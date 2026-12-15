from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from app.persistence.models import AIExperiment, SystemEvent
from app.services.ai_experiment_service import record_ai_experiment


def test_experiment_service_persists_report_decision_and_safe_event_pair(db_session, tmp_path: Path):
    result = {
        "status": "inconclusive",
        "reason_code": "CANDIDATE_RUNTIME_UNAVAILABLE",
        "criterion_presented": True,
        "run": {
            "baseline_version": "employee-count-rules-v1",
            "model_id": "qwen3:4b",
            "model_hash": None,
            "runtime_version": "unavailable",
            "prompt_version": "employee-count-json-v1",
            "generation_parameters": {"temperature": 0, "seed": 20261130},
            "dataset_version": "synthetic-notes-v1",
            "dataset_hash": "a" * 64,
            "seed": 20261130,
        },
        "evaluation": {"baseline": {"completeness": 0.75, "unsupported_claims": 0}},
    }

    report = record_ai_experiment(db_session, result, report_dir=tmp_path)

    persisted = db_session.get(AIExperiment, UUID(report["experiment_id"]))
    events = list(db_session.scalars(select(SystemEvent).order_by(SystemEvent.occurred_at, SystemEvent.event_id)))
    assert persisted is not None
    assert persisted.decision == "inconclusive"
    assert Path(persisted.report_path).is_file()
    assert persisted.report_hash
    assert [event.phase for event in events] == ["started", "succeeded"]
    assert events[0].operation_id == events[1].operation_id
    assert events[1].previous_event_id == events[0].event_id
    assert events[0].parameters_json == events[1].parameters_json == {
        "resource_id": str(persisted.experiment_id),
        "data_mode": "synthetic",
    }
    saved_report = json.loads(Path(persisted.report_path).read_text(encoding="utf-8"))
    assert saved_report["decision"] == "inconclusive"
    assert "exact_excerpt" not in str(saved_report)
    assert "125 сотрудников" not in str(saved_report)
