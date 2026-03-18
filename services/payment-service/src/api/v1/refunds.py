"""
환불 API: 전액/부분 환불 요청 및 조회
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import get_db
from src.dependencies import get_current_user
from src.schemas.payment import (
    RefundRequest,
    PartialRefundRequest,
    RefundResponse,
)
from src.services.payment_service import PaymentService

router = APIRouter(tags=["refunds"])


def get_payment_service(
    session: AsyncSession = Depends(get_db),
) -> PaymentService:
    """PaymentService DI"""
    from src.main import app
    return PaymentService(
        session=session,
        redis=app.state.redis,
        publisher=getattr(app.state, "event_publisher", None),
    )


@router.post(
    "/payments/{payment_id}/refund",
    response_model=RefundResponse,
    status_code=status.HTTP_201_CREATED,
)
async def request_full_refund(
    payment_id: str,
    refund_request: RefundRequest = RefundRequest(),
    current_user: dict = Depends(get_current_user),
    payment_service: PaymentService = Depends(get_payment_service),
):
    """
    전액 환불 요청
    - COMPLETED 또는 PARTIALLY_REFUNDED 상태에서만 가능
    - 잔여 금액 전액 환불
    """
    try:
        return await payment_service.process_refund(
            payment_id=payment_id,
            amount=None,  # 전액 (잔여 금액)
            reason=refund_request.reason,
            requested_by=current_user["user_id"],
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post(
    "/payments/{payment_id}/partial-refund",
    response_model=RefundResponse,
    status_code=status.HTTP_201_CREATED,
)
async def request_partial_refund(
    payment_id: str,
    refund_request: PartialRefundRequest,
    current_user: dict = Depends(get_current_user),
    payment_service: PaymentService = Depends(get_payment_service),
):
    """
    부분 환불 요청
    - 요청 금액이 잔여 환불 가능 금액 이내여야 함
    """
    try:
        return await payment_service.process_refund(
            payment_id=payment_id,
            amount=refund_request.amount,
            reason=refund_request.reason,
            requested_by=current_user["user_id"],
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("/refunds/{refund_id}", response_model=RefundResponse)
async def get_refund(
    refund_id: int,
    current_user: dict = Depends(get_current_user),
    payment_service: PaymentService = Depends(get_payment_service),
):
    """환불 상태 조회"""
    from src.repositories.payment_repository import PaymentRepository
    repo = PaymentRepository(payment_service.session)
    refund = await repo.get_refund_by_id(refund_id)

    if not refund:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Refund not found",
        )

    return RefundResponse.model_validate(refund)
