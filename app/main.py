"""
FastAPI application factory.

Mounts:
  /           → HTML dashboard
  /ui/phones  → phone number table
  /listings   → REST API
  /tasks      → task control API
  /docs       → Swagger UI (auto)
  /health     → liveness probe
"""

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import listings, tasks, ui, debug
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.core.redis import close_redis
from app.db.session import init_db
from app.scheduler.scheduler import create_scheduler

configure_logging()
log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Startup and shutdown hooks."""
    log.info("app_starting", env=settings.APP_ENV)

    # Ensure tables exist (Alembic handles this in production, but useful for dev)
    await init_db()

    # Start the APScheduler
    scheduler = create_scheduler()
    scheduler.start()
    log.info("scheduler_started")

    app.state.scheduler = scheduler

    yield  # ← application runs here

    scheduler.shutdown(wait=False)
    await close_redis()
    log.info("app_shutdown")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Avito Phone Scraper",
        version="1.0.0",
        description="Microservice for extracting phone numbers from Avito listings.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Routers ──────────────────────────────────────────────────────────────
    app.include_router(ui.router)
    app.include_router(listings.router)
    app.include_router(tasks.router)
    app.include_router(debug.router)

    # ── Health probe ─────────────────────────────────────────────────────────
    @app.get("/health", tags=["ops"])
    async def health() -> dict:
        from app.worker.queue import task_queue
        queue_len = await task_queue.queue_length()
        return {"status": "ok", "queue_length": queue_len}

    return app


app = create_app()