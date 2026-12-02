"""API: справочники ФСНБ, ТСН, индексы, НЦС."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_session
from app.models.tables import FsnbItem, Index, NcsItem

router = APIRouter()


@router.get("/fsnb")
async def search_fsnb(
    search: str = Query("", description="Поиск по шифру или наименованию"),
    chapter: int | None = Query(None, description="Фильтр по главе 1-12"),
    limit: int = Query(100, le=500),
    session: AsyncSession = Depends(get_session),
):
    q = select(FsnbItem).limit(limit)
    if search:
        q = q.where(FsnbItem.code.contains(search) | FsnbItem.name.contains(search))
    if chapter:
        q = q.where(FsnbItem.chapter == chapter)
    result = await session.execute(q)
    return result.scalars().all()


@router.get("/indices")
async def list_indices(region: str | None = None, session: AsyncSession = Depends(get_session)):
    q = select(Index)
    if region:
        q = q.where(Index.region == region)
    result = await session.execute(q)
    return result.scalars().all()


@router.get("/ncs")
async def search_ncs(search: str = "", session: AsyncSession = Depends(get_session)):
    q = select(NcsItem)
    if search:
        q = q.where(NcsItem.name.contains(search))
    result = await session.execute(q.limit(50))
    return result.scalars().all()
