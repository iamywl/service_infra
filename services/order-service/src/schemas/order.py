from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field, ConfigDict


# ── 장바구니 스키마 ──

class CartItemAdd(BaseModel):
    """장바구니에 상품 추가"""
    product_id: str
    sku_id: str
    quantity: int = Field(ge=1, le=99, default=1)


class CartItemUpdate(BaseModel):
    """장바구니 수량 변경"""
    quantity: int = Field(ge=1, le=99)


class CartItemResponse(BaseModel):
    """장바구니 아이템 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: str
    product_id: str
    sku_id: str
    quantity: int
    product_name: Optional[str] = None
    sku_option_name: Optional[str] = None
    unit_price: Optional[Decimal] = None
    subtotal: Optional[Decimal] = None
    added_at: Optional[datetime] = None


class CartResponse(BaseModel):
    """장바구니 전체 응답"""
    items: list[CartItemResponse] = []
    total_items: int = 0
    total_amount: Decimal = Decimal("0")


# ── 배송 정보 ──

class ShippingInfo(BaseModel):
    """배송 정보"""
    shipping_address_id: Optional[str] = None
    recipient_name: str = Field(max_length=100)
    recipient_phone: str = Field(max_length=20)
    shipping_zipcode: str = Field(max_length=10)
    shipping_address1: str = Field(max_length=500)
    shipping_address2: Optional[str] = Field(default=None, max_length=500)


# ── 주문 스키마 ──

class OrderCreate(BaseModel):
    """주문 생성 (장바구니 기반 체크아웃)"""
    shipping: ShippingInfo
    order_note: Optional[str] = None


class OrderItemResponse(BaseModel):
    """주문 상품 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: str
    sku_id: str
    product_name: str
    sku_option_name: Optional[str] = None
    unit_price: Decimal
    quantity: int
    subtotal: Decimal


class OrderStateHistoryResponse(BaseModel):
    """주문 상태 변경 이력 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    from_status: Optional[str] = None
    to_status: str
    reason: Optional[str] = None
    changed_by: Optional[str] = None
    changed_at: datetime


class OrderResponse(BaseModel):
    """주문 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: str
    order_number: str
    user_id: str
    status: str
    total_amount: Decimal
    shipping_fee: Decimal
    discount_amount: Decimal
    final_amount: Decimal
    recipient_name: str
    recipient_phone: str
    shipping_zipcode: str
    shipping_address1: str
    shipping_address2: Optional[str] = None
    order_note: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    paid_at: Optional[datetime] = None
    shipped_at: Optional[datetime] = None
    delivered_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    cancelled_at: Optional[datetime] = None


class OrderDetailResponse(OrderResponse):
    """주문 상세 응답 (아이템 + 상태 이력 포함)"""
    items: list[OrderItemResponse] = []
    state_history: list[OrderStateHistoryResponse] = []


class OrderListResponse(BaseModel):
    """주문 목록 응답 (페이지네이션)"""
    items: list[OrderResponse]
    total: int
    page: int
    size: int
    pages: int


class CancelRequest(BaseModel):
    """주문 취소 요청"""
    reason: Optional[str] = None
