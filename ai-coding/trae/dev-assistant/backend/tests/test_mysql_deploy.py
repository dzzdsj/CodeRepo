"""M0-03 部署物料校验：schema.sql 与模型一致性 + 种子管理员脚本端到端。"""

import re
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

import app.models  # noqa: F401  确保所有模型已注册
from app.db.base import Base

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_FILE = REPO_ROOT / "deploy" / "mysql" / "schema.sql"
SEED_FILE = REPO_ROOT / "deploy" / "mysql" / "seed_admin.py"


def _load_seed_module():
    import importlib.util

    spec = importlib.util.spec_from_file_location("seed_admin", SEED_FILE)
    module = importlib.util.module_from_spec(spec)
    sys.modules["seed_admin"] = module
    spec.loader.exec_module(module)
    return module


# ---------------- schema.sql 结构校验 ----------------

def test_schema_file_exists():
    assert SCHEMA_FILE.exists(), f"缺少 {SCHEMA_FILE}"


def _parse_schema_tables(sql: str) -> dict[str, set[str]]:
    """从 schema.sql 提取 {表名: {列名集合}}。"""
    tables: dict[str, set[str]] = {}
    for match in re.finditer(
        r"CREATE TABLE IF NOT EXISTS (\w+)\s*\((.*?)\) ENGINE",
        sql,
        re.DOTALL,
    ):
        table_name = match.group(1)
        body = match.group(2)
        columns = set()
        for line in body.splitlines():
            line = line.strip()
            # 跳过约束/索引/主键行，以及 ON UPDATE 延续行
            if not line or line.upper().startswith(
                ("PRIMARY KEY", "UNIQUE KEY", "KEY ", "FULLTEXT", "CONSTRAINT", "INDEX", "ON ")
            ):
                continue
            col_match = re.match(r"(\w+)\s+", line)
            if col_match:
                columns.add(col_match.group(1))
        tables[table_name] = columns
    return tables


def test_schema_tables_match_models():
    sql = SCHEMA_FILE.read_text(encoding="utf-8")
    schema_tables = _parse_schema_tables(sql)
    model_tables = {name: {c.name for c in table.columns} for name, table in Base.metadata.tables.items()}

    # 表集合一致
    assert set(schema_tables) == set(model_tables), (
        f"表不一致：schema 多出 {set(schema_tables) - set(model_tables)}，"
        f"缺少 {set(model_tables) - set(schema_tables)}"
    )

    # 每张表的列集合一致
    for name, model_cols in model_tables.items():
        schema_cols = schema_tables[name]
        assert schema_cols == model_cols, (
            f"表 {name} 列不一致：schema 多出 {schema_cols - model_cols}，"
            f"缺少 {model_cols - schema_cols}"
        )


def test_schema_has_ngram_fulltext_index():
    sql = SCHEMA_FILE.read_text(encoding="utf-8")
    assert "FULLTEXT KEY ft_chunks_content (content) WITH PARSER ngram" in sql
    assert "ngram_token_size=2" in sql  # 前置说明


# ---------------- 种子管理员端到端（SQLite） ----------------

@pytest.fixture
def sqlite_url(tmp_path):
    url = f"sqlite:///{tmp_path / 'seed.db'}"
    engine = create_engine(url)
    # 只建 users 表即可
    Base.metadata.tables["users"].create(bind=engine)
    engine.dispose()
    return url


def test_seed_admin_creates_then_updates(sqlite_url):
    seed = _load_seed_module()

    msg1 = seed.seed_admin(sqlite_url, "admin", "password123")
    assert "已创建账号 admin" in msg1

    engine = create_engine(sqlite_url)
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT username, role, status, password_hash FROM users WHERE username='admin'")
        ).fetchone()
    assert row[0] == "admin"
    assert row[1] == "admin"
    assert row[2] == "active"
    assert row[3].startswith("$2")  # bcrypt 哈希

    # 再次执行：幂等更新密码
    msg2 = seed.seed_admin(sqlite_url, "admin", "newpassword456")
    assert "已更新账号 admin" in msg2

    with engine.connect() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM users WHERE username='admin'")).scalar()
        new_hash = conn.execute(text("SELECT password_hash FROM users WHERE username='admin'")).scalar()
    assert count == 1
    assert new_hash != row[3]


def test_seed_admin_rejects_short_password(sqlite_url):
    seed = _load_seed_module()
    with pytest.raises(ValueError, match="至少 8 位"):
        seed.seed_admin(sqlite_url, "admin", "short")


def test_seed_admin_password_verifiable_with_bcrypt(sqlite_url):
    import bcrypt

    seed = _load_seed_module()
    seed.seed_admin(sqlite_url, "root", "rootpassword")
    engine = create_engine(sqlite_url)
    with engine.connect() as conn:
        stored = conn.execute(text("SELECT password_hash FROM users WHERE username='root'")).scalar()
    assert bcrypt.checkpw(b"rootpassword", stored.encode("utf-8"))
