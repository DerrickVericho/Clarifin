"""Every route of the API in one router, which `main.create_app` registers."""

from fastapi import APIRouter

from auth.router import router as auth_router
from extraction.router import router as extraction_router
from report.router import router as report_router
from shared.health import router as health_router

# Feature routers are versioned; a new feature adds one line here.
v1_router = APIRouter(prefix="/v1")
v1_router.include_router(extraction_router)
v1_router.include_router(auth_router)
v1_router.include_router(report_router)

# Health stays unversioned, because container health checks call it.
router = APIRouter()
router.include_router(health_router)
router.include_router(v1_router)
