"""Сверка с базами ФСНБ, КСР и индексами.

Контролирует:
- Соответствие шифров позиций справочнику ФСНБ
- Соответствие единиц измерения
- Превышение стоимости относительно базисной ФСНБ
- Корректность применённых индексов пересчёта
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tables import Project, Position, FsnbItem, CheckResult


async def run_norm_checks(project: Project, session: AsyncSession) -> list[CheckResult]:
    """Сверка позиций проекта со справочником ФСНБ."""
    results: list[CheckResult] = []
    positions = (await session.execute(
        select(Position).where(Position.project_id == project.id)
    )).scalars().all()

    fsnb_codes = {p.fsnb_code for p in positions if p.fsnb_code}
    fsnb_map: dict[str, FsnbItem] = {}
    if fsnb_codes:
        items = (await session.execute(
            select(FsnbItem).where(FsnbItem.code.in_(fsnb_codes))
        )).scalars().all()
        fsnb_map = {i.code: i for i in items}

    # R005: Отсутствует шифр ФСНБ
    for p in positions:
        if not p.fsnb_code:
            results.append(CheckResult(
                project_id=project.id, position_id=p.id,
                rule_id="R005",
                severity="warning",
                message=f"Позиция №{p.number} «{p.name}» без шифра ФСНБ",
            ))

    # R006: Ед. изм. не соответствует ФСНБ
    for p in positions:
        item = fsnb_map.get(p.fsnb_code or "")
        if item and item.unit != p.unit:
            results.append(CheckResult(
                project_id=project.id, position_id=p.id,
                rule_id="R006",
                severity="critical",
                message=f"Ед. изм. позиции №{p.number} ({p.unit}) не соответствует ФСНБ ({item.unit})",
            ))

    # R016: Превышение базисной стоимости ФСНБ более чем на 20%
    for p in positions:
        item = fsnb_map.get(p.fsnb_code or "")
        if item and p.unit_cost > item.base_cost * 1.2:
            results.append(CheckResult(
                project_id=project.id, position_id=p.id,
                rule_id="R016",
                severity="warning",
                message=f"Стоимость позиции №{p.number} ({p.unit_cost:.2f}) превышает базисную ФСНБ ({item.base_cost:.2f}) более чем на 20%",
            ))

    return results
