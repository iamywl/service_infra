"""
SMS 알림 채널 (Mock - NHN Cloud 스타일)
"""
import structlog

from src.config import get_settings

logger = structlog.get_logger()
settings = get_settings()


class SmsChannel:
    """Mock SMS Channel (NHN Cloud Toast SMS API 모사)"""

    def __init__(self):
        self.api_key = settings.SMS_API_KEY
        self.sender = settings.SMS_SENDER_NUMBER

    async def send(
        self,
        phone: str,
        message: str,
    ) -> bool:
        """
        SMS 발송 (Mock).
        실 운영에서는 NHN Cloud Toast SMS API 호출.
        POST https://api-sms.cloud.toast.com/sms/v3.0/appKeys/{appKey}/sender/sms
        """
        # 80바이트 초과 시 LMS로 전환
        msg_type = "LMS" if len(message.encode("utf-8")) > 80 else "SMS"

        logger.info(
            "sms_sent",
            sender=self.sender,
            recipient=phone,
            msg_type=msg_type,
            message=message[:50],
        )
        return True
