"""
RabbitMQ 이벤트 발행: payment 도메인 이벤트
"""

import json
from datetime import datetime, timezone

import aio_pika
import structlog

logger = structlog.get_logger()


class PaymentEventPublisher:
    EXCHANGE_NAME = "payment_events"

    def __init__(self, connection: aio_pika.RobustConnection):
        self.connection = connection
        self._channel: aio_pika.Channel | None = None
        self._exchange: aio_pika.Exchange | None = None

    async def setup(self) -> None:
        """채널 및 Exchange 초기화"""
        self._channel = await self.connection.channel()
        self._exchange = await self._channel.declare_exchange(
            self.EXCHANGE_NAME,
            aio_pika.ExchangeType.TOPIC,
            durable=True,
        )
        logger.info("payment_event_publisher_ready", exchange=self.EXCHANGE_NAME)

    async def publish(self, routing_key: str, payload: dict) -> None:
        """이벤트 발행"""
        if not self._exchange:
            await self.setup()

        message_body = {
            "event": routing_key,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": payload,
        }

        message = aio_pika.Message(
            body=json.dumps(message_body, default=str).encode(),
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )

        await self._exchange.publish(message, routing_key=routing_key)
        logger.info(
            "event_published",
            routing_key=routing_key,
            payment_id=payload.get("payment_id"),
        )

    async def close(self) -> None:
        if self._channel:
            await self._channel.close()
