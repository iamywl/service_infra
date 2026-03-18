"""
결제 API: 결제 생성, 조회, 확인
"""

from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import get_db
from src.dependencies import get_current_user
from src.schemas.payment import (
    PaymentCreate,
    PaymentConfirm,
    PaymentResponse,
)
from src.services.payment_service import PaymentService

router = APIRouter(prefix="/payments", tags=["payments"])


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


@router.post("", response_model=PaymentResponse, status_code=status.HTTP_201_CREATED)
async def create_payment(
    data: PaymentCreate,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    current_user: dict = Depends(get_current_user),
    payment_service: PaymentService = Depends(get_payment_service),
):
    """
    결제 생성
    - Idempotency-Key 헤더로 중복 요청 방지
    - Mock PG에 결제 요청 전송
    """
    try:
        return await payment_service.create_payment(
            user_id=current_user["user_id"],
            data=data,
            idempotency_key=idempotency_key,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("/{payment_id}", response_model=PaymentResponse)
async def get_payment(
    payment_id: str,
    current_user: dict = Depends(get_current_user),
    payment_service: PaymentService = Depends(get_payment_service),
):
    """결제 상태 조회"""
    result = await payment_service.get_payment(payment_id)
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )
    return result


@router.post("/{payment_id}/confirm", response_model=PaymentResponse)
async def confirm_payment(
    payment_id: str,
    confirm_data: PaymentConfirm,
    current_user: dict = Depends(get_current_user),
    payment_service: PaymentService = Depends(get_payment_service),
):
    """
    결제 확인 (PG 콜백 후 최종 승인)
    - pg_transaction_id로 PG 측 확인
    - 성공 시 payment.completed 이벤트 발행
    """
    try:
        return await payment_service.confirm_payment(
            payment_id=payment_id,
            pg_transaction_id=confirm_data.pg_transaction_id,
            pg_response=confirm_data.pg_response,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("/order/{order_id}", response_model=PaymentResponse)
async def get_payment_by_order(
    order_id: str,
    current_user: dict = Depends(get_current_user),
    payment_service: PaymentService = Depends(get_payment_service),
):
    """주문 ID로 결제 조회"""
    result = await payment_service.get_payment_by_order(order_id)
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found for this order",
        )
    return result
