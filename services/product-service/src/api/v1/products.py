"""
상품 API 라우터
목록 조회, 상세, 생성, 수정, 삭제, SKU 조회
"""
import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.events.publisher import publish_event
from src.middleware.auth import TokenUser, get_admin_user
from src.models import get_db
from src.schemas.product import (
    ProductCreate,
    ProductListResponse,
    ProductResponse,
    ProductSearchParams,
    ProductUpdate,
    SKUResponse,
    SortField,
    SortOrder,
)
from src.services.product_service import ProductService

router = APIRouter(prefix="/products", tags=["상품"])


@router.get("", response_model=ProductListResponse, summary="상품 목록 조회")
async def list_products(
    keyword: str | None = Query(None, description="검색 키워드"),
    category_id: int | None = Query(None, description="카테고리 ID"),
    brand: str | None = Query(None, description="브랜드"),
    min_price: Decimal | None = Query(None, description="최소 가격"),
    max_price: Decimal | None = Query(None, description="최대 가격"),
    sort_by: SortField = Query(SortField.CREATED_AT, description="정렬 기준"),
    sort_order: SortOrder = Query(SortOrder.DESC, description="정렬 방향"),
    page: int = Query(1, ge=1, description="페이지 번호"),
    page_size: int = Query(20, ge=1, le=100, description="페이지 크기"),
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
    return await service.list_products(params)


@router.get("/{product_id}", response_model=ProductResponse, summary="상품 상세 조회")
async def get_product(
    product_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    service = ProductService(db)
    return await service.get_product(product_id)


@router.post(
    "",
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED,
    summary="상품 생성 (관리자 전용)",
)
async def create_product(
    body: ProductCreate,
    admin: TokenUser = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    service = ProductService(db)
    product = await service.create_product(body)

    await publish_event(
        "product.created",
        {
            "product_id": str(product.id),
            "name": product.name,
            "base_price": str(product.base_price),
        },
    )

    return product


@router.put(
    "/{product_id}",
    response_model=ProductResponse,
    summary="상품 수정 (관리자 전용)",
)
async def update_product(
    product_id: uuid.UUID,
    body: ProductUpdate,
    admin: TokenUser = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    service = ProductService(db)
    product = await service.update_product(product_id, body)

    await publish_event(
        "product.updated",
        {
            "product_id": str(product.id),
            "updated_fields": list(body.model_dump(exclude_unset=True).keys()),
        },
    )

    return product


@router.delete(
    "/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="상품 삭제 (관리자 전용, 소프트 삭제)",
)
async def delete_product(
    product_id: uuid.UUID,
    admin: TokenUser = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    service = ProductService(db)
    await service.delete_product(product_id)

    await publish_event(
        "product.deleted",
        {"product_id": str(product_id)},
    )


@router.get(
    "/{product_id}/variants",
    response_model=list[SKUResponse],
    summary="상품 SKU(옵션) 목록",
)
async def get_product_variants(
    product_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    service = ProductService(db)
    return await service.get_product_variants(product_id)
