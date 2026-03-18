"""
Delivery Pydantic 스키마
"""
import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from src.models.delivery import Carrier, ShipmentStatus


# ── Shipment ──────────────────────────────────────────
class ShipmentCreate(BaseModel):
    order_id: uuid.UUID
    user_id: uuid.UUID
    carrier: Carrier = Carrier.CJ
    recipient_name: str = Field(..., max_length=100)
    phone: str = Field(..., max_length=20)
    zipcode: str = Field(..., max_length=10)
    address1: str = Field(..., max_length=255)
    address2: str | None = Field(None, max_length=255)


class ShipmentResponse(BaseModel):
    id: uuid.UUID
    shipment_number: str
    order_id: uuid.UUID
    user_id: uuid.UUID
    carrier: Carrier
    tracking_number: str | None
    status: ShipmentStatus
    recipient_name: str
    phone: str
    zipcode: str
    address1: str
    address2: str | None
    created_at: datetime
    shipped_at: datetime | None
    delivered_at: datetime | None

    model_config = {"from_attributes": True}


# ── Tracking ──────────────────────────────────────────
class TrackingEventResponse(BaseModel):
    id: int
    status: ShipmentStatus
    location: str
    description: str
    event_at: datetime
    created_at: datetime

    model_config = {"from_attributes": True}


class TrackingResponse(BaseModel):
    shipment_id: uuid.UUID
    shipment_number: str
    status: ShipmentStatus
    carrier: Carrier
    tracking_number: str | None
    events: list[TrackingEventResponse]


# ── Shipping Method ───────────────────────────────────
class ShippingMethodResponse(BaseModel):
    id: int
    name: str
    carrier: Carrier
    base_fee: int
    free_threshold: int
    estimated_days: int
    is_active: bool

    model_config = {"from_attributes": True}


# ── Estimate ──────────────────────────────────────────
class ShippingEstimate(BaseModel):
    method_name: str
    carrier: Carrier
    fee: int
    estimated_delivery_date: str
    estimated_days: int


# ── Return ────────────────────────────────────────────
class ReturnRequest(BaseModel):
    reason: str = Field(..., min_length=5, max_length=500)
