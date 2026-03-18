"""
notification-service 설정 모듈
"""
from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    """Notification Service 설정"""

    # 서비스 기본 정보
    SERVICE_NAME: str = "notification-service"
    SERVICE_VERSION: str = "1.0.0"
    DEBUG: bool = False

    # 데이터베이스
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/notification_db"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/7"

    # RabbitMQ
    RABBITMQ_URL: str = "amqp://guest:guest@localhost:5672/"

    # JWT 설정
    JWT_SECRET: str = "super-secret-key-change-in-production"
    JWT_ALGORITHM: str = "HS256"

    # 카카오 알림톡 (Mock)
    KAKAO_API_KEY: str = "mock-kakao-api-key"
    KAKAO_API_URL: str = "https://kapi.kakao.com"

    # SMS (Mock - NHN Cloud 스타일)
    SMS_API_KEY: str = "mock-sms-api-key"
    SMS_SENDER_NUMBER: str = "1588-0000"

    # Email
    EMAIL_SMTP_HOST: str = "localhost"
    EMAIL_SMTP_PORT: int = 587
    EMAIL_SENDER: str = "noreply@ecommerce.kr"
    EMAIL_SENDER_NAME: str = "이커머스"

    # OpenTelemetry
    OTLP_ENDPOINT: str = "http://localhost:4317"

    model_config = {"env_prefix": "NOTIFICATION_", "env_file": ".env"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
