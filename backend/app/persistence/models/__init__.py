"""ORM models; importing this module registers every table with ``Base``."""

from app.persistence.models.ai_experiments import AIExperiment
from app.persistence.models.agent_runs import AgentRun
from app.persistence.models.analysis import AnalysisRun, BundleAnalysis, ComparisonResult
from app.persistence.models.base import Base
from app.persistence.models.cards import CardEvidence, CardFeedback, EvidenceCard
from app.persistence.models.clients import ClientSnapshotProfile, SyntheticClient
from app.persistence.models.events import SystemEvent
from app.persistence.models.evidence import EvidenceItem, ProductContextItem, PublicEvidenceItem
from app.persistence.models.imports import ImportPreview, ImportReport
from app.persistence.models.packages import DataPackageVersion
from app.persistence.models.products import ClientProductState, Product, ProductSnapshotState
from app.persistence.models.public_organizations import PublicOrganization
from app.persistence.models.reports import ReportArtifact
from app.persistence.models.snapshots import DataSnapshot
from app.persistence.models.sources import DataSource, SourceObservation

__all__ = [
    "AIExperiment", "AgentRun", "AnalysisRun", "Base", "BundleAnalysis", "CardEvidence",
    "CardFeedback", "ClientProductState", "ClientSnapshotProfile", "ComparisonResult",
    "DataPackageVersion", "DataSnapshot", "DataSource", "EvidenceCard", "EvidenceItem",
    "ImportPreview", "ImportReport", "Product", "ProductContextItem", "ProductSnapshotState",
    "PublicEvidenceItem", "PublicOrganization", "ReportArtifact", "SourceObservation",
    "SystemEvent", "SyntheticClient",
]
