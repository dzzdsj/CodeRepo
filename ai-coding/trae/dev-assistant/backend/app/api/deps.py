from typing import Annotated

import jwt
from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import BusinessException
from app.core.security import decode_token
from app.db.session import get_db
from app.models.user import User


def extract_token(authorization: str | None) -> str:
    if not authorization:
        raise BusinessException("未登录", code=40101, status_code=401)
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        raise BusinessException("无效 token", code=40101, status_code=401)
    return parts[1]


def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    token = extract_token(authorization)
    try:
        payload = decode_token(token, settings)
    except jwt.ExpiredSignatureError as exc:
        raise BusinessException("token 已过期", code=40102, status_code=401) from exc
    except jwt.InvalidTokenError as exc:
        raise BusinessException("无效 token", code=40101, status_code=401) from exc

    user_id = payload.get("sub")
    if user_id is None:
        raise BusinessException("无效 token", code=40101, status_code=401)

    user = db.get(User, int(user_id))
    if user is None or user.status != "active":
        raise BusinessException("账号不可用", code=40101, status_code=401)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_admin(current_user: CurrentUser) -> User:
    if current_user.role != "admin":
        raise BusinessException("无权限", code=40301, status_code=403)
    return current_user
