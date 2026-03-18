"""
이메일 알림 채널 (Mock - aiosmtplib)
"""
import structlog

from src.config import get_settings

logger = structlog.get_logger()
settings = get_settings()


class EmailChannel:
    """Mock Email Channel"""

    def __init__(self):
        self.smtp_host = settings.EMAIL_SMTP_HOST
        self.smtp_port = settings.EMAIL_SMTP_PORT
        self.sender = settings.EMAIL_SENDER
        self.sender_name = settings.EMAIL_SENDER_NAME

    async def send(
        self,
        to_email: str,
        subject: str,
        body_html: str,
    ) -> bool:
        """
        이메일 발송 (Mock).
        실 운영에서는 aiosmtplib으로 SMTP 발송.
        """
        logger.info(
            "email_sent",
            from_addr=f"{self.sender_name} <{self.sender}>",
            to=to_email,
            subject=subject,
            body_length=len(body_html),
        )
        # Mock: 항상 성공
        return True

    @staticmethod
    def render_html(title: str, message: str) -> str:
        """간단한 HTML 이메일 렌더링"""
        return f"""
        <!DOCTYPE html>
        <html>
        <head><meta charset="utf-8"></head>
        <body style="font-family: 'Apple SD Gothic Neo', sans-serif; padding: 20px;">
            <div style="max-width: 600px; margin: 0 auto; border: 1px solid #e0e0e0; border-radius: 8px; padding: 30px;">
                <h2 style="color: #333;">{title}</h2>
                <p style="color: #666; line-height: 1.6;">{message}</p>
                <hr style="border: none; border-top: 1px solid #eee; margin: 20px 0;">
                <p style="color: #999; font-size: 12px;">
                    본 메일은 발신 전용입니다. 문의사항은 고객센터(1588-0000)로 연락해 주세요.
                </p>
            </div>
        </body>
        </html>
        """
