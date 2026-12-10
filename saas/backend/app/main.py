import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.routes import auth, channels, devices, incidents
from app.core.config import get_settings
from app.core.logging import request_id_var, setup_logging
from app.db.session import SessionLocal, engine

log = logging.getLogger("netguard.api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    setup_logging()
    yield
    await engine.dispose()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title="VNPT-NetGuard API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=None if s.env == "prod" else "/api/docs",
        openapi_url=None if s.env == "prod" else "/api/openapi.json",
    )
    if s.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_methods=["*"],
                           allow_headers=["Authorization", "Content-Type"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        token = request_id_var.set(rid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error")
            response = JSONResponse({"detail": "Lỗi máy chủ", "request_id": rid}, status_code=500)
        response.headers["X-Request-ID"] = rid
        if request.url.path not in ("/healthz", "/readyz"):
            log.info("request", extra={"extra": {
                "method": request.method, "path": request.url.path, "status": response.status_code,
                "ms": round((time.perf_counter() - start) * 1000, 1)}})
        request_id_var.reset(token)
        return response

    for r in (auth.router, devices.router, incidents.router, channels.router):
        app.include_router(r, prefix="/api/v1")

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    async def readyz() -> JSONResponse:
        try:
            async with SessionLocal() as db:
                await db.execute(text("SELECT 1"))
            return JSONResponse({"status": "ready"})
        except Exception:
            return JSONResponse({"status": "db unavailable"}, status_code=503)

    return app


app = create_app()
