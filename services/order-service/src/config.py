from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    """Order Service 설정"""

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/order_db"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/2"

    # RabbitMQ
    RABBITMQ_URL: str = "amqp://guest:guest@localhost:5672/"

    # JWT
    JWT_SECRET: str = "your-secret-key"
    JWT_ALGORITHM: str = "HS256"

    # 외부 서비스 URL
    PRODUCT_SERVICE_URL: str = "http://product-service:8000"
    USER_SERVICE_URL: str = "http://user-service:8000"

    # 결제 타임아웃 (분)
    PAYMENT_TIMEOUT_MINUTES: int = 30

    # 자동 구매확정 (일)
    AUTO_COMPLETE_DAYS: int = 7

    # 장바구니 TTL (초)
    CART_TTL_SECONDS: int = 86400  # 24시간

    # Service
    SERVICE_NAME: str = "order-service"
    SERVICE_VERSION: str = "1.0.0"

    model_config = {"env_prefix": "ORDER_", "env_file": ".env"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
