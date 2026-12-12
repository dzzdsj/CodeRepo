from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BusinessException
from app.models.feedback import Feedback
from app.models.message import Message
from app.models.proxy_audit import ProxyAudit
from app.models.session import ChatSession
from app.models.stats_daily import StatsDaily
from app.models.unanswerable import UnanswerablePool


def day_window(stat_date: date, timezone_name: str) -> tuple[datetime, datetime]:
    """把统计日按配置时区换算为 UTC naive 区间，与数据库存储口径一致。"""
    tz = ZoneInfo(timezone_name)
    start = datetime.combine(stat_date, time.min, tzinfo=tz).astimezone(UTC)
    end = datetime.combine(stat_date, time.max, tzinfo=tz).astimezone(UTC)
    return start.replace(tzinfo=None), end.replace(tzinfo=None)


def _count(db: Session, stmt) -> int:  # noqa: ANN001
    return int(db.execute(stmt).scalar_one())


def aggregate_day(db: Session, settings: Settings, stat_date: date) -> StatsDaily:
    start, end = day_window(stat_date, settings.scheduler.timezone)
    in_window = (Message.created_at >= start, Message.created_at <= end)

    qa_count = _count(
        db,
        select(func.count())
        .select_from(Message)
        .where(Message.role == "user", *in_window),
    )
    active_users = _count(
        db,
        select(func.count(func.distinct(ChatSession.user_id)))
        .select_from(Message)
        .join(ChatSession, ChatSession.id == Message.session_id)
        .where(*in_window),
    )

    feedback_rows = db.execute(
        select(Feedback.type, func.count())
        .where(Feedback.created_at >= start, Feedback.created_at <= end)
        .group_by(Feedback.type)
    ).all()
    feedback_counts = {feedback_type: count for feedback_type, count in feedback_rows}
    up_count = feedback_counts.get("up", 0)
    down_count = feedback_counts.get("down", 0)
    feedback_total = up_count + down_count
    satisfaction = round(up_count / feedback_total, 4) if feedback_total else None

    unanswerable_cnt = _count(
        db,
        select(func.count())
        .select_from(UnanswerablePool)
        .where(
            UnanswerablePool.created_at >= start,
            UnanswerablePool.created_at <= end,
        ),
    )

    invoke_count = _count(
        db,
        select(func.count())
        .select_from(ProxyAudit)
        .where(ProxyAudit.created_at >= start, ProxyAudit.created_at <= end),
    )
    invoke_success = _count(
        db,
        select(func.count())
        .select_from(ProxyAudit)
        .where(
            ProxyAudit.created_at >= start,
            ProxyAudit.created_at <= end,
            ProxyAudit.resp_status >= 200,
            ProxyAudit.resp_status < 300,
        ),
    )
    invoke_success_rate = (
        round(invoke_success / invoke_count, 4) if invoke_count else None
    )

    item = db.execute(
        select(StatsDaily).where(StatsDaily.stat_date == stat_date)
    ).scalar_one_or_none()
    if item is None:
        item = StatsDaily(stat_date=stat_date)
        db.add(item)

    item.qa_count = qa_count
    item.active_users = active_users
    item.satisfaction = satisfaction
    item.unanswerable_cnt = unanswerable_cnt
    item.invoke_count = invoke_count
    item.invoke_success_rate = invoke_success_rate
    db.commit()
    db.refresh(item)
    return item


def aggregate_and_store(
    db: Session, settings: Settings, stat_date: date | None = None
) -> StatsDaily:
    """默认聚合调度时区下的昨天，支持手动指定日期回补。"""
    if stat_date is None:
        today = datetime.now(ZoneInfo(settings.scheduler.timezone)).date()
        stat_date = today - timedelta(days=1)
    return aggregate_day(db, settings, stat_date)


def overview(
    db: Session,
    settings: Settings,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict:
    """概览指标：默认最近 7 天（截至昨天），含趋势、未命中 TopN 与失败接口 TopN。"""
    if end_date is None:
        end_date = datetime.now(ZoneInfo(settings.scheduler.timezone)).date() - timedelta(
            days=1
        )
    if start_date is None:
        start_date = end_date - timedelta(days=6)
    if start_date > end_date:
        raise BusinessException(
            "开始日期不能晚于结束日期", code=40001, status_code=400
        )

    start, _ = day_window(start_date, settings.scheduler.timezone)
    _, end = day_window(end_date, settings.scheduler.timezone)

    qa_count = _count(
        db,
        select(func.count())
        .select_from(Message)
        .where(
            Message.role == "user",
            Message.created_at >= start,
            Message.created_at <= end,
        ),
    )
    active_users = _count(
        db,
        select(func.count(func.distinct(ChatSession.user_id)))
        .select_from(Message)
        .join(ChatSession, ChatSession.id == Message.session_id)
        .where(Message.created_at >= start, Message.created_at <= end),
    )

    feedback_rows = db.execute(
        select(Feedback.type, func.count())
        .where(Feedback.created_at >= start, Feedback.created_at <= end)
        .group_by(Feedback.type)
    ).all()
    feedback_counts = {feedback_type: count for feedback_type, count in feedback_rows}
    up_count = feedback_counts.get("up", 0)
    down_count = feedback_counts.get("down", 0)
    feedback_total = up_count + down_count
    satisfaction = round(up_count / feedback_total, 4) if feedback_total else None

    unanswerable_cnt = _count(
        db,
        select(func.count())
        .select_from(UnanswerablePool)
        .where(
            UnanswerablePool.created_at >= start,
            UnanswerablePool.created_at <= end,
        ),
    )
    invoke_count = _count(
        db,
        select(func.count())
        .select_from(ProxyAudit)
        .where(ProxyAudit.created_at >= start, ProxyAudit.created_at <= end),
    )
    invoke_success = _count(
        db,
        select(func.count())
        .select_from(ProxyAudit)
        .where(
            ProxyAudit.created_at >= start,
            ProxyAudit.created_at <= end,
            ProxyAudit.resp_status >= 200,
            ProxyAudit.resp_status < 300,
        ),
    )
    invoke_success_rate = (
        round(invoke_success / invoke_count, 4) if invoke_count else None
    )

    trend_rows = (
        db.execute(
            select(StatsDaily)
            .where(
                StatsDaily.stat_date >= start_date,
                StatsDaily.stat_date <= end_date,
            )
            .order_by(StatsDaily.stat_date.asc())
        )
        .scalars()
        .all()
    )

    unanswerable_top = db.execute(
        select(UnanswerablePool.question, func.count().label("cnt"))
        .where(
            UnanswerablePool.created_at >= start,
            UnanswerablePool.created_at <= end,
        )
        .group_by(UnanswerablePool.question)
        .order_by(func.count().desc())
        .limit(5)
    ).all()

    failed_rows = db.execute(
        select(
            ProxyAudit.method,
            ProxyAudit.path,
            func.count().label("cnt"),
            func.max(ProxyAudit.resp_status),
        )
        .where(
            ProxyAudit.created_at >= start,
            ProxyAudit.created_at <= end,
            or_(ProxyAudit.resp_status >= 400, ProxyAudit.resp_status.is_(None)),
        )
        .group_by(ProxyAudit.method, ProxyAudit.path)
        .order_by(func.count().desc())
        .limit(5)
    ).all()

    return {
        "start_date": start_date,
        "end_date": end_date,
        "totals": {
            "qa_count": qa_count,
            "active_users": active_users,
            "satisfaction": satisfaction,
            "unanswerable_cnt": unanswerable_cnt,
            "invoke_count": invoke_count,
            "invoke_success_rate": invoke_success_rate,
        },
        "trend": [
            {
                "stat_date": row.stat_date,
                "qa_count": row.qa_count,
                "active_users": row.active_users,
                "unanswerable_cnt": row.unanswerable_cnt,
                "invoke_count": row.invoke_count,
                "satisfaction": row.satisfaction,
            }
            for row in trend_rows
        ],
        "unanswerable_top": [
            {"question": question, "count": count}
            for question, count in unanswerable_top
        ],
        "failed_endpoints": [
            {"method": method, "path": path, "count": count, "last_status": status}
            for method, path, count, status in failed_rows
        ],
    }
