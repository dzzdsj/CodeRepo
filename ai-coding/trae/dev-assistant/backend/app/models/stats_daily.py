from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, Integer, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class StatsDaily(Base):
    __tablename__ = "stats_daily"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stat_date: Mapped[date] = mapped_column(Date, nullable=False, unique=True, index=True)
    qa_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active_users: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    satisfaction: Mapped[float | None] = mapped_column(Float, nullable=True)
    unanswerable_cnt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    invoke_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    invoke_success_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
