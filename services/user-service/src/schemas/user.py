"""
User 도메인 Pydantic v2 스키마
"""
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from src.models.user import MembershipTier


# ──────────────────────────── Auth 관련 ────────────────────────────

class UserCreate(BaseModel):
    """회원가입 요청"""
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=100)
    name: str = Field(..., min_length=1, max_length=100)
    phone: str | None = Field(None, max_length=20)


class UserLogin(BaseModel):
    """로그인 요청"""
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    """토큰 응답"""
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class TokenPayload(BaseModel):
    """JWT 페이로드"""
    sub: str  # user_id
    exp: int
    iat: int
    type: str  # "access" | "refresh"


class RefreshRequest(BaseModel):
    """토큰 갱신 요청"""
    refresh_token: str


# ──────────────────────────── User 관련 ────────────────────────────

class UserResponse(BaseModel):
    """사용자 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    name: str
    phone: str | None
    membership_tier: MembershipTier
    is_active: bool
    created_at: datetime
    updated_at: datetime


class UserUpdate(BaseModel):
    """프로필 수정 요청"""
    name: str | None = Field(None, min_length=1, max_length=100)
    phone: str | None = Field(None, max_length=20)


# ──────────────────────────── Address 관련 ────────────────────────────

class AddressCreate(BaseModel):
    """배송지 생성 요청"""
    label: str = Field(..., max_length=50)
    recipient_name: str = Field(..., max_length=100)
    phone: str = Field(..., max_length=20)
    zipcode: str = Field(..., max_length=10)
    address1: str = Field(..., max_length=255)
    address2: str | None = Field(None, max_length=255)
    is_default: bool = False


class AddressUpdate(BaseModel):
    """배송지 수정 요청"""
    label: str | None = Field(None, max_length=50)
    recipient_name: str | None = Field(None, max_length=100)
    phone: str | None = Field(None, max_length=20)
    zipcode: str | None = Field(None, max_length=10)
    address1: str | None = Field(None, max_length=255)
    address2: str | None = Field(None, max_length=255)
    is_default: bool | None = None


class AddressResponse(BaseModel):
    """배송지 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str
    recipient_name: str
    phone: str
    zipcode: str
    address1: str
    address2: str | None
    is_default: bool
    created_at: datetime
