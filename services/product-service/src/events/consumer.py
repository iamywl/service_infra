"""
RabbitMQ 이벤트 컨슈머
주문 서비스로부터 재고 변경 이벤트를 수신하여 처리한다.

구독 이벤트:
  - order.confirmed  -> 재고 차감
  - order.cancelled  -> 재고 복원
"""
import json

import aio_pika
import structlog

from src.config import get_settings
from src.models import async_session_factory
from src.services.inventory_service import InventoryService

logger = structlog.get_logger()
settings = get_settings()

QUEUE_NAME = "product_service.order_events"
ORDER_EXCHANGE = "order_events"

_connection: aio_pika.abc.AbstractRobustConnection | None = None


async def start_consuming() -> None:
    """주문 이벤트 큐를 구독하고 메시지를 처리"""
    global _connection
    _connection = await aio_pika.connect_robust(settings.RABBITMQ_URL)
    channel = await _connection.channel()

    # prefetch = 1 로 설정하여 한 번에 하나씩 처리 (동시성 제어)
    await channel.set_qos(prefetch_count=1)

    # exchange 선언 (이미 order-service 에서 생성했을 수 있으므로 passive=False)
    exchange = await channel.declare_exchange(
        ORDER_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True
    )

    # 큐 선언 및 바인딩
    queue = await channel.declare_queue(QUEUE_NAME, durable=True)
    await queue.bind(exchange, routing_key="order.confirmed")
    await queue.bind(exchange, routing_key="order.cancelled")

    logger.info("consumer_started", queue=QUEUE_NAME)

    async with queue.iterator() as queue_iter:
        async for message in queue_iter:
            async with message.process():
                await _handle_message(message)


async def _handle_message(message: aio_pika.IncomingMessage) -> None:
    """수신 메시지 처리"""
    try:
        body = json.loads(message.body.decode())
        event_type = body.get("event_type", "")
        payload = body.get("payload", {})

        logger.info("event_received", event_type=event_type, event_id=body.get("event_id"))

        async with async_session_factory() as session:
            inventory_service = InventoryService(session)

            if event_type == "order.confirmed":
                # 주문 확정 시 재고 차감
                for item in payload.get("items", []):
                    await inventory_service.decrement_stock(
                        sku_id=item["sku_id"],
                        quantity=item["quantity"],
                    )
                await session.commit()
                logger.info("order_confirmed_processed", order_id=payload.get("order_id"))

            elif event_type == "order.cancelled":
                # 주문 취소 시 재고 복원
                for item in payload.get("items", []):
                    await inventory_service.increment_stock(
                        sku_id=item["sku_id"],
                        quantity=item["quantity"],
                    )
                await session.commit()
                logger.info("order_cancelled_processed", order_id=payload.get("order_id"))

            else:
                logger.warning("unknown_event_type", event_type=event_type)

    except Exception as e:
        logger.error("message_processing_failed", error=str(e), exc_info=True)


async def stop_consuming() -> None:
    global _connection
    if _connection:
        await _connection.close()
        _connection = None
    logger.info("consumer_stopped")
