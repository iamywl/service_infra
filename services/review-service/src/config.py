"""
review-service 설정 모듈
"""
from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    """Review Service 설정"""

    # 서비스 기본 정보
    SERVICE_NAME: str = "review-service"
    SERVICE_VERSION: str = "1.0.0"
    DEBUG: bool = False

    # 데이터베이스
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/review_db"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/6"

    # RabbitMQ
    RABBITMQ_URL: str = "amqp://guest:guest@localhost:5672/"

    # JWT 설정
    JWT_SECRET: str = "super-secret-key-change-in-production"
    JWT_ALGORITHM: str = "HS256"

    # 외부 서비스
    ORDER_SERVICE_URL: str = "http://order-service:8000"

    # OpenTelemetry
    OTLP_ENDPOINT: str = "http://localhost:4317"

    model_config = {"env_prefix": "REVIEW_", "env_file": ".env"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
