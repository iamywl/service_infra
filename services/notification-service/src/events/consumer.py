"""
RabbitMQ 이벤트 컨슈머 (메인)
notification-service는 주로 이벤트 드리븐으로 동작한다.
모든 주요 이벤트를 구독하여 적절한 알림을 발송한다.
"""
import json
import uuid

import aio_pika
import structlog

from src.config import get_settings
from src.models import async_session_factory
from src.models.notification import NotificationChannel, NotificationType
from src.schemas.notification import NotificationSend
from src.services.notification_service import NotificationService

logger = structlog.get_logger()
settings = get_settings()


async def _send_notification(
    notification_type: NotificationType,
    channels: list[NotificationChannel],
    data: dict,
) -> None:
    """공통 알림 발송 헬퍼"""
    user_id = data.get("user_id")
    if not user_id:
        logger.warning("missing_user_id_in_event", data=data)
        return

    async with async_session_factory() as session:
        service = NotificationService(session)
        title, message = service.render_template(notification_type, data)

        request = NotificationSend(
            user_id=uuid.UUID(str(user_id)),
            type=notification_type,
            channels=channels,
            title=title,
            message=message,
            data=data,
        )

        await service.send_notification(request)
        await session.commit()


async def handle_order_confirmed(
    message: aio_pika.abc.AbstractIncomingMessage,
) -> None:
    """주문 확정 -> '주문 확인' 알림 (카카오 + 푸시)"""
    async with message.process():
        try:
            data = json.loads(message.body)
            logger.info("event_received", event="order.confirmed", data=data)

            await _send_notification(
                NotificationType.ORDER_CONFIRMED,
                [NotificationChannel.KAKAO_ALIMTALK, NotificationChannel.PUSH],
                data,
            )
        except Exception:
            logger.exception("handle_order_confirmed_failed")


async def handle_payment_completed(
    message: aio_pika.abc.AbstractIncomingMessage,
) -> None:
    """결제 완료 -> '결제 완료' 알림 (카카오 + 이메일)"""
    async with message.process():
        try:
            data = json.loads(message.body)
            logger.info("event_received", event="payment.completed", data=data)

            await _send_notification(
                NotificationType.PAYMENT_COMPLETED,
                [NotificationChannel.KAKAO_ALIMTALK, NotificationChannel.EMAIL],
                data,
            )
        except Exception:
            logger.exception("handle_payment_completed_failed")


async def handle_delivery_status_changed(
    message: aio_pika.abc.AbstractIncomingMessage,
) -> None:
    """배송 상태 변경 -> '배송 상태 업데이트' 알림 (푸시)"""
    async with message.process():
        try:
            data = json.loads(message.body)
            logger.info("event_received", event="delivery.status_changed", data=data)

            await _send_notification(
                NotificationType.SHIPPING_UPDATE,
                [NotificationChannel.PUSH],
                data,
            )
        except Exception:
            logger.exception("handle_delivery_status_changed_failed")


async def handle_delivery_completed(
    message: aio_pika.abc.AbstractIncomingMessage,
) -> None:
    """배송 완료 -> '배송 완료' 알림 (카카오 + 푸시)"""
    async with message.process():
        try:
            data = json.loads(message.body)
            logger.info("event_received", event="delivery.completed", data=data)

            await _send_notification(
                NotificationType.DELIVERY_COMPLETE,
                [NotificationChannel.KAKAO_ALIMTALK, NotificationChannel.PUSH],
                data,
            )
        except Exception:
            logger.exception("handle_delivery_completed_failed")


async def handle_order_completed(
    message: aio_pika.abc.AbstractIncomingMessage,
) -> None:
    """
    주문 완료 (구매 확정, 배송 완료 후 7일) -> '리뷰 작성 요청' 알림 (푸시).
    실 운영에서는 스케줄러로 배송 완료 7일 후 트리거.
    """
    async with message.process():
        try:
            data = json.loads(message.body)
            logger.info("event_received", event="order.completed", data=data)

            await _send_notification(
                NotificationType.REVIEW_REMINDER,
                [NotificationChannel.PUSH],
                data,
            )
        except Exception:
            logger.exception("handle_order_completed_failed")


async def start_consumer() -> None:
    """RabbitMQ 컨슈머 시작 - 모든 이벤트 구독"""
    connection = await aio_pika.connect_robust(settings.RABBITMQ_URL)
    channel = await connection.channel()
    await channel.set_qos(prefetch_count=20)

    exchange = await channel.declare_exchange(
        "ecommerce.events", aio_pika.ExchangeType.TOPIC, durable=True
    )

    # order.confirmed
    q1 = await channel.declare_queue("notification.order_confirmed", durable=True)
    await q1.bind(exchange, routing_key="order.confirmed")
    await q1.consume(handle_order_confirmed)

    # payment.completed
    q2 = await channel.declare_queue("notification.payment_completed", durable=True)
    await q2.bind(exchange, routing_key="payment.completed")
    await q2.consume(handle_payment_completed)

    # delivery.status_changed
    q3 = await channel.declare_queue("notification.delivery_status_changed", durable=True)
    await q3.bind(exchange, routing_key="delivery.status_changed")
    await q3.consume(handle_delivery_status_changed)

    # delivery.completed
    q4 = await channel.declare_queue("notification.delivery_completed", durable=True)
    await q4.bind(exchange, routing_key="delivery.completed")
    await q4.consume(handle_delivery_completed)

    # order.completed (리뷰 작성 요청용)
    q5 = await channel.declare_queue("notification.order_completed", durable=True)
    await q5.bind(exchange, routing_key="order.completed")
    await q5.consume(handle_order_completed)

    logger.info(
        "notification_consumer_started",
        queues=[
            "notification.order_confirmed",
            "notification.payment_completed",
            "notification.delivery_status_changed",
            "notification.delivery_completed",
            "notification.order_completed",
        ],
    )
