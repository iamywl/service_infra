"""
Mock PG (Payment Gateway) 클라이언트

실제 PG사(토스페이먼츠, KG이니시스, NHN KCP) API를 모방한 Mock 구현.
테스트 및 개발 환경에서 사용하며, 설정 가능한 실패율을 지원.
"""

import hashlib
import hmac
import random
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

import structlog

from src.config import get_settings

logger = structlog.get_logger()
settings = get_settings()


@dataclass
class PGResponse:
    """PG 응답 공통 구조"""
    success: bool
    transaction_id: Optional[str] = None
    status: str = ""
    message: str = ""
    data: Optional[dict] = None


class MockTossClient:
    """
    토스페이먼츠 Mock 클라이언트
    - 결제 요청, 확인, 환불 시뮬레이션
    - 설정 가능한 실패율
    """

    def __init__(self, failure_rate: float = 0.0):
        self.failure_rate = failure_rate

    def _should_fail(self) -> bool:
        """설정된 실패율에 따라 실패 여부 결정"""
        return random.random() < self.failure_rate

    async def initiate_payment(
        self,
        order_id: str,
        amount: Decimal,
        method: str,
    ) -> PGResponse:
        """
        결제 요청 시작
        - 실제로는 PG사에 결제창 URL을 요청
        - Mock에서는 즉시 트랜잭션 ID 반환
        """
        if self._should_fail():
            logger.warning("mock_pg_initiate_failed", order_id=order_id)
            return PGResponse(
                success=False,
                status="FAILED",
                message="PG 결제 요청 실패 (Mock)",
            )

        transaction_id = f"toss_{uuid.uuid4().hex[:16]}"

        return PGResponse(
            success=True,
            transaction_id=transaction_id,
            status="READY",
            message="결제 준비 완료",
            data={
                "paymentKey": transaction_id,
                "orderId": order_id,
                "amount": str(amount),
                "method": method,
                "requestedAt": datetime.now(timezone.utc).isoformat(),
                # 실제로는 checkout_url 등이 포함됨
                "checkout_url": f"https://mock-pay.toss.im/checkout/{transaction_id}",
            },
        )

    async def confirm_payment(
        self,
        transaction_id: str,
        order_id: str,
        amount: Decimal,
    ) -> PGResponse:
        """
        결제 승인 확인
        - 사용자가 결제를 완료한 후 서버에서 최종 확인
        """
        if self._should_fail():
            logger.warning("mock_pg_confirm_failed", transaction_id=transaction_id)
            return PGResponse(
                success=False,
                transaction_id=transaction_id,
                status="FAILED",
                message="결제 승인 실패 (Mock): 카드사 거부",
                data={
                    "errorCode": "CARD_DECLINED",
                    "errorMessage": "카드사에서 거래를 거부했습니다.",
                },
            )

        return PGResponse(
            success=True,
            transaction_id=transaction_id,
            status="DONE",
            message="결제 승인 완료",
            data={
                "paymentKey": transaction_id,
                "orderId": order_id,
                "totalAmount": str(amount),
                "status": "DONE",
                "approvedAt": datetime.now(timezone.utc).isoformat(),
                "receipt": {
                    "url": f"https://mock-pay.toss.im/receipt/{transaction_id}",
                },
                "card": {
                    "issuerCode": "11",
                    "number": "4242-****-****-4242",
                    "installmentPlanMonths": 0,
                },
            },
        )

    async def refund(
        self,
        transaction_id: str,
        amount: Decimal,
        reason: str = "",
    ) -> PGResponse:
        """
        환불 처리
        - 전액 또는 부분 환불
        """
        if self._should_fail():
            logger.warning("mock_pg_refund_failed", transaction_id=transaction_id)
            return PGResponse(
                success=False,
                transaction_id=transaction_id,
                status="FAILED",
                message="환불 처리 실패 (Mock)",
            )

        return PGResponse(
            success=True,
            transaction_id=transaction_id,
            status="REFUNDED",
            message="환불 처리 완료",
            data={
                "paymentKey": transaction_id,
                "cancelAmount": str(amount),
                "cancelReason": reason,
                "cancelledAt": datetime.now(timezone.utc).isoformat(),
                "transactionKey": f"refund_{uuid.uuid4().hex[:12]}",
            },
        )

    @staticmethod
    def verify_webhook_signature(
        payload: bytes,
        signature: str,
        secret: str,
    ) -> bool:
        """
        웹훅 서명 검증
        - HMAC-SHA256으로 페이로드 무결성 확인
        """
        expected = hmac.new(
            secret.encode(), payload, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, signature)


def get_pg_client(provider: str = "TOSS") -> MockTossClient:
    """PG 클라이언트 팩토리 (현재는 모두 MockTossClient 사용)"""
    return MockTossClient(failure_rate=settings.PG_FAILURE_RATE)
