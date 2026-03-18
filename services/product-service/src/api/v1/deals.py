"""
딜(특가) API 라우터
로켓딜, 타임딜, 일일딜 조회
"""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import get_db
from src.schemas.product import DealResponse
from src.services.product_service import ProductService

router = APIRouter(prefix="/deals", tags=["딜/특가"])


@router.get("", response_model=list[DealResponse], summary="활성 딜 목록")
async def list_active_deals(db: AsyncSession = Depends(get_db)):
    """현재 진행 중인 딜(로켓딜, 타임딜 등) 목록을 반환"""
    service = ProductService(db)
    return await service.list_active_deals()


@router.get("/{deal_id}", response_model=DealResponse, summary="딜 상세 조회")
async def get_deal(deal_id: int, db: AsyncSession = Depends(get_db)):
    service = ProductService(db)
    return await service.get_deal(deal_id)
