"""СметаЭксперт — FastAPI приложение для проверки строительных смет."""
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from app.core.config import settings
from app.core.database import init_db
from app.api import checks, dictionaries, projects
from app.services.fsnb_service import init_fsnb_db, init_fsnb2020_db
from app.services.indices_service import _ensure_indices_ready
from app.services.price_zone_service import get_price_zones_data
from app.validators.engine import warmup_xsd_schemas, get_available_rules


def _warmup_dictionaries_and_schemas() -> None:
    init_fsnb_db()
    init_fsnb2020_db()
    _ensure_indices_ready()
    get_price_zones_data()
    xsd_count = warmup_xsd_schemas()
    rules = get_available_rules()
    logger.info(f"Прогрев завершён: XSD-схем={xsd_count}, правил={len(rules)}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    projects.init_projects_db()
    settings.LOCAL_STORAGE_PATH.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(_warmup_dictionaries_and_schemas)
    yield



app = FastAPI(
    title="СметаЭксперт API",
    description="Единый движок парсинга и проверки сметной документации (.gge / .gsfx)",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(checks.router, prefix="/api/checks", tags=["checks"])
app.include_router(dictionaries.router, prefix="/api/dictionaries", tags=["dictionaries"])
app.include_router(projects.router, prefix="/api/projects", tags=["projects"])


@app.get("/health", tags=["system"])
async def health():
    return {"status": "ok", "version": "2.0.0"}

