"""
Search Service FastAPI 애플리케이션
"""
import asyncio
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.api.v1 import search
from src.config import get_settings
from src.dependencies import close_clients, get_es_client
from src.events.consumer import start_consumer
from src.services.indexer_service import IndexerService

logger = structlog.get_logger()
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """애플리케이션 라이프사이클 관리"""
    logger.info("search_service_starting", service=settings.SERVICE_NAME)

    # ES 인덱스 초기화
    es = get_es_client()
    indexer = IndexerService(es)
    await indexer.ensure_index()

    # RabbitMQ 컨슈머 시작
    consumer_task = asyncio.create_task(start_consumer())

    yield

    consumer_task.cancel()
    await close_clients()
    logger.info("search_service_stopped")


app = FastAPI(
    title="Search Service",
    description="검색 마이크로서비스 (Elasticsearch + nori)",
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

app.include_router(search.router, prefix="/api/v1")


@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": settings.SERVICE_NAME}
