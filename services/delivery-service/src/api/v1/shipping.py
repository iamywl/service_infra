"""
배송 방법 및 요금 API 엔드포인트
"""
import structlog
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import get_db
from src.schemas.delivery import ShippingEstimate, ShippingMethodResponse
from src.services.delivery_service import DeliveryService

logger = structlog.get_logger()
router = APIRouter(prefix="/shipping", tags=["shipping"])


@router.get("/methods", response_model=list[ShippingMethodResponse])
async def get_shipping_methods(
    db: AsyncSession = Depends(get_db),
):
    """사용 가능한 배송 방법 조회"""
    service = DeliveryService(db)
    methods = await service.get_shipping_methods()
    return methods


@router.get("/estimate", response_model=list[ShippingEstimate])
async def estimate_shipping(
    zipcode: str = Query(..., description="배송지 우편번호"),
    order_amount: int = Query(..., ge=0, description="주문 금액"),
    db: AsyncSession = Depends(get_db),
):
    """배송비 및 예상 배송일 계산"""
    service = DeliveryService(db)
    estimates = await service.estimate_shipping(zipcode, order_amount)
    return estimates
