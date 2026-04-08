"""
Structured logging via structlog.

Every log record emitted anywhere in the codebase is a JSON object with:
  timestamp, level, logger, event  + any extra key=value context.

Usage:
    from app.core.logging import get_logger
    log = get_logger(__name__)
    log.info("task_started", task_id=task_id, url=url)
"""

import logging
import sys
from typing import Any

import structlog
from app.core.config import settings


def configure_logging() -> None:
    """Call once at application start-up."""
    log_level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)

    # stdlib handler → structlog
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=log_level,
    )

    # Silence noisy third-party loggers
    for noisy in ("uvicorn.access", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    if settings.APP_ENV == "development":
        # Human-friendly colourised output in dev
        renderer: Any = structlog.dev.ConsoleRenderer()
    else:
        # JSON in production / Docker
        renderer = structlog.processors.JSONRenderer()

    structlog.configure(
        processors=shared_processors + [renderer],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)