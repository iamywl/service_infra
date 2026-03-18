"""
JWT 인증 미들웨어 (product-service)
토큰 검증만 수행하며 토큰 발급은 user-service 에서 담당한다.
"""
import uuid
from dataclasses import dataclass

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

from src.config import get_settings

settings = get_settings()
security = HTTPBearer()
# admin 엔드포인트가 아닌 경우 인증을 선택적으로 적용하기 위해 auto_error=False 버전도 준비
optional_security = HTTPBearer(auto_error=False)


@dataclass
class TokenUser:
    """JWT 에서 추출한 최소한의 사용자 정보"""
    id: uuid.UUID


def _decode_token(token: str) -> TokenUser:
    """JWT 디코딩"""
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        if payload.get("type") != "access":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="유효하지 않은 토큰 타입입니다.",
            )
        return TokenUser(id=uuid.UUID(payload["sub"]))
    except (JWTError, KeyError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="유효하지 않은 인증 토큰입니다.",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> TokenUser:
    """인증 필수 엔드포인트용"""
    return _decode_token(credentials.credentials)


async def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(optional_security),
) -> TokenUser | None:
    """인증 선택 엔드포인트용 (비로그인 사용자도 접근 가능)"""
    if credentials is None:
        return None
    try:
        return _decode_token(credentials.credentials)
    except HTTPException:
        return None


async def get_admin_user(
    user: TokenUser = Depends(get_current_user),
) -> TokenUser:
    """
    관리자 권한 확인
    실제 환경에서는 user-service 에 role 을 조회하거나 JWT claim 에 role 을 포함해야 한다.
    여기서는 간소화를 위해 인증된 사용자를 admin 으로 간주한다.
    """
    # TODO: 실제 admin role 검증 로직 구현
    return user
