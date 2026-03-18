"""
RabbitMQ 이벤트 소비자: 외부 서비스 이벤트를 수신하여 주문 상태 업데이트

구독 이벤트:
- payment.completed  -> 주문 상태를 PAID로 변경, order.confirmed 발행
- payment.failed     -> 주문 취소, 재고 복구
- delivery.status_changed -> 배송 상태 업데이트
- delivery.completed -> DELIVERED로 변경, 자동 구매확정 스케줄
"""

import json
from typing import Callable

import aio_pika
import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.models.order import OrderStatus
from src.services.order_service import OrderService
from src.services.cart_service import CartService
from src.events.publisher import OrderEventPublisher

logger = structlog.get_logger()


class OrderEventConsumer:
    QUEUE_NAME = "order_service_queue"
    EXCHANGE_NAME = "order_events"

    # 구독할 외부 이벤트 라우팅 키
    BINDINGS = [
        "payment.completed",
        "payment.failed",
        "delivery.status_changed",
        "delivery.completed",
    ]

    def __init__(
        self,
        connection: aio_pika.RobustConnection,
        session_factory: async_sessionmaker,
        redis,
        publisher: OrderEventPublisher,
    ):
        self.connection = connection
        self.session_factory = session_factory
        self.redis = redis
        self.publisher = publisher

    async def start(self) -> None:
        """이벤트 소비 시작"""
        channel = await self.connection.channel()
        await channel.set_qos(prefetch_count=10)

        # 여러 Exchange에서 이벤트를 수신하기 위해 바인딩
        queue = await channel.declare_queue(self.QUEUE_NAME, durable=True)

        # payment_events, delivery_events Exchange 바인딩
        for exchange_name in ["payment_events", "delivery_events"]:
            try:
                exchange = await channel.declare_exchange(
                    exchange_name,
                    aio_pika.ExchangeType.TOPIC,
                    durable=True,
                )
                for binding_key in self.BINDINGS:
                    if binding_key.startswith(exchange_name.split("_")[0]):
                        await queue.bind(exchange, routing_key=binding_key)
            except Exception as e:
                logger.warning("exchange_bind_failed", exchange=exchange_name, error=str(e))

        await queue.consume(self._handle_message)
        logger.info("order_event_consumer_started", queue=self.QUEUE_NAME)

    async def _handle_message(self, message: aio_pika.IncomingMessage) -> None:
        """메시지 핸들러: 이벤트 유형에 따라 적절한 핸들러 호출"""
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
                logger.error("event_processing_failed", error=str(e), body=message.body.decode())

    def _get_handler(self, event_type: str) -> Callable | None:
        handlers = {
            "payment.completed": self._handle_payment_completed,
            "payment.failed": self._handle_payment_failed,
            "delivery.status_changed": self._handle_delivery_status_changed,
            "delivery.completed": self._handle_delivery_completed,
        }
        return handlers.get(event_type)

    async def _handle_payment_completed(self, data: dict) -> None:
        """결제 완료 -> 주문 PAID 상태로 전환, order.confirmed 발행"""
        order_id = data.get("order_id")
        if not order_id:
            return

        async with self.session_factory() as session:
            cart_service = CartService(self.redis)
            order_service = OrderService(session, cart_service, self.publisher)

            order = await order_service.update_order_status(
                order_id=order_id,
                new_status=OrderStatus.PAID,
                reason="결제 완료",
                changed_by="payment-service",
            )

            if order:
                await session.commit()
                logger.info("order_paid", order_id=order_id)

    async def _handle_payment_failed(self, data: dict) -> None:
        """결제 실패 -> 주문 취소 및 재고 복구"""
        order_id = data.get("order_id")
        reason = data.get("reason", "결제 실패")
        if not order_id:
            return

        async with self.session_factory() as session:
            cart_service = CartService(self.redis)
            order_service = OrderService(session, cart_service, self.publisher)

            order = await order_service.update_order_status(
                order_id=order_id,
                new_status=OrderStatus.CANCELLED,
                reason=f"결제 실패: {reason}",
                changed_by="payment-service",
            )

            if order:
                await session.commit()
                logger.info("order_cancelled_payment_failed", order_id=order_id)

    async def _handle_delivery_status_changed(self, data: dict) -> None:
        """배송 상태 변경 -> 주문 배송 상태 업데이트"""
        order_id = data.get("order_id")
        delivery_status = data.get("status")
        if not order_id or not delivery_status:
            return

        # 배송 상태를 주문 상태로 매핑
        status_map = {
            "PICKED_UP": OrderStatus.SHIPPED,
            "IN_TRANSIT": OrderStatus.SHIPPED,
            "OUT_FOR_DELIVERY": OrderStatus.SHIPPED,
            "DELIVERED": OrderStatus.DELIVERED,
        }

        new_status = status_map.get(delivery_status)
        if not new_status:
            return

        async with self.session_factory() as session:
            cart_service = CartService(self.redis)
            order_service = OrderService(session, cart_service, self.publisher)

            try:
                order = await order_service.update_order_status(
                    order_id=order_id,
                    new_status=new_status,
                    reason=f"배송 상태 변경: {delivery_status}",
                    changed_by="delivery-service",
                )
                if order:
                    await session.commit()
            except ValueError as e:
                # 이미 해당 상태이거나 전이 불가능한 경우
                logger.warning("delivery_status_transition_skip", error=str(e))

    async def _handle_delivery_completed(self, data: dict) -> None:
        """배송 완료 -> DELIVERED 상태로 전환"""
        order_id = data.get("order_id")
        if not order_id:
            return

        async with self.session_factory() as session:
            cart_service = CartService(self.redis)
            order_service = OrderService(session, cart_service, self.publisher)

            try:
                order = await order_service.update_order_status(
                    order_id=order_id,
                    new_status=OrderStatus.DELIVERED,
                    reason="배송 완료",
                    changed_by="delivery-service",
                )
                if order:
                    await session.commit()
                    logger.info("order_delivered", order_id=order_id)
            except ValueError as e:
                logger.warning("delivery_complete_skip", error=str(e))
