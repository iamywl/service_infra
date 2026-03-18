"""
User 비즈니스 로직
CRUD 처리 및 회원 등급 관리
"""
import uuid

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.user import User, Address, MembershipTier
from src.repositories.user_repository import UserRepository
from src.schemas.user import UserCreate, UserUpdate, AddressCreate, AddressUpdate
from src.services.auth_service import hash_password


class UserService:
    def __init__(self, db: AsyncSession):
        self.repo = UserRepository(db)

    # ── User ──

    async def create_user(self, data: UserCreate) -> User:
        """회원가입 처리. 이메일 중복 시 예외 발생"""
        existing = await self.repo.get_by_email(data.email)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="이미 등록된 이메일입니다.",
            )

        user = User(
            email=data.email,
            hashed_password=hash_password(data.password),
            name=data.name,
            phone=data.phone,
            membership_tier=MembershipTier.BASIC,
        )
        return await self.repo.create(user)

    async def get_user(self, user_id: uuid.UUID) -> User:
        user = await self.repo.get_by_id(user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="사용자를 찾을 수 없습니다.",
            )
        return user

    async def update_user(self, user_id: uuid.UUID, data: UserUpdate) -> User:
        update_data = data.model_dump(exclude_unset=True)
        if not update_data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="수정할 필드가 없습니다.",
            )
        user = await self.repo.update(user_id, **update_data)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="사용자를 찾을 수 없습니다.",
            )
        return user

    async def upgrade_membership(self, user_id: uuid.UUID, tier: MembershipTier) -> User:
        """관리자 또는 시스템에 의한 등급 변경"""
        user = await self.repo.update(user_id, membership_tier=tier)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="사용자를 찾을 수 없습니다.",
            )
        return user

    # ── Address ──

    async def list_addresses(self, user_id: uuid.UUID) -> list[Address]:
        return await self.repo.get_addresses(user_id)

    async def create_address(self, user_id: uuid.UUID, data: AddressCreate) -> Address:
        address = Address(user_id=user_id, **data.model_dump())
        return await self.repo.create_address(address)

    async def update_address(
        self, user_id: uuid.UUID, address_id: int, data: AddressUpdate
    ) -> Address:
        update_data = data.model_dump(exclude_unset=True)
        if not update_data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="수정할 필드가 없습니다.",
            )
        address = await self.repo.update_address(address_id, user_id, **update_data)
        if not address:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="배송지를 찾을 수 없습니다.",
            )
        return address

    async def delete_address(self, user_id: uuid.UUID, address_id: int) -> None:
        deleted = await self.repo.delete_address(address_id, user_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="배송지를 찾을 수 없습니다.",
            )
