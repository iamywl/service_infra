"""
user-service FastAPI 애플리케이션 엔트리포인트
lifespan 을 통해 DB, Redis, RabbitMQ 연결을 관리한다.
"""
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

from src.api.v1 import auth, users
from src.config import get_settings
from src.events import publisher
from src.middleware.error_handler import register_error_handlers
from src.models import Base, engine

settings = get_settings()
logger = structlog.get_logger()

# Redis 클라이언트 (앱 전역에서 접근 가능)
redis_client: aioredis.Redis | None = None


def _setup_telemetry() -> None:
    """OpenTelemetry 트레이싱 초기화"""
    resource = Resource.create({"service.name": settings.SERVICE_NAME})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=settings.OTLP_ENDPOINT, insecure=True)
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """앱 시작/종료 시 리소스 관리"""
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

    # RabbitMQ 연결
    try:
        await publisher.connect()
    except Exception as e:
        logger.warning("rabbitmq_connect_failed", error=str(e))

    # OpenTelemetry
    try:
        _setup_telemetry()
    except Exception as e:
        logger.warning("telemetry_setup_failed", error=str(e))

    logger.info("service_ready", service=settings.SERVICE_NAME)

    yield

    # ── shutdown ──
    logger.info("shutting_down_service", service=settings.SERVICE_NAME)
    await publisher.disconnect()
    if redis_client:
        await redis_client.close()
    await engine.dispose()


app = FastAPI(
    title="User Service",
    description="E-Commerce 사용자 관리 마이크로서비스",
    version="1.0.0",
    lifespan=lifespan,
)

# OpenTelemetry 계측
FastAPIInstrumentor.instrument_app(app)

# 예외 핸들러 등록
register_error_handlers(app)

# API 라우터 등록
app.include_router(auth.router, prefix="/api/v1")
app.include_router(users.router, prefix="/api/v1")


@app.get("/health", tags=["헬스체크"])
async def health_check():
    return {"status": "healthy", "service": settings.SERVICE_NAME}
