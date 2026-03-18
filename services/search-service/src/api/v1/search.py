"""
검색 API 엔드포인트
"""
import structlog
from fastapi import APIRouter, Depends, Query as QueryParam

from src.schemas.search import (
    AutocompleteResponse,
    PopularSearchResponse,
    SearchQuery,
    SearchResponse,
)
from src.services.search_service import SearchService
from src.dependencies import get_search_service

logger = structlog.get_logger()
router = APIRouter(prefix="/search", tags=["search"])


@router.get("", response_model=SearchResponse)
async def search(
    q: str = QueryParam("", description="검색어"),
    category: str | None = QueryParam(None, description="카테고리 필터"),
    brand: str | None = QueryParam(None, description="브랜드 필터"),
    price_min: int | None = QueryParam(None, ge=0, description="최소 가격"),
    price_max: int | None = QueryParam(None, ge=0, description="최대 가격"),
    sort: str = QueryParam("relevance", description="정렬 기준"),
    page: int = QueryParam(1, ge=1, description="페이지 번호"),
    size: int = QueryParam(20, ge=1, le=100, description="페이지 크기"),
    service: SearchService = Depends(get_search_service),
):
    """전문 검색 (한국어 nori 분석기, 패싯, 하이라이트)"""
    query = SearchQuery(
        q=q,
        category=category,
        brand=brand,
        price_min=price_min,
        price_max=price_max,
        sort=sort,
        page=page,
        size=size,
    )
    return await service.search(query)


@router.get("/autocomplete", response_model=AutocompleteResponse)
async def autocomplete(
    q: str = QueryParam(..., min_length=1, description="검색어"),
    service: SearchService = Depends(get_search_service),
):
    """자동 완성"""
    return await service.autocomplete(q)


@router.get("/popular", response_model=PopularSearchResponse)
async def popular_searches(
    limit: int = QueryParam(10, ge=1, le=50, description="조회 개수"),
    service: SearchService = Depends(get_search_service),
):
    """인기 검색어"""
    return await service.get_popular_searches(limit)
