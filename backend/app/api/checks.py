"""API: запуск проверок сметы и просмотр протокола ошибок."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.validators.xsd_check import run_xsd_checks
from app.validators.cross_check import run_cross_checks
from app.validators.norm_check import run_norm_checks
from app.models.tables import Project, CheckResult

router = APIRouter()


@router.post("/run/{project_id}")
async def run_all_checks(project_id: str, session: AsyncSession = Depends(get_session)):
    project = await session.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Проект не найден")

    results: list[CheckResult] = []
    results.extend(await run_xsd_checks(project, session))
    results.extend(await run_cross_checks(project, session))
    results.extend(await run_norm_checks(project, session))

    summary = {
        "critical": sum(1 for r in results if r.severity == "critical"),
        "warning": sum(1 for r in results if r.severity == "warning"),
        "info": sum(1 for r in results if r.severity == "info"),
        "total": len(results),
    }
    return {"summary": summary, "results": results}


@router.get("/{project_id}")
async def get_results(project_id: str, session: AsyncSession = Depends(get_session)):
    from sqlalchemy import select
    result = await session.execute(
        select(CheckResult).where(CheckResult.project_id == project_id).order_by(CheckResult.created_at.desc())
    )
    return {"results": result.scalars().all()}
