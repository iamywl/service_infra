"""
배송 비즈니스 로직
"""
import uuid
from datetime import datetime, timedelta, timezone

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.delivery import (
    Carrier,
    Shipment,
    ShipmentStatus,
    ShippingMethod,
    TrackingEvent,
)
from src.schemas.delivery import ShipmentCreate, ShippingEstimate
from src.services.carrier_client import CarrierClient

logger = structlog.get_logger()
KST = timezone(timedelta(hours=9))


class DeliveryService:
    """배송 서비스"""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.carrier_client = CarrierClient()

    @staticmethod
    def _generate_shipment_number() -> str:
        """배송번호 생성: SHP-YYYYMMDD-XXXXX"""
        now = datetime.now(KST)
        seq = uuid.uuid4().hex[:5].upper()
        return f"SHP-{now.strftime('%Y%m%d')}-{seq}"

    async def create_shipment(self, data: ShipmentCreate) -> Shipment:
        """배송건 생성"""
        tracking_number = self.carrier_client.generate_tracking_number(data.carrier)
        shipment = Shipment(
            shipment_number=self._generate_shipment_number(),
            order_id=data.order_id,
            user_id=data.user_id,
            carrier=data.carrier,
            tracking_number=tracking_number,
            status=ShipmentStatus.PREPARING,
            recipient_name=data.recipient_name,
            phone=data.phone,
            zipcode=data.zipcode,
            address1=data.address1,
            address2=data.address2,
        )
        self.db.add(shipment)
        await self.db.flush()

        # 초기 추적 이벤트 생성
        initial_event = TrackingEvent(
            shipment_id=shipment.id,
            status=ShipmentStatus.PREPARING,
            location="물류센터",
            description="상품 출고 준비 중입니다",
            event_at=datetime.now(KST),
        )
        self.db.add(initial_event)
        await self.db.flush()
        await self.db.refresh(shipment)

        logger.info(
            "shipment_created",
            shipment_id=str(shipment.id),
            order_id=str(data.order_id),
            carrier=data.carrier.value,
        )
        return shipment

    async def get_shipment(self, shipment_id: uuid.UUID) -> Shipment | None:
        """배송건 상세 조회"""
        result = await self.db.execute(
            select(Shipment).where(Shipment.id == shipment_id)
        )
        return result.scalar_one_or_none()

    async def get_shipment_by_order(self, order_id: uuid.UUID) -> list[Shipment]:
        """주문 ID로 배송건 조회"""
        result = await self.db.execute(
            select(Shipment)
            .where(Shipment.order_id == order_id)
            .order_by(Shipment.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_tracking_events(self, shipment_id: uuid.UUID) -> list[TrackingEvent]:
        """배송 추적 이벤트 조회"""
        result = await self.db.execute(
            select(TrackingEvent)
            .where(TrackingEvent.shipment_id == shipment_id)
            .order_by(TrackingEvent.event_at.desc())
        )
        return list(result.scalars().all())

    async def update_tracking(
        self,
        shipment_id: uuid.UUID,
        status: ShipmentStatus,
        location: str,
        description: str,
    ) -> TrackingEvent:
        """배송 추적 상태 업데이트"""
        shipment = await self.get_shipment(shipment_id)
        if not shipment:
            raise ValueError(f"Shipment {shipment_id} not found")

        now = datetime.now(KST)

        # 상태 업데이트
        shipment.status = status
        if status == ShipmentStatus.PICKED_UP and not shipment.shipped_at:
            shipment.shipped_at = now
        elif status == ShipmentStatus.DELIVERED:
            shipment.delivered_at = now

        event = TrackingEvent(
            shipment_id=shipment_id,
            status=status,
            location=location,
            description=description,
            event_at=now,
        )
        self.db.add(event)
        await self.db.flush()

        logger.info(
            "tracking_updated",
            shipment_id=str(shipment_id),
            status=status.value,
            location=location,
        )
        return event

    async def initiate_return(
        self, shipment_id: uuid.UUID, reason: str
    ) -> Shipment:
        """반품 접수"""
        shipment = await self.get_shipment(shipment_id)
        if not shipment:
            raise ValueError(f"Shipment {shipment_id} not found")

        if shipment.status != ShipmentStatus.DELIVERED:
            raise ValueError("배송 완료 상태에서만 반품이 가능합니다")

        shipment.status = ShipmentStatus.RETURNED

        event = TrackingEvent(
            shipment_id=shipment_id,
            status=ShipmentStatus.RETURNED,
            location="고객",
            description=f"반품 접수 - 사유: {reason}",
            event_at=datetime.now(KST),
        )
        self.db.add(event)
        await self.db.flush()
        await self.db.refresh(shipment)

        logger.info(
            "return_initiated",
            shipment_id=str(shipment_id),
            reason=reason,
        )
        return shipment

    async def get_shipping_methods(self, active_only: bool = True) -> list[ShippingMethod]:
        """배송 방법 목록 조회"""
        stmt = select(ShippingMethod)
        if active_only:
            stmt = stmt.where(ShippingMethod.is_active.is_(True))
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def estimate_shipping(
        self, zipcode: str, order_amount: int
    ) -> list[ShippingEstimate]:
        """배송비 및 예상 배송일 계산"""
        methods = await self.get_shipping_methods()
        estimates = []

        for method in methods:
            days = self.carrier_client.estimate_delivery_days(method.carrier, zipcode)
            fee = 0 if order_amount >= method.free_threshold else method.base_fee
            delivery_date = datetime.now(KST) + timedelta(days=days)

            estimates.append(
                ShippingEstimate(
                    method_name=method.name,
                    carrier=method.carrier,
                    fee=fee,
                    estimated_delivery_date=delivery_date.strftime("%Y-%m-%d"),
                    estimated_days=days,
                )
            )

        return estimates
