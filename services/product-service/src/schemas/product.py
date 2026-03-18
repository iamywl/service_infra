"""
Product 도메인 Pydantic v2 스키마
"""
import uuid
from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from src.models.product import DealType, DiscountType, RuleType


# ──────────────────────────── Category ────────────────────────────

class CategoryBase(BaseModel):
    name: str = Field(..., max_length=100)
    slug: str = Field(..., max_length=120)
    parent_id: int | None = None
    sort_order: int = 0


class CategoryCreate(CategoryBase):
    pass


class CategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    parent_id: int | None
    depth: int
    sort_order: int
    is_active: bool
    children: list["CategoryResponse"] = []


# ──────────────────────────── SKU ────────────────────────────

class SKUCreate(BaseModel):
    sku_code: str = Field(..., max_length=50)
    option_name: str = Field(..., max_length=200)  # 예: "색상: 블랙 / 사이즈: L"
    additional_price: Decimal = Decimal("0")
    stock_quantity: int = 0


class SKUResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku_code: str
    option_name: str
    additional_price: Decimal
    stock_quantity: int
    is_active: bool


# ──────────────────────────── PricingRule ────────────────────────────

class PricingRuleCreate(BaseModel):
    rule_type: RuleType
    discount_type: DiscountType
    discount_value: Decimal
    start_at: datetime | None = None
    end_at: datetime | None = None


class PricingRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    rule_type: RuleType
    discount_type: DiscountType
    discount_value: Decimal
    start_at: datetime | None
    end_at: datetime | None
    is_active: bool


# ──────────────────────────── Deal ────────────────────────────

class DealCreate(BaseModel):
    deal_type: DealType
    start_at: datetime
    end_at: datetime
    deal_price: Decimal
    max_quantity: int


class DealResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: uuid.UUID
    deal_type: DealType
    start_at: datetime
    end_at: datetime
    deal_price: Decimal
    max_quantity: int
    sold_quantity: int


# ──────────────────────────── Product ────────────────────────────

class ProductCreate(BaseModel):
    name: str = Field(..., max_length=255)
    slug: str = Field(..., max_length=280)
    description: str | None = None
    category_id: int | None = None
    brand: str | None = Field(None, max_length=100)
    base_price: Decimal
    discount_price: Decimal | None = None
    main_image_url: str | None = None
    skus: list[SKUCreate] = []
    pricing_rules: list[PricingRuleCreate] = []


class ProductUpdate(BaseModel):
    name: str | None = Field(None, max_length=255)
    slug: str | None = Field(None, max_length=280)
    description: str | None = None
    category_id: int | None = None
    brand: str | None = None
    base_price: Decimal | None = None
    discount_price: Decimal | None = None
    main_image_url: str | None = None


class ProductResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    description: str | None
    category_id: int | None
    brand: str | None
    base_price: Decimal
    discount_price: Decimal | None
    main_image_url: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    skus: list[SKUResponse] = []
    pricing_rules: list[PricingRuleResponse] = []
    deals: list[DealResponse] = []


class ProductListItem(BaseModel):
    """목록용 간소화 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    brand: str | None
    base_price: Decimal
    discount_price: Decimal | None
    main_image_url: str | None
    is_active: bool
    created_at: datetime


class ProductListResponse(BaseModel):
    """페이지네이션 포함 목록 응답"""
    items: list[ProductListItem]
    total: int
    page: int
    page_size: int
    total_pages: int


# ──────────────────────────── Search Params ────────────────────────────

class SortField(str, Enum):
    CREATED_AT = "created_at"
    PRICE = "base_price"
    NAME = "name"


class SortOrder(str, Enum):
    ASC = "asc"
    DESC = "desc"


class ProductSearchParams(BaseModel):
    """상품 검색/필터링 파라미터"""
    keyword: str | None = None
    category_id: int | None = None
    brand: str | None = None
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    sort_by: SortField = SortField.CREATED_AT
    sort_order: SortOrder = SortOrder.DESC
    page: int = Field(1, ge=1)
    page_size: int = Field(20, ge=1, le=100)
