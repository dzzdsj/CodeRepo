import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal, get_engine
from app.services import knowledge_source_service, vector_reconcile_service
from app.services.sync_service import sync_source

logger = logging.getLogger(__name__)

SYNC_JOB_ID = "daily-knowledge-sync"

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
    scheduler.start()
    _scheduler = scheduler
    logger.info(
        "知识源定时同步已启动 hour=%s minute=%s timezone=%s",
        settings.scheduler.hour,
        settings.scheduler.minute,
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
