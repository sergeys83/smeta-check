"""Pydantic-схемы для API."""
from datetime import datetime
from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    name: str = Field(..., max_length=500)
    code: str = Field(..., max_length=50)
    address: str | None = None
    stage: str = "Рабочая документация"
    region: str = "Москва"
    base_year: int = 2024
    vat_rate: float = 20.0


class ProjectOut(ProjectCreate):
    id: str
    created_at: datetime

    class Config:
        from_attributes = True


class PositionCreate(BaseModel):
    chapter: int = Field(..., ge=1, le=12)
    number: str
    fsnb_code: str | None = None
    name: str
    unit: str = "шт"
    quantity: float
    unit_cost: float
    overhead: float = 95.0
    profit: float = 65.0
    labor_cost: float | None = None
    machine_cost: float | None = None


class PositionOut(PositionCreate):
    id: str
    total: float

    class Config:
        from_attributes = True
