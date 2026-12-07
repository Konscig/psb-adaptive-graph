"""Evaluate real provider through the import API against fixed synthetic cases."""

import argparse
import json
import os
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.domain.data_mode import is_valid_synthetic_inn
from app.main import create_app
from app.persistence.database import get_session
from app.persistence.models import Base, ClientSnapshotProfile, DataSnapshot
from app.services import document_import
from app.services import document_payloads
from app.services.document_fragments import read_fragments
from app.services.import_parser import UploadParseError
from app.settings import settings

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
ORIGIN = "http://127.0.0.1:8000"


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def keys(rows):
    return {
        (row["source_client_id"], field): value
        for row in rows
        if row.get("source_client_id")
        for field, value in row.items()
        if value not in (None, "", "unknown") and field != "snapshot_date"
    }


def diff(case, preview):
    expected, actual = keys(case["rows"]), keys(preview.get("rows", []))
    expected["document", "snapshot_date"] = case["date"]
    actual["document", "snapshot_date"] = preview.get("suggested_snapshot_date")
    matched, missing, wrong, extra = [], [], [], []
    for (client_id, field), value in expected.items():
        got = actual.get((client_id, field))
        if value == got and value is not None:
            matched.append([client_id, field])
        elif got is None and value is not None:
            missing.append([client_id, field, value])
        elif value != got:
            wrong.append([client_id, field, value, got])
    for (client_id, field), value in actual.items():
        if (client_id, field) not in expected:
            extra.append([client_id, field, value])
    return dict(matched=matched, missing=missing, wrong=wrong, extra=extra)


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=ROOT, help="Directory containing cases.json and inputs/")
    parser.add_argument("--prepare", action="store_true", help="Inspect synthetic inputs and pin their SHA-256 without a network call")
    parser.add_argument("--replay", type=Path, help="Reuse recorded raw model answers for the same corpus, without network")
    parser.add_argument("--tokenizer", type=Path, help="Path to the published GigaChat tokenizer")
    parser.add_argument("--fragment-budget", type=int, help="Override the document-only request budget for one experiment")
    parser.add_argument("--case", action="append", help="Select input names for a diagnostic run")
    parser.add_argument("--report", default="results.json", help="Output file for this run")
    args = parser.parse_args()
    root = args.dataset
    cases = json.loads((root / "cases.json").read_text(encoding="utf-8"))
    inputs = {case["file"]: (root / "inputs" / case["file"]).read_bytes() for case in cases}
    fingerprints = {name: sha256(content).hexdigest() for name, content in inputs.items()}
    if args.prepare:
        for case in cases:
            name = case["file"]
            try:
                fragments, formulas = read_fragments(name.rsplit(".", 1)[1], inputs[name], max_rows=50_000, max_chars=40_000)
            except UploadParseError as error:
                if error.code != case.get("preview_error"):
                    raise
                print(f"{name}: expected parser rejection {error.code}")
                continue
            print(f"{name}: {len(fragments)} fragments, formulas={formulas}")
            assert fragments
            assert not case.get("preview_error"), f"Parser accepted unexpected input: {name}"
        save(root / "sha256.json", fingerprints)
        return
    if fingerprints != json.loads((root / "sha256.json").read_text(encoding="utf-8")):
        raise SystemExit("Synthetic inputs differ from the approved SHA-256 list. The network was not used.")
    if args.case:
        if not set(args.case) <= inputs.keys():
            raise SystemExit("Selected case is outside the approved corpus")
        cases = [case for case in cases if case["file"] in args.case]
        inputs = {case["file"]: inputs[case["file"]] for case in cases}

    replay = None
    if args.replay:
        replay = {case["file"]: case["provider"]
                  for case in json.loads(args.replay.read_text(encoding="utf-8"))["cases"]}
        if not inputs.keys() <= replay.keys() or (not args.case and replay.keys() != inputs.keys()):
            raise SystemExit("Replay report lists a different corpus")
        if not any(previous.get("calls") for previous in replay.values()):
            document_payloads.fragment_tokens = lambda _: 0
    if replay is None and not os.environ.get("LLM_API_KEY"):
        for envfile in (REPO / ".env", REPO / "backend/app/config/.env"):
            if envfile.is_file() and (key := dotenv_values(envfile).get("LLM_API_KEY")):
                os.environ["LLM_API_KEY"] = key
                break
    if replay is None and not os.environ.get("LLM_API_KEY"):
        raise SystemExit("LLM_API_KEY is missing")

    settings.allowed_origin = ORIGIN
    settings.document_llm_enabled = True
    settings.document_llm_approved_sha256 = ",".join(fingerprints.values())
    if args.tokenizer:
        settings.document_llm_tokenizer_file = args.tokenizer
    if args.fragment_budget is not None:
        settings.document_llm_max_fragment_tokens = args.fragment_budget
    engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def register(dbapi, _):
        dbapi.create_function("is_valid_synthetic_inn", 1, is_valid_synthetic_inn)
        dbapi.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)

    def new_session():
        with Session(engine, autoflush=False, expire_on_commit=False) as session:
            yield session

    application = create_app()
    application.dependency_overrides[get_session] = new_session

    @asynccontextmanager
    async def evaluation_lifespan(_):
        yield

    application.router.lifespan_context = evaluation_lifespan
    remote = document_import.request_document_fields
    provider = {}
    recorded = None

    def observed_provider(payload):
        provider["called"] = True
        calls = provider.setdefault("calls", [])
        digest = sha256(payload.encode("utf-8")).hexdigest()
        try:
            if recorded is None:
                result, provenance = remote(payload)
            elif recorded.get("calls"):
                previous = recorded["calls"][len(calls)]
                if previous.get("payload_sha256") != digest:
                    raise UploadParseError("DOCUMENT_LLM_INVALID_RESPONSE", "Вход запроса отличается от сохранённой записи")
                result, provenance = previous["synthetic_response"], previous.get("provenance", {})
            elif "synthetic_response" in recorded:
                result, provenance = recorded["synthetic_response"], recorded.get("provenance", {})
            else:
                raise UploadParseError("DOCUMENT_LLM_INVALID_RESPONSE", "Нет сохранённого ответа модели")
        except UploadParseError as error:
            cause = error.__cause__
            provider["error_class"] = type(cause).__name__ if cause is not None else None
            provider["http_status"] = getattr(cause, "code", None)
            raise
        rows = result.get("rows")
        calls.append({"payload_sha256": digest, "provenance": provenance, "synthetic_response": result})
        provider.update(provenance=provenance, returned_rows=len(rows) if isinstance(rows, list) else None,
                        synthetic_response=result)
        return result, provenance

    document_import.request_document_fields = observed_provider
    results = []
    with TestClient(application, base_url=ORIGIN, headers={"Origin": ORIGIN}, raise_server_exceptions=False) as client:
        for case in cases:
            name = case["file"]
            recorded = replay[name] if replay is not None else None
            provider.clear()
            start = perf_counter()
            response = client.post("/api/v1/imports/preview", files={"file": (name, inputs[name])})
            elapsed = round(perf_counter() - start, 2)
            body = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
            entry = {"file": name, "preview_status": response.status_code, "seconds": elapsed, "provider": dict(provider)}
            entry["preview_matches_expected"] = (
                response.status_code == case.get("preview_status", 201)
                and (not case.get("preview_error") or (body.get("error") or {}).get("code") == case["preview_error"])
            )
            if response.status_code == 201:
                issues = {issue["code"] for issue in body["issues"]}
                entry.update(
                    rows=body["rows"], issues=body["issues"], date_sources=body.get("snapshot_date_sources"),
                    field_sources=body.get("field_sources"), date=body["suggested_snapshot_date"],
                    can_confirm=body["can_confirm"], diff=diff(case, body),
                    expected_issue_found=(case.get("expected_issue") in issues) if case.get("expected_issue") else None,
                )
                confirmed = client.post("/api/v1/snapshots", headers={"Idempotency-Key": str(uuid4())}, json={
                    "preview_id": body["preview_id"],
                    "column_mapping": body["proposed_mapping"],
                    "snapshot_date": body["suggested_snapshot_date"] or "2026-11-30",
                    "demo_role": "administrator",
                    "accepted_warnings": body["warnings"],
                })
                entry["confirmation_status"] = confirmed.status_code
                expected_confirmation = 201 if case["confirmable"] else 422
                entry["confirmation_matches_expected"] = confirmed.status_code == expected_confirmation
                if confirmed.status_code != 201:
                    entry["confirmation_error"] = confirmed.json().get("error")
            else:
                entry["error"] = body.get("error")
                entry["diff"] = diff(case, {})
            results.append(entry)
            with Session(engine) as session:
                snapshot_count = session.scalar(select(func.count()).select_from(DataSnapshot))
                profile_count = session.scalar(select(func.count()).select_from(ClientSnapshotProfile))
            save(root / args.report, {"mode": "replay" if replay is not None else "live",
                                      "input_sha256": fingerprints, "snapshots": snapshot_count,
                                      "profiles": profile_count, "cases": results})
            print(f"{name}: HTTP {response.status_code}, {elapsed}s, "
                  f"matched={len(entry['diff']['matched'])}, missing={len(entry['diff']['missing'])}, "
                  f"wrong={len(entry['diff']['wrong'])}, extra={len(entry['diff']['extra'])}, "
                  f"confirm={entry.get('confirmation_status')}, cause={provider.get('http_status') or provider.get('error_class')}",
                  flush=True)
            if provider.get("http_status") in {401, 403}:
                break


if __name__ == "__main__":
    run()
