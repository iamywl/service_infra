"""
RabbitMQ 이벤트 퍼블리셔
delivery.created, delivery.status_changed, delivery.completed 이벤트 발행
"""
import json
import uuid
from datetime import datetime

import aio_pika
import structlog

from src.config import get_settings

logger = structlog.get_logger()
settings = get_settings()

_connection: aio_pika.abc.AbstractRobustConnection | None = None
_channel: aio_pika.abc.AbstractChannel | None = None


async def get_channel() -> aio_pika.abc.AbstractChannel:
    global _connection, _channel
    if _connection is None or _connection.is_closed:
        _connection = await aio_pika.connect_robust(settings.RABBITMQ_URL)
    if _channel is None or _channel.is_closed:
        _channel = await _connection.channel()
    return _channel


async def close_connection() -> None:
    global _connection, _channel
    if _channel and not _channel.is_closed:
        await _channel.close()
    if _connection and not _connection.is_closed:
        await _connection.close()
    _connection = None
    _channel = None


class _JSONEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, uuid.UUID):
            return str(obj)
        if isinstance(obj, datetime):
            return obj.isoformat()
        return super().default(obj)


async def publish_event(routing_key: str, data: dict) -> None:
    """이벤트 발행"""
    try:
        channel = await get_channel()
        exchange = await channel.declare_exchange(
            "ecommerce.events", aio_pika.ExchangeType.TOPIC, durable=True
        )
        message = aio_pika.Message(
            body=json.dumps(data, cls=_JSONEncoder).encode(),
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        await exchange.publish(message, routing_key=routing_key)
        logger.info("event_published", routing_key=routing_key, data=data)
    except Exception:
        logger.exception("event_publish_failed", routing_key=routing_key)


async def publish_delivery_created(
    shipment_id: uuid.UUID, order_id: uuid.UUID, carrier: str
) -> None:
    await publish_event(
        "delivery.created",
        {
            "event": "delivery.created",
            "shipment_id": shipment_id,
            "order_id": order_id,
            "carrier": carrier,
        },
    )


async def publish_delivery_status_changed(
    shipment_id: uuid.UUID,
    order_id: uuid.UUID,
    status: str,
    location: str,
    description: str,
) -> None:
    await publish_event(
        "delivery.status_changed",
        {
            "event": "delivery.status_changed",
            "shipment_id": shipment_id,
            "order_id": order_id,
            "status": status,
            "location": location,
            "description": description,
        },
    )


async def publish_delivery_completed(
    shipment_id: uuid.UUID, order_id: uuid.UUID
) -> None:
    await publish_event(
        "delivery.completed",
        {
            "event": "delivery.completed",
            "shipment_id": shipment_id,
            "order_id": order_id,
        },
    )
