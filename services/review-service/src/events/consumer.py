"""
RabbitMQ 이벤트 컨슈머
order.completed -> 리뷰 작성 가능 상태 저장 (Redis)
"""
import json
import uuid

import aio_pika
import redis.asyncio as aioredis
import structlog

from src.config import get_settings

logger = structlog.get_logger()
settings = get_settings()

REVIEW_ELIGIBLE_KEY_PREFIX = "review:eligible:"
REVIEW_ELIGIBLE_TTL = 60 * 60 * 24 * 90  # 90일


async def handle_order_completed(
    message: aio_pika.abc.AbstractIncomingMessage,
) -> None:
    """주문 완료 이벤트 -> 리뷰 작성 가능 상태 저장"""
    async with message.process():
        try:
            data = json.loads(message.body)
            logger.info("order_completed_received", data=data)

            order_id = data.get("order_id")
            user_id = data.get("user_id")
            product_ids = data.get("product_ids", [])

            redis_client = aioredis.from_url(
                settings.REDIS_URL, decode_responses=True
            )
            try:
                for product_id in product_ids:
                    key = f"{REVIEW_ELIGIBLE_KEY_PREFIX}{user_id}:{order_id}:{product_id}"
                    await redis_client.setex(key, REVIEW_ELIGIBLE_TTL, "1")

                logger.info(
                    "review_eligibility_stored",
                    order_id=order_id,
                    user_id=user_id,
                    product_count=len(product_ids),
                )
            finally:
                await redis_client.close()
        except Exception:
            logger.exception("order_completed_handler_failed")


async def start_consumer() -> None:
    """RabbitMQ 컨슈머 시작"""
    connection = await aio_pika.connect_robust(settings.RABBITMQ_URL)
    channel = await connection.channel()
    await channel.set_qos(prefetch_count=10)

    exchange = await channel.declare_exchange(
        "ecommerce.events", aio_pika.ExchangeType.TOPIC, durable=True
    )

    queue = await channel.declare_queue(
        "review.order_completed", durable=True
    )
    await queue.bind(exchange, routing_key="order.completed")
    await queue.consume(handle_order_completed)

    logger.info("review_consumer_started")
