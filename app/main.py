from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import get_settings
from app.core.errors import ExternalServiceError
from app.core.logging import configure_logging
from app.core.redaction import redact
from app.routers import health, meetings
from app.services.anam import AnamService
from app.services.recall import RecallService
from app.services.store import InMemoryBotStore

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)

    logger.info(
        "Starting Anam avatar meeting service recall_api_url=%s anam_api_url=%s",
        settings.recall_api_url,
        settings.anam_api_url,
    )

    http_client = httpx.AsyncClient(timeout=settings.http_timeout_seconds)
    app.state.settings = settings
    app.state.http_client = http_client
    app.state.bot_store = InMemoryBotStore()
    app.state.anam_service = AnamService(settings, http_client)
    app.state.recall_service = RecallService(settings, http_client)

    try:
        yield
    finally:
        await http_client.aclose()
        logger.info("Stopped Anam avatar meeting service")


app = FastAPI(
    title="Anam Recall Avatar Service",
    version="0.1.0",
    lifespan=lifespan,
)

settings = get_settings()
if settings.cors_origin_list:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Access-Token"],
    )


@app.exception_handler(ExternalServiceError)
async def external_service_error_handler(
    _: Request,
    exc: ExternalServiceError,
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": exc.message,
            "service": exc.service,
            "upstream_status_code": exc.upstream_status_code,
            "details": redact(exc.details),
        },
    )


app.include_router(health.router)
app.include_router(meetings.router)

static_dir = Path(__file__).parent / "static"
if static_dir.exists():
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="web")
