from datetime import datetime
from decimal import Decimal
from typing import Optional, Any

from pydantic import BaseModel, Field, ConfigDict


# ── 결제 스키마 ──

class PaymentCreate(BaseModel):
    """결제 생성 요청"""
    order_id: str
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: str = Field(default="CARD")  # CARD, BANK_TRANSFER, VIRTUAL_ACCOUNT, KAKAO_PAY, TOSS_PAY
    pg_provider: str = Field(default="TOSS")  # TOSS, INICIS, KCP


class PaymentConfirm(BaseModel):
    """결제 확인 (PG 콜백 후)"""
    pg_transaction_id: str
    pg_response: Optional[dict] = None


class TransactionResponse(BaseModel):
    """거래 내역 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: str
    amount: Decimal
    balance_after: Decimal
    description: Optional[str] = None
    created_at: datetime


class PaymentResponse(BaseModel):
    """결제 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: str
    payment_number: str
    order_id: str
    user_id: str
    amount: Decimal
    method: str
    status: str
    pg_provider: str
    pg_transaction_id: Optional[str] = None
    paid_at: Optional[datetime] = None
    failed_at: Optional[datetime] = None
    failed_reason: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    transactions: list[TransactionResponse] = []


# ── 환불 스키마 ──

class RefundRequest(BaseModel):
    """환불 요청"""
    reason: Optional[str] = None


class PartialRefundRequest(BaseModel):
    """부분 환불 요청"""
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    reason: Optional[str] = None


class RefundResponse(BaseModel):
    """환불 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    payment_id: str
    order_id: str
    amount: Decimal
    reason: Optional[str] = None
    status: str
    requested_at: datetime
    processed_at: Optional[datetime] = None
    processed_by: Optional[str] = None


# ── Webhook 스키마 ──

class WebhookPayload(BaseModel):
    """PG 웹훅 페이로드"""
    event_type: str  # e.g., "payment.confirmed", "payment.failed"
    transaction_id: str
    order_id: Optional[str] = None
    amount: Optional[Decimal] = None
    status: str
    data: Optional[dict] = None
    timestamp: Optional[str] = None
