"""СметаЭксперт — FastAPI приложение для проверки строительных смет."""
import asyncio
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from fastapi.security.utils import get_authorization_scheme_param
from fastapi.openapi.docs import get_swagger_ui_html, get_redoc_html
from loguru import logger

from app.core.config import settings
from app.core.database import init_db
from app.api import admin, auth, checks, dictionaries, projects
from app.api.deps import require_admin
from app.core import guests, users_db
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


async def _guest_cleanup_loop(interval_seconds: int = 1800) -> None:
    """Каждые 30 минут удаляет гостей и их проекты старше GUEST_TTL_HOURS (12 ч)."""
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await asyncio.to_thread(guests.cleanup_expired_guests)
        except Exception:
            logger.exception("Фоновая очистка гостей не удалась")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    users_db.init_users_db()
    projects.init_projects_db()
    _assign_legacy_projects_to_admin()
    # Гостевой режим: разовая очистка просроченных гостей при старте
    # и периодическая очистка каждые 30 минут, пока сервер работает.
    try:
        removed = await asyncio.to_thread(guests.cleanup_expired_guests)
        if removed:
            logger.info(f"При старте удалено просроченных гостей: {removed}")
    except Exception:
        logger.exception("Не удалось очистить просроченных гостей при старте")
    cleanup_task = asyncio.create_task(_guest_cleanup_loop())
    settings.LOCAL_STORAGE_PATH.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(_warmup_dictionaries_and_schemas)
    yield
    cleanup_task.cancel()



app = FastAPI(
    title="СметаЭксперт API",
    description="Единый движок парсинга и проверки сметной документации (.gge / .gsfx)",
    version="2.0.0",
    lifespan=lifespan,
    # Swagger/OpenAPI закрыт от общего доступа: публичные /docs /redoc
    # /openapi.json отключены, ниже — аналоги только для администратора.
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


def _assign_legacy_projects_to_admin() -> None:
    """Проекты, созданные до внедрения авторизации (owner_id IS NULL),
    закрепляются за первым администратором."""
    users_db_path = Path(settings.PROJECTS_DB_PATH).parent / "users.db"
    ucon = sqlite3.connect(str(users_db_path))
    pcon = sqlite3.connect(str(settings.PROJECTS_DB_PATH))
    try:
        admin = ucon.execute(
            "SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1"
        ).fetchone()
        if admin:
            cur = pcon.execute(
                "UPDATE projects SET owner_id=? WHERE owner_id IS NULL", (admin[0],)
            )
            if cur.rowcount:
                pcon.commit()
                logger.info(f"Проекты без владельца ({cur.rowcount}) закреплены за админом id={admin[0]}")
    finally:
        ucon.close()
        pcon.close()


@app.get("/openapi.json", include_in_schema=False)
async def openapi_json(admin=Depends(require_admin)):
    return JSONResponse(
        get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
        )
    )


@app.get("/docs", include_in_schema=False)
async def swagger_docs(admin=Depends(require_admin)):
    return get_swagger_ui_html(openapi_url="/openapi.json", title=app.title)


@app.get("/redoc", include_in_schema=False)
async def redoc_docs(admin=Depends(require_admin)):
    return get_redoc_html(openapi_url="/openapi.json", title=app.title)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(admin.router, prefix="/api/admin", tags=["admin"])
app.include_router(checks.router, prefix="/api/checks", tags=["checks"])
app.include_router(dictionaries.router, prefix="/api/dictionaries", tags=["dictionaries"])
app.include_router(projects.router, prefix="/api/projects", tags=["projects"])


@app.get("/health", tags=["system"])
async def health():
    return {"status": "ok", "version": "2.0.0"}

