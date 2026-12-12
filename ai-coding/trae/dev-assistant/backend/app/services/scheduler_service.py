import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal, get_engine
from app.services import knowledge_source_service, stats_service, vector_reconcile_service
from app.services.sync_service import sync_source

logger = logging.getLogger(__name__)

SYNC_JOB_ID = "daily-knowledge-sync"
STATS_JOB_ID = "daily-stats-aggregate"

_scheduler: BackgroundScheduler | None = None


def sync_all_active_sources() -> None:
    settings = get_settings()
    db = SessionLocal(bind=get_engine())
    try:
        sources = knowledge_source_service.list_sources(db, status="active")
        for source in sources:
            try:
                log = sync_source(db, source.id, settings)
                logger.info(
                    "定时同步完成 source_id=%s status=%s success=%s fail=%s skipped=%s",
                    source.id,
                    log.status,
                    log.success_cnt,
                    log.fail_cnt,
                    log.skipped_cnt,
                )
            except Exception:
                logger.exception("定时同步知识源失败 source_id=%s", source.id)

        try:
            result = vector_reconcile_service.reconcile_vectors(db, settings)
            logger.info(
                "向量对账完成 retried=%s recovered=%s failed=%s orphans=%s",
                result.retried_cnt,
                result.recovered_cnt,
                result.fail_cnt,
                result.orphan_removed,
            )
        except Exception:
            logger.exception("向量对账任务失败")
    finally:
        db.close()


def aggregate_daily_stats() -> None:
    settings = get_settings()
    db = SessionLocal(bind=get_engine())
    try:
        item = stats_service.aggregate_and_store(db, settings)
        logger.info(
            "统计聚合完成 date=%s qa=%s active=%s satisfaction=%s unanswerable=%s invoke=%s",
            item.stat_date,
            item.qa_count,
            item.active_users,
            item.satisfaction,
            item.unanswerable_cnt,
            item.invoke_count,
        )
    except Exception:
        logger.exception("统计聚合任务失败")
    finally:
        db.close()


def _stats_schedule(settings: Settings) -> tuple[int, int]:
    """统计任务排在知识源同步后 30 分钟执行。"""
    total_minutes = settings.scheduler.hour * 60 + settings.scheduler.minute + 30
    hour, minute = divmod(total_minutes % (24 * 60), 60)
    return hour, minute


def start_scheduler(settings: Settings | None = None) -> BackgroundScheduler | None:
    global _scheduler

    settings = settings or get_settings()
    if not settings.scheduler.enabled:
        return None
    if _scheduler is not None and _scheduler.running:
        return _scheduler

    scheduler = BackgroundScheduler(timezone=settings.scheduler.timezone)
    scheduler.add_job(
        sync_all_active_sources,
        CronTrigger(
            hour=settings.scheduler.hour,
            minute=settings.scheduler.minute,
            timezone=settings.scheduler.timezone,
        ),
        id=SYNC_JOB_ID,
        name="每日知识源增量同步",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    stats_hour, stats_minute = _stats_schedule(settings)
    scheduler.add_job(
        aggregate_daily_stats,
        CronTrigger(
            hour=stats_hour,
            minute=stats_minute,
            timezone=settings.scheduler.timezone,
        ),
        id=STATS_JOB_ID,
        name="每日统计聚合",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler
    logger.info(
        "定时任务已启动 sync=%02d:%02d stats=%02d:%02d timezone=%s",
        settings.scheduler.hour,
        settings.scheduler.minute,
        stats_hour,
        stats_minute,
        settings.scheduler.timezone,
    )
    return scheduler


def stop_scheduler() -> None:
    global _scheduler

    if _scheduler is None:
        return
    _scheduler.shutdown(wait=False)
    _scheduler = None


def get_scheduler() -> BackgroundScheduler | None:
    return _scheduler
