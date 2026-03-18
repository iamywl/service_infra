"""
주문 API: 주문 생성, 조회, 취소, 상태 이력
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import get_db
from src.dependencies import get_current_user
from src.schemas.order import (
    OrderCreate,
    OrderDetailResponse,
    OrderListResponse,
    OrderStateHistoryResponse,
    CancelRequest,
)
from src.services.cart_service import CartService
from src.services.order_service import OrderService

router = APIRouter(prefix="/orders", tags=["orders"])


def get_order_service(
    session: AsyncSession = Depends(get_db),
) -> OrderService:
    """OrderService DI"""
    from src.main import app
    cart_service = CartService(app.state.redis)
    publisher = getattr(app.state, "event_publisher", None)
    return OrderService(session, cart_service, publisher)


@router.post("", response_model=OrderDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_order(
    order_data: OrderCreate,
    current_user: dict = Depends(get_current_user),
    order_service: OrderService = Depends(get_order_service),
):
    """
    주문 생성 (체크아웃)
    - 장바구니 아이템 검증
    - 재고 확인 및 예약
    - 주문 레코드 생성
    - 결제 요청 이벤트 발행
    """
    try:
        return await order_service.create_order(
            user_id=current_user["user_id"],
            order_data=order_data,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("", response_model=OrderListResponse)
async def list_orders(
    status_filter: Optional[str] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
    order_service: OrderService = Depends(get_order_service),
):
    """주문 목록 조회 (페이지네이션, 상태 필터)"""
    return await order_service.list_orders(
        user_id=current_user["user_id"],
        status=status_filter,
        page=page,
        size=size,
    )


@router.get("/{order_id}", response_model=OrderDetailResponse)
async def get_order(
    order_id: str,
    current_user: dict = Depends(get_current_user),
    order_service: OrderService = Depends(get_order_service),
):
    """주문 상세 조회"""
    result = await order_service.get_order(order_id, current_user["user_id"])
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )
    return result


@router.post("/{order_id}/cancel", response_model=OrderDetailResponse)
async def cancel_order(
    order_id: str,
    cancel_request: CancelRequest = CancelRequest(),
    current_user: dict = Depends(get_current_user),
    order_service: OrderService = Depends(get_order_service),
):
    """주문 취소 (CREATED 또는 PENDING_PAYMENT 상태에서만 가능)"""
    try:
        result = await order_service.cancel_order(
            order_id=order_id,
            user_id=current_user["user_id"],
            reason=cancel_request.reason,
        )
        if not result:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Order not found",
            )
        return result
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("/{order_id}/history", response_model=list[OrderStateHistoryResponse])
async def get_order_history(
    order_id: str,
    current_user: dict = Depends(get_current_user),
    order_service: OrderService = Depends(get_order_service),
):
    """주문 상태 변경 이력 조회"""
    result = await order_service.get_order_history(order_id, current_user["user_id"])
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )
    return result
