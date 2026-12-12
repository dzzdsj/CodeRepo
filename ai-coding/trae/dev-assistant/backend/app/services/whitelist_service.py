from fnmatch import fnmatch
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import BusinessException
from app.models.environment import Environment
from app.models.whitelist import WhitelistRule


def list_rules(db: Session, env_id: int) -> list[WhitelistRule]:
    return list(
        db.execute(
            select(WhitelistRule)
            .where(WhitelistRule.env_id == env_id)
            .order_by(WhitelistRule.id.asc())
        )
        .scalars()
        .all()
    )


def get_rule(db: Session, rule_id: int) -> WhitelistRule:
    rule = db.get(WhitelistRule, rule_id)
    if rule is None:
        raise BusinessException("白名单规则不存在", code=40401, status_code=404)
    return rule


def create_rule(
    db: Session,
    env_id: int,
    *,
    domain: str,
    path_pattern: str,
    methods: list[str],
) -> WhitelistRule:
    rule = WhitelistRule(
        env_id=env_id,
        domain=domain.strip().lower(),
        path_pattern=path_pattern or "/",
        methods=[method.upper() for method in methods],
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return rule


def update_rule(
    db: Session,
    rule_id: int,
    *,
    domain: str | None = None,
    path_pattern: str | None = None,
    methods: list[str] | None = None,
) -> WhitelistRule:
    rule = get_rule(db, rule_id)
    if domain is not None:
        rule.domain = domain.strip().lower()
    if path_pattern is not None:
        rule.path_pattern = path_pattern or "/"
    if methods is not None:
        rule.methods = [method.upper() for method in methods]
    db.commit()
    db.refresh(rule)
    return rule


def delete_rule(db: Session, rule_id: int) -> None:
    rule = get_rule(db, rule_id)
    db.delete(rule)
    db.commit()


def _match_domain(host: str, domain: str) -> bool:
    host = (host or "").lower()
    domain = (domain or "").lower()
    return bool(domain) and (host == domain or host.endswith(f".{domain}"))


def _match_path(path: str, pattern: str) -> bool:
    if pattern in {"", "/"}:
        return True
    if any(char in pattern for char in "*?["):
        return fnmatch(path, pattern)
    normalized = pattern.rstrip("/") or "/"
    return path == normalized or path.startswith(f"{normalized}/")


def check(db: Session, environment: Environment, method: str, path: str) -> None:
    """域名 + 方法 + 路径三重校验，未命中任何规则即拒绝。"""
    host = urlparse(environment.base_url).hostname or ""
    normalized_method = method.upper()
    for rule in list_rules(db, environment.id):
        if not _match_domain(host, rule.domain):
            continue
        if normalized_method not in {str(item).upper() for item in (rule.methods or [])}:
            continue
        if not _match_path(path, rule.path_pattern):
            continue
        return
    raise BusinessException(
        f"试调用被白名单拦截：{normalized_method} {host}{path} 不在允许范围内",
        code=40310,
        status_code=403,
    )
