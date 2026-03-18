"""
delivery-service 설정 모듈
환경 변수를 통해 서비스 구성값을 관리한다.
"""
from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    """Delivery Service 설정"""

    # 서비스 기본 정보
    SERVICE_NAME: str = "delivery-service"
    SERVICE_VERSION: str = "1.0.0"
    DEBUG: bool = False

    # 데이터베이스
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/delivery_db"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/4"

    # RabbitMQ
    RABBITMQ_URL: str = "amqp://guest:guest@localhost:5672/"

    # JWT 설정
    JWT_SECRET: str = "super-secret-key-change-in-production"
    JWT_ALGORITHM: str = "HS256"

    # 택배사 API 타임아웃
    CARRIER_API_TIMEOUT: int = 10

    # OpenTelemetry
    OTLP_ENDPOINT: str = "http://localhost:4317"

    model_config = {"env_prefix": "DELIVERY_", "env_file": ".env"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
