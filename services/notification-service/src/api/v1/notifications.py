"""
알림 API 엔드포인트
"""
import uuid

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import get_db
from src.schemas.notification import (
    NotificationListResponse,
    UnreadCountResponse,
)
from src.services.notification_service import NotificationService

logger = structlog.get_logger()
router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=NotificationListResponse)
async def get_notifications(
    user_id: uuid.UUID = Query(..., description="사용자 ID"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """알림 목록 조회"""
    service = NotificationService(db)
    return await service.get_notifications(user_id, page, size)


@router.put("/{notification_id}/read")
async def mark_as_read(
    notification_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """알림 읽음 처리"""
    service = NotificationService(db)
    success = await service.mark_as_read(notification_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="알림을 찾을 수 없습니다",
        )
    return {"message": "읽음 처리되었습니다"}


@router.put("/read-all")
async def mark_all_as_read(
    user_id: uuid.UUID = Query(..., description="사용자 ID"),
    db: AsyncSession = Depends(get_db),
):
    """전체 읽음 처리"""
    service = NotificationService(db)
    count = await service.mark_all_as_read(user_id)
    return {"message": f"{count}개의 알림이 읽음 처리되었습니다", "count": count}


@router.get("/unread-count", response_model=UnreadCountResponse)
async def get_unread_count(
    user_id: uuid.UUID = Query(..., description="사용자 ID"),
    db: AsyncSession = Depends(get_db),
):
    """읽지 않은 알림 개수"""
    service = NotificationService(db)
    count = await service.get_unread_count(user_id)
    return UnreadCountResponse(count=count)
