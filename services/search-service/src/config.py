"""
search-service 설정 모듈
"""
from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    """Search Service 설정"""

    # 서비스 기본 정보
    SERVICE_NAME: str = "search-service"
    SERVICE_VERSION: str = "1.0.0"
    DEBUG: bool = False

    # Elasticsearch
    ELASTICSEARCH_URL: str = "http://localhost:9200"
    ES_PRODUCT_INDEX: str = "products"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/5"

    # RabbitMQ
    RABBITMQ_URL: str = "amqp://guest:guest@localhost:5672/"

    # JWT 설정
    JWT_SECRET: str = "super-secret-key-change-in-production"
    JWT_ALGORITHM: str = "HS256"

    # 검색 설정
    POPULAR_SEARCH_LIMIT: int = 10
    AUTOCOMPLETE_LIMIT: int = 10
    DEFAULT_PAGE_SIZE: int = 20

    # OpenTelemetry
    OTLP_ENDPOINT: str = "http://localhost:4317"

    model_config = {"env_prefix": "SEARCH_", "env_file": ".env"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
