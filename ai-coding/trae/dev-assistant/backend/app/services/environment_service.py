import json
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.crypto import decrypt_text, encrypt_text
from app.core.errors import BusinessException
from app.models.environment import Environment
from app.models.proxy_audit import ProxyAudit
from app.models.whitelist import WhitelistRule

CREDENTIAL_MASK = "******"


def _normalize_methods(methods: list[str] | None) -> list[str]:
    normalized = [str(method).upper() for method in (methods or ["GET"])]
    return normalized or ["GET"]


def _dump_credential(credential: dict[str, Any]) -> str:
    return json.dumps(
        {
            "headers": credential.get("headers") or {},
            "query": credential.get("query") or {},
        },
        ensure_ascii=False,
    )


def save_credential(credential: dict[str, Any], settings: Settings) -> tuple[str, str]:
    return encrypt_text(_dump_credential(credential), settings.security.encryption_key)


def load_credential(environment: Environment, settings: Settings) -> dict[str, Any]:
    if not environment.credential_encrypted or not environment.credential_nonce:
        return {"headers": {}, "query": {}}
    try:
        raw = decrypt_text(
            environment.credential_encrypted,
            environment.credential_nonce,
            settings.security.encryption_key,
        )
        data = json.loads(raw)
    except Exception as exc:
        raise BusinessException("环境凭证解密失败，请重新配置", code=50001, status_code=500) from exc
    return {
        "headers": data.get("headers") or {},
        "query": data.get("query") or {},
    }


def to_payload(environment: Environment) -> dict[str, Any]:
    configured = bool(environment.credential_encrypted)
    return {
        "id": environment.id,
        "name": environment.name,
        "base_url": environment.base_url,
        "allow_methods": _normalize_methods(environment.allow_methods),
        "status": environment.status,
        "credential_configured": configured,
        "credential_masked": CREDENTIAL_MASK if configured else "",
    }


def list_environments(db: Session, include_inactive: bool = False) -> list[Environment]:
    stmt = select(Environment).order_by(Environment.id.asc())
    if not include_inactive:
        stmt = stmt.where(Environment.status == "active")
    return list(db.execute(stmt).scalars().all())


def get_environment(db: Session, env_id: int) -> Environment:
    environment = db.get(Environment, env_id)
    if environment is None:
        raise BusinessException("环境不存在", code=40401, status_code=404)
    return environment


def _validate_base_url(base_url: str) -> str:
    normalized = (base_url or "").strip().rstrip("/")
    if not normalized.startswith(("http://", "https://")):
        raise BusinessException("base_url 必须以 http:// 或 https:// 开头", code=40001, status_code=400)
    return normalized


def create_environment(
    db: Session,
    settings: Settings,
    *,
    name: str,
    base_url: str,
    credential: dict[str, Any] | None,
    allow_methods: list[str],
    status: str = "active",
) -> Environment:
    exists = db.execute(select(Environment.id).where(Environment.name == name)).scalar_one_or_none()
    if exists is not None:
        raise BusinessException("环境名称已存在", code=40901, status_code=409)

    encrypted, nonce = save_credential(credential or {}, settings)
    environment = Environment(
        name=name.strip(),
        base_url=_validate_base_url(base_url),
        credential_encrypted=encrypted,
        credential_nonce=nonce,
        allow_methods=_normalize_methods(allow_methods),
        status=status,
    )
    db.add(environment)
    db.commit()
    db.refresh(environment)
    return environment


def update_environment(
    db: Session,
    settings: Settings,
    env_id: int,
    *,
    name: str | None = None,
    base_url: str | None = None,
    credential: dict[str, Any] | None = None,
    allow_methods: list[str] | None = None,
    status: str | None = None,
) -> Environment:
    environment = get_environment(db, env_id)
    if name is not None and name.strip() != environment.name:
        exists = db.execute(
            select(Environment.id).where(Environment.name == name, Environment.id != env_id)
        ).scalar_one_or_none()
        if exists is not None:
            raise BusinessException("环境名称已存在", code=40901, status_code=409)
        environment.name = name.strip()
    if base_url is not None:
        environment.base_url = _validate_base_url(base_url)
    if credential is not None:
        environment.credential_encrypted, environment.credential_nonce = save_credential(
            credential, settings
        )
    if allow_methods is not None:
        environment.allow_methods = _normalize_methods(allow_methods)
    if status is not None:
        environment.status = status
    db.commit()
    db.refresh(environment)
    return environment


def delete_environment(db: Session, env_id: int) -> None:
    environment = get_environment(db, env_id)
    audit_count = db.execute(
        select(func.count()).select_from(ProxyAudit).where(ProxyAudit.env_id == env_id)
    ).scalar_one()
    if audit_count:
        raise BusinessException(
            "该环境已有试调用审计记录，不能删除，可将状态改为 inactive",
            code=40901,
            status_code=409,
        )
    db.execute(delete(WhitelistRule).where(WhitelistRule.env_id == env_id))
    db.delete(environment)
    db.commit()
