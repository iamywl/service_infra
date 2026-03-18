"""
카테고리 API 라우터
트리 구조 조회 및 카테고리별 상품 목록
"""
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import get_db
from src.schemas.product import (
    CategoryResponse,
    ProductListResponse,
    ProductSearchParams,
    SortField,
    SortOrder,
)
from src.services.product_service import ProductService

router = APIRouter(prefix="/categories", tags=["카테고리"])


@router.get("", response_model=list[CategoryResponse], summary="카테고리 트리 조회")
async def list_categories(db: AsyncSession = Depends(get_db)):
    """최상위 카테고리를 기준으로 하위 카테고리를 트리 형태로 반환"""
    service = ProductService(db)
    return await service.list_categories()


@router.get(
    "/{category_id}/products",
    response_model=ProductListResponse,
    summary="카테고리별 상품 목록",
)
async def get_category_products(
    category_id: int,
    keyword: str | None = Query(None),
    brand: str | None = Query(None),
    min_price: Decimal | None = Query(None),
    max_price: Decimal | None = Query(None),
    sort_by: SortField = Query(SortField.CREATED_AT),
    sort_order: SortOrder = Query(SortOrder.DESC),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    params = ProductSearchParams(
        keyword=keyword,
        category_id=category_id,
        brand=brand,
        min_price=min_price,
        max_price=max_price,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )
    service = ProductService(db)
    return await service.get_category_products(category_id, params)
