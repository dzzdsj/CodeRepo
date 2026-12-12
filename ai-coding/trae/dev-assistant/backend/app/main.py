from contextlib import asynccontextmanager
from time import monotonic

import uvicorn
from fastapi import FastAPI, Request

import app.models  # noqa: F401
from app.api.router import api_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import setup_logging
from app.core.metrics import metrics_registry
from app.core.ratelimit import RateLimitMiddleware
from app.core.security import hash_password
from app.core.trace import TraceIdMiddleware
from app.db.base import Base
from app.db.session import SessionLocal, get_engine
from app.models.user import User
from app.schemas.auth import UserCreate
from app.services import scheduler_service
from app.services.auth_service import create_user, get_user_by_username


def ensure_initial_admin() -> None:
    settings = get_settings()
    if not settings.initial_admin_username or not settings.initial_admin_password:
        return
    db = SessionLocal(bind=get_engine())
    try:
        if get_user_by_username(db, settings.initial_admin_username) is None:
            create_user(
                db,
                UserCreate(
                    username=settings.initial_admin_username,
                    password=settings.initial_admin_password,
                    role="admin",
                ),
            )
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=get_engine())
    ensure_initial_admin()
    scheduler_service.start_scheduler()
    try:
        yield
    finally:
        scheduler_service.stop_scheduler()


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging()
    application = FastAPI(title=settings.name, version=settings.version, lifespan=lifespan)

    @application.middleware("http")
    async def collect_metrics(request: Request, call_next):  # noqa: ANN001, ANN202
        started = monotonic()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = request.scope.get("route")
            path = getattr(route, "path", "unmatched")
            if path != "/api/v1/metrics":
                metrics_registry.observe(
                    request.method, path, status, monotonic() - started
                )

    # user_middleware 顺序：[metrics, ratelimit, trace]；Starlette 倒序包裹，
    # 因此实际请求链路为 trace → ratelimit → metrics → endpoint。
    application.add_middleware(RateLimitMiddleware, settings=settings)
    application.add_middleware(TraceIdMiddleware)

    application.include_router(api_router, prefix="/api/v1")
    register_exception_handlers(application)
    return application


app = create_app()


def main() -> None:
    settings = get_settings()
    uvicorn.run(app, host=settings.server.host, port=settings.server.port)


if __name__ == "__main__":
    main()
