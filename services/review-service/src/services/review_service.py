"""
리뷰 비즈니스 로직
"""
import json
import math
import uuid

import httpx
import redis.asyncio as aioredis
import structlog
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import get_settings
from src.models.review import Review, ReviewVote
from src.schemas.review import (
    RatingDistribution,
    RatingSummary,
    ReviewCreate,
    ReviewListResponse,
    ReviewResponse,
    ReviewUpdate,
    ReviewVoteRequest,
)

logger = structlog.get_logger()
settings = get_settings()

RATING_CACHE_PREFIX = "rating_summary:"
RATING_CACHE_TTL = 3600  # 1시간


class ReviewService:
    """리뷰 서비스"""

    def __init__(self, db: AsyncSession, redis_client: aioredis.Redis):
        self.db = db
        self.redis = redis_client

    async def _verify_purchase(self, user_id: uuid.UUID, order_id: uuid.UUID) -> bool:
        """주문 서비스를 통해 구매 확인"""
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(
                    f"{settings.ORDER_SERVICE_URL}/api/v1/orders/{order_id}",
                )
                if response.status_code == 200:
                    order = response.json()
                    return str(order.get("user_id")) == str(user_id)
        except Exception:
            logger.warning(
                "purchase_verification_failed",
                user_id=str(user_id),
                order_id=str(order_id),
            )
        return False

    async def create_review(self, data: ReviewCreate) -> Review:
        """리뷰 생성"""
        # 구매 확인
        is_verified = await self._verify_purchase(data.user_id, data.order_id)

        review = Review(
            user_id=data.user_id,
            product_id=data.product_id,
            order_id=data.order_id,
            rating=data.rating,
            title=data.title,
            content=data.content,
            image_urls=data.image_urls,
            is_verified_purchase=is_verified,
        )
        self.db.add(review)
        try:
            await self.db.flush()
        except IntegrityError:
            await self.db.rollback()
            raise ValueError("이미 해당 주문에 대한 리뷰가 존재합니다")

        await self.db.refresh(review)

        # 캐시 무효화
        await self._invalidate_rating_cache(data.product_id)

        logger.info(
            "review_created",
            review_id=str(review.id),
            product_id=str(data.product_id),
            rating=data.rating,
        )
        return review

    async def get_product_reviews(
        self,
        product_id: uuid.UUID,
        sort: str = "recent",
        page: int = 1,
        size: int = 20,
    ) -> ReviewListResponse:
        """상품 리뷰 목록 조회"""
        base_query = select(Review).where(Review.product_id == product_id)

        # 정렬
        sort_map = {
            "recent": Review.created_at.desc(),
            "helpful": Review.helpful_count.desc(),
            "rating_high": Review.rating.desc(),
            "rating_low": Review.rating.asc(),
        }
        order_clause = sort_map.get(sort, Review.created_at.desc())

        # 전체 카운트
        count_result = await self.db.execute(
            select(func.count()).select_from(
                base_query.subquery()
            )
        )
        total = count_result.scalar() or 0

        # 페이지네이션
        offset = (page - 1) * size
        result = await self.db.execute(
            base_query.order_by(order_clause).offset(offset).limit(size)
        )
        reviews = list(result.scalars().all())

        return ReviewListResponse(
            total=total,
            page=page,
            size=size,
            total_pages=math.ceil(total / size) if total > 0 else 0,
            reviews=[ReviewResponse.model_validate(r) for r in reviews],
        )

    async def get_rating_summary(self, product_id: uuid.UUID) -> RatingSummary:
        """평점 요약 조회 (캐시 우선)"""
        cache_key = f"{RATING_CACHE_PREFIX}{product_id}"

        # Redis 캐시 확인
        cached = await self.redis.get(cache_key)
        if cached:
            data = json.loads(cached)
            return RatingSummary(**data)

        # DB에서 계산
        summary = await self._calculate_rating_summary(product_id)

        # 캐시 저장
        await self.redis.setex(
            cache_key,
            RATING_CACHE_TTL,
            json.dumps(summary.model_dump(), default=str),
        )
        return summary

    async def _calculate_rating_summary(
        self, product_id: uuid.UUID
    ) -> RatingSummary:
        """DB에서 평점 요약 계산"""
        # 평균 및 총 개수
        result = await self.db.execute(
            select(
                func.avg(Review.rating).label("avg_rating"),
                func.count(Review.id).label("total_count"),
            ).where(Review.product_id == product_id)
        )
        row = result.one()
        avg_rating = float(row.avg_rating) if row.avg_rating else 0.0
        total_count = row.total_count or 0

        # 별점별 분포
        dist_result = await self.db.execute(
            select(
                Review.rating,
                func.count(Review.id).label("count"),
            )
            .where(Review.product_id == product_id)
            .group_by(Review.rating)
        )
        dist_map = {row.rating: row.count for row in dist_result}

        return RatingSummary(
            product_id=product_id,
            average_rating=round(avg_rating, 1),
            total_count=total_count,
            distribution=RatingDistribution(
                star_1=dist_map.get(1, 0),
                star_2=dist_map.get(2, 0),
                star_3=dist_map.get(3, 0),
                star_4=dist_map.get(4, 0),
                star_5=dist_map.get(5, 0),
            ),
        )

    async def vote(
        self, review_id: uuid.UUID, data: ReviewVoteRequest
    ) -> ReviewVote:
        """리뷰 투표 (도움됨/안됨)"""
        # 리뷰 존재 확인
        review = await self.db.get(Review, review_id)
        if not review:
            raise ValueError("리뷰를 찾을 수 없습니다")

        vote = ReviewVote(
            review_id=review_id,
            user_id=data.user_id,
            is_helpful=data.is_helpful,
        )
        self.db.add(vote)
        try:
            await self.db.flush()
        except IntegrityError:
            await self.db.rollback()
            raise ValueError("이미 해당 리뷰에 투표하셨습니다")

        # helpful_count 업데이트
        if data.is_helpful:
            review.helpful_count += 1
            await self.db.flush()

        logger.info(
            "review_vote_created",
            review_id=str(review_id),
            user_id=str(data.user_id),
            is_helpful=data.is_helpful,
        )
        return vote

    async def update_review(
        self,
        review_id: uuid.UUID,
        user_id: uuid.UUID,
        data: ReviewUpdate,
    ) -> Review:
        """리뷰 수정 (본인만)"""
        review = await self.db.get(Review, review_id)
        if not review:
            raise ValueError("리뷰를 찾을 수 없습니다")
        if review.user_id != user_id:
            raise PermissionError("본인의 리뷰만 수정할 수 있습니다")

        if data.rating is not None:
            review.rating = data.rating
        if data.title is not None:
            review.title = data.title
        if data.content is not None:
            review.content = data.content
        if data.image_urls is not None:
            review.image_urls = data.image_urls

        await self.db.flush()
        await self.db.refresh(review)

        # 캐시 무효화
        await self._invalidate_rating_cache(review.product_id)

        return review

    async def delete_review(
        self, review_id: uuid.UUID, user_id: uuid.UUID
    ) -> None:
        """리뷰 삭제 (본인만)"""
        review = await self.db.get(Review, review_id)
        if not review:
            raise ValueError("리뷰를 찾을 수 없습니다")
        if review.user_id != user_id:
            raise PermissionError("본인의 리뷰만 삭제할 수 있습니다")

        product_id = review.product_id
        await self.db.delete(review)
        await self.db.flush()

        # 캐시 무효화
        await self._invalidate_rating_cache(product_id)

        logger.info("review_deleted", review_id=str(review_id))

    async def _invalidate_rating_cache(self, product_id: uuid.UUID) -> None:
        """평점 캐시 무효화"""
        cache_key = f"{RATING_CACHE_PREFIX}{product_id}"
        await self.redis.delete(cache_key)
