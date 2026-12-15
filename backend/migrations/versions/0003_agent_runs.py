"""Persist LangGraph agent runs and tool traces."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003_agent_runs"
down_revision = "0002_upload_provenance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0001 creates current metadata on fresh installs; skip if it already made this table.
    if sa.inspect(op.get_bind()).has_table("agent_runs"):
        return
    op.create_table(
        "agent_runs",
        sa.Column("run_id", sa.Uuid(), primary_key=True),
        sa.Column("card_id", sa.Uuid(), sa.ForeignKey("evidence_cards.card_id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("question", sa.String(2000)),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("agent_version", sa.String(20), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("result_json", JSONB, nullable=False),
        sa.Column("trace_json", JSONB, nullable=False),
        sa.Column("error_code", sa.String(80)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_agent_runs_card_id", "agent_runs", ["card_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_runs_card_id", table_name="agent_runs")
    op.drop_table("agent_runs")
