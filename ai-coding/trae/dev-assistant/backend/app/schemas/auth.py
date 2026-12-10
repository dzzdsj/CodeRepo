from typing import Literal

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)


class UserResponse(BaseModel):
    id: int
    username: str
    role: str
    status: str


class LoginResponse(BaseModel):
    token_type: str = "bearer"
    access_token: str
    user: UserResponse


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    role: Literal["admin", "user"] = "user"


class UserStatusUpdate(BaseModel):
    status: Literal["active", "disabled"]


class PasswordResetRequest(BaseModel):
    password: str | None = Field(default=None, min_length=8, max_length=128)
