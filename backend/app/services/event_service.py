"""Safe event journal writes for reproducible workflows."""

from datetime import UTC, datetime
import re
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.persistence.models.events import SystemEvent

_ALLOWED_PARAMETER_KEYS = frozenset(
    {
        "filters_hash",
        "low_n",
        "format",
        "snapshot_id",
        "snapshot_version",
        "selected_fields",
        "data_mode",
        "resource_id",
        "group_by",
        "idempotency_key_hash",
        "request_hash",
    }
)
_FORMATS = frozenset({"csv", "svg", "png", "pdf", "pptx", "json"})
_MODES = frozenset({"synthetic", "public"})


def _safe_parameters(parameters: dict[str, object] | None) -> dict[str, object]:
    safe: dict[str, object] = {}
    for key, value in (parameters or {}).items():
        if key not in _ALLOWED_PARAMETER_KEYS:
            continue
        if key in {"filters_hash", "idempotency_key_hash", "request_hash"}:
            if isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value.lower()):
                safe[key] = value.lower()
        elif key == "low_n":
            if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
                safe[key] = value
        elif key == "format":
            if isinstance(value, str) and value.lower() in _FORMATS:
                safe[key] = value.lower()
        elif key == "data_mode":
            if isinstance(value, str) and value in _MODES:
                safe[key] = value
        elif key == "snapshot_version":
            if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
                safe[key] = value
        elif key in {"snapshot_id", "resource_id"}:
            try:
                safe[key] = str(UUID(str(value)))
            except (ValueError, TypeError, AttributeError):
                continue
        elif key in {"selected_fields", "group_by"}:
            if isinstance(value, (list, tuple)) and len(value) <= 50 and all(
                isinstance(item, str) and 0 < len(item) <= 80 and item.replace("_", "").isalnum()
                for item in value
            ):
                safe[key] = list(value)
    return safe


def _safe_snapshot_versions(values: list[dict[str, object]] | None) -> list[dict[str, object]]:
    safe: list[dict[str, object]] = []
    for value in values or []:
        item: dict[str, object] = {}
        raw_id = value.get("snapshot_id")
        try:
            item["snapshot_id"] = str(UUID(str(raw_id)))
        except (ValueError, TypeError, AttributeError):
            continue
        version = value.get("version")
        if isinstance(version, int) and not isinstance(version, bool) and version >= 1:
            item["version"] = version
        snapshot_date = value.get("snapshot_date")
        if isinstance(snapshot_date, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", snapshot_date):
            item["snapshot_date"] = snapshot_date
        safe.append(item)
    return safe


def record_event(
    session: Session,
    *,
    event_type: str,
    phase: str,
    operation_id: UUID | None = None,
    demo_role: str | None = None,
    snapshot_ids: list[UUID] | None = None,
    snapshot_versions: list[dict[str, object]] | None = None,
    analysis_run_id: UUID | None = None,
    report_id: UUID | None = None,
    import_report_id: UUID | None = None,
    previous_event_id: UUID | None = None,
    outcome_code: str | None = None,
    duration_ms: int | None = None,
    message_code: str | None = None,
    parameters: dict[str, object] | None = None,
) -> SystemEvent:
    """Add one event containing only safe, allowlisted metadata."""
    if phase not in {"started", "succeeded", "failed"}:
        raise ValueError("phase must be started, succeeded, or failed")
    if not event_type or len(event_type) > 120 or not re.fullmatch(r"[a-z0-9_.-]+", event_type):
        raise ValueError("event_type must be a safe code of 1 to 120 characters")
    if duration_ms is not None and duration_ms < 0:
        raise ValueError("duration_ms cannot be negative")
    for code_name, code_value in (("outcome_code", outcome_code), ("message_code", message_code)):
        if code_value is not None and (len(code_value) > 100 or not re.fullmatch(r"[A-Z0-9_]+", code_value)):
            raise ValueError(f"{code_name} must be a safe uppercase code")
    if demo_role is not None and (len(demo_role) > 40 or not re.fullmatch(r"[a-z_]+", demo_role)):
        raise ValueError("demo_role must be a safe role code")
    event = SystemEvent(
        event_id=uuid4(),
        operation_id=operation_id or uuid4(),
        event_type=event_type,
        phase=phase,
        occurred_at=datetime.now(UTC),
        demo_role=demo_role,
        snapshot_ids=[str(value) for value in (snapshot_ids or [])],
        snapshot_versions=_safe_snapshot_versions(snapshot_versions),
        analysis_run_id=analysis_run_id,
        report_id=report_id,
        import_report_id=import_report_id,
        previous_event_id=previous_event_id,
        outcome_code=outcome_code,
        duration_ms=duration_ms,
        message_code=message_code,
        parameters_json=_safe_parameters(parameters),
    )
    session.add(event)
    return event
