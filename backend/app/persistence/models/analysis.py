"""Reproducible analysis runs and descriptive aggregate results."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.models.base import Base, JSONDocument


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"
    __table_args__ = (
        CheckConstraint("run_kind IN ('coverage', 'card', 'comparison', 'bundle', 'report', 'ai_evaluation')", name="run_kind_valid"),
        CheckConstraint("low_n IS NULL OR (run_kind = 'bundle' AND low_n >= 1)", name="low_n_bundle_only"),
        CheckConstraint("status IN ('started', 'succeeded', 'failed')", name="status_valid"),
    )

    run_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    run_kind: Mapped[str] = mapped_column(String(30), nullable=False)
    input_snapshot_ids: Mapped[list] = mapped_column(JSONDocument, default=list, nullable=False)
    input_versions: Mapped[list] = mapped_column(JSONDocument, default=list, nullable=False)
    filters_json: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)
    filters_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    rules_version: Mapped[str] = mapped_column(String(60), nullable=False)
    code_version: Mapped[str | None] = mapped_column(String(60))
    package_id: Mapped[UUID | None] = mapped_column(ForeignKey("data_package_versions.package_id"))
    result_hash: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(80))
    low_n: Mapped[int | None]
    demo_role: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="started", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BundleAnalysis(Base):
    __tablename__ = "bundle_analyses"

    run_id: Mapped[UUID] = mapped_column(ForeignKey("analysis_runs.run_id", ondelete="CASCADE"), primary_key=True)
    dms_product_code: Mapped[str] = mapped_column(String(80), nullable=False)
    ns_product_code: Mapped[str] = mapped_column(String(80), nullable=False)
    joint_count: Mapped[int] = mapped_column(nullable=False)
    dms_known_count: Mapped[int] = mapped_column(nullable=False)
    ns_known_count: Mapped[int] = mapped_column(nullable=False)
    total_count: Mapped[int] = mapped_column(nullable=False)
    unknown_counts: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)
    share_of_dms_group: Mapped[float | None]
    share_of_ns_group: Mapped[float | None]
    low_n: Mapped[int] = mapped_column(nullable=False)
    is_suppressed: Mapped[bool] = mapped_column(nullable=False)
    explanation: Mapped[str] = mapped_column(String(500), nullable=False)


class ComparisonResult(Base):
    __tablename__ = "comparison_results"

    run_id: Mapped[UUID] = mapped_column(ForeignKey("analysis_runs.run_id", ondelete="CASCADE"), primary_key=True)
    left_snapshot_id: Mapped[UUID] = mapped_column(ForeignKey("data_snapshots.snapshot_id"), nullable=False)
    right_snapshot_id: Mapped[UUID] = mapped_column(ForeignKey("data_snapshots.snapshot_id"), nullable=False)
    counts_json: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)
    result_json: Mapped[dict] = mapped_column(JSONDocument, nullable=False)
