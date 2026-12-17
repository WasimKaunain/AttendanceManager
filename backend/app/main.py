from app.core.config import load_environment
load_environment()

import os
from fastapi import FastAPI
from app.api import auth, projects, sites, workers, attendance, shifts, dashboard, audit_logs, geocode, users, mobile, reports, media_repository,timezone,diagnostics
from fastapi.middleware.cors import CORSMiddleware


def _is_docs_enabled() -> bool:
    env = (os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or "").strip().lower()
    if env in {"production", "prod"}:
        return False
    explicit = os.getenv("ENABLE_DOCS", "").strip().lower()
    if explicit == "true":
        return True
    if explicit == "false":
        return False
    return env in {"development", "dev", "local"}



def create_app() -> FastAPI:
    docs_enabled = _is_docs_enabled()
    root_path = os.getenv("ROOT_PATH", "").rstrip("/")

    application = FastAPI(
        title="Attendance Manager API",
        root_path=root_path,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    return application


app = create_app()

_default_cors_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    "http://localhost:3000",
    "https://app.aintsol.com",
]
_cors_env = os.getenv("CORS_ORIGINS", "").strip()
_allow_origins = (
    [origin.strip() for origin in _cors_env.split(",") if origin.strip()]
    if _cors_env
    else _default_cors_origins
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(auth.router)
app.include_router(projects.router)
app.include_router(sites.router)
app.include_router(workers.router)  
app.include_router(attendance.router)
app.include_router(shifts.router)
app.include_router(dashboard.router)
app.include_router(audit_logs.router)
app.include_router(geocode.router)  
app.include_router(users.router)  
app.include_router(mobile.router)
app.include_router(reports.router)
app.include_router(media_repository.router)
app.include_router(timezone.router)
app.include_router(diagnostics.router)

@app.get("/")
def health():
    return {"status": "ok"}
