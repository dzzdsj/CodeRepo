from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, require_admin
from app.core.config import Settings, get_settings
from app.core.errors import BusinessException
from app.db.session import get_db
from app.schemas.auth import (
    LoginRequest,
    LoginResponse,
    PasswordResetRequest,
    UserCreate,
    UserResponse,
    UserStatusUpdate,
)
from app.schemas.common import ApiResponse
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=ApiResponse[LoginResponse])
def login(
    payload: LoginRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[LoginResponse]:
    user = auth_service.authenticate_user(db, payload.username, payload.password)
    if user is None:
        raise BusinessException("用户名或密码错误", code=40101, status_code=401)
    token = auth_service.issue_token(user, settings)
    return ApiResponse(
        data=LoginResponse(
            access_token=token,
            user=UserResponse(
                id=user.id, username=user.username, role=user.role, status=user.status
            ),
        )
    )


@router.get("/me", response_model=ApiResponse[UserResponse])
def me(current_user: CurrentUser) -> ApiResponse[UserResponse]:
    return ApiResponse(
        data=UserResponse(
            id=current_user.id,
            username=current_user.username,
            role=current_user.role,
            status=current_user.status,
        )
    )


@router.get("/users", response_model=ApiResponse[list[UserResponse]])
def list_users(
    current_user: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[list[UserResponse]]:
    users = auth_service.list_users(db)
    return ApiResponse(
        data=[
            UserResponse(id=u.id, username=u.username, role=u.role, status=u.status)
            for u in users
        ]
    )


@router.post("/users", response_model=ApiResponse[UserResponse], status_code=201)
def create_user(
    payload: UserCreate,
    current_user: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[UserResponse]:
    user = auth_service.create_user(db, payload)
    return ApiResponse(
        data=UserResponse(id=user.id, username=user.username, role=user.role, status=user.status)
    )


@router.patch("/users/{user_id}/status", response_model=ApiResponse[UserResponse])
def update_user_status(
    user_id: int,
    payload: UserStatusUpdate,
    current_user: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[UserResponse]:
    user = auth_service.update_user_status(db, user_id, payload.status)
    return ApiResponse(
        data=UserResponse(id=user.id, username=user.username, role=user.role, status=user.status)
    )


@router.post("/users/{user_id}/reset-password", response_model=ApiResponse[dict])
def reset_password(
    user_id: int,
    payload: PasswordResetRequest,
    current_user: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[dict]:
    user, new_password = auth_service.reset_user_password(db, user_id, payload.password)
    return ApiResponse(data={"id": user.id, "username": user.username, "password": new_password})
