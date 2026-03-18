"""
재고 관리 비즈니스 로직
동시성 제어를 위해 SELECT FOR UPDATE 를 사용한다.
"""
import structlog
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.events.publisher import publish_event
from src.repositories.product_repository import ProductRepository

logger = structlog.get_logger()


class InventoryService:
    def __init__(self, db: AsyncSession):
        self.repo = ProductRepository(db)

    async def decrement_stock(self, sku_id: int, quantity: int) -> int:
        """
        재고 차감 (주문 확정 시 호출)
        동시성 제어: SELECT FOR UPDATE 로 행 잠금
        반환: 차감 후 재고 수량
        """
        if quantity <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="차감 수량은 1 이상이어야 합니다.",
            )

        sku = await self.repo.get_sku_for_update(sku_id)
        if not sku:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"SKU({sku_id})를 찾을 수 없습니다.",
            )

        if sku.stock_quantity < quantity:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"재고가 부족합니다. 현재 재고: {sku.stock_quantity}, 요청 수량: {quantity}",
            )

        sku.stock_quantity -= quantity
        await self.repo.db.flush()

        logger.info(
            "stock_decremented",
            sku_id=sku_id,
            quantity=quantity,
            remaining=sku.stock_quantity,
        )

        # 재고 변경 이벤트 발행
        await publish_event(
            "inventory.changed",
            {
                "sku_id": sku_id,
                "product_id": str(sku.product_id),
                "sku_code": sku.sku_code,
                "change": -quantity,
                "remaining": sku.stock_quantity,
            },
        )

        return sku.stock_quantity

    async def increment_stock(self, sku_id: int, quantity: int) -> int:
        """
        재고 복원 (주문 취소 시 호출)
        """
        if quantity <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="복원 수량은 1 이상이어야 합니다.",
            )

        sku = await self.repo.get_sku_for_update(sku_id)
        if not sku:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"SKU({sku_id})를 찾을 수 없습니다.",
            )

        sku.stock_quantity += quantity
        await self.repo.db.flush()

        logger.info(
            "stock_incremented",
            sku_id=sku_id,
            quantity=quantity,
            remaining=sku.stock_quantity,
        )

        await publish_event(
            "inventory.changed",
            {
                "sku_id": sku_id,
                "product_id": str(sku.product_id),
                "sku_code": sku.sku_code,
                "change": quantity,
                "remaining": sku.stock_quantity,
            },
        )

        return sku.stock_quantity
