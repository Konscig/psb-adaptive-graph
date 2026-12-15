"""API v1 router."""

from fastapi import APIRouter

from app.api.strict_route import StrictAPIRoute
from app.api.v1.health import router as health_router
from app.api.v1.coverage import router as coverage_router
from app.api.v1.clients import router as clients_router
from app.api.v1.imports import router as imports_router
from app.api.v1.meta import router as meta_router
from app.api.v1.snapshots import router as snapshots_router
from app.api.v1.cards import router as cards_router
from app.api.v1.card_feedback import router as card_feedback_router
from app.api.v1.bundle_analyses import router as bundle_analyses_router
from app.api.v1.reports import router as reports_router
from app.api.v1.exports import router as exports_router
from app.api.v1.events import router as events_router
from app.api.v1.comparisons import router as comparisons_router
from app.api.v1.public_organizations import router as public_organizations_router
from app.api.v1.agent_tools import router as agent_tools_router

router = APIRouter(route_class=StrictAPIRoute)
router.include_router(health_router)
router.include_router(meta_router)
router.include_router(imports_router)
router.include_router(snapshots_router)
router.include_router(coverage_router)
router.include_router(clients_router)
router.include_router(cards_router)
router.include_router(card_feedback_router)
router.include_router(bundle_analyses_router)
router.include_router(reports_router)
router.include_router(exports_router)
router.include_router(events_router)
router.include_router(comparisons_router)
router.include_router(public_organizations_router)
router.include_router(agent_tools_router)
