"""
사용자 프로필 및 배송지 관리 API
인증된 사용자만 접근 가능
"""
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.events.publisher import publish_event
from src.middleware.auth import get_current_user
from src.models import get_db
from src.models.user import User
from src.schemas.user import (
    AddressCreate,
    AddressResponse,
    AddressUpdate,
    UserResponse,
    UserUpdate,
)
from src.services.user_service import UserService

router = APIRouter(prefix="/users", tags=["사용자"])


@router.get("/me", response_model=UserResponse, summary="내 프로필 조회")
async def get_my_profile(current_user: User = Depends(get_current_user)):
    return current_user


@router.put("/me", response_model=UserResponse, summary="내 프로필 수정")
async def update_my_profile(
    body: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = UserService(db)
    user = await service.update_user(current_user.id, body)

    await publish_event(
        "user.updated",
        {"user_id": str(user.id), "updated_fields": list(body.model_dump(exclude_unset=True).keys())},
    )

    return user


# ──────────────────────────── 배송지 ────────────────────────────


@router.get(
    "/me/addresses",
    response_model=list[AddressResponse],
    summary="내 배송지 목록",
)
async def list_addresses(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = UserService(db)
    return await service.list_addresses(current_user.id)


@router.post(
    "/me/addresses",
    response_model=AddressResponse,
    status_code=status.HTTP_201_CREATED,
    summary="배송지 추가",
)
async def create_address(
    body: AddressCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = UserService(db)
    return await service.create_address(current_user.id, body)


@router.put(
    "/me/addresses/{address_id}",
    response_model=AddressResponse,
    summary="배송지 수정",
)
async def update_address(
    address_id: int,
    body: AddressUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = UserService(db)
    return await service.update_address(current_user.id, address_id, body)


@router.delete(
    "/me/addresses/{address_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="배송지 삭제",
)
async def delete_address(
    address_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = UserService(db)
    await service.delete_address(current_user.id, address_id)
