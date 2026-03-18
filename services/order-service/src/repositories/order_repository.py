import math
from typing import Optional

from sqlalchemy import select, func, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.models.order import Order, OrderItem, OrderStateHistory, OrderStatus


class OrderRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_order(self, order: Order) -> Order:
        """주문 생성"""
        self.session.add(order)
        await self.session.flush()
        return order

    async def get_by_id(self, order_id: str) -> Optional[Order]:
        """주문 ID로 조회 (아이템, 상태이력 포함)"""
        result = await self.session.execute(
            select(Order)
            .options(
                selectinload(Order.items),
                selectinload(Order.state_history),
            )
            .where(Order.id == order_id)
        )
        return result.scalar_one_or_none()

    async def get_by_order_number(self, order_number: str) -> Optional[Order]:
        """주문번호로 조회"""
        result = await self.session.execute(
            select(Order)
            .options(
                selectinload(Order.items),
                selectinload(Order.state_history),
            )
            .where(Order.order_number == order_number)
        )
        return result.scalar_one_or_none()

    async def list_by_user(
        self,
        user_id: str,
        status: Optional[OrderStatus] = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[Order], int]:
        """사용자의 주문 목록 조회 (페이지네이션)"""
        conditions = [Order.user_id == user_id]
        if status:
            conditions.append(Order.status == status)

        # 전체 건수 조회
        count_query = select(func.count(Order.id)).where(and_(*conditions))
        total_result = await self.session.execute(count_query)
        total = total_result.scalar_one()

        # 페이지 데이터 조회
        query = (
            select(Order)
            .where(and_(*conditions))
            .order_by(Order.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        result = await self.session.execute(query)
        orders = list(result.scalars().all())

        return orders, total

    async def update(self, order: Order) -> Order:
        """주문 업데이트"""
        await self.session.flush()
        return order

    async def add_state_history(self, history: OrderStateHistory) -> OrderStateHistory:
        """상태 변경 이력 추가"""
        self.session.add(history)
        await self.session.flush()
        return history

    async def get_state_history(self, order_id: str) -> list[OrderStateHistory]:
        """주문 상태 변경 이력 조회"""
        result = await self.session.execute(
            select(OrderStateHistory)
            .where(OrderStateHistory.order_id == order_id)
            .order_by(OrderStateHistory.changed_at.asc())
        )
        return list(result.scalars().all())

    async def get_delivered_orders_for_auto_complete(
        self, before_datetime
    ) -> list[Order]:
        """자동 구매확정 대상 주문 조회: 배송완료 후 N일 경과"""
        result = await self.session.execute(
            select(Order).where(
                and_(
                    Order.status == OrderStatus.DELIVERED,
                    Order.delivered_at <= before_datetime,
                )
            )
        )
        return list(result.scalars().all())
