import logging

from fastapi import APIRouter
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import redis_ping
from app.database import AsyncSessionLocal
from app.schemas import HealthResponse

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Check service health including database and Redis connectivity."""
    db_status = "ok"
    redis_status = "ok"

    # Check database
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
    except Exception as exc:
        logger.error("Database health check failed: %s", exc)
        db_status = "error"

    # Check Redis
    try:
        ping_ok = await redis_ping()
        if not ping_ok:
            redis_status = "error"
    except Exception as exc:
        logger.error("Redis health check failed: %s", exc)
        redis_status = "error"

    overall = "ok" if db_status == "ok" and redis_status == "ok" else "degraded"

    return HealthResponse(
        status=overall,
        database=db_status,
        redis=redis_status,
    )
