"""
Review Pydantic 스키마
"""
import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class ReviewCreate(BaseModel):
    """리뷰 생성 요청"""
    user_id: uuid.UUID
    product_id: uuid.UUID
    order_id: uuid.UUID
    rating: int = Field(..., ge=1, le=5, description="평점 (1-5)")
    title: str = Field(..., min_length=2, max_length=200)
    content: str = Field(..., min_length=10, max_length=5000)
    image_urls: list[str] = Field(default_factory=list, max_length=10)


class ReviewUpdate(BaseModel):
    """리뷰 수정 요청"""
    rating: int | None = Field(None, ge=1, le=5)
    title: str | None = Field(None, min_length=2, max_length=200)
    content: str | None = Field(None, min_length=10, max_length=5000)
    image_urls: list[str] | None = Field(None, max_length=10)


class ReviewResponse(BaseModel):
    """리뷰 응답"""
    id: uuid.UUID
    user_id: uuid.UUID
    product_id: uuid.UUID
    order_id: uuid.UUID
    rating: int
    title: str
    content: str
    image_urls: list[str] | None
    is_verified_purchase: bool
    helpful_count: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ReviewListResponse(BaseModel):
    """리뷰 목록 응답 (페이지네이션)"""
    total: int
    page: int
    size: int
    total_pages: int
    reviews: list[ReviewResponse]


class RatingDistribution(BaseModel):
    """평점별 분포"""
    star_1: int = 0
    star_2: int = 0
    star_3: int = 0
    star_4: int = 0
    star_5: int = 0


class RatingSummary(BaseModel):
    """평점 요약"""
    product_id: uuid.UUID
    average_rating: float
    total_count: int
    distribution: RatingDistribution


class ReviewVoteRequest(BaseModel):
    """리뷰 투표 요청"""
    user_id: uuid.UUID
    is_helpful: bool
