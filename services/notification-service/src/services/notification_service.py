"""
알림 비즈니스 로직
"""
import math
import uuid
from datetime import datetime, time, timedelta, timezone

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.notification import (
    Notification,
    NotificationChannel,
    NotificationPreference,
    NotificationStatus,
    NotificationType,
)
from src.schemas.notification import (
    NotificationListResponse,
    NotificationResponse,
    NotificationSend,
    PreferenceResponse,
    PreferenceUpdate,
)
from src.services.channels.email_channel import EmailChannel
from src.services.channels.kakao_channel import KakaoChannel
from src.services.channels.push_channel import PushChannel
from src.services.channels.sms_channel import SmsChannel

logger = structlog.get_logger()
KST = timezone(timedelta(hours=9))


# 알림 타입별 한국어 제목/메시지 템플릿
NOTIFICATION_TEMPLATES = {
    NotificationType.ORDER_CONFIRMED: {
        "title": "주문이 확인되었습니다",
        "message": "주문번호 {order_number}의 주문이 정상 확인되었습니다. 배송 준비가 시작됩니다.",
    },
    NotificationType.PAYMENT_COMPLETED: {
        "title": "결제가 완료되었습니다",
        "message": "주문번호 {order_number} 결제가 완료되었습니다. 결제금액: {amount}원",
    },
    NotificationType.SHIPPING_UPDATE: {
        "title": "배송 상태가 업데이트되었습니다",
        "message": "{carrier} 택배 - {status}: {location} ({description})",
    },
    NotificationType.DELIVERY_COMPLETE: {
        "title": "배송이 완료되었습니다",
        "message": "주문번호 {order_number}의 상품이 배송 완료되었습니다. 리뷰를 작성해 주세요!",
    },
    NotificationType.REVIEW_REMINDER: {
        "title": "리뷰를 작성해 주세요",
        "message": "구매하신 '{product_name}' 상품의 리뷰를 작성해 주세요. 적립금 500원을 드립니다!",
    },
    NotificationType.PROMOTION: {
        "title": "{title}",
        "message": "{message}",
    },
}


class NotificationService:
    """알림 서비스"""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.push_channel = PushChannel()
        self.sms_channel = SmsChannel()
        self.email_channel = EmailChannel()
        self.kakao_channel = KakaoChannel()

    async def send_notification(self, request: NotificationSend) -> list[Notification]:
        """알림 발송 (채널별 preference 확인, quiet hours 확인)"""
        # 사용자 설정 조회
        preference = await self._get_or_create_preference(request.user_id)

        notifications = []
        for channel in request.channels:
            # 채널별 활성 여부 확인
            if not self._is_channel_enabled(preference, channel):
                logger.info(
                    "channel_disabled",
                    user_id=str(request.user_id),
                    channel=channel.value,
                )
                continue

            # Quiet Hours 확인 (프로모션이 아닌 경우 존중)
            if request.type != NotificationType.PROMOTION and self._is_quiet_hours(preference):
                logger.info(
                    "quiet_hours_skip",
                    user_id=str(request.user_id),
                    channel=channel.value,
                )
                continue

            # 알림 레코드 생성
            notification = Notification(
                user_id=request.user_id,
                type=request.type,
                channel=channel,
                title=request.title,
                message=request.message,
                data=request.data,
                status=NotificationStatus.PENDING,
            )
            self.db.add(notification)
            await self.db.flush()

            # 채널별 발송
            success = await self._dispatch(channel, request)

            now = datetime.now(KST)
            if success:
                notification.status = NotificationStatus.SENT
                notification.sent_at = now
            else:
                notification.status = NotificationStatus.FAILED

            await self.db.flush()
            notifications.append(notification)

            logger.info(
                "notification_sent",
                notification_id=str(notification.id),
                user_id=str(request.user_id),
                type=request.type.value,
                channel=channel.value,
                success=success,
            )

        return notifications

    async def _dispatch(
        self, channel: NotificationChannel, request: NotificationSend
    ) -> bool:
        """채널별 실제 발송"""
        try:
            if channel == NotificationChannel.PUSH:
                return await self.push_channel.send(
                    user_id=str(request.user_id),
                    title=request.title,
                    message=request.message,
                    data=request.data,
                )
            elif channel == NotificationChannel.SMS:
                return await self.sms_channel.send(
                    phone=request.data.get("phone", "") if request.data else "",
                    message=f"[이커머스] {request.title}\n{request.message}",
                )
            elif channel == NotificationChannel.EMAIL:
                email = request.data.get("email", "") if request.data else ""
                body_html = self.email_channel.render_html(
                    request.title, request.message
                )
                return await self.email_channel.send(
                    to_email=email,
                    subject=f"[이커머스] {request.title}",
                    body_html=body_html,
                )
            elif channel == NotificationChannel.KAKAO_ALIMTALK:
                phone = request.data.get("phone", "") if request.data else ""
                template_code = request.type.value
                return await self.kakao_channel.send(
                    phone=phone,
                    template_code=template_code,
                    template_data=request.data,
                )
        except Exception:
            logger.exception(
                "dispatch_failed",
                channel=channel.value,
                user_id=str(request.user_id),
            )
        return False

    def _is_channel_enabled(
        self, pref: NotificationPreference, channel: NotificationChannel
    ) -> bool:
        """채널 활성 여부"""
        channel_map = {
            NotificationChannel.PUSH: pref.push_enabled,
            NotificationChannel.SMS: pref.sms_enabled,
            NotificationChannel.EMAIL: pref.email_enabled,
            NotificationChannel.KAKAO_ALIMTALK: pref.kakao_enabled,
        }
        return channel_map.get(channel, True)

    @staticmethod
    def _is_quiet_hours(pref: NotificationPreference) -> bool:
        """야간 방해 금지 시간 여부"""
        if not pref.quiet_hours_start or not pref.quiet_hours_end:
            return False

        now = datetime.now(KST).time()
        start = pref.quiet_hours_start
        end = pref.quiet_hours_end

        # 22:00 ~ 08:00 같이 자정을 걸치는 경우
        if start > end:
            return now >= start or now < end
        else:
            return start <= now < end

    async def _get_or_create_preference(
        self, user_id: uuid.UUID
    ) -> NotificationPreference:
        """사용자 설정 조회 또는 기본값 생성"""
        result = await self.db.execute(
            select(NotificationPreference).where(
                NotificationPreference.user_id == user_id
            )
        )
        pref = result.scalar_one_or_none()

        if not pref:
            pref = NotificationPreference(user_id=user_id)
            self.db.add(pref)
            await self.db.flush()
            await self.db.refresh(pref)

        return pref

    async def get_notifications(
        self,
        user_id: uuid.UUID,
        page: int = 1,
        size: int = 20,
    ) -> NotificationListResponse:
        """알림 목록 조회"""
        base_query = select(Notification).where(Notification.user_id == user_id)

        count_result = await self.db.execute(
            select(func.count()).select_from(base_query.subquery())
        )
        total = count_result.scalar() or 0

        offset = (page - 1) * size
        result = await self.db.execute(
            base_query.order_by(Notification.created_at.desc())
            .offset(offset)
            .limit(size)
        )
        notifications = list(result.scalars().all())

        return NotificationListResponse(
            total=total,
            page=page,
            size=size,
            notifications=[
                NotificationResponse.model_validate(n) for n in notifications
            ],
        )

    async def mark_as_read(self, notification_id: uuid.UUID) -> bool:
        """알림 읽음 처리"""
        notification = await self.db.get(Notification, notification_id)
        if not notification:
            return False

        notification.status = NotificationStatus.READ
        notification.read_at = datetime.now(KST)
        await self.db.flush()
        return True

    async def mark_all_as_read(self, user_id: uuid.UUID) -> int:
        """전체 읽음 처리"""
        now = datetime.now(KST)
        result = await self.db.execute(
            update(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.status != NotificationStatus.READ,
            )
            .values(status=NotificationStatus.READ, read_at=now)
        )
        await self.db.flush()
        return result.rowcount

    async def get_unread_count(self, user_id: uuid.UUID) -> int:
        """읽지 않은 알림 개수"""
        result = await self.db.execute(
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.status.in_(
                    [NotificationStatus.PENDING, NotificationStatus.SENT]
                ),
            )
        )
        return result.scalar() or 0

    async def get_preference(self, user_id: uuid.UUID) -> PreferenceResponse:
        """알림 설정 조회"""
        pref = await self._get_or_create_preference(user_id)
        return PreferenceResponse.model_validate(pref)

    async def update_preference(
        self, user_id: uuid.UUID, data: PreferenceUpdate
    ) -> PreferenceResponse:
        """알림 설정 변경"""
        pref = await self._get_or_create_preference(user_id)

        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(pref, field, value)

        await self.db.flush()
        await self.db.refresh(pref)
        return PreferenceResponse.model_validate(pref)

    @staticmethod
    def render_template(
        notification_type: NotificationType, data: dict | None = None
    ) -> tuple[str, str]:
        """템플릿 렌더링 -> (title, message)"""
        template = NOTIFICATION_TEMPLATES.get(notification_type, {})
        title_template = template.get("title", "알림")
        message_template = template.get("message", "")

        if data:
            try:
                title = title_template.format(**data)
                message = message_template.format(**data)
            except KeyError:
                title = title_template
                message = message_template
        else:
            title = title_template
            message = message_template

        return title, message
