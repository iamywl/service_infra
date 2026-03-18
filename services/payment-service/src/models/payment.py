import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Column,
    String,
    Integer,
    DateTime,
    Numeric,
    Text,
    ForeignKey,
    Index,
    JSON,
    Enum as SAEnum,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship, DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


# ── 결제 수단 ──
class PaymentMethod(str, enum.Enum):
    CARD = "CARD"                      # 카드 결제
    BANK_TRANSFER = "BANK_TRANSFER"    # 계좌이체
    VIRTUAL_ACCOUNT = "VIRTUAL_ACCOUNT"  # 가상계좌
    KAKAO_PAY = "KAKAO_PAY"            # 카카오페이
    TOSS_PAY = "TOSS_PAY"              # 토스페이


# ── 결제 상태 ──
class PaymentStatus(str, enum.Enum):
    PENDING = "PENDING"                        # 결제 대기
    PROCESSING = "PROCESSING"                  # 처리 중
    COMPLETED = "COMPLETED"                    # 결제 완료
    FAILED = "FAILED"                          # 결제 실패
    CANCELLED = "CANCELLED"                    # 결제 취소
    REFUNDED = "REFUNDED"                      # 전액 환불
    PARTIALLY_REFUNDED = "PARTIALLY_REFUNDED"  # 부분 환불


# ── PG사 ──
class PGProvider(str, enum.Enum):
    TOSS = "TOSS"        # 토스페이먼츠
    INICIS = "INICIS"    # KG이니시스
    KCP = "KCP"          # NHN KCP


# ── 거래 유형 (복식부기 패턴) ──
class TransactionType(str, enum.Enum):
    CHARGE = "CHARGE"            # 충전 (결제)
    REFUND = "REFUND"            # 전액 환불
    PARTIAL_REFUND = "PARTIAL_REFUND"  # 부분 환불
    CANCEL = "CANCEL"            # 취소


# ── 환불 상태 ──
class RefundStatus(str, enum.Enum):
    REQUESTED = "REQUESTED"      # 환불 요청
    PROCESSING = "PROCESSING"    # 처리 중
    COMPLETED = "COMPLETED"      # 환불 완료
    REJECTED = "REJECTED"        # 환불 거부


class Payment(Base):
    """결제 정보"""
    __tablename__ = "payments"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    payment_number: Mapped[str] = mapped_column(
        String(30), unique=True, nullable=False, index=True
    )
    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)

    # 금액
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    # 결제 수단 및 상태
    method: Mapped[PaymentMethod] = mapped_column(
        SAEnum(PaymentMethod, name="payment_method", create_constraint=True),
        nullable=False,
        default=PaymentMethod.CARD,
    )
    status: Mapped[PaymentStatus] = mapped_column(
        SAEnum(PaymentStatus, name="payment_status", create_constraint=True),
        nullable=False,
        default=PaymentStatus.PENDING,
        index=True,
    )

    # PG 정보
    pg_provider: Mapped[PGProvider] = mapped_column(
        SAEnum(PGProvider, name="pg_provider", create_constraint=True),
        nullable=False,
        default=PGProvider.TOSS,
    )
    pg_transaction_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True, unique=True
    )
    pg_response: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # 타임스탬프
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    transactions: Mapped[list["Transaction"]] = relationship(
        "Transaction", back_populates="payment", cascade="all, delete-orphan",
        lazy="selectin", order_by="Transaction.created_at"
    )
    refunds: Mapped[list["Refund"]] = relationship(
        "Refund", back_populates="payment", cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_payments_order_user", "order_id", "user_id"),
    )


class Transaction(Base):
    """
    거래 내역 (Append-only, 복식부기 패턴)
    - 모든 금액 변동을 기록하여 감사 추적 가능
    - balance_after로 현재 잔액 추적
    """
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    payment_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("payments.id", ondelete="CASCADE"),
        nullable=False,
    )

    type: Mapped[TransactionType] = mapped_column(
        SAEnum(TransactionType, name="transaction_type", create_constraint=True),
        nullable=False,
    )
    # 양수: 충전, 음수: 환불/취소
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    # 해당 거래 후 잔액 (결제 금액 - 누적 환불 금액)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    payment: Mapped["Payment"] = relationship("Payment", back_populates="transactions")

    __table_args__ = (
        Index("ix_transactions_payment", "payment_id", "created_at"),
    )


class Refund(Base):
    """환불 정보"""
    __tablename__ = "refunds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    payment_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("payments.id", ondelete="CASCADE"),
        nullable=False,
    )
    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)

    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[RefundStatus] = mapped_column(
        SAEnum(RefundStatus, name="refund_status", create_constraint=True),
        nullable=False,
        default=RefundStatus.REQUESTED,
    )

    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    processed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)

    # Relationships
    payment: Mapped["Payment"] = relationship("Payment", back_populates="refunds")
