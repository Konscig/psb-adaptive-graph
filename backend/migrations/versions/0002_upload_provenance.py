"""Allow upload provenance for confirmed document imports."""

from alembic import op

revision = "0002_upload_provenance"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None

_CHECKS = (
    ("data_sources", "data_mode_valid", "data_mode IN ('synthetic','public')",
     "data_mode_valid", "data_mode IN ('synthetic','public','upload')"),
    ("source_observations", "data_mode_valid", "data_mode IN ('synthetic','public')",
     "data_mode_valid", "data_mode IN ('synthetic','public','upload')"),
    ("evidence_items", "synthetic_evidence_only", "data_mode = 'synthetic'",
     "evidence_data_mode_allowed", "data_mode IN ('synthetic','upload')"),
    ("client_product_states", "synthetic_product_state_only", "data_mode = 'synthetic'",
     "product_state_data_mode_allowed", "data_mode IN ('synthetic','upload')"),
)


def upgrade() -> None:
    for table, old_name, _, new_name, predicate in _CHECKS:
        # Revision 0001 uses current metadata on fresh installs, so it may already have the new check.
        for name in dict.fromkeys((old_name, new_name)):
            op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS ck_{table}_{name}")
        op.create_check_constraint(op.f(f"ck_{table}_{new_name}"), table, predicate)


def downgrade() -> None:
    for table, old_name, predicate, new_name, _ in reversed(_CHECKS):
        op.drop_constraint(op.f(f"ck_{table}_{new_name}"), table, type_="check")
        op.create_check_constraint(op.f(f"ck_{table}_{old_name}"), table, predicate)
