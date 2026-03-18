"""
RabbitMQ 이벤트 소비자: 외부 서비스 이벤트를 수신하여 결제 처리

구독 이벤트:
- order.created   -> 결제 플로우 시작
- order.cancelled -> 결제 취소 / 환불 처리
"""

import json
from typing import Callable

import aio_pika
import structlog
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.models.payment import PaymentStatus
from src.schemas.payment import PaymentCreate
from src.services.payment_service import PaymentService
from src.events.publisher import PaymentEventPublisher

logger = structlog.get_logger()


class PaymentEventConsumer:
    QUEUE_NAME = "payment_service_queue"

    def __init__(
        self,
        connection: aio_pika.RobustConnection,
        session_factory: async_sessionmaker,
        redis: Redis,
        publisher: PaymentEventPublisher,
    ):
        self.connection = connection
        self.session_factory = session_factory
        self.redis = redis
        self.publisher = publisher

    async def start(self) -> None:
        """이벤트 소비 시작"""
        channel = await self.connection.channel()
        await channel.set_qos(prefetch_count=10)

        queue = await channel.declare_queue(self.QUEUE_NAME, durable=True)

        # order_events Exchange 바인딩
        try:
            exchange = await channel.declare_exchange(
                "order_events",
                aio_pika.ExchangeType.TOPIC,
                durable=True,
            )
            await queue.bind(exchange, routing_key="order.created")
            await queue.bind(exchange, routing_key="order.cancelled")
        except Exception as e:
            logger.warning("exchange_bind_failed", error=str(e))

        await queue.consume(self._handle_message)
        logger.info("payment_event_consumer_started", queue=self.QUEUE_NAME)

    async def _handle_message(self, message: aio_pika.IncomingMessage) -> None:
        """메시지 핸들러"""
        async with message.process():
            try:
                body = json.loads(message.body.decode())
                event_type = body.get("event", message.routing_key)
                data = body.get("data", body)

                logger.info("event_received", event=event_type, data=data)

                handler = self._get_handler(event_type)
                if handler:
                    await handler(data)
                else:
                    logger.warning("unknown_event", event=event_type)

            except Exception as e:
                logger.error(
                    "event_processing_failed",
                    error=str(e),
                    body=message.body.decode(),
                )

    def _get_handler(self, event_type: str) -> Callable | None:
        handlers = {
            "order.created": self._handle_order_created,
            "order.cancelled": self._handle_order_cancelled,
        }
        return handlers.get(event_type)

    async def _handle_order_created(self, data: dict) -> None:
        """
        주문 생성 이벤트 -> 결제 생성
        - order-service에서 주문이 생성되면 자동으로 결제 레코드 생성
        """
        order_id = data.get("order_id")
        user_id = data.get("user_id")
        amount = data.get("amount")

        if not all([order_id, user_id, amount]):
            logger.error("order_created_event_missing_data", data=data)
            return

        async with self.session_factory() as session:
            payment_service = PaymentService(session, self.redis, self.publisher)

            try:
                payment_data = PaymentCreate(
                    order_id=order_id,
                    amount=amount,
                    method="CARD",
                    pg_provider="TOSS",
                )

                # 멱등성 키: order_id 기반 (동일 주문에 대한 중복 결제 방지)
                idempotency_key = f"order_payment:{order_id}"

                result = await payment_service.create_payment(
                    user_id=user_id,
                    data=payment_data,
                    idempotency_key=idempotency_key,
                )

                await session.commit()
                logger.info(
                    "payment_created_from_order",
                    order_id=order_id,
                    payment_id=result.id,
                    status=result.status,
                )

            except Exception as e:
                await session.rollback()
                logger.error(
                    "payment_creation_failed",
                    order_id=order_id,
                    error=str(e),
                )

    async def _handle_order_cancelled(self, data: dict) -> None:
        """
        주문 취소 이벤트 -> 결제 취소/환불
        """
        order_id = data.get("order_id")
        reason = data.get("reason", "주문 취소")

        if not order_id:
            return

        async with self.session_factory() as session:
            payment_service = PaymentService(session, self.redis, self.publisher)

            try:
                payment_response = await payment_service.get_payment_by_order(order_id)
                if payment_response:
                    await payment_service.cancel_payment(
                        payment_id=payment_response.id,
                        reason=reason,
                    )
                    await session.commit()
                    logger.info(
                        "payment_cancelled_from_order",
                        order_id=order_id,
                        payment_id=payment_response.id,
                    )

            except Exception as e:
                await session.rollback()
                logger.error(
                    "payment_cancel_failed",
                    order_id=order_id,
                    error=str(e),
                )
