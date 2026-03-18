"""
product-service 설정 모듈
"""
from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    SERVICE_NAME: str = "product-service"
    DEBUG: bool = False

    # 데이터베이스
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/product_db"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/1"

    # RabbitMQ
    RABBITMQ_URL: str = "amqp://guest:guest@localhost:5672/"

    # Elasticsearch (상품 검색용)
    ELASTICSEARCH_URL: str = "http://localhost:9200"

    # JWT (토큰 검증 전용 — 이 서비스에서는 토큰 발급 안 함)
    JWT_SECRET: str = "super-secret-key-change-in-production"
    JWT_ALGORITHM: str = "HS256"

    # OpenTelemetry
    OTLP_ENDPOINT: str = "http://localhost:4317"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
