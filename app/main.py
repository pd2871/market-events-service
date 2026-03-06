import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI

from app.cache import close_redis
from app.database import Base, engine
from app.routers import events, health

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Create DB tables on startup; clean up connections on shutdown."""
    logger.info("Starting up Market Events Service...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database tables ready.")

    yield

    logger.info("Shutting down...")
    await close_redis()
    await engine.dispose()
    logger.info("Shutdown complete.")


app = FastAPI(
    title="Market Events Service",
    version="0.2.0",
    description="Aggregates financial market events from multiple providers.",
    lifespan=lifespan,
)

app.include_router(events.router, prefix="/api/v1", tags=["events"])
app.include_router(health.router, prefix="/api/v1", tags=["health"])


@app.get("/")
async def root() -> dict:
    return {"status": "success", "message": "Market Events Service is running successfully."}
