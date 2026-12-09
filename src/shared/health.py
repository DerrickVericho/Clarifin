"""Unversioned liveness and readiness endpoints for container health checks."""

from __future__ import annotations

from typing import Literal

import httpx2
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from shared.config.settings import VLLMSettings
from shared.resources import get_resources

# A readiness probe must answer fast even when vLLM hangs mid cold start.
VLLM_HEALTH_TIMEOUT_SECONDS = 3.0

VLLMStatus = Literal["ok", "unavailable", "model_missing"]

router = APIRouter()


class _ServedModels(BaseModel):
    """The OpenAI `/v1/models` answer; each entry names a served model under `id`."""

    data: list[dict[str, object]]


@router.get("/health")
async def health() -> dict[str, str]:
    """Report that the API process is running."""
    return {"status": "ok"}


# DB Healthcheck
@router.get("/health/db")
async def database_health(request: Request) -> JSONResponse:
    """Check PostgreSQL readiness with a minimal query."""
    resources = get_resources(request)
    if resources is None:
        return JSONResponse(status_code=503, content={"status": "unavailable"})

    try:
        async with resources.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError, TimeoutError):
        return JSONResponse(status_code=503, content={"status": "unavailable"})

    return JSONResponse(status_code=200, content={"status": "ok"})


# vLLM Healthcheck
@router.get("/health/vllm")
async def vllm_health(request: Request) -> JSONResponse:
    """Check that vLLM answers, accepts the key and serves the configured model."""
    resources = get_resources(request)
    if resources is None:
        return JSONResponse(status_code=503, content={"status": "unavailable"})

    status = await vllm_status(resources.vllm)

    return JSONResponse(
        status_code=200 if status == "ok" else 503, content={"status": status}
    )


async def vllm_status(
    settings: VLLMSettings, transport: httpx2.AsyncBaseTransport | None = None
) -> VLLMStatus:
    """Ask vLLM for its served models with the configured key and look for the configured one."""
    url = f"{str(settings.vllm_base_url).rstrip('/')}/models"
    headers = {"Authorization": f"Bearer {settings.vllm_api_key.get_secret_value()}"}

    try:
        async with httpx2.AsyncClient(
            transport=transport, timeout=VLLM_HEALTH_TIMEOUT_SECONDS
        ) as client:
            response = await client.get(url, headers=headers)
        response.raise_for_status()
        served = _ServedModels.model_validate_json(response.content)
    except (httpx2.HTTPError, ValidationError):
        return "unavailable"

    if any(model.get("id") == settings.vllm_model for model in served.data):
        return "ok"
    return "model_missing"
