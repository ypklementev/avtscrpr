"""
Worker entry point.

Run with:
    python -m app.worker_main
or (via Docker):
    CMD ["python", "-m", "app.worker_main"]
"""

import asyncio

from app.core.logging import configure_logging
from app.db.session import init_db
from app.worker.worker import run_worker


async def main() -> None:
    configure_logging()
    await init_db()
    await run_worker()


if __name__ == "__main__":
    asyncio.run(main())
