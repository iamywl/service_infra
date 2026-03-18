"""
알림 설정 API 엔드포인트
"""
import uuid

import structlog
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import get_db
from src.schemas.notification import PreferenceResponse, PreferenceUpdate
from src.services.notification_service import NotificationService

logger = structlog.get_logger()
router = APIRouter(prefix="/notifications/preferences", tags=["notification-preferences"])


@router.get("", response_model=PreferenceResponse)
async def get_preferences(
    user_id: uuid.UUID = Query(..., description="사용자 ID"),
    db: AsyncSession = Depends(get_db),
):
    """알림 설정 조회"""
    service = NotificationService(db)
    return await service.get_preference(user_id)


@router.put("", response_model=PreferenceResponse)
async def update_preferences(
    data: PreferenceUpdate,
    user_id: uuid.UUID = Query(..., description="사용자 ID"),
    db: AsyncSession = Depends(get_db),
):
    """알림 설정 변경"""
    service = NotificationService(db)
    return await service.update_preference(user_id, data)
