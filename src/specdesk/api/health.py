import asyncio
from collections.abc import Awaitable

import structlog
from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from specdesk.api.deps import QueueDep, SessionDep
from specdesk.config import get_settings

router = APIRouter(tags=["health"])
log = structlog.get_logger()


@router.get("/health")
async def health(session: SessionDep, queue: QueueDep) -> dict[str, str]:
    checks: dict[str, Awaitable[object]] = {"database": session.execute(text("SELECT 1"))}
    if get_settings().uploads_enabled:  # only uploads use the queue
        checks["redis"] = queue.ping()
    down = []
    for name, check in checks.items():
        try:
            # A dead host may hang instead of refusing, and a health check must answer quickly.
            await asyncio.wait_for(check, timeout=2)
        except Exception:
            log.exception("health_check_failed", dependency=name)
            down.append(name)
    if down:
        raise HTTPException(503, f"Unavailable: {', '.join(down)}")
    return {"status": "ok"}
