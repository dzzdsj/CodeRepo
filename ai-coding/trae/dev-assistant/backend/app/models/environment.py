from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Environment(Base):
    __tablename__ = "environments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    credential_encrypted: Mapped[str] = mapped_column(Text, nullable=False, default="")
    credential_nonce: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    allow_methods: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=lambda: ["GET"]
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


def allow_methods_of(environment: Environment) -> list[str]:
    methods: Any = environment.allow_methods or ["GET"]
    return [str(method).upper() for method in methods]
