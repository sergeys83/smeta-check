"""SQLAlchemy-модели таблиц БД."""
from datetime import datetime
from sqlalchemy import String, Integer, Float, Text, ForeignKey, DateTime, Boolean
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(500))
    code: Mapped[str] = mapped_column(String(50))
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    stage: Mapped[str] = mapped_column(String(100), default="Рабочая документация")
    region: Mapped[str] = mapped_column(String(100), default="Москва")
    base_year: Mapped[int] = mapped_column(Integer, default=2024)
    vat_rate: Mapped[float] = mapped_column(Float, default=20.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    positions: Mapped[list["Position"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    check_results: Mapped[list["CheckResult"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    imports: Mapped[list["ImportFile"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class Position(Base):
    __tablename__ = "positions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    chapter: Mapped[int] = mapped_column(Integer)
    number: Mapped[str] = mapped_column(String(50))
    fsnb_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    name: Mapped[str] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(String(20))
    quantity: Mapped[float] = mapped_column(Float)
    unit_cost: Mapped[float] = mapped_column(Float)
    overhead: Mapped[float] = mapped_column(Float, default=95.0)
    profit: Mapped[float] = mapped_column(Float, default=65.0)
    total: Mapped[float] = mapped_column(Float, default=0)
    labor_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    machine_cost: Mapped[float | None] = mapped_column(Float, nullable=True)

    project: Mapped["Project"] = relationship(back_populates="positions")

    def recalculate_total(self):
        self.total = self.quantity * self.unit_cost * (1 + self.overhead / 100) * (1 + self.profit / 100)


class FsnbItem(Base):
    __tablename__ = "fsnb_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    chapter: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(String(20))
    base_cost: Mapped[float] = mapped_column(Float)
    labor_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    machine_cost: Mapped[float | None] = mapped_column(Float, nullable=True)


class CheckRule(Base):
    __tablename__ = "check_rules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(10), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(20))  # critical | warning | info
    chapter: Mapped[int | None] = mapped_column(Integer, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class CheckResult(Base):
    __tablename__ = "check_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    rule_id: Mapped[str] = mapped_column(ForeignKey("check_rules.id"))
    position_id: Mapped[str | None] = mapped_column(ForeignKey("positions.id", ondelete="CASCADE"), nullable=True)
    message: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    project: Mapped["Project"] = relationship(back_populates="check_results")


class ImportFile(Base):
    __tablename__ = "import_files"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(255))
    format: Mapped[str] = mapped_column(String(10))
    size: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default="parsed")
    rows_imported: Mapped[int] = mapped_column(Integer, default=0)
    s3_key: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    project: Mapped["Project"] = relationship(back_populates="imports")


class Index(Base):
    __tablename__ = "indices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    region: Mapped[str] = mapped_column(String(100), index=True)
    period: Mapped[str] = mapped_column(String(20))  # YYYY-MM
    chapter: Mapped[int] = mapped_column(Integer)
    value: Mapped[float] = mapped_column(Float)


class NcsItem(Base):
    __tablename__ = "ncs_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(String(20))
    price: Mapped[float] = mapped_column(Float)
