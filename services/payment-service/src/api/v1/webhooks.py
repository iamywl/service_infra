"""
PG 웹훅 API: PG사에서 결제 상태 변경 시 호출하는 엔드포인트

각 PG사별로 별도 엔드포인트를 제공하며,
서명 검증 후 결제 상태를 업데이트한다.
"""

import json

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import get_settings
from src.database import get_db
from src.schemas.payment import WebhookPayload
from src.services.payment_service import PaymentService
from src.services.pg_client import MockTossClient

import structlog

logger = structlog.get_logger()
settings = get_settings()

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


def get_payment_service(
    session: AsyncSession = Depends(get_db),
) -> PaymentService:
    from src.main import app
    return PaymentService(
        session=session,
        redis=app.state.redis,
        publisher=getattr(app.state, "event_publisher", None),
    )


@router.post("/toss")
async def toss_webhook(
    request: Request,
    payment_service: PaymentService = Depends(get_payment_service),
):
    """
    토스페이먼츠 웹훅 핸들러
    - HMAC-SHA256 서명 검증
    - 결제 확인 또는 실패 처리
    """
    # 서명 검증
    body = await request.body()
    signature = request.headers.get("X-Toss-Signature", "")

    if not MockTossClient.verify_webhook_signature(
        body, signature, settings.PG_WEBHOOK_SECRET
    ):
        logger.warning("toss_webhook_invalid_signature")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature",
        )

    try:
        payload = json.loads(body)
        webhook_data = WebhookPayload(**payload)
    except Exception as e:
        logger.error("toss_webhook_parse_error", error=str(e))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid webhook payload",
        )

    logger.info(
        "toss_webhook_received",
        event_type=webhook_data.event_type,
        transaction_id=webhook_data.transaction_id,
    )

    await _process_webhook(payment_service, webhook_data)

    return {"status": "ok"}


@router.post("/inicis")
async def inicis_webhook(
    request: Request,
    payment_service: PaymentService = Depends(get_payment_service),
):
    """
    KG이니시스 웹훅 핸들러
    - Mock: 토스와 동일 구조 사용
    """
    body = await request.body()
    signature = request.headers.get("X-Inicis-Signature", "")

    if not MockTossClient.verify_webhook_signature(
        body, signature, settings.PG_WEBHOOK_SECRET
    ):
        logger.warning("inicis_webhook_invalid_signature")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature",
        )

    try:
        payload = json.loads(body)
        webhook_data = WebhookPayload(**payload)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid webhook payload",
        )

    logger.info(
        "inicis_webhook_received",
        event_type=webhook_data.event_type,
        transaction_id=webhook_data.transaction_id,
    )

    await _process_webhook(payment_service, webhook_data)

    return {"status": "ok"}


async def _process_webhook(
    payment_service: PaymentService,
    webhook: WebhookPayload,
) -> None:
    """
    웹훅 공통 처리 로직
    - PG 이벤트 유형에 따라 결제 확인/실패 처리
    """
    if webhook.event_type in ("payment.confirmed", "DONE"):
        # PG에서 결제 완료 통보 -> 결제 확인
        payment = await payment_service.get_payment_by_order(webhook.order_id)
        if payment:
            try:
                await payment_service.confirm_payment(
                    payment_id=payment.id,
                    pg_transaction_id=webhook.transaction_id,
                    pg_response=webhook.data,
                )
                logger.info("webhook_payment_confirmed", payment_id=payment.id)
            except ValueError as e:
                logger.warning(
                    "webhook_confirm_failed",
                    payment_id=payment.id,
                    error=str(e),
                )

    elif webhook.event_type in ("payment.failed", "FAILED", "ABORTED"):
        # PG에서 결제 실패 통보
        payment = await payment_service.get_payment_by_order(webhook.order_id)
        if payment:
            await payment_service.cancel_payment(
                payment_id=payment.id,
                reason=f"PG 웹훅: {webhook.status}",
            )
            logger.info("webhook_payment_failed", payment_id=payment.id)

    elif webhook.event_type in ("payment.cancelled", "CANCELED"):
        # PG에서 결제 취소 통보
        payment = await payment_service.get_payment_by_order(webhook.order_id)
        if payment:
            await payment_service.cancel_payment(
                payment_id=payment.id,
                reason=f"PG 측 취소: {webhook.status}",
            )
            logger.info("webhook_payment_cancelled", payment_id=payment.id)

    else:
        logger.warning("webhook_unknown_event", event_type=webhook.event_type)
