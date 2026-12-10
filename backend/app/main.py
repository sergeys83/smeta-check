"""СметаЭксперт — FastAPI приложение для проверки строительных смет.

Запуск (разработка):
    uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

Запуск (продакшн):
    gunicorn app.main:app -w 4 -k uvicorn.workers.UvicornWorker -b 0.0.0.0:8000
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.api import checks, dictionaries, projects

app = FastAPI(
    title="СметаЭксперт API",
    description="Единый движок парсинга и проверки сметной документации (.gge / .gsfx)",
    version="2.0.0",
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
