"""
User 도메인 데이터베이스 접근 계층
SQLAlchemy async session 기반 CRUD 처리
"""
import uuid
from datetime import datetime

from sqlalchemy import select, update, delete
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.user import User, Address, AuthToken


class UserRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    # ── User CRUD ──

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        result = await self.db.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()

    async def get_by_email(self, email: str) -> User | None:
        result = await self.db.execute(select(User).where(User.email == email))
        return result.scalar_one_or_none()

    async def create(self, user: User) -> User:
        self.db.add(user)
        await self.db.flush()
        await self.db.refresh(user)
        return user

    async def update(self, user_id: uuid.UUID, **kwargs) -> User | None:
        await self.db.execute(
            update(User).where(User.id == user_id).values(**kwargs)
        )
        await self.db.flush()
        return await self.get_by_id(user_id)

    # ── Address CRUD ──

    async def get_addresses(self, user_id: uuid.UUID) -> list[Address]:
        result = await self.db.execute(
            select(Address).where(Address.user_id == user_id).order_by(Address.id)
        )
        return list(result.scalars().all())

    async def get_address(self, address_id: int, user_id: uuid.UUID) -> Address | None:
        result = await self.db.execute(
            select(Address).where(Address.id == address_id, Address.user_id == user_id)
        )
        return result.scalar_one_or_none()

    async def create_address(self, address: Address) -> Address:
        # 기본 배송지로 설정 시, 기존 기본 배송지 해제
        if address.is_default:
            await self._clear_default_address(address.user_id)
        self.db.add(address)
        await self.db.flush()
        await self.db.refresh(address)
        return address

    async def update_address(self, address_id: int, user_id: uuid.UUID, **kwargs) -> Address | None:
        if kwargs.get("is_default"):
            await self._clear_default_address(user_id)
        await self.db.execute(
            update(Address)
            .where(Address.id == address_id, Address.user_id == user_id)
            .values(**kwargs)
        )
        await self.db.flush()
        return await self.get_address(address_id, user_id)

    async def delete_address(self, address_id: int, user_id: uuid.UUID) -> bool:
        result = await self.db.execute(
            delete(Address).where(Address.id == address_id, Address.user_id == user_id)
        )
        await self.db.flush()
        return result.rowcount > 0

    async def _clear_default_address(self, user_id: uuid.UUID):
        """기존 기본 배송지를 해제"""
        await self.db.execute(
            update(Address)
            .where(Address.user_id == user_id, Address.is_default.is_(True))
            .values(is_default=False)
        )

    # ── AuthToken CRUD ──

    async def create_auth_token(self, token: AuthToken) -> AuthToken:
        self.db.add(token)
        await self.db.flush()
        return token

    async def get_auth_token(self, refresh_token: str) -> AuthToken | None:
        result = await self.db.execute(
            select(AuthToken).where(AuthToken.refresh_token == refresh_token)
        )
        return result.scalar_one_or_none()

    async def revoke_auth_token(self, refresh_token: str) -> bool:
        result = await self.db.execute(
            update(AuthToken)
            .where(AuthToken.refresh_token == refresh_token)
            .values(is_revoked=True)
        )
        await self.db.flush()
        return result.rowcount > 0
