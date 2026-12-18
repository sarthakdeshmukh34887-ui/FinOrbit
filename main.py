"""FinOrbit single-process entrypoint: starts scheduler, read-only API, and built dashboard."""

from __future__ import annotations

import logging

import uvicorn

from api.app import create_app
from committee.config import load_settings


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    settings = load_settings()
    app = create_app(settings=settings, enable_scheduler=True)
    # Run without reload=True to prevent duplicate APScheduler instances
    uvicorn.run(
        app,
        host=settings.dashboard_host,
        port=settings.dashboard_port,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
