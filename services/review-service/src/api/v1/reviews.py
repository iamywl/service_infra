"""
리뷰 API 엔드포인트
"""
import uuid

import redis.asyncio as aioredis
import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import get_settings
from src.events.publisher import publish_review_created
from src.models import get_db
from src.schemas.review import (
    RatingSummary,
    ReviewCreate,
    ReviewListResponse,
    ReviewResponse,
    ReviewUpdate,
    ReviewVoteRequest,
)
from src.services.review_service import ReviewService

logger = structlog.get_logger()
settings = get_settings()
router = APIRouter(tags=["reviews"])

_redis_client: aioredis.Redis | None = None


def get_redis() -> aioredis.Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = aioredis.from_url(
            settings.REDIS_URL, decode_responses=True
        )
    return _redis_client


@router.post("/reviews", response_model=ReviewResponse, status_code=status.HTTP_201_CREATED)
async def create_review(
    data: ReviewCreate,
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """리뷰 작성 (구매 확인 후)"""
    service = ReviewService(db, redis_client)
    try:
        review = await service.create_review(data)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )

    await publish_review_created(
        review_id=review.id,
        product_id=review.product_id,
        user_id=review.user_id,
        rating=review.rating,
    )
    return review


@router.get(
    "/products/{product_id}/reviews",
    response_model=ReviewListResponse,
)
async def get_product_reviews(
    product_id: uuid.UUID,
    sort: str = Query("recent", description="정렬: recent, helpful, rating_high, rating_low"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """상품 리뷰 목록 조회"""
    service = ReviewService(db, redis_client)
    return await service.get_product_reviews(product_id, sort, page, size)


@router.get(
    "/products/{product_id}/rating-summary",
    response_model=RatingSummary,
)
async def get_rating_summary(
    product_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """상품 평점 요약 (평균, 분포)"""
    service = ReviewService(db, redis_client)
    return await service.get_rating_summary(product_id)


@router.post("/reviews/{review_id}/vote", status_code=status.HTTP_201_CREATED)
async def vote_review(
    review_id: uuid.UUID,
    data: ReviewVoteRequest,
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """리뷰 투표 (도움됨/안됨)"""
    service = ReviewService(db, redis_client)
    try:
        vote = await service.vote(review_id, data)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )
    return {"message": "투표가 등록되었습니다", "is_helpful": vote.is_helpful}


@router.put("/reviews/{review_id}", response_model=ReviewResponse)
async def update_review(
    review_id: uuid.UUID,
    data: ReviewUpdate,
    user_id: uuid.UUID = Query(..., description="사용자 ID"),
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """리뷰 수정 (본인만)"""
    service = ReviewService(db, redis_client)
    try:
        review = await service.update_review(review_id, user_id, data)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except PermissionError as e:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(e),
        )
    return review


@router.delete("/reviews/{review_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_review(
    review_id: uuid.UUID,
    user_id: uuid.UUID = Query(..., description="사용자 ID"),
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """리뷰 삭제 (본인만)"""
    service = ReviewService(db, redis_client)
    try:
        await service.delete_review(review_id, user_id)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except PermissionError as e:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(e),
        )
