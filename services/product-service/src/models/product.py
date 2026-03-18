"""
Product 도메인 SQLAlchemy 모델
카테고리, 상품, SKU, 가격정책, 딜 관리
"""
import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.models import Base


# ──────────────────────────── Enums ────────────────────────────

class RuleType(str, enum.Enum):
    """가격 정책 유형"""
    DEAL = "DEAL"
    COUPON = "COUPON"
    MEMBERSHIP = "MEMBERSHIP"


class DiscountType(str, enum.Enum):
    """할인 방식"""
    PERCENTAGE = "PERCENTAGE"
    FIXED = "FIXED"


class DealType(str, enum.Enum):
    """딜 유형"""
    ROCKET_DEAL = "ROCKET_DEAL"
    TIME_DEAL = "TIME_DEAL"
    DAILY_DEAL = "DAILY_DEAL"


# ──────────────────────────── Models ────────────────────────────

class Category(Base):
    """상품 카테고리 (자기참조 트리 구조)"""
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), nullable=True
    )
    depth: Mapped[int] = mapped_column(Integer, default=0)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # 자기참조 관계
    parent: Mapped["Category | None"] = relationship(
        back_populates="children", remote_side=[id]
    )
    children: Mapped[list["Category"]] = relationship(
        back_populates="parent", lazy="selectin"
    )
    products: Mapped[list["Product"]] = relationship(back_populates="category")


class Product(Base):
    """상품 기본 정보"""
    __tablename__ = "products"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(280), unique=True, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), nullable=True
    )
    brand: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    base_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False
    )
    discount_price: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    main_image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # relationships
    category: Mapped["Category | None"] = relationship(back_populates="products")
    skus: Mapped[list["SKU"]] = relationship(
        back_populates="product", cascade="all, delete-orphan", lazy="selectin"
    )
    pricing_rules: Mapped[list["PricingRule"]] = relationship(
        back_populates="product", cascade="all, delete-orphan", lazy="selectin"
    )
    deals: Mapped[list["Deal"]] = relationship(
        back_populates="product", cascade="all, delete-orphan", lazy="selectin"
    )


class SKU(Base):
    """상품 옵션별 재고 단위 (Stock Keeping Unit)"""
    __tablename__ = "skus"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    sku_code: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False, index=True
    )
    option_name: Mapped[str] = mapped_column(
        String(200), nullable=False
    )  # 예: "색상: 블랙 / 사이즈: L"
    additional_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=Decimal("0")
    )
    stock_quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    product: Mapped["Product"] = relationship(back_populates="skus")


class PricingRule(Base):
    """동적 가격 정책 (할인, 쿠폰, 멤버십 가격 등)"""
    __tablename__ = "pricing_rules"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    rule_type: Mapped[RuleType] = mapped_column(Enum(RuleType), nullable=False)
    discount_type: Mapped[DiscountType] = mapped_column(Enum(DiscountType), nullable=False)
    discount_value: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    product: Mapped["Product"] = relationship(back_populates="pricing_rules")


class Deal(Base):
    """특가 딜 (로켓딜, 타임딜, 일일딜)"""
    __tablename__ = "deals"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    deal_type: Mapped[DealType] = mapped_column(Enum(DealType), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deal_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    max_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    sold_quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    product: Mapped["Product"] = relationship(back_populates="deals")
