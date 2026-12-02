"""API: управление проектами и сметами."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.models.schemas import ProjectCreate, ProjectOut, PositionCreate, PositionOut
from app.models.tables import Project, Position

router = APIRouter()


@router.get("", response_model=list[ProjectOut])
async def list_projects(session: AsyncSession = Depends(get_session)):
    result = await session.execute(Project.__table__.select().order_by(Project.created_at.desc()))
    return result.scalars().all()


@router.post("", response_model=ProjectOut, status_code=201)
async def create_project(data: ProjectCreate, session: AsyncSession = Depends(get_session)):
    project = Project(**data.model_dump())
    session.add(project)
    await session.commit()
    await session.refresh(project)
    return project


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(project_id: str, session: AsyncSession = Depends(get_session)):
    project = await session.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Проект не найден")
    return project


@router.post("/{project_id}/positions", response_model=PositionOut, status_code=201)
async def add_position(project_id: str, data: PositionCreate, session: AsyncSession = Depends(get_session)):
    project = await session.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Проект не найден")
    pos = Position(**data.model_dump(), project_id=project_id)
    pos.recalculate_total()
    session.add(pos)
    await session.commit()
    await session.refresh(pos)
    return pos
