"""Initial schema for synthetic and public DMS demo modes."""

from alembic import op

from app.persistence.models import Base  # noqa: F401 - imports all mapped tables

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    op.execute(
        """
        CREATE FUNCTION is_valid_synthetic_inn(value text) RETURNS boolean AS $$
        DECLARE
            digits text;
            weights integer[] := ARRAY[2, 4, 10, 3, 5, 9, 4, 6, 8];
            total integer := 0;
            i integer;
        BEGIN
            IF value IS NULL THEN RETURN true; END IF;
            IF value !~ '^DEMO-[0-9]{10}$' THEN RETURN false; END IF;
            digits := substring(value from 6 for 10);
            FOR i IN 1..9 LOOP
                total := total + substring(digits from i for 1)::integer * weights[i];
            END LOOP;
            RETURN substring(digits from 10 for 1)::integer = ((total % 11) % 10);
        END;
        $$ LANGUAGE plpgsql IMMUTABLE
        """
    )
    Base.metadata.create_all(bind=bind)
    op.execute(
        """
        CREATE FUNCTION reject_immutable_snapshot_change() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'data snapshots are immutable; create a child version';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER data_snapshots_immutable BEFORE UPDATE OR DELETE ON data_snapshots "
        "FOR EACH ROW EXECUTE FUNCTION reject_immutable_snapshot_change()"
    )
    op.execute(
        """
        CREATE FUNCTION reject_data_mode_change() RETURNS trigger AS $$
        BEGIN
            IF NEW.data_mode IS DISTINCT FROM OLD.data_mode THEN
                RAISE EXCEPTION 'data_mode is immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    for table in ("data_package_versions", "data_sources", "source_observations"):
        op.execute(
            f"CREATE TRIGGER {table}_mode_immutable BEFORE UPDATE OF data_mode ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION reject_data_mode_change()"
        )
    op.execute(
        """
        CREATE FUNCTION protect_system_event_journal() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'DELETE' AND current_setting('app.demo_cleanup', true) = 'on' THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION 'system events are append-only; use explicit demo cleanup';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER system_events_append_only BEFORE UPDATE OR DELETE ON system_events "
        "FOR EACH ROW EXECUTE FUNCTION protect_system_event_journal()"
    )
    op.execute(
        """
        CREATE FUNCTION require_verified_card_evidence() RETURNS trigger AS $$
        BEGIN
            IF NEW.evidence_role = 'supports' AND NOT EXISTS (
                SELECT 1 FROM evidence_items e
                WHERE e.evidence_id = NEW.evidence_id
                  AND e.link_status = 'verified'
                  AND e.exact_excerpt <> ''
            ) THEN
                RAISE EXCEPTION 'supporting card evidence must be verified and have an exact excerpt';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER card_evidence_verified_support BEFORE INSERT OR UPDATE ON card_evidence "
        "FOR EACH ROW EXECUTE FUNCTION require_verified_card_evidence()"
    )


def downgrade() -> None:
    for function in (
        "require_verified_card_evidence",
        "protect_system_event_journal",
        "reject_data_mode_change",
        "reject_immutable_snapshot_change",
    ):
        op.execute(f"DROP FUNCTION IF EXISTS {function}() CASCADE")
    op.execute("DROP FUNCTION IF EXISTS is_valid_synthetic_inn(text) CASCADE")
    Base.metadata.drop_all(bind=op.get_bind())
