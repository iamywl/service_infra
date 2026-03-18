"""
RabbitMQ 이벤트 컨슈머
product.created -> 색인, product.updated -> 재색인, product.deleted -> 삭제
"""
import json

import aio_pika
import structlog
from elasticsearch import AsyncElasticsearch

from src.config import get_settings
from src.services.indexer_service import IndexerService

logger = structlog.get_logger()
settings = get_settings()

_es_client: AsyncElasticsearch | None = None


def get_es_client() -> AsyncElasticsearch:
    global _es_client
    if _es_client is None:
        _es_client = AsyncElasticsearch(settings.ELASTICSEARCH_URL)
    return _es_client


async def handle_product_created(message: aio_pika.abc.AbstractIncomingMessage) -> None:
    """상품 생성 이벤트 -> ES 색인"""
    async with message.process():
        try:
            data = json.loads(message.body)
            logger.info("product_created_received", data=data)

            es = get_es_client()
            indexer = IndexerService(es)
            product_id = data.get("product_id", data.get("id"))

            product_data = {
                "name": data.get("name", ""),
                "description": data.get("description", ""),
                "price": data.get("price", 0),
                "sale_price": data.get("sale_price"),
                "brand": data.get("brand"),
                "category": data.get("category"),
                "image_url": data.get("image_url"),
                "rating_avg": 0.0,
                "review_count": 0,
                "is_active": data.get("is_active", True),
                "created_at": data.get("created_at"),
                "updated_at": data.get("updated_at"),
            }

            await indexer.index_product(str(product_id), product_data)
        except Exception:
            logger.exception("handle_product_created_failed")


async def handle_product_updated(message: aio_pika.abc.AbstractIncomingMessage) -> None:
    """상품 수정 이벤트 -> ES 재색인"""
    async with message.process():
        try:
            data = json.loads(message.body)
            logger.info("product_updated_received", data=data)

            es = get_es_client()
            indexer = IndexerService(es)
            product_id = data.get("product_id", data.get("id"))

            product_data = {
                k: v
                for k, v in data.items()
                if k not in ("event", "product_id", "id")
            }
            await indexer.index_product(str(product_id), product_data)
        except Exception:
            logger.exception("handle_product_updated_failed")


async def handle_product_deleted(message: aio_pika.abc.AbstractIncomingMessage) -> None:
    """상품 삭제 이벤트 -> ES 에서 삭제"""
    async with message.process():
        try:
            data = json.loads(message.body)
            logger.info("product_deleted_received", data=data)

            es = get_es_client()
            indexer = IndexerService(es)
            product_id = data.get("product_id", data.get("id"))
            await indexer.delete_product(str(product_id))
        except Exception:
            logger.exception("handle_product_deleted_failed")


async def start_consumer() -> None:
    """RabbitMQ 컨슈머 시작"""
    connection = await aio_pika.connect_robust(settings.RABBITMQ_URL)
    channel = await connection.channel()
    await channel.set_qos(prefetch_count=10)

    exchange = await channel.declare_exchange(
        "ecommerce.events", aio_pika.ExchangeType.TOPIC, durable=True
    )

    # product.created
    queue_created = await channel.declare_queue(
        "search.product_created", durable=True
    )
    await queue_created.bind(exchange, routing_key="product.created")
    await queue_created.consume(handle_product_created)

    # product.updated
    queue_updated = await channel.declare_queue(
        "search.product_updated", durable=True
    )
    await queue_updated.bind(exchange, routing_key="product.updated")
    await queue_updated.consume(handle_product_updated)

    # product.deleted
    queue_deleted = await channel.declare_queue(
        "search.product_deleted", durable=True
    )
    await queue_deleted.bind(exchange, routing_key="product.deleted")
    await queue_deleted.consume(handle_product_deleted)

    logger.info("search_consumer_started")
