"""
Push 알림 채널 (Mock)
FCM / APNs 등을 모사한다.
"""
import structlog

logger = structlog.get_logger()


class PushChannel:
    """Mock Push Notification Channel"""

    async def send(
        self,
        user_id: str,
        title: str,
        message: str,
        data: dict | None = None,
    ) -> bool:
        """
        Push 알림 발송 (Mock).
        실 운영에서는 Firebase Cloud Messaging 또는 APNs 호출.
        """
        logger.info(
            "push_notification_sent",
            user_id=user_id,
            title=title,
            message=message[:50],
            data=data,
        )
        # Mock: 항상 성공
        return True
