from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BusinessException
from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.schemas.auth import UserCreate


def get_user_by_username(db: Session, username: str) -> User | None:
    return db.execute(select(User).where(User.username == username)).scalar_one_or_none()


def authenticate_user(db: Session, username: str, password: str) -> User | None:
    user = get_user_by_username(db, username)
    if user is None or user.status != "active":
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def issue_token(user: User, settings: Settings) -> str:
    return create_access_token(user, settings)


def list_users(db: Session) -> list[User]:
    return db.execute(select(User).order_by(User.id)).scalars().all()


def create_user(db: Session, data: UserCreate) -> User:
    if get_user_by_username(db, data.username) is not None:
        raise BusinessException("用户名已存在", code=40901, status_code=409)
    user = User(
        username=data.username,
        password_hash=hash_password(data.password),
        role=data.role,
        status="active",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def update_user_status(db: Session, user_id: int, status: str) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise BusinessException("用户不存在", code=40401, status_code=404)
    user.status = status
    db.commit()
    db.refresh(user)
    return user


def reset_user_password(db: Session, user_id: int, password: str | None) -> tuple[User, str]:
    user = db.get(User, user_id)
    if user is None:
        raise BusinessException("用户不存在", code=40401, status_code=404)
    new_password = password or secrets_password()
    user.password_hash = hash_password(new_password)
    db.commit()
    db.refresh(user)
    return user, new_password


def secrets_password() -> str:
    import secrets

    return secrets.token_urlsafe(12)
