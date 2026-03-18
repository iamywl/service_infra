"""
Product 도메인 데이터베이스 접근 계층
"""
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select, update, delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.models.product import Category, Deal, PricingRule, Product, SKU
from src.schemas.product import ProductSearchParams, SortField, SortOrder


class ProductRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    # ── Product ──

    async def list_products(
        self, params: ProductSearchParams
    ) -> tuple[list[Product], int]:
        """상품 목록 조회 (필터링, 정렬, 페이지네이션)"""
        query = select(Product).where(Product.is_active.is_(True))
        count_query = select(func.count()).select_from(Product).where(Product.is_active.is_(True))

        # 필터 적용
        if params.keyword:
            keyword_filter = Product.name.ilike(f"%{params.keyword}%")
            query = query.where(keyword_filter)
            count_query = count_query.where(keyword_filter)

        if params.category_id is not None:
            query = query.where(Product.category_id == params.category_id)
            count_query = count_query.where(Product.category_id == params.category_id)

        if params.brand:
            query = query.where(Product.brand == params.brand)
            count_query = count_query.where(Product.brand == params.brand)

        if params.min_price is not None:
            query = query.where(Product.base_price >= params.min_price)
            count_query = count_query.where(Product.base_price >= params.min_price)

        if params.max_price is not None:
            query = query.where(Product.base_price <= params.max_price)
            count_query = count_query.where(Product.base_price <= params.max_price)

        # 정렬
        sort_column = getattr(Product, params.sort_by.value)
        if params.sort_order == SortOrder.DESC:
            query = query.order_by(sort_column.desc())
        else:
            query = query.order_by(sort_column.asc())

        # 전체 개수
        total_result = await self.db.execute(count_query)
        total = total_result.scalar_one()

        # 페이지네이션
        offset = (params.page - 1) * params.page_size
        query = query.offset(offset).limit(params.page_size)

        result = await self.db.execute(query)
        products = list(result.scalars().all())

        return products, total

    async def get_by_id(self, product_id: uuid.UUID) -> Product | None:
        """상품 상세 조회 (SKU, 딜 포함)"""
        result = await self.db.execute(
            select(Product)
            .options(
                selectinload(Product.skus),
                selectinload(Product.pricing_rules),
                selectinload(Product.deals),
            )
            .where(Product.id == product_id)
        )
        return result.scalar_one_or_none()

    async def get_by_slug(self, slug: str) -> Product | None:
        result = await self.db.execute(
            select(Product).where(Product.slug == slug)
        )
        return result.scalar_one_or_none()

    async def create(self, product: Product) -> Product:
        self.db.add(product)
        await self.db.flush()
        await self.db.refresh(product)
        return product

    async def update(self, product_id: uuid.UUID, **kwargs) -> Product | None:
        await self.db.execute(
            update(Product).where(Product.id == product_id).values(**kwargs)
        )
        await self.db.flush()
        return await self.get_by_id(product_id)

    async def soft_delete(self, product_id: uuid.UUID) -> bool:
        """소프트 삭제: is_active = False"""
        result = await self.db.execute(
            update(Product)
            .where(Product.id == product_id)
            .values(is_active=False)
        )
        await self.db.flush()
        return result.rowcount > 0

    # ── SKU ──

    async def get_skus(self, product_id: uuid.UUID) -> list[SKU]:
        result = await self.db.execute(
            select(SKU).where(SKU.product_id == product_id, SKU.is_active.is_(True))
        )
        return list(result.scalars().all())

    async def get_sku_for_update(self, sku_id: int) -> SKU | None:
        """재고 변경 시 행 잠금 (SELECT FOR UPDATE)"""
        result = await self.db.execute(
            select(SKU).where(SKU.id == sku_id).with_for_update()
        )
        return result.scalar_one_or_none()

    async def update_stock(self, sku_id: int, quantity_delta: int) -> SKU | None:
        """재고 증감 처리"""
        sku = await self.get_sku_for_update(sku_id)
        if not sku:
            return None
        new_qty = sku.stock_quantity + quantity_delta
        if new_qty < 0:
            return None  # 재고 부족
        sku.stock_quantity = new_qty
        await self.db.flush()
        await self.db.refresh(sku)
        return sku

    # ── Category ──

    async def list_root_categories(self) -> list[Category]:
        """최상위 카테고리 목록 (children selectin load)"""
        result = await self.db.execute(
            select(Category)
            .where(Category.parent_id.is_(None), Category.is_active.is_(True))
            .order_by(Category.sort_order)
        )
        return list(result.scalars().all())

    async def get_category(self, category_id: int) -> Category | None:
        result = await self.db.execute(
            select(Category).where(Category.id == category_id)
        )
        return result.scalar_one_or_none()

    async def create_category(self, category: Category) -> Category:
        self.db.add(category)
        await self.db.flush()
        await self.db.refresh(category)
        return category

    # ── Deal ──

    async def list_active_deals(self) -> list[Deal]:
        """현재 활성 딜 목록"""
        now = datetime.now(timezone.utc)
        result = await self.db.execute(
            select(Deal)
            .where(Deal.start_at <= now, Deal.end_at >= now)
            .order_by(Deal.start_at.desc())
        )
        return list(result.scalars().all())

    async def get_deal(self, deal_id: int) -> Deal | None:
        result = await self.db.execute(select(Deal).where(Deal.id == deal_id))
        return result.scalar_one_or_none()

    async def create_deal(self, deal: Deal) -> Deal:
        self.db.add(deal)
        await self.db.flush()
        await self.db.refresh(deal)
        return deal
