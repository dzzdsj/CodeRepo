import hashlib
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.core.config import get_settings
from app.db.base import Base
from app.db.session import get_engine
from app.models.document import Document
from app.models.knowledge_source import KnowledgeSource
from app.models.sync_log import SyncLog
from app.services import scheduler_service
from app.services.vector_store import get_vector_store, reset_vector_stores


@pytest.fixture(autouse=True)
def clean_vector_store():
    reset_vector_stores()
    yield
    reset_vector_stores()
    scheduler_service.stop_scheduler()


@pytest.fixture
def session_factory(tmp_path, monkeypatch) -> Iterator[sessionmaker[Session]]:
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("APP__SECURITY__SECRET_KEY", "test-secret-key-at-least-32-bytes-long")
    monkeypatch.setenv("APP__VECTOR_STORE__BACKEND", "memory")
    monkeypatch.setenv("APP__SCHEDULER__ENABLED", "false")
    get_settings.cache_clear()

    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    yield sessionmaker(bind=engine)
    get_settings.cache_clear()


def add_source(session: Session, name: str, status: str = "active") -> KnowledgeSource:
    source = KnowledgeSource(
        name=name,
        source_type="upload",
        config={"source_type": "upload", "upload_dir": "./uploads"},
        status=status,
    )
    session.add(source)
    session.commit()
    session.refresh(source)
    return source


def add_document(session: Session, source_id: int, path: Path) -> Document:
    content = path.read_bytes()
    document = Document(
        source_id=source_id,
        file_name=path.name,
        file_path=str(path),
        file_type=path.suffix.lstrip("."),
        content_hash=hashlib.sha256(content).hexdigest(),
        status="pending",
        chunk_count=0,
    )
    session.add(document)
    session.commit()
    session.refresh(document)
    return document


def test_daily_job_syncs_only_active_sources(session_factory, tmp_path):
    active_path = tmp_path / "active.md"
    active_path.write_text("# Active\n\n有效内容", encoding="utf-8")
    inactive_path = tmp_path / "inactive.md"
    inactive_path.write_text("# Inactive\n\n停用内容", encoding="utf-8")

    session = session_factory()
    active_source = add_source(session, "active-src")
    inactive_source = add_source(session, "inactive-src", status="inactive")
    active_doc = add_document(session, active_source.id, active_path)
    inactive_doc = add_document(session, inactive_source.id, inactive_path)
    active_source_id = active_source.id
    active_doc_id = active_doc.id
    inactive_doc_id = inactive_doc.id
    session.close()

    scheduler_service.sync_all_active_sources()

    session = session_factory()
    active_doc = session.get(Document, active_doc_id)
    inactive_doc = session.get(Document, inactive_doc_id)
    assert active_doc is not None
    assert inactive_doc is not None
    assert active_doc.status == "indexed"
    assert active_doc.chunk_count > 0
    assert inactive_doc.status == "pending"

    logs = session.execute(select(SyncLog)).scalars().all()
    assert len(logs) == 1
    assert logs[0].source_id == active_source_id
    assert logs[0].status == "success"
    assert logs[0].success_cnt == 1
    chunk_count = active_doc.chunk_count
    session.close()

    assert get_vector_store(get_settings()).count() == chunk_count


def test_start_scheduler_registers_cron_job(tmp_path, monkeypatch):
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("APP__SCHEDULER__ENABLED", "true")
    monkeypatch.setenv("APP__SCHEDULER__HOUR", "3")
    monkeypatch.setenv("APP__SCHEDULER__MINUTE", "30")
    monkeypatch.setenv("APP__SCHEDULER__TIMEZONE", "UTC")
    get_settings.cache_clear()

    try:
        scheduler = scheduler_service.start_scheduler(get_settings())
        assert scheduler is not None
        assert scheduler is scheduler_service.get_scheduler()

        job = scheduler.get_job(scheduler_service.SYNC_JOB_ID)
        assert job is not None
        trigger_text = str(job.trigger)
        assert "hour='3'" in trigger_text
        assert "minute='30'" in trigger_text

        stats_job = scheduler.get_job(scheduler_service.STATS_JOB_ID)
        assert stats_job is not None
        stats_trigger = str(stats_job.trigger)
        assert "hour='4'" in stats_trigger
        assert "minute='0'" in stats_trigger
    finally:
        scheduler_service.stop_scheduler()
        get_settings.cache_clear()

    assert scheduler_service.get_scheduler() is None


def test_scheduler_disabled_does_not_start(tmp_path, monkeypatch):
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("APP__SCHEDULER__ENABLED", "false")
    get_settings.cache_clear()

    assert scheduler_service.start_scheduler(get_settings()) is None
    assert scheduler_service.get_scheduler() is None
    get_settings.cache_clear()
