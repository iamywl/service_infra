"""
장바구니 API: Redis 기반 장바구니 CRUD
"""

from fastapi import APIRouter, Depends, HTTPException, status

from src.dependencies import get_current_user
from src.schemas.order import (
    CartItemAdd,
    CartItemUpdate,
    CartItemResponse,
    CartResponse,
)
from src.services.cart_service import CartService

router = APIRouter(prefix="/cart", tags=["cart"])


def get_cart_service() -> CartService:
    """CartService DI - app.state.redis에서 주입"""
    from src.main import app
    return CartService(app.state.redis)


@router.get("", response_model=CartResponse)
async def get_cart(
    current_user: dict = Depends(get_current_user),
    cart_service: CartService = Depends(get_cart_service),
):
    """현재 사용자의 장바구니 조회"""
    return await cart_service.get_cart(current_user["user_id"])


@router.post("/items", response_model=CartItemResponse, status_code=status.HTTP_201_CREATED)
async def add_cart_item(
    item: CartItemAdd,
    current_user: dict = Depends(get_current_user),
    cart_service: CartService = Depends(get_cart_service),
):
    """장바구니에 상품 추가"""
    try:
        return await cart_service.add_item(current_user["user_id"], item)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.put("/items/{item_id}", response_model=CartItemResponse)
async def update_cart_item(
    item_id: str,
    update: CartItemUpdate,
    current_user: dict = Depends(get_current_user),
    cart_service: CartService = Depends(get_cart_service),
):
    """장바구니 아이템 수량 변경"""
    result = await cart_service.update_item_quantity(
        current_user["user_id"], item_id, update.quantity
    )
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cart item not found",
        )
    return result


@router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_cart_item(
    item_id: str,
    current_user: dict = Depends(get_current_user),
    cart_service: CartService = Depends(get_cart_service),
):
    """장바구니 아이템 삭제"""
    removed = await cart_service.remove_item(current_user["user_id"], item_id)
    if not removed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cart item not found",
        )


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def clear_cart(
    current_user: dict = Depends(get_current_user),
    cart_service: CartService = Depends(get_cart_service),
):
    """장바구니 비우기"""
    await cart_service.clear_cart(current_user["user_id"])
