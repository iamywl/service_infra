"""
카카오톡 알림톡 채널 (Mock)
"""
import structlog

from src.config import get_settings

logger = structlog.get_logger()
settings = get_settings()

# 알림톡 템플릿
KAKAO_TEMPLATES = {
    "ORDER_CONFIRMED": (
        "[주문 확인]\n"
        "\n"
        "고객님의 주문이 확인되었습니다.\n"
        "\n"
        "주문번호: {order_number}\n"
        "주문일시: {order_date}\n"
        "결제금액: {amount}원\n"
        "\n"
        "배송 준비가 시작되면 다시 안내드리겠습니다.\n"
        "\n"
        "▶ 주문 상세 보기"
    ),
    "PAYMENT_COMPLETED": (
        "[결제 완료]\n"
        "\n"
        "결제가 완료되었습니다.\n"
        "\n"
        "주문번호: {order_number}\n"
        "결제수단: {payment_method}\n"
        "결제금액: {amount}원\n"
        "\n"
        "주문이 정상 처리되었습니다.\n"
        "\n"
        "▶ 결제 내역 확인"
    ),
    "SHIPPING_UPDATE": (
        "[배송 안내]\n"
        "\n"
        "주문하신 상품의 배송 상태가 업데이트되었습니다.\n"
        "\n"
        "주문번호: {order_number}\n"
        "택배사: {carrier}\n"
        "운송장번호: {tracking_number}\n"
        "현재상태: {status}\n"
        "위치: {location}\n"
        "\n"
        "▶ 배송 조회"
    ),
    "DELIVERY_COMPLETE": (
        "[배송 완료]\n"
        "\n"
        "고객님의 상품이 배송 완료되었습니다.\n"
        "\n"
        "주문번호: {order_number}\n"
        "배송완료: {delivered_at}\n"
        "\n"
        "상품에 만족하셨다면 리뷰를 작성해 주세요!\n"
        "리뷰 작성 시 적립금 500원을 드립니다.\n"
        "\n"
        "▶ 리뷰 작성하기"
    ),
    "REVIEW_REMINDER": (
        "[리뷰 작성 요청]\n"
        "\n"
        "고객님, 구매하신 상품은 만족스러우셨나요?\n"
        "\n"
        "주문번호: {order_number}\n"
        "상품명: {product_name}\n"
        "\n"
        "소중한 리뷰를 남겨주시면\n"
        "적립금 500원을 드립니다!\n"
        "\n"
        "▶ 리뷰 작성하기"
    ),
}


class KakaoChannel:
    """Mock KakaoTalk 알림톡 Channel"""

    def __init__(self):
        self.api_key = settings.KAKAO_API_KEY

    async def send(
        self,
        phone: str,
        template_code: str,
        template_data: dict | None = None,
    ) -> bool:
        """
        카카오 알림톡 발송 (Mock).
        실 운영에서는 카카오 비즈메시지 API 호출.
        POST https://kapi.kakao.com/v2/api/talk/memo/default/send
        """
        template = KAKAO_TEMPLATES.get(template_code, "")
        if template and template_data:
            try:
                rendered = template.format(**template_data)
            except KeyError:
                rendered = template
        else:
            rendered = template

        logger.info(
            "kakao_alimtalk_sent",
            phone=phone,
            template_code=template_code,
            message=rendered[:80],
        )
        return True

    async def send_custom(
        self,
        phone: str,
        message: str,
    ) -> bool:
        """커스텀 메시지 발송"""
        logger.info(
            "kakao_custom_sent",
            phone=phone,
            message=message[:80],
        )
        return True
