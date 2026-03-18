"""
FastAPI 의존성 주입
"""
import redis.asyncio as redis
from elasticsearch import AsyncElasticsearch

from src.config import get_settings
from src.services.search_service import SearchService

settings = get_settings()

_es_client: AsyncElasticsearch | None = None
_redis_client: redis.Redis | None = None


def get_es_client() -> AsyncElasticsearch:
    global _es_client
    if _es_client is None:
        _es_client = AsyncElasticsearch(settings.ELASTICSEARCH_URL)
    return _es_client


def get_redis_client() -> redis.Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = redis.from_url(
            settings.REDIS_URL, decode_responses=False
        )
    return _redis_client


async def get_search_service() -> SearchService:
    return SearchService(
        es=get_es_client(),
        redis_client=get_redis_client(),
    )


async def close_clients() -> None:
    global _es_client, _redis_client
    if _es_client is not None:
        await _es_client.close()
        _es_client = None
    if _redis_client is not None:
        await _redis_client.close()
        _redis_client = None
