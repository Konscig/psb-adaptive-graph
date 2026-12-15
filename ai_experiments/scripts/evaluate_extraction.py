"""Run a local, offline-only Ollama extraction evaluation after criterion presentation."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[1]
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from app.services.ai_evaluation import compare_extractions, make_candidate_input, validate_case  # noqa: E402
from baseline_extractor import RULES_VERSION, extract  # noqa: E402

DATASET_VERSION = "synthetic-notes-v1"
PROMPT_VERSION = "employee-count-json-v1"
DEFAULT_MODEL = "qwen3:4b"
DEFAULT_SEED = 20261130
DEFAULT_DATASET = REPO_ROOT / "ai_experiments" / "datasets" / "v1" / "cases.jsonl"
DEFAULT_PROTOCOL = REPO_ROOT / "ai_experiments" / "protocol.md"
GENERATION_PARAMETERS = {"temperature": 0, "seed": DEFAULT_SEED, "num_predict": 512, "format": "json"}


def load_cases(path: Path = DEFAULT_DATASET) -> tuple[list[dict[str, Any]], str]:
    raw = path.read_bytes()
    cases = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    for case in cases:
        validate_case(case)
    return cases, hashlib.sha256(raw).hexdigest()


def baseline_outputs(cases: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    return {case["case_id"]: extract(case["note"]) for case in cases}


def make_prompt(case: dict[str, Any]) -> str:
    model_input = make_candidate_input(case)
    return (
        "Извлеки только явно указанные сведения о численности сотрудников из синтетической заметки. "
        "Не делай выводов. Каждый факт должен включать точную непрерывную цитату из заметки. "
        'Верни только JSON вида {"facts":[{"kind":"employee_count","value":42,"excerpt":"точный фрагмент"}]}.\n'
        f"Заметка: {json.dumps(model_input['note'], ensure_ascii=False)}"
    )


def protocol_was_presented(path: Path = DEFAULT_PROTOCOL) -> bool:
    try:
        protocol = path.read_text(encoding="utf-8")
    except OSError:
        return False
    return bool(re.search(r"^\*\*Criterion status: presented to customer on \d{4}-\d{2}-\d{2}\.\*\*", protocol, re.MULTILINE))


def _post_json(base_url: str, path: str, payload: dict[str, Any] | None = None, *, timeout: int = 120) -> dict[str, Any]:
    parsed = urlparse(base_url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("Ollama URL must use local loopback HTTP")
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(f"{base_url.rstrip('/')}{path}", data=body, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=timeout) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not isinstance(result, dict):
        raise ValueError("Ollama returned an invalid response")
    return result


def probe_alternative_local_runtimes() -> dict[str, str]:
    """Check local model-list endpoints only; no note text or prompts are sent."""
    probes = {
        "lm_studio": "http://127.0.0.1:1234/v1/models",
        "llama_cpp": "http://127.0.0.1:8080/v1/models",
    }
    results: dict[str, str] = {}
    for runtime, url in probes.items():
        try:
            parsed = urlparse(url)
            if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
                results[runtime] = "not_checked_nonlocal"
                continue
            with urlopen(url, timeout=1) as response:
                payload = json.loads(response.read(4096).decode("utf-8"))
            results[runtime] = "available" if isinstance(payload, dict) else "invalid_response"
        except (OSError, HTTPError, URLError, TimeoutError, json.JSONDecodeError):
            results[runtime] = "unavailable"
    return results


def _runtime_details(post_json, base_url: str, model: str) -> dict[str, str]:
    version = post_json(base_url, "/api/version").get("version")
    tags = post_json(base_url, "/api/tags").get("models", [])
    selected = next((item for item in tags if item.get("name") == model or item.get("model") == model), None)
    if not version:
        raise ValueError("Ollama did not provide a runtime version")
    if selected is None:
        raise ValueError("Candidate model is not installed locally; no model download was attempted")
    digest = selected.get("digest")
    if not isinstance(digest, str) or not digest:
        raise ValueError("Local candidate did not provide a model digest")
    return {"runtime_version": str(version), "model_id": model, "model_hash": digest}


def _candidate_facts(post_json, base_url: str, model: str, prompt: str, *, seed: int) -> list[dict[str, Any]]:
    parameters = {**GENERATION_PARAMETERS, "seed": seed}
    response = post_json(
        base_url,
        "/api/generate",
        {"model": model, "prompt": prompt, "stream": False, "options": parameters},
    )
    generated = response.get("response")
    if not isinstance(generated, str):
        raise ValueError("Candidate returned no JSON response")
    parsed = json.loads(generated)
    facts = parsed.get("facts") if isinstance(parsed, dict) else None
    if not isinstance(facts, list) or len(facts) > 100:
        raise ValueError("Candidate output must contain a facts list")
    normalized = []
    for fact in facts:
        if not isinstance(fact, dict) or set(fact) != {"kind", "value", "excerpt"}:
            raise ValueError("Candidate facts must contain only kind, value, and excerpt")
        normalized.append(fact)
    return normalized


def evaluate_candidate(
    *,
    cases: list[dict[str, Any]],
    dataset_hash: str,
    model: str = DEFAULT_MODEL,
    base_url: str = "http://127.0.0.1:11434",
    seed: int = DEFAULT_SEED,
    criterion_presented: bool = False,
    protocol_path: Path = DEFAULT_PROTOCOL,
    post_json=_post_json,
    probe_alternatives=probe_alternative_local_runtimes,
) -> dict[str, Any]:
    """Evaluate the configured local model; never downloads weights or uses a remote host."""
    if not criterion_presented or not protocol_was_presented(protocol_path):
        raise PermissionError("The experiment criterion must be presented in the protocol before candidate execution")
    parsed_base = urlparse(base_url)
    if parsed_base.scheme != "http" or parsed_base.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("Ollama URL must use local loopback HTTP")
    for case in cases:
        validate_case(case)
    run = {
        "baseline_version": RULES_VERSION,
        "model_id": model,
        "model_hash": None,
        "runtime_version": "unavailable",
        "prompt_version": PROMPT_VERSION,
        "generation_parameters": {**GENERATION_PARAMETERS, "seed": seed},
        "dataset_version": DATASET_VERSION,
        "dataset_hash": dataset_hash,
        "seed": seed,
    }
    base = baseline_outputs(cases)
    try:
        details = _runtime_details(post_json, base_url, model)
        run.update(details)
        outputs: dict[str, list[dict[str, Any]]] = {}
        for case in cases:
            outputs[case["case_id"]] = _candidate_facts(
                post_json,
                base_url,
                model,
                make_prompt(case),
                seed=seed,
            )
        comparison = compare_extractions(cases, base, outputs)
        return {"status": "completed", "reason_code": None, "criterion_presented": True, "evaluation": comparison, "run": run}
    except (OSError, HTTPError, URLError, TimeoutError, json.JSONDecodeError, ValueError, KeyError) as exc:
        if isinstance(exc, (OSError, HTTPError, URLError, TimeoutError)):
            reason_code = "CANDIDATE_RUNTIME_UNAVAILABLE"
        elif "not installed locally" in str(exc):
            reason_code = "CANDIDATE_MODEL_UNAVAILABLE"
        else:
            reason_code = "CANDIDATE_RUN_INCOMPLETE"
        run["local_runtime_probes"] = {"ollama": "unavailable", **probe_alternatives()}
        return {
            "status": "inconclusive",
            "reason_code": reason_code,
            "reason": str(exc)[:240],
            "evaluation": {
                "baseline": compare_extractions(cases, base, base)["baseline"],
                "candidate": None,
            },
            "criterion_presented": True,
            "run": run,
        }


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--criterion-presented", action="store_true", help="Confirm the criterion is recorded in the protocol")
    args = parser.parse_args()
    cases, dataset_hash = load_cases()
    try:
        result = evaluate_candidate(
            cases=cases,
            dataset_hash=dataset_hash,
            model=args.model,
            base_url=args.ollama_url,
            seed=args.seed,
            criterion_presented=args.criterion_presented,
        )
    except PermissionError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
