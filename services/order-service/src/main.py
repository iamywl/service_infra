"""
Order Service - FastAPI 메인 애플리케이션

주문 관리 및 장바구니 기능을 제공하는 마이크로서비스.
Saga 패턴을 통한 분산 트랜잭션 관리.
"""

from contextlib import asynccontextmanager

import aio_pika
import structlog
from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from src.config import get_settings
from src.models.order import Base
from src.events.publisher import OrderEventPublisher
from src.events.consumer import OrderEventConsumer

logger = structlog.get_logger()
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """애플리케이션 라이프사이클: DB, Redis, RabbitMQ 연결 관리"""

    # ── Startup ──
    logger.info("order_service_starting", version=settings.SERVICE_VERSION)

    # Database
    engine = create_async_engine(
        settings.DATABASE_URL,
        echo=False,
        pool_size=20,
        max_overflow=10,
        pool_pre_ping=True,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    app.state.db_engine = engine
    app.state.session_factory = session_factory

    # Redis
    redis = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    await redis.ping()
    app.state.redis = redis
    logger.info("redis_connected")

    # RabbitMQ
    rmq_connection = await aio_pika.connect_robust(settings.RABBITMQ_URL)
    app.state.rmq_connection = rmq_connection

    # Event Publisher
    publisher = OrderEventPublisher(rmq_connection)
    await publisher.setup()
    app.state.event_publisher = publisher

    # Event Consumer
    consumer = OrderEventConsumer(rmq_connection, session_factory, redis, publisher)
    await consumer.start()
    app.state.event_consumer = consumer

    logger.info("order_service_started")

    yield

    # ── Shutdown ──
    logger.info("order_service_stopping")

    await publisher.close()
    await rmq_connection.close()
    await redis.close()
    await engine.dispose()

    logger.info("order_service_stopped")


app = FastAPI(
    title="Order Service",
    description="주문 관리 마이크로서비스 - 장바구니, 주문, Saga 오케스트레이션",
    version=settings.SERVICE_VERSION,
    lifespan=lifespan,
)

# ── 라우터 등록 ──
from src.api.v1.cart import router as cart_router
from src.api.v1.orders import router as orders_router

app.include_router(cart_router, prefix="/api/v1")
app.include_router(orders_router, prefix="/api/v1")


@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": settings.SERVICE_NAME}
