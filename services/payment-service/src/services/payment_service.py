"""
결제 핵심 비즈니스 로직
- 멱등성 처리 (Redis 기반)
- 복식부기 패턴 (Transaction append-only)
- Mock PG 연동
"""

import hashlib
import json
import uuid
from datetime import datetime, date, timezone
from decimal import Decimal
from typing import Optional

import structlog
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import get_settings
from src.models.payment import (
    Payment,
    Transaction,
    Refund,
    PaymentMethod,
    PaymentStatus,
    PGProvider,
    TransactionType,
    RefundStatus,
)
from src.repositories.payment_repository import PaymentRepository
from src.schemas.payment import PaymentCreate, PaymentResponse, RefundResponse, TransactionResponse
from src.services.pg_client import get_pg_client

logger = structlog.get_logger()
settings = get_settings()


def _generate_payment_number() -> str:
    """결제번호 생성: PAY-YYYYMMDD-XXXXX"""
    today = date.today().strftime("%Y%m%d")
    suffix = uuid.uuid4().hex[:5].upper()
    return f"PAY-{today}-{suffix}"


class PaymentService:
    def __init__(
        self,
        session: AsyncSession,
        redis: Redis,
        publisher=None,
    ):
        self.session = session
        self.repo = PaymentRepository(session)
        self.redis = redis
        self.publisher = publisher

    async def create_payment(
        self,
        user_id: str,
        data: PaymentCreate,
        idempotency_key: Optional[str] = None,
    ) -> PaymentResponse:
        """
        결제 생성 (멱등성 보장)
        1. 멱등성 키 확인 -> 동일 요청이면 기존 결과 반환
        2. 결제 레코드 생성
        3. Mock PG에 결제 요청
        4. 초기 Transaction 기록 (복식부기 차변)
        """
        # ── 멱등성 확인 ──
        if idempotency_key:
            cached = await self._check_idempotency(idempotency_key)
            if cached:
                logger.info("idempotent_request_hit", key=idempotency_key)
                return PaymentResponse(**cached)

        # ── 결제 레코드 생성 ──
        payment_id = str(uuid.uuid4())
        payment_number = _generate_payment_number()

        payment = Payment(
            id=payment_id,
            payment_number=payment_number,
            order_id=data.order_id,
            user_id=user_id,
            amount=data.amount,
            method=PaymentMethod(data.method),
            status=PaymentStatus.PENDING,
            pg_provider=PGProvider(data.pg_provider),
        )

        await self.repo.create_payment(payment)

        # ── Mock PG 결제 요청 ──
        pg_client = get_pg_client(data.pg_provider)
        pg_response = await pg_client.initiate_payment(
            order_id=data.order_id,
            amount=data.amount,
            method=data.method,
        )

        if pg_response.success:
            payment.pg_transaction_id = pg_response.transaction_id
            payment.pg_response = pg_response.data
            payment.status = PaymentStatus.PROCESSING
        else:
            payment.status = PaymentStatus.FAILED
            payment.failed_at = datetime.now(timezone.utc)
            payment.failed_reason = pg_response.message

        await self.repo.update(payment)

        # ── 결과 응답 생성 ──
        # 결제 레코드 다시 조회 (relationships 포함)
        payment = await self.repo.get_by_id(payment_id)
        response = self._to_response(payment)

        # ── 멱등성 캐시 저장 ──
        if idempotency_key:
            await self._store_idempotency(idempotency_key, response)

        # ── 결제 실패 시 이벤트 발행 ──
        if payment.status == PaymentStatus.FAILED and self.publisher:
            await self.publisher.publish(
                "payment.failed",
                {
                    "payment_id": payment_id,
                    "order_id": data.order_id,
                    "user_id": user_id,
                    "reason": pg_response.message,
                },
            )

        logger.info(
            "payment_created",
            payment_id=payment_id,
            payment_number=payment_number,
            status=payment.status.value,
        )

        return response

    async def confirm_payment(
        self, payment_id: str, pg_transaction_id: str, pg_response: Optional[dict] = None
    ) -> PaymentResponse:
        """
        결제 확인 (PG 승인 후)
        1. PG 최종 승인 확인
        2. 결제 상태 COMPLETED로 변경
        3. Transaction 기록 (복식부기: CHARGE)
        4. payment.completed 이벤트 발행
        """
        payment = await self.repo.get_by_id(payment_id)
        if not payment:
            raise ValueError("결제 정보를 찾을 수 없습니다")

        if payment.status != PaymentStatus.PROCESSING:
            raise ValueError(f"결제 확인 불가 상태: {payment.status.value}")

        # ── Mock PG 승인 확인 ──
        pg_client = get_pg_client(payment.pg_provider.value)
        confirm_result = await pg_client.confirm_payment(
            transaction_id=pg_transaction_id,
            order_id=payment.order_id,
            amount=payment.amount,
        )

        if not confirm_result.success:
            payment.status = PaymentStatus.FAILED
            payment.failed_at = datetime.now(timezone.utc)
            payment.failed_reason = confirm_result.message
            payment.pg_response = confirm_result.data
            await self.repo.update(payment)

            if self.publisher:
                await self.publisher.publish(
                    "payment.failed",
                    {
                        "payment_id": payment_id,
                        "order_id": payment.order_id,
                        "user_id": payment.user_id,
                        "reason": confirm_result.message,
                    },
                )

            raise ValueError(f"PG 결제 승인 실패: {confirm_result.message}")

        # ── 결제 완료 처리 ──
        now = datetime.now(timezone.utc)
        payment.status = PaymentStatus.COMPLETED
        payment.paid_at = now
        payment.pg_response = confirm_result.data
        await self.repo.update(payment)

        # ── 복식부기: CHARGE 거래 기록 ──
        # 차변(Debit): 결제 금액 수입
        charge_tx = Transaction(
            payment_id=payment_id,
            type=TransactionType.CHARGE,
            amount=payment.amount,                    # 양수: 충전
            balance_after=payment.amount,              # 최초 잔액 = 결제 금액
            description=f"결제 완료 - {payment.payment_number}",
        )
        await self.repo.add_transaction(charge_tx)

        # ── 이벤트 발행 ──
        if self.publisher:
            await self.publisher.publish(
                "payment.completed",
                {
                    "payment_id": payment_id,
                    "order_id": payment.order_id,
                    "user_id": payment.user_id,
                    "amount": str(payment.amount),
                    "payment_number": payment.payment_number,
                    "pg_transaction_id": pg_transaction_id,
                },
            )

        logger.info(
            "payment_confirmed",
            payment_id=payment_id,
            payment_number=payment.payment_number,
            amount=str(payment.amount),
        )

        payment = await self.repo.get_by_id(payment_id)
        return self._to_response(payment)

    async def get_payment(self, payment_id: str) -> Optional[PaymentResponse]:
        """결제 조회"""
        payment = await self.repo.get_by_id(payment_id)
        if not payment:
            return None
        return self._to_response(payment)

    async def get_payment_by_order(self, order_id: str) -> Optional[PaymentResponse]:
        """주문 ID로 결제 조회"""
        payment = await self.repo.get_by_order_id(order_id)
        if not payment:
            return None
        return self._to_response(payment)

    async def process_refund(
        self,
        payment_id: str,
        amount: Optional[Decimal] = None,
        reason: Optional[str] = None,
        requested_by: Optional[str] = None,
    ) -> RefundResponse:
        """
        환불 처리 (전액 또는 부분)
        1. 환불 가능 여부 검증 (결제 완료 상태, 잔액 확인)
        2. PG 환불 요청
        3. Refund 레코드 생성
        4. Transaction 기록 (복식부기: 대변 REFUND/PARTIAL_REFUND)
        5. 결제 상태 업데이트
        6. payment.refunded 이벤트 발행
        """
        payment = await self.repo.get_by_id(payment_id)
        if not payment:
            raise ValueError("결제 정보를 찾을 수 없습니다")

        # 환불 가능 상태 확인
        refundable_statuses = (
            PaymentStatus.COMPLETED,
            PaymentStatus.PARTIALLY_REFUNDED,
        )
        if payment.status not in refundable_statuses:
            raise ValueError(
                f"현재 상태({payment.status.value})에서는 환불할 수 없습니다"
            )

        # 환불 금액 결정
        refund_amount = amount or payment.amount
        total_refunded = await self.repo.get_total_refunded(payment_id)
        remaining = payment.amount - Decimal(str(total_refunded))

        if refund_amount > remaining:
            raise ValueError(
                f"환불 가능 금액 초과 (요청: {refund_amount}, 잔여: {remaining})"
            )

        is_full_refund = refund_amount == remaining

        # ── PG 환불 요청 ──
        pg_client = get_pg_client(payment.pg_provider.value)
        pg_result = await pg_client.refund(
            transaction_id=payment.pg_transaction_id,
            amount=refund_amount,
            reason=reason or "고객 환불 요청",
        )

        if not pg_result.success:
            raise ValueError(f"PG 환불 실패: {pg_result.message}")

        now = datetime.now(timezone.utc)

        # ── Refund 레코드 생성 ──
        refund = Refund(
            payment_id=payment_id,
            order_id=payment.order_id,
            amount=refund_amount,
            reason=reason,
            status=RefundStatus.COMPLETED,
            processed_at=now,
            processed_by=requested_by,
        )
        await self.repo.create_refund(refund)

        # ── 복식부기: REFUND 거래 기록 ──
        # 대변(Credit): 환불 금액 차감
        new_balance = remaining - refund_amount
        tx_type = TransactionType.REFUND if is_full_refund else TransactionType.PARTIAL_REFUND

        refund_tx = Transaction(
            payment_id=payment_id,
            type=tx_type,
            amount=-refund_amount,              # 음수: 환불
            balance_after=new_balance,           # 환불 후 잔액
            description=f"환불 - {reason or '고객 요청'} ({refund_amount}원)",
        )
        await self.repo.add_transaction(refund_tx)

        # ── 결제 상태 업데이트 ──
        if is_full_refund:
            payment.status = PaymentStatus.REFUNDED
        else:
            payment.status = PaymentStatus.PARTIALLY_REFUNDED
        await self.repo.update(payment)

        # ── 이벤트 발행 ──
        if self.publisher:
            await self.publisher.publish(
                "payment.refunded",
                {
                    "payment_id": payment_id,
                    "order_id": payment.order_id,
                    "user_id": payment.user_id,
                    "refund_amount": str(refund_amount),
                    "is_full_refund": is_full_refund,
                    "reason": reason,
                },
            )

        logger.info(
            "refund_processed",
            payment_id=payment_id,
            refund_amount=str(refund_amount),
            is_full_refund=is_full_refund,
        )

        return RefundResponse.model_validate(refund)

    async def cancel_payment(self, payment_id: str, reason: str = "주문 취소") -> None:
        """
        결제 취소 (PENDING/PROCESSING 상태에서만)
        - order.cancelled 이벤트 수신 시 호출
        """
        payment = await self.repo.get_by_id(payment_id)
        if not payment:
            return

        if payment.status in (PaymentStatus.PENDING, PaymentStatus.PROCESSING):
            payment.status = PaymentStatus.CANCELLED
            payment.failed_reason = reason
            await self.repo.update(payment)

            # 취소 Transaction 기록
            cancel_tx = Transaction(
                payment_id=payment_id,
                type=TransactionType.CANCEL,
                amount=Decimal("0"),
                balance_after=Decimal("0"),
                description=f"결제 취소 - {reason}",
            )
            await self.repo.add_transaction(cancel_tx)

            logger.info("payment_cancelled", payment_id=payment_id, reason=reason)

        elif payment.status == PaymentStatus.COMPLETED:
            # 이미 완료된 결제는 환불 처리
            await self.process_refund(
                payment_id=payment_id,
                reason=reason,
                requested_by="system",
            )

    # ── 멱등성 관리 ──

    async def _check_idempotency(self, key: str) -> Optional[dict]:
        """멱등성 키로 캐시된 응답 조회"""
        cache_key = f"idempotency:{key}"
        cached = await self.redis.get(cache_key)
        if cached:
            return json.loads(cached)
        return None

    async def _store_idempotency(self, key: str, response: PaymentResponse) -> None:
        """멱등성 키로 응답 캐시"""
        cache_key = f"idempotency:{key}"
        response_data = response.model_dump(mode="json")
        await self.redis.setex(
            cache_key,
            settings.IDEMPOTENCY_TTL_SECONDS,
            json.dumps(response_data, default=str),
        )

    def _to_response(self, payment: Payment) -> PaymentResponse:
        return PaymentResponse(
            id=payment.id,
            payment_number=payment.payment_number,
            order_id=payment.order_id,
            user_id=payment.user_id,
            amount=payment.amount,
            method=payment.method.value,
            status=payment.status.value,
            pg_provider=payment.pg_provider.value,
            pg_transaction_id=payment.pg_transaction_id,
            paid_at=payment.paid_at,
            failed_at=payment.failed_at,
            failed_reason=payment.failed_reason,
            created_at=payment.created_at,
            updated_at=payment.updated_at,
            transactions=[
                TransactionResponse.model_validate(tx) for tx in payment.transactions
            ],
        )
