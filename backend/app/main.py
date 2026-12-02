"""СметаЭксперт — FastAPI приложение для проверки строительных смет.

Запуск (разработка):
    uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

Запуск (продакшн):
    gunicorn app.main:app -w 4 -k uvicorn.workers.UvicornWorker -b 0.0.0.0:8000
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.database import init_db
from app.core.storage import init_minio
from app.api import projects, files, dictionaries, checks


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Инициализация при старте: БД, MinIO-бакеты, справочники."""
    await init_db()
    await init_minio()
    yield


app = FastAPI(
    title="СметаЭксперт API",
    description="Бэкенд для проверки строительных смет: импорт GGE/Excel/PDF, "
                "форматно-логический контроль по XSD, сверка с ФСНБ/ТСН/индексами",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(projects.router, prefix="/api/projects", tags=["projects"])
app.include_router(files.router, prefix="/api/files", tags=["files"])
app.include_router(dictionaries.router, prefix="/api/dictionaries", tags=["dictionaries"])
app.include_router(checks.router, prefix="/api/checks", tags=["checks"])


@app.get("/health", tags=["system"])
async def health():
    return {"status": "ok", "version": "1.0.0"}
