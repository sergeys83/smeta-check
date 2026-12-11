"""СметаЭксперт — FastAPI приложение для проверки строительных смет."""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.database import init_db
from app.api import checks, dictionaries, projects


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    projects.init_projects_db()
    settings.LOCAL_STORAGE_PATH.mkdir(parents=True, exist_ok=True)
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

