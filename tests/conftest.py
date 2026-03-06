"""Shared test fixtures."""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.main import app

# Use SQLite in-memory for tests (no Postgres/Redis required)
TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"


@pytest_asyncio.fixture
async def test_engine():
    engine = create_async_engine(TEST_DATABASE_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(test_engine):
    session_factory = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def client(test_engine):
    """HTTP test client with an in-memory database and mocked cache."""
    session_factory = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    # Patch cache so tests don't need Redis
    import app.routers.events as events_router
    import app.cache as cache_module

    original_cache_get = cache_module.cache_get
    original_cache_set = cache_module.cache_set
    original_cache_delete = cache_module.cache_delete_pattern
    original_redis_ping = cache_module.redis_ping

    async def _no_cache_get(key):
        return None

    async def _no_cache_set(key, value, ttl=300):
        pass

    async def _no_cache_delete(pattern):
        pass

    async def _mock_redis_ping():
        return True

    cache_module.cache_get = _no_cache_get
    cache_module.cache_set = _no_cache_set
    cache_module.cache_delete_pattern = _no_cache_delete
    cache_module.redis_ping = _mock_redis_ping

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()
    cache_module.cache_get = original_cache_get
    cache_module.cache_set = original_cache_set
    cache_module.cache_delete_pattern = original_cache_delete
    cache_module.redis_ping = original_redis_ping
