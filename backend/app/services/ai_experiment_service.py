"""Persist offline experiment outcomes without copying source note contents."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.persistence.models import AIExperiment
from app.services.event_service import record_event


def _decision(result: dict) -> str:
    if result.get("criterion_presented") is not True:
        return "inconclusive"
    if result.get("status") != "completed":
        return "inconclusive"
    evaluation = result.get("evaluation") or {}
    return evaluation.get("decision", "inconclusive")


def _safe_metrics(result: dict) -> dict:
    evaluation = result.get("evaluation") or {}
    return {
        key: evaluation.get(key)
        for key in ("baseline", "candidate", "criterion")
        if evaluation.get(key) is not None
    }


def _safe_criterion(result: dict) -> dict:
    return {
        "criterion_presented": result.get("criterion_presented") is True,
        "completeness": "candidate > baseline",
        "attribution_accuracy": "candidate >= baseline",
        "unsupported_claims": 0,
        "all_cases_required": True,
    }


def _reason(decision: str, result: dict) -> str:
    if decision == "accepted":
        return "Candidate met the presented acceptance criterion on the complete synthetic evaluation set."
    if decision == "rejected":
        return "Candidate did not meet one or more presented acceptance criteria."
    reason_code = result.get("reason_code")
    if reason_code == "CANDIDATE_RUNTIME_UNAVAILABLE":
        return "The configured local Ollama runtime was unavailable; no model outputs were evaluated."
    if reason_code == "CANDIDATE_MODEL_UNAVAILABLE":
        return "Candidate model was not installed locally; no model download was attempted."
    if reason_code == "CANDIDATE_RUN_INCOMPLETE":
        return "Candidate run was incomplete or returned invalid output; AI remains disabled."
    return "The experiment did not produce a complete candidate evaluation."


def record_ai_experiment(
    session: Session,
    result: dict,
    *,
    report_dir: Path | None = None,
) -> dict:
    """Write a report, persist its metadata, and journal safe start/terminal events."""
    run = result.get("run") or {}
    decision = _decision(result)
    experiment_id = uuid4()
    operation_id = uuid4()
    report_root = report_dir or Path(__file__).resolve().parents[3] / "ai_experiments" / "reports" / "v1"
    report_root.mkdir(parents=True, exist_ok=True)

    started = record_event(
        session,
        event_type="ai.experiment",
        phase="started",
        operation_id=operation_id,
        parameters={"resource_id": str(experiment_id), "data_mode": "synthetic"},
    )
    session.commit()

    report = {
        "report_version": "1",
        "experiment_id": str(experiment_id),
        "recorded_at": datetime.now(UTC).isoformat(),
        "hypothesis_id": "synthetic-note-extraction-v1",
        "decision": decision,
        "reason": _reason(decision, result),
        "run": {
            "baseline_version": run.get("baseline_version", "employee-count-rules-v1"),
            "model_id": run.get("model_id", "qwen3:4b"),
            "model_hash": run.get("model_hash"),
            "runtime_version": run.get("runtime_version", "unavailable"),
            "prompt_version": run.get("prompt_version", "employee-count-json-v1"),
            "generation_parameters": run.get("generation_parameters", {}),
            "dataset_version": run.get("dataset_version", "synthetic-notes-v1"),
            "dataset_hash": run.get("dataset_hash", "0" * 64),
            "seed": run.get("seed", 20261130),
            "local_runtime_probes": run.get("local_runtime_probes", {}),
        },
        "metrics": _safe_metrics(result),
        "acceptance_criterion": _safe_criterion(result),
        "limitations": [
            "Synthetic notes only; this result does not establish performance on bank or customer data.",
            "AI output remains excluded from cards because no candidate evaluation has passed the complete criterion.",
            "Alternative runtime probes inspected only loopback model-list endpoints and did not send note text.",
        ],
    }
    target = (report_root / f"ai-experiment-{experiment_id}.json").resolve()
    temporary = target.with_suffix(".json.tmp")
    try:
        if report_root.resolve() not in target.parents:
            raise ValueError("Experiment report path must remain within its report directory")
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(target)
        report_hash = hashlib.sha256(target.read_bytes()).hexdigest()

        model_hash = run.get("model_hash")
        experiment = AIExperiment(
            experiment_id=experiment_id,
            hypothesis_id=report["hypothesis_id"],
            baseline_version=report["run"]["baseline_version"],
            model_id=report["run"]["model_id"],
            model_hash=model_hash if isinstance(model_hash, str) and model_hash else None,
            runtime_version=report["run"]["runtime_version"],
            prompt_version=report["run"]["prompt_version"],
            generation_parameters=report["run"]["generation_parameters"],
            dataset_version=report["run"]["dataset_version"],
            dataset_hash=report["run"]["dataset_hash"],
            seed=report["run"]["seed"],
            metrics=report["metrics"],
            acceptance_criterion=report["acceptance_criterion"],
            decision=decision,
            reason=report["reason"],
            report_path=str(target),
            report_hash=report_hash,
        )
        session.add(experiment)
        record_event(
            session,
            event_type="ai.experiment",
            phase="succeeded",
            operation_id=operation_id,
            previous_event_id=started.event_id,
            outcome_code=decision.upper(),
            parameters={"resource_id": str(experiment_id), "data_mode": "synthetic"},
        )
        session.commit()
    except Exception:
        session.rollback()
        target.unlink(missing_ok=True)
        temporary.unlink(missing_ok=True)
        record_event(
            session,
            event_type="ai.experiment",
            phase="failed",
            operation_id=operation_id,
            previous_event_id=started.event_id,
            outcome_code="REPORT_WRITE_FAILED",
            message_code="AI_EXPERIMENT_RECORD_FAILED",
            parameters={"resource_id": str(experiment_id), "data_mode": "synthetic"},
        )
        session.commit()
        raise
    return report


def get_ai_experiment(session: Session, experiment_id: UUID) -> AIExperiment | None:
    return session.get(AIExperiment, experiment_id)
