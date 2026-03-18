"""
배송 API 엔드포인트
"""
import uuid

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.events.publisher import (
    publish_delivery_created,
    publish_delivery_completed,
    publish_delivery_status_changed,
)
from src.models import get_db
from src.models.delivery import ShipmentStatus
from src.schemas.delivery import (
    ReturnRequest,
    ShipmentCreate,
    ShipmentResponse,
    TrackingEventResponse,
    TrackingResponse,
)
from src.services.delivery_service import DeliveryService

logger = structlog.get_logger()
router = APIRouter(prefix="/shipments", tags=["shipments"])


@router.post("", response_model=ShipmentResponse, status_code=status.HTTP_201_CREATED)
async def create_shipment(
    data: ShipmentCreate,
    db: AsyncSession = Depends(get_db),
):
    """배송건 생성"""
    service = DeliveryService(db)
    shipment = await service.create_shipment(data)

    await publish_delivery_created(
        shipment_id=shipment.id,
        order_id=shipment.order_id,
        carrier=shipment.carrier.value,
    )
    return shipment


@router.get("/{shipment_id}", response_model=ShipmentResponse)
async def get_shipment(
    shipment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """배송건 상세 조회"""
    service = DeliveryService(db)
    shipment = await service.get_shipment(shipment_id)
    if not shipment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="배송건을 찾을 수 없습니다",
        )
    return shipment


@router.get("/{shipment_id}/tracking", response_model=TrackingResponse)
async def get_tracking(
    shipment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """배송 추적 이벤트 조회"""
    service = DeliveryService(db)
    shipment = await service.get_shipment(shipment_id)
    if not shipment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="배송건을 찾을 수 없습니다",
        )

    events = await service.get_tracking_events(shipment_id)
    return TrackingResponse(
        shipment_id=shipment.id,
        shipment_number=shipment.shipment_number,
        status=shipment.status,
        carrier=shipment.carrier,
        tracking_number=shipment.tracking_number,
        events=[TrackingEventResponse.model_validate(e) for e in events],
    )


@router.get("/order/{order_id}", response_model=list[ShipmentResponse])
async def get_shipments_by_order(
    order_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """주문 ID로 배송건 조회"""
    service = DeliveryService(db)
    shipments = await service.get_shipment_by_order(order_id)
    return shipments


@router.post("/{shipment_id}/return", response_model=ShipmentResponse)
async def initiate_return(
    shipment_id: uuid.UUID,
    data: ReturnRequest,
    db: AsyncSession = Depends(get_db),
):
    """반품 접수"""
    service = DeliveryService(db)
    try:
        shipment = await service.initiate_return(shipment_id, data.reason)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    await publish_delivery_status_changed(
        shipment_id=shipment.id,
        order_id=shipment.order_id,
        status=ShipmentStatus.RETURNED.value,
        location="고객",
        description=f"반품 접수 - 사유: {data.reason}",
    )
    return shipment
