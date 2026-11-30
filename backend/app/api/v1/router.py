"""API v1 router."""

from fastapi import APIRouter

from app.api.strict_route import StrictAPIRoute
from app.api.v1.health import router as health_router
from app.api.v1.meta import router as meta_router

router = APIRouter(route_class=StrictAPIRoute)
router.include_router(health_router)
router.include_router(meta_router)
