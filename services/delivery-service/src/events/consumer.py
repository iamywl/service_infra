"""
RabbitMQ 이벤트 컨슈머
order.confirmed -> 배송건 자동 생성
"""
import json
import uuid

import aio_pika
import structlog

from src.config import get_settings
from src.models import async_session_factory
from src.models.delivery import Carrier
from src.schemas.delivery import ShipmentCreate
from src.services.delivery_service import DeliveryService
from src.events.publisher import publish_delivery_created

logger = structlog.get_logger()
settings = get_settings()


async def handle_order_confirmed(message: aio_pika.abc.AbstractIncomingMessage) -> None:
    """주문 확정 이벤트 처리 -> 배송건 생성"""
    async with message.process():
        try:
            data = json.loads(message.body)
            logger.info("order_confirmed_received", data=data)

            order_id = uuid.UUID(data["order_id"])
            user_id = uuid.UUID(data["user_id"])

            shipment_data = ShipmentCreate(
                order_id=order_id,
                user_id=user_id,
                carrier=Carrier(data.get("carrier", "CJ")),
                recipient_name=data["recipient_name"],
                phone=data["phone"],
                zipcode=data["zipcode"],
                address1=data["address1"],
                address2=data.get("address2"),
            )

            async with async_session_factory() as session:
                service = DeliveryService(session)
                shipment = await service.create_shipment(shipment_data)
                await session.commit()

                await publish_delivery_created(
                    shipment_id=shipment.id,
                    order_id=order_id,
                    carrier=shipment.carrier.value,
                )

            logger.info(
                "shipment_created_from_order",
                shipment_id=str(shipment.id),
                order_id=str(order_id),
            )
        except Exception:
            logger.exception("order_confirmed_handler_failed")


async def start_consumer() -> None:
    """RabbitMQ 컨슈머 시작"""
    connection = await aio_pika.connect_robust(settings.RABBITMQ_URL)
    channel = await connection.channel()
    await channel.set_qos(prefetch_count=10)

    exchange = await channel.declare_exchange(
        "ecommerce.events", aio_pika.ExchangeType.TOPIC, durable=True
    )

    queue = await channel.declare_queue(
        "delivery.order_confirmed", durable=True
    )
    await queue.bind(exchange, routing_key="order.confirmed")
    await queue.consume(handle_order_confirmed)

    logger.info("delivery_consumer_started", queue="delivery.order_confirmed")
