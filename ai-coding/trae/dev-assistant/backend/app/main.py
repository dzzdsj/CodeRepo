from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

import app.models  # noqa: F401
from app.api.router import api_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.security import hash_password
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
    application = FastAPI(title=settings.name, version=settings.version, lifespan=lifespan)
    application.include_router(api_router, prefix="/api/v1")
    register_exception_handlers(application)
    return application


app = create_app()


def main() -> None:
    settings = get_settings()
    uvicorn.run(app, host=settings.server.host, port=settings.server.port)


if __name__ == "__main__":
    main()
