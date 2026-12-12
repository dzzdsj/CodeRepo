"""M0-06 部署物料校验：.env.example 字段对齐 + nginx/systemd 关键指令。"""

import os
import re
from pathlib import Path

import pytest

from app.core.config import Settings, get_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY = REPO_ROOT / "deploy"
ENV_EXAMPLE = DEPLOY / ".env.example"
NGINX_CONF = DEPLOY / "nginx.conf"
API_SERVICE = DEPLOY / "dev-assistant-api.service"
CHROMA_SERVICE = DEPLOY / "dev-assistant-chroma.service"


def _env_keys(text: str) -> list[str]:
    keys = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        keys.append(line.split("=", 1)[0].strip())
    return keys


def _field_exists(model: type, path: list[str]) -> bool:
    """递归校验嵌套字段路径是否存在于 pydantic 模型。"""
    current = model
    for depth, part in enumerate(path):
        fields = getattr(current, "model_fields", {})
        if part not in fields:
            return False
        if depth < len(path) - 1:
            annotation = fields[part].annotation
            # 处理 Optional/默认值场景，取实际模型类
            current = getattr(annotation, "model_fields", None) and annotation or annotation
    return True


def test_env_example_app_keys_match_settings_fields():
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    app_keys = [k for k in _env_keys(text) if k.startswith("APP__")]

    invalid = []
    for key in app_keys:
        stripped = key[len("APP__"):]
        parts = [p.lower() for p in stripped.split("__")]
        if not _field_exists(Settings, parts):
            invalid.append(key)

    assert not invalid, f".env.example 中存在无法映射到 Settings 的变量: {invalid}"


def test_env_example_loads_into_settings(monkeypatch):
    """把 .env.example 的 APP__ 变量注入环境，验证 Settings 能正确解析关键字段。"""
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key.startswith("APP__"):
            monkeypatch.setenv(key, value.strip())
    # 不读真实 config.yaml，避免本地值干扰
    monkeypatch.setenv("APP_CONFIG_FILE", "/nonexistent.yaml")
    get_settings.cache_clear()
    try:
        settings = Settings()
        assert settings.database_url.startswith("mysql+pymysql://")
        assert settings.security.secret_key == "CHANGE_ME_use_32_bytes_random"
        assert settings.vector_store.chroma_host == "127.0.0.1"
        assert settings.vector_store.chroma_port == 8001
        assert settings.database.pool_size == 10
        assert settings.ratelimit.chat_per_user_per_minute == 60
        assert settings.provider.chat_provider == "openai_compatible"
        assert settings.initial_admin_username == "admin"
    finally:
        get_settings.cache_clear()


# ---------------- nginx.conf ----------------

def test_nginx_conf_has_sse_buffering_disabled():
    text = NGINX_CONF.read_text(encoding="utf-8")
    # SSE location 正则命中 :stream 与 :retry
    assert re.search(r"location\s*~\s*\^/api/v1/chat/.*:\(stream\|retry\)", text)
    assert "proxy_buffering off;" in text
    assert "add_header X-Accel-Buffering no;" in text
    assert "proxy_cache off;" in text


def test_nginx_conf_has_static_and_api_routes():
    text = NGINX_CONF.read_text(encoding="utf-8")
    assert "root /opt/dev-assistant/frontend/dist;" in text
    assert "location /api/" in text
    assert "proxy_pass http://dev_assistant_api;" in text
    assert "try_files $uri $uri/ /index.html;" in text
    assert "client_max_body_size 50m;" in text
    assert "upstream dev_assistant_api" in text


# ---------------- systemd unit ----------------

def _assert_unit_structure(path: Path, must_have_exec: str):
    text = path.read_text(encoding="utf-8")
    for section in ("[Unit]", "[Service]", "[Install]"):
        assert section in text, f"{path.name} 缺少 {section}"
    assert "ExecStart=" in text
    assert must_have_exec in text
    assert "Restart=on-failure" in text
    assert "WantedBy=multi-user.target" in text


def test_api_service_unit():
    _assert_unit_structure(API_SERVICE, "uvicorn app.main:app")
    text = API_SERVICE.read_text(encoding="utf-8")
    assert "EnvironmentFile=/opt/dev-assistant/deploy/.env" in text


def test_chroma_service_unit():
    _assert_unit_structure(CHROMA_SERVICE, "chroma run")
    text = CHROMA_SERVICE.read_text(encoding="utf-8")
    assert "--port 8001" in text
    assert "--path /data/dev-assistant/chroma" in text


# ---------------- 部署文档 ----------------

def test_deploy_readme_covers_steps():
    readme = DEPLOY / "README.md"
    assert readme.exists()
    text = readme.read_text(encoding="utf-8")
    for keyword in (
        "ngram_token_size=2",
        "schema.sql",
        "seed_admin.py",
        "systemctl",
        "nginx",
        "proxy_buffering off",
        "/api/v1/health/chroma",
    ):
        assert keyword in text, f"部署文档缺少关键步骤: {keyword}"
