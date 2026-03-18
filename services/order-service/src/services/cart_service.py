import json
from decimal import Decimal
from typing import Optional

import httpx
import structlog
from redis.asyncio import Redis

from src.config import get_settings
from src.schemas.order import CartItemAdd, CartItemResponse, CartResponse

logger = structlog.get_logger()
settings = get_settings()


class CartService:
    """Redis 기반 장바구니 서비스"""

    CART_KEY_PREFIX = "user:{user_id}:cart"

    def __init__(self, redis: Redis):
        self.redis = redis

    def _cart_key(self, user_id: str) -> str:
        return self.CART_KEY_PREFIX.format(user_id=user_id)

    def _item_key(self, product_id: str, sku_id: str) -> str:
        """장바구니 해시 내 개별 아이템 필드 키"""
        return f"{product_id}:{sku_id}"

    async def get_cart(self, user_id: str) -> CartResponse:
        """사용자 장바구니 조회"""
        cart_key = self._cart_key(user_id)
        cart_data = await self.redis.hgetall(cart_key)

        if not cart_data:
            return CartResponse()

        items: list[CartItemResponse] = []
        total_amount = Decimal("0")

        for field_key, value in cart_data.items():
            item_data = json.loads(value)
            item = CartItemResponse(
                id=field_key.decode() if isinstance(field_key, bytes) else field_key,
                product_id=item_data["product_id"],
                sku_id=item_data["sku_id"],
                quantity=item_data["quantity"],
                product_name=item_data.get("product_name"),
                sku_option_name=item_data.get("sku_option_name"),
                unit_price=Decimal(str(item_data.get("unit_price", 0))),
                subtotal=Decimal(str(item_data.get("subtotal", 0))),
                added_at=item_data.get("added_at"),
            )
            items.append(item)
            total_amount += item.subtotal or Decimal("0")

        return CartResponse(
            items=items,
            total_items=len(items),
            total_amount=total_amount,
        )

    async def add_item(self, user_id: str, item: CartItemAdd) -> CartItemResponse:
        """장바구니에 상품 추가 (product-service에서 상품 정보 검증)"""
        # 상품 정보 조회 및 검증
        product_info = await self._validate_product(item.product_id, item.sku_id)

        cart_key = self._cart_key(user_id)
        item_key = self._item_key(item.product_id, item.sku_id)

        # 이미 장바구니에 있으면 수량 합산
        existing = await self.redis.hget(cart_key, item_key)
        quantity = item.quantity
        if existing:
            existing_data = json.loads(existing)
            quantity += existing_data["quantity"]

        unit_price = Decimal(str(product_info.get("price", 0)))
        subtotal = unit_price * quantity

        item_data = {
            "product_id": item.product_id,
            "sku_id": item.sku_id,
            "quantity": quantity,
            "product_name": product_info.get("name", ""),
            "sku_option_name": product_info.get("sku_option_name", ""),
            "unit_price": str(unit_price),
            "subtotal": str(subtotal),
            "added_at": product_info.get("added_at"),
        }

        await self.redis.hset(cart_key, item_key, json.dumps(item_data))
        await self.redis.expire(cart_key, settings.CART_TTL_SECONDS)

        logger.info("cart_item_added", user_id=user_id, product_id=item.product_id, quantity=quantity)

        return CartItemResponse(
            id=item_key,
            product_id=item.product_id,
            sku_id=item.sku_id,
            quantity=quantity,
            product_name=product_info.get("name"),
            sku_option_name=product_info.get("sku_option_name"),
            unit_price=unit_price,
            subtotal=subtotal,
        )

    async def update_item_quantity(
        self, user_id: str, item_id: str, quantity: int
    ) -> Optional[CartItemResponse]:
        """장바구니 아이템 수량 변경"""
        cart_key = self._cart_key(user_id)
        existing = await self.redis.hget(cart_key, item_id)

        if not existing:
            return None

        item_data = json.loads(existing)
        unit_price = Decimal(str(item_data.get("unit_price", 0)))
        item_data["quantity"] = quantity
        item_data["subtotal"] = str(unit_price * quantity)

        await self.redis.hset(cart_key, item_id, json.dumps(item_data))
        await self.redis.expire(cart_key, settings.CART_TTL_SECONDS)

        return CartItemResponse(
            id=item_id,
            product_id=item_data["product_id"],
            sku_id=item_data["sku_id"],
            quantity=quantity,
            product_name=item_data.get("product_name"),
            sku_option_name=item_data.get("sku_option_name"),
            unit_price=unit_price,
            subtotal=Decimal(item_data["subtotal"]),
        )

    async def remove_item(self, user_id: str, item_id: str) -> bool:
        """장바구니 아이템 삭제"""
        cart_key = self._cart_key(user_id)
        removed = await self.redis.hdel(cart_key, item_id)
        return removed > 0

    async def clear_cart(self, user_id: str) -> bool:
        """장바구니 비우기"""
        cart_key = self._cart_key(user_id)
        deleted = await self.redis.delete(cart_key)
        return deleted > 0

    async def get_cart_items_for_checkout(self, user_id: str) -> list[dict]:
        """체크아웃용 장바구니 아이템 조회 (재고 재검증 포함)"""
        cart_key = self._cart_key(user_id)
        cart_data = await self.redis.hgetall(cart_key)

        if not cart_data:
            return []

        items = []
        for field_key, value in cart_data.items():
            item_data = json.loads(value)
            # 체크아웃 시 재고 재검증
            product_info = await self._validate_product(
                item_data["product_id"], item_data["sku_id"]
            )
            # 최신 가격으로 업데이트
            unit_price = Decimal(str(product_info.get("price", 0)))
            item_data["unit_price"] = str(unit_price)
            item_data["subtotal"] = str(unit_price * item_data["quantity"])
            item_data["product_name"] = product_info.get("name", item_data.get("product_name", ""))
            item_data["sku_option_name"] = product_info.get(
                "sku_option_name", item_data.get("sku_option_name", "")
            )
            item_data["available_stock"] = product_info.get("stock", 0)
            items.append(item_data)

        return items

    async def _validate_product(self, product_id: str, sku_id: str) -> dict:
        """product-service에 상품 존재 여부 및 재고 확인"""
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(
                    f"{settings.PRODUCT_SERVICE_URL}/api/v1/products/{product_id}/skus/{sku_id}"
                )
                if response.status_code == 200:
                    return response.json()
                elif response.status_code == 404:
                    raise ValueError(f"Product {product_id} with SKU {sku_id} not found")
                else:
                    logger.warning(
                        "product_service_error",
                        status_code=response.status_code,
                        product_id=product_id,
                    )
                    raise ValueError("Failed to validate product")
        except httpx.RequestError as e:
            logger.error("product_service_unavailable", error=str(e))
            raise ValueError("Product service is unavailable")
