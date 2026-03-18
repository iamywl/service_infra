"""
인증 관련 API 라우터
회원가입, 로그인, 토큰 갱신, 로그아웃 처리
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.events.publisher import publish_event
from src.models import get_db
from src.models.user import AuthToken
from src.repositories.user_repository import UserRepository
from src.schemas.user import (
    RefreshRequest,
    TokenResponse,
    UserCreate,
    UserLogin,
    UserResponse,
)
from src.services.auth_service import (
    create_access_token,
    create_refresh_token,
    decode_token,
    get_refresh_token_expiry,
    verify_password,
)
from src.services.user_service import UserService

router = APIRouter(prefix="/auth", tags=["인증"])


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="회원가입",
)
async def register(body: UserCreate, db: AsyncSession = Depends(get_db)):
    service = UserService(db)
    user = await service.create_user(body)

    # 도메인 이벤트 발행
    await publish_event(
        "user.created",
        {"user_id": str(user.id), "email": user.email, "name": user.name},
    )

    return user


@router.post("/login", response_model=TokenResponse, summary="로그인")
async def login(body: UserLogin, db: AsyncSession = Depends(get_db)):
    repo = UserRepository(db)
    user = await repo.get_by_email(body.email)

    if not user or not verify_password(body.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="이메일 또는 비밀번호가 올바르지 않습니다.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="비활성화된 계정입니다.",
        )

    access_token = create_access_token(user.id)
    refresh_token = create_refresh_token(user.id)

    # 리프레시 토큰을 DB 에 저장
    auth_token = AuthToken(
        user_id=user.id,
        refresh_token=refresh_token,
        expires_at=get_refresh_token_expiry(),
    )
    await repo.create_auth_token(auth_token)

    return TokenResponse(access_token=access_token, refresh_token=refresh_token)


@router.post("/refresh", response_model=TokenResponse, summary="토큰 갱신")
async def refresh(body: RefreshRequest, db: AsyncSession = Depends(get_db)):
    # 리프레시 토큰 디코딩
    token_data = decode_token(body.refresh_token)
    if not token_data or token_data.type != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="유효하지 않은 리프레시 토큰입니다.",
        )

    repo = UserRepository(db)
    auth_token = await repo.get_auth_token(body.refresh_token)

    if not auth_token or auth_token.is_revoked:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="만료되었거나 취소된 리프레시 토큰입니다.",
        )

    if auth_token.expires_at < datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="리프레시 토큰이 만료되었습니다.",
        )

    # 기존 토큰 폐기 후 새 토큰 쌍 발급 (rotation)
    await repo.revoke_auth_token(body.refresh_token)

    import uuid
    user_id = uuid.UUID(token_data.sub)

    new_access = create_access_token(user_id)
    new_refresh = create_refresh_token(user_id)

    new_auth_token = AuthToken(
        user_id=user_id,
        refresh_token=new_refresh,
        expires_at=get_refresh_token_expiry(),
    )
    await repo.create_auth_token(new_auth_token)

    return TokenResponse(access_token=new_access, refresh_token=new_refresh)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="로그아웃",
)
async def logout(body: RefreshRequest, db: AsyncSession = Depends(get_db)):
    repo = UserRepository(db)
    revoked = await repo.revoke_auth_token(body.refresh_token)
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="유효하지 않은 리프레시 토큰입니다.",
        )
