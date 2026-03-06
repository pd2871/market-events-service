from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+asyncpg://assessment:assessment@localhost:5433/events_db"
    REDIS_URL: str = "redis://localhost:6380"
    PROVIDER_A_API_KEY: str = "test-key-a"
    PROVIDER_B_API_KEY: str = "test-key-b"
    LOG_LEVEL: str = "INFO"
    ENV: str = "development"

    # Cache TTL in seconds
    CACHE_TTL: int = 300
    # Cooldown in seconds before re-syncing the same symbol
    SYNC_COOLDOWN: int = 3600

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
