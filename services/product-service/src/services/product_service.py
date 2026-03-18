"""
Product 비즈니스 로직
CRUD, 가격 계산, 딜/쿠폰 적용
"""
import math
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.product import (
    Category,
    Deal,
    DiscountType,
    PricingRule,
    Product,
    SKU,
)
from src.repositories.product_repository import ProductRepository
from src.schemas.product import (
    ProductCreate,
    ProductListResponse,
    ProductSearchParams,
    ProductUpdate,
)


class ProductService:
    def __init__(self, db: AsyncSession):
        self.repo = ProductRepository(db)

    # ── Product CRUD ──

    async def list_products(self, params: ProductSearchParams) -> ProductListResponse:
        """상품 목록 조회 (필터, 정렬, 페이지네이션)"""
        products, total = await self.repo.list_products(params)
        total_pages = math.ceil(total / params.page_size) if total > 0 else 1

        return ProductListResponse(
            items=products,
            total=total,
            page=params.page,
            page_size=params.page_size,
            total_pages=total_pages,
        )

    async def get_product(self, product_id: uuid.UUID) -> Product:
        product = await self.repo.get_by_id(product_id)
        if not product:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="상품을 찾을 수 없습니다.",
            )
        return product

    async def create_product(self, data: ProductCreate) -> Product:
        """상품 생성 (SKU, 가격정책 포함)"""
        # slug 중복 확인
        existing = await self.repo.get_by_slug(data.slug)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="이미 사용 중인 slug입니다.",
            )

        product = Product(
            name=data.name,
            slug=data.slug,
            description=data.description,
            category_id=data.category_id,
            brand=data.brand,
            base_price=data.base_price,
            discount_price=data.discount_price,
            main_image_url=data.main_image_url,
        )

        # SKU 생성
        for sku_data in data.skus:
            sku = SKU(
                sku_code=sku_data.sku_code,
                option_name=sku_data.option_name,
                additional_price=sku_data.additional_price,
                stock_quantity=sku_data.stock_quantity,
            )
            product.skus.append(sku)

        # 가격 정책 생성
        for rule_data in data.pricing_rules:
            rule = PricingRule(
                rule_type=rule_data.rule_type,
                discount_type=rule_data.discount_type,
                discount_value=rule_data.discount_value,
                start_at=rule_data.start_at,
                end_at=rule_data.end_at,
            )
            product.pricing_rules.append(rule)

        return await self.repo.create(product)

    async def update_product(self, product_id: uuid.UUID, data: ProductUpdate) -> Product:
        update_data = data.model_dump(exclude_unset=True)
        if not update_data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="수정할 필드가 없습니다.",
            )

        # slug 변경 시 중복 확인
        if "slug" in update_data:
            existing = await self.repo.get_by_slug(update_data["slug"])
            if existing and existing.id != product_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="이미 사용 중인 slug입니다.",
                )

        product = await self.repo.update(product_id, **update_data)
        if not product:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="상품을 찾을 수 없습니다.",
            )
        return product

    async def delete_product(self, product_id: uuid.UUID) -> None:
        """소프트 삭제"""
        deleted = await self.repo.soft_delete(product_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="상품을 찾을 수 없습니다.",
            )

    async def get_product_variants(self, product_id: uuid.UUID) -> list[SKU]:
        """상품의 SKU(옵션) 목록"""
        # 상품 존재 여부 확인
        product = await self.repo.get_by_id(product_id)
        if not product:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="상품을 찾을 수 없습니다.",
            )
        return await self.repo.get_skus(product_id)

    # ── 가격 계산 ──

    def calculate_final_price(self, product: Product) -> Decimal:
        """
        최종 판매 가격 계산
        할인가 > 활성 딜 가격 > 가격정책 적용 순서로 최저가를 반환
        """
        prices = [product.base_price]

        # 기본 할인가
        if product.discount_price is not None:
            prices.append(product.discount_price)

        # 활성 딜 가격
        now = datetime.now(timezone.utc)
        for deal in product.deals:
            if deal.start_at <= now <= deal.end_at and deal.sold_quantity < deal.max_quantity:
                prices.append(deal.deal_price)

        # 활성 가격정책 적용
        for rule in product.pricing_rules:
            if not rule.is_active:
                continue
            if rule.start_at and rule.start_at > now:
                continue
            if rule.end_at and rule.end_at < now:
                continue

            if rule.discount_type == DiscountType.FIXED:
                prices.append(product.base_price - rule.discount_value)
            elif rule.discount_type == DiscountType.PERCENTAGE:
                prices.append(
                    product.base_price * (Decimal("1") - rule.discount_value / Decimal("100"))
                )

        # 최저가 반환 (0 이하 방지)
        return max(min(prices), Decimal("0"))

    # ── Category ──

    async def list_categories(self) -> list[Category]:
        return await self.repo.list_root_categories()

    async def get_category_products(
        self, category_id: int, params: ProductSearchParams
    ) -> ProductListResponse:
        """특정 카테고리의 상품 목록"""
        category = await self.repo.get_category(category_id)
        if not category:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="카테고리를 찾을 수 없습니다.",
            )
        params.category_id = category_id
        return await self.list_products(params)

    # ── Deal ──

    async def list_active_deals(self) -> list[Deal]:
        return await self.repo.list_active_deals()

    async def get_deal(self, deal_id: int) -> Deal:
        deal = await self.repo.get_deal(deal_id)
        if not deal:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="딜을 찾을 수 없습니다.",
            )
        return deal
