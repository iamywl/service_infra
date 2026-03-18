"""
결제 데이터 접근 레이어
- 모든 쓰기 작업은 트랜잭션 내에서 수행
- Transaction 테이블은 append-only (수정/삭제 불가)
"""

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.models.payment import Payment, Transaction, Refund


class PaymentRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_payment(self, payment: Payment) -> Payment:
        """결제 레코드 생성"""
        self.session.add(payment)
        await self.session.flush()
        return payment

    async def get_by_id(self, payment_id: str) -> Optional[Payment]:
        """결제 ID로 조회 (거래내역, 환불 포함)"""
        result = await self.session.execute(
            select(Payment)
            .options(
                selectinload(Payment.transactions),
                selectinload(Payment.refunds),
            )
            .where(Payment.id == payment_id)
        )
        return result.scalar_one_or_none()

    async def get_by_order_id(self, order_id: str) -> Optional[Payment]:
        """주문 ID로 결제 조회"""
        result = await self.session.execute(
            select(Payment)
            .options(
                selectinload(Payment.transactions),
                selectinload(Payment.refunds),
            )
            .where(Payment.order_id == order_id)
        )
        return result.scalar_one_or_none()

    async def get_by_payment_number(self, payment_number: str) -> Optional[Payment]:
        """결제번호로 조회"""
        result = await self.session.execute(
            select(Payment)
            .options(
                selectinload(Payment.transactions),
                selectinload(Payment.refunds),
            )
            .where(Payment.payment_number == payment_number)
        )
        return result.scalar_one_or_none()

    async def get_by_pg_transaction_id(self, pg_transaction_id: str) -> Optional[Payment]:
        """PG 거래 ID로 조회"""
        result = await self.session.execute(
            select(Payment).where(Payment.pg_transaction_id == pg_transaction_id)
        )
        return result.scalar_one_or_none()

    async def update(self, payment: Payment) -> Payment:
        """결제 업데이트"""
        await self.session.flush()
        return payment

    async def add_transaction(self, transaction: Transaction) -> Transaction:
        """
        거래 내역 추가 (append-only)
        복식부기: 모든 금액 변동을 기록
        """
        self.session.add(transaction)
        await self.session.flush()
        return transaction

    async def create_refund(self, refund: Refund) -> Refund:
        """환불 레코드 생성"""
        self.session.add(refund)
        await self.session.flush()
        return refund

    async def get_refund_by_id(self, refund_id: int) -> Optional[Refund]:
        """환불 ID로 조회"""
        result = await self.session.execute(
            select(Refund).where(Refund.id == refund_id)
        )
        return result.scalar_one_or_none()

    async def update_refund(self, refund: Refund) -> Refund:
        """환불 업데이트"""
        await self.session.flush()
        return refund

    async def get_total_refunded(self, payment_id: str) -> float:
        """특정 결제의 총 환불 금액 (완료된 것만)"""
        from sqlalchemy import func
        from src.models.payment import RefundStatus

        result = await self.session.execute(
            select(func.coalesce(func.sum(Refund.amount), 0)).where(
                Refund.payment_id == payment_id,
                Refund.status == RefundStatus.COMPLETED,
            )
        )
        return result.scalar_one()
