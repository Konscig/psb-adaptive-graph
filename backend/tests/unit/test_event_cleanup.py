from sqlalchemy import select

from app.persistence.models import SystemEvent
from app.services.event_service import record_event
from app.cli import clear_demo_history


def test_manual_cleanup_removes_journal_events_only(db_session):
    event = record_event(db_session, event_type="coverage.run", phase="succeeded", outcome_code="OK")
    db_session.commit()

    removed = clear_demo_history(db_session)

    assert removed == 1
    assert db_session.scalar(select(SystemEvent).where(SystemEvent.event_id == event.event_id)) is None
