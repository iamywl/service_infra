"""
RabbitMQ 이벤트 퍼블리셔
product.created, product.updated, product.deleted, inventory.changed, price.changed
"""
import json
import uuid
from datetime import datetime, timezone
from typing import Any

import aio_pika
import structlog

from src.config import get_settings

logger = structlog.get_logger()
settings = get_settings()

_connection: aio_pika.abc.AbstractRobustConnection | None = None
_channel: aio_pika.abc.AbstractChannel | None = None

EXCHANGE_NAME = "product_events"


async def connect() -> None:
    global _connection, _channel
    _connection = await aio_pika.connect_robust(settings.RABBITMQ_URL)
    _channel = await _connection.channel()
    await _channel.declare_exchange(EXCHANGE_NAME, aio_pika.ExchangeType.TOPIC, durable=True)
    logger.info("rabbitmq_connected", exchange=EXCHANGE_NAME)


async def disconnect() -> None:
    global _connection, _channel
    if _channel:
        await _channel.close()
    if _connection:
        await _connection.close()
    _channel = None
    _connection = None
    logger.info("rabbitmq_disconnected")


async def publish_event(routing_key: str, payload: dict[str, Any]) -> None:
    if not _channel:
        logger.warning("rabbitmq_not_connected", routing_key=routing_key)
        return

    exchange = await _channel.get_exchange(EXCHANGE_NAME)

    message_body = {
        "event_id": str(uuid.uuid4()),
        "event_type": routing_key,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
    }

    message = aio_pika.Message(
        body=json.dumps(message_body, default=str).encode(),
        content_type="application/json",
        delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
    )

    await exchange.publish(message, routing_key=routing_key)
    logger.info("event_published", routing_key=routing_key, event_id=message_body["event_id"])
