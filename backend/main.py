"""Point d'entrée FastAPI : uvicorn backend.main:app --reload"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api import admin, auth, payments, requests, survey
from backend.core.config import settings, validate_settings
from backend.db import create_schema, init_engine


def create_app() -> FastAPI:
    validate_settings(settings)
    init_engine(settings.database_url)
    create_schema(settings.payment_env)
    app = FastAPI(title="ENSPY FINANCE CONNECT API", version="1.0.0",
                  description="API sécurisée du portail financier de l'ENSPY (prototype académique).")
    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                           allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def security_headers(request, call_next):
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if settings.payment_env == "production":
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return resp

    for r in (auth.router, payments.router, requests.router, survey.router, admin.router):
        app.include_router(r, prefix="/api")

    @app.get("/health")
    def health():
        return {"status": "ok", "environment": settings.payment_env}

    return app


app = create_app()
