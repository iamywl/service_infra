from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    """Payment Service 설정"""

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/payment_db"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/3"

    # RabbitMQ
    RABBITMQ_URL: str = "amqp://guest:guest@localhost:5672/"

    # JWT
    JWT_SECRET: str = "your-secret-key"
    JWT_ALGORITHM: str = "HS256"

    # PG (Payment Gateway) - Mock 설정
    PG_API_KEY: str = "mock-pg-api-key"
    PG_API_SECRET: str = "mock-pg-api-secret"
    PG_WEBHOOK_SECRET: str = "mock-webhook-secret"

    # 멱등성 키 TTL (초)
    IDEMPOTENCY_TTL_SECONDS: int = 86400  # 24시간

    # Mock PG 실패율 (테스트용, 0.0~1.0)
    PG_FAILURE_RATE: float = 0.0

    # Service
    SERVICE_NAME: str = "payment-service"
    SERVICE_VERSION: str = "1.0.0"

    model_config = {"env_prefix": "PAYMENT_", "env_file": ".env"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
