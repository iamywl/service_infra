"""
Delivery Service FastAPI 애플리케이션
"""
import asyncio
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.api.v1 import shipments, shipping
from src.config import get_settings
from src.events.consumer import start_consumer
from src.events.publisher import close_connection

logger = structlog.get_logger()
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """애플리케이션 라이프사이클 관리"""
    logger.info("delivery_service_starting", service=settings.SERVICE_NAME)

    # RabbitMQ 컨슈머 시작
    consumer_task = asyncio.create_task(start_consumer())

    yield

    # 종료 처리
    consumer_task.cancel()
    await close_connection()
    logger.info("delivery_service_stopped")


app = FastAPI(
    title="Delivery Service",
    description="배송 관리 마이크로서비스",
    version=settings.SERVICE_VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API 라우터 등록
app.include_router(shipments.router, prefix="/api/v1")
app.include_router(shipping.router, prefix="/api/v1")


@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": settings.SERVICE_NAME}
