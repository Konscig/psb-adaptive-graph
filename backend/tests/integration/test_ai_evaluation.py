from __future__ import annotations

import json
import runpy
from pathlib import Path

import pytest

from app.services.ai_evaluation import compare_extractions, make_candidate_input, validate_case


def case(case_id: str, note: str, expected: list[dict]) -> dict:
    return {"case_id": case_id, "data_mode": "synthetic", "note": note, "expected_facts": expected}


def fact(value: int, excerpt: str) -> dict:
    return {"kind": "employee_count", "value": value, "excerpt": excerpt}


def test_candidate_must_improve_completeness_without_losing_attribution_or_making_claims():
    note_a = "В синтетической анкете DEMO-001 указано 125 сотрудников."
    note_b = "По синтетической записи DEMO-002 численность составляет 80 человек."
    cases = [
        case("a", note_a, [fact(125, "125 сотрудников")]),
        case("b", note_b, [fact(80, "80 человек")]),
    ]
    baseline = {"a": [fact(125, "125 сотрудников")], "b": []}
    candidate = {"a": [fact(125, "125 сотрудников")], "b": [fact(80, "80 человек")]}

    report = compare_extractions(cases, baseline, candidate)

    assert report["baseline"]["completeness"] == 0.5
    assert report["candidate"]["completeness"] == 1.0
    assert report["candidate"]["attribution_accuracy"] == 1.0
    assert report["candidate"]["unsupported_claims"] == 0
    assert report["decision"] == "accepted"


def test_wrong_excerpt_and_extra_claims_are_unsupported_and_lower_attribution():
    note = "В синтетической анкете DEMO-003 указано 125 сотрудников."
    cases = [case("a", note, [fact(125, "125 сотрудников")])]
    candidate = {"a": [fact(125, "125 сотрудников"), fact(900, "900 сотрудников") ]}

    report = compare_extractions(cases, {"a": [fact(125, "125 сотрудников")]}, candidate)

    assert report["candidate"]["attribution_accuracy"] == 0.5
    assert report["candidate"]["unsupported_claims"] == 1
    assert report["decision"] == "rejected"


@pytest.mark.parametrize(
    "invalid_case",
    [
        {"case_id": "public", "data_mode": "public", "note": "", "expected_facts": []},
        {"case_id": "feedback", "data_mode": "synthetic", "note": "synthetic", "expected_facts": [], "manager_feedback": "approved"},
        {"case_id": "bank", "data_mode": "synthetic", "note": "synthetic", "expected_facts": [], "bank_data": {"balance": 10}},
    ],
)
def test_evaluation_rejects_public_bank_and_manager_feedback_inputs(invalid_case):
    with pytest.raises(ValueError):
        validate_case(invalid_case)


def test_candidate_input_contains_only_synthetic_note_and_case_id():
    clean_case = case("synthetic-1", "DEMO-001: 125 сотрудников", [])
    prompt_input = make_candidate_input(clean_case)

    assert prompt_input == {"case_id": "synthetic-1", "data_mode": "synthetic", "note": "DEMO-001: 125 сотрудников"}
    assert "expected_facts" not in prompt_input
    assert "manager_feedback" not in prompt_input


def test_local_candidate_runner_is_approval_gated_reproducible_and_sends_only_note(tmp_path):
    repo_root = Path(__file__).resolve().parents[3]
    runner = runpy.run_path(str(repo_root / "ai_experiments/scripts/evaluate_extraction.py"))
    cases, dataset_hash = runner["load_cases"]()
    protocol = tmp_path / "protocol.md"
    protocol.write_text("**Criterion status: presented to customer on 2026-11-30.**\n", encoding="utf-8")
    calls = []

    def fake_post(url, path, payload=None):
        calls.append((url, path, payload))
        if path == "/api/version":
            return {"version": "test-runtime"}
        if path == "/api/tags":
            return {"models": [{"name": "qwen3:4b", "digest": "sha256:test-model"}]}
        return {"response": json.dumps({"facts": []})}

    result = runner["evaluate_candidate"](
        cases=cases,
        dataset_hash=dataset_hash,
        criterion_presented=True,
        protocol_path=protocol,
        post_json=fake_post,
    )

    assert result["status"] == "completed"
    assert result["run"]["dataset_hash"] == dataset_hash
    assert result["run"]["model_hash"] == "sha256:test-model"
    assert len([call for call in calls if call[1] == "/api/generate"]) == len(cases)
    for url, path, payload in calls:
        assert url == "http://127.0.0.1:11434"
        if path == "/api/generate":
            assert payload["options"]["temperature"] == 0
            assert "expected_facts" not in payload["prompt"]
            assert "manager_feedback" not in payload["prompt"]


def test_local_candidate_runner_refuses_unapproved_or_remote_execution(tmp_path):
    repo_root = Path(__file__).resolve().parents[3]
    runner = runpy.run_path(str(repo_root / "ai_experiments/scripts/evaluate_extraction.py"))
    cases, dataset_hash = runner["load_cases"]()
    protocol = tmp_path / "protocol.md"
    protocol.write_text("**Criterion status: pending.**\n", encoding="utf-8")
    with pytest.raises(PermissionError):
        runner["evaluate_candidate"](cases=cases, dataset_hash=dataset_hash, criterion_presented=True, protocol_path=protocol)

    protocol.write_text("**Criterion status: presented to customer on 2026-11-30.**\n", encoding="utf-8")
    with pytest.raises(ValueError, match="loopback"):
        runner["evaluate_candidate"](
            cases=cases,
            dataset_hash=dataset_hash,
            criterion_presented=True,
            protocol_path=protocol,
            base_url="https://example.test",
        )


def test_unavailable_candidate_records_local_runtime_probes_without_note_payload(tmp_path):
    from urllib.error import URLError

    repo_root = Path(__file__).resolve().parents[3]
    runner = runpy.run_path(str(repo_root / "ai_experiments/scripts/evaluate_extraction.py"))
    cases, dataset_hash = runner["load_cases"]()
    protocol = tmp_path / "protocol.md"
    protocol.write_text("**Criterion status: presented to customer on 2026-11-30.**\n", encoding="utf-8")

    def offline_post(_url, _path, _payload=None):
        raise URLError("no local model service")

    result = runner["evaluate_candidate"](
        cases=cases,
        dataset_hash=dataset_hash,
        criterion_presented=True,
        protocol_path=protocol,
        post_json=offline_post,
        probe_alternatives=lambda: {"lm_studio": "unavailable", "llama_cpp": "unavailable"},
    )

    assert result["status"] == "inconclusive"
    assert result["reason_code"] == "CANDIDATE_RUNTIME_UNAVAILABLE"
    assert result["run"]["local_runtime_probes"] == {
        "ollama": "unavailable",
        "lm_studio": "unavailable",
        "llama_cpp": "unavailable",
    }


def test_versioned_rules_baseline_covers_all_labeled_cases_and_exact_excerpts():
    repo_root = Path(__file__).resolve().parents[3]
    runner = runpy.run_path(str(repo_root / "ai_experiments/scripts/evaluate_extraction.py"))
    cases, _ = runner["load_cases"]()
    baseline = runner["baseline_outputs"](cases)

    report = compare_extractions(cases, baseline, baseline)

    assert report["baseline"]["correctly_extracted_facts"] == 6
    assert report["baseline"]["expected_facts"] == 7
    assert report["baseline"]["completeness"] == 6 / 7
    assert report["baseline"]["attribution_accuracy"] == 1.0
    assert report["baseline"]["unsupported_claims"] == 0
    assert runner["RULES_VERSION"] == "employee-count-rules-v1"
