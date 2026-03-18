"""
product-service FastAPI 애플리케이션 엔트리포인트
"""
import asyncio
from contextlib import asynccontextmanager

import redis.asyncio as aioredis
import structlog
from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from src.api.v1 import categories, deals, products
from src.config import get_settings
from src.events import consumer, publisher
from src.middleware.error_handler import register_error_handlers
from src.models import Base, engine

settings = get_settings()
logger = structlog.get_logger()

redis_client: aioredis.Redis | None = None


def _setup_telemetry() -> None:
    resource = Resource.create({"service.name": settings.SERVICE_NAME})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=settings.OTLP_ENDPOINT, insecure=True)
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global redis_client

    # ── startup ──
    logger.info("starting_service", service=settings.SERVICE_NAME)

    # DB 테이블 생성 (개발 편의; 프로덕션에서는 Alembic 사용 권장)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Redis 연결
    redis_client = aioredis.from_url(
        settings.REDIS_URL, decode_responses=True, max_connections=20
    )

    # RabbitMQ publisher 연결
    try:
        await publisher.connect()
    except Exception as e:
        logger.warning("rabbitmq_publisher_connect_failed", error=str(e))

    # RabbitMQ consumer 를 백그라운드 태스크로 시작
    consumer_task = None
    try:
        consumer_task = asyncio.create_task(consumer.start_consuming())
    except Exception as e:
        logger.warning("rabbitmq_consumer_start_failed", error=str(e))

    # OpenTelemetry
    try:
        _setup_telemetry()
    except Exception as e:
        logger.warning("telemetry_setup_failed", error=str(e))

    logger.info("service_ready", service=settings.SERVICE_NAME)

    yield

    # ── shutdown ──
    logger.info("shutting_down_service", service=settings.SERVICE_NAME)

    if consumer_task:
        consumer_task.cancel()
        try:
            await consumer_task
        except asyncio.CancelledError:
            pass
    await consumer.stop_consuming()
    await publisher.disconnect()
    if redis_client:
        await redis_client.close()
    await engine.dispose()


app = FastAPI(
    title="Product Service",
    description="E-Commerce 상품 관리 마이크로서비스",
    version="1.0.0",
    lifespan=lifespan,
)

FastAPIInstrumentor.instrument_app(app)
register_error_handlers(app)

# API 라우터 등록
app.include_router(products.router, prefix="/api/v1")
app.include_router(categories.router, prefix="/api/v1")
app.include_router(deals.router, prefix="/api/v1")


@app.get("/health", tags=["헬스체크"])
async def health_check():
    return {"status": "healthy", "service": settings.SERVICE_NAME}
