import hashlib
import json
import logging
import time
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BusinessException
from app.models.api_endpoint import ApiEndpoint
from app.models.environment import Environment, allow_methods_of
from app.models.proxy_audit import ProxyAudit
from app.models.user import User
from app.services import desensitize, environment_service, whitelist_service
from app.services.endpoint_search_service import get_endpoint

logger = logging.getLogger(__name__)

WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_NUMERIC_TYPES = {"integer", "int", "int32", "int64", "long", "number", "float", "double"}
_BOOLEAN_TYPES = {"boolean", "bool"}


class ResponseTooLarge(Exception):
    pass


def _collect_param_keys(endpoint: ApiEndpoint, params: dict[str, Any]) -> list[str]:
    keys: list[str] = []
    for location in ("path", "query", "headers", "body"):
        value = params.get(location)
        if isinstance(value, dict):
            keys.extend(f"{location}:{key}" for key in value)
        elif value not in (None, ""):
            keys.append(location)
    if not keys:
        keys = [f"{param.get('in')}:{param.get('name')}" for param in endpoint.parameters or []]
    return keys


def _request_hash(params: dict[str, Any]) -> str:
    try:
        raw = json.dumps(params, ensure_ascii=False, sort_keys=True, default=str)
    except TypeError:
        raw = str(params)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _validate_required(endpoint: ApiEndpoint, params: dict[str, Any]) -> None:
    query = params.get("query") or {}
    path = params.get("path") or {}
    headers = params.get("headers") or {}
    body = params.get("body")

    missing: list[str] = []
    for param in endpoint.parameters or []:
        if not param.get("required"):
            continue
        name = str(param.get("name") or "")
        location = str(param.get("in") or "").lower()
        if location == "path" and name not in path:
            missing.append(f"path.{name}")
        elif location == "query" and name not in query:
            missing.append(f"query.{name}")
        elif location == "header" and name not in headers:
            missing.append(f"header.{name}")
        elif location == "body" and body in (None, {}, ""):
            missing.append("body")
    if missing:
        raise BusinessException(
            "缺少必填参数: " + ", ".join(missing), code=40001, status_code=400
        )

    for param in endpoint.parameters or []:
        location = str(param.get("in") or "").lower()
        name = str(param.get("name") or "")
        if location not in {"path", "query"}:
            continue
        location_params = params.get(location) or {}
        if name not in location_params:
            continue
        raw_value = location_params[name]
        param_type = str(param.get("type") or "").lower()
        if param_type in _NUMERIC_TYPES:
            try:
                float(raw_value)
            except (TypeError, ValueError) as exc:
                raise BusinessException(
                    f"参数 {name} 应为数值类型", code=40001, status_code=400
                ) from exc
        elif param_type in _BOOLEAN_TYPES:
            if str(raw_value).lower() not in {"true", "false", "1", "0"}:
                raise BusinessException(
                    f"参数 {name} 应为布尔类型", code=40001, status_code=400
                )


def _build_path(endpoint: ApiEndpoint, path_params: dict[str, Any]) -> str:
    path = endpoint.path
    for name, value in path_params.items():
        path = path.replace(f"{{{name}}}", str(value))
    if "{" in path:
        raise BusinessException(
            "存在未替换的路径参数，请在 path 中补充", code=40001, status_code=400
        )
    return path if path.startswith("/") else f"/{path}"


def _build_body(body: Any) -> tuple[bytes | None, bool]:
    if body in (None, ""):
        return None, False
    if isinstance(body, (dict, list)):
        return json.dumps(body, ensure_ascii=False).encode("utf-8"), True
    return str(body).encode("utf-8"), True


def _record_audit(
    db: Session,
    user: User,
    environment: Environment,
    endpoint: ApiEndpoint,
    params: dict[str, Any],
    resp_status: int | None,
    latency_ms: int | None,
) -> ProxyAudit:
    audit = ProxyAudit(
        user_id=user.id,
        env_id=environment.id,
        endpoint_id=endpoint.id,
        method=endpoint.method,
        path=endpoint.path,
        req_param_keys=_collect_param_keys(endpoint, params),
        req_hash=_request_hash(params),
        resp_status=resp_status,
        latency_ms=latency_ms,
    )
    db.add(audit)
    db.commit()
    db.refresh(audit)
    return audit


async def invoke(
    db: Session,
    settings: Settings,
    user: User,
    endpoint_id: int,
    *,
    env_id: int,
    params: dict[str, Any] | None,
    confirm: bool,
) -> dict[str, Any]:
    endpoint, _document = get_endpoint(db, endpoint_id)
    environment = environment_service.get_environment(db, env_id)
    if environment.status != "active":
        raise BusinessException("环境已停用，无法发起试调用", code=40901, status_code=409)

    method = endpoint.method.upper()
    if method not in allow_methods_of(environment):
        raise BusinessException(
            f"当前环境不允许 {method} 方法，允许: {', '.join(allow_methods_of(environment))}",
            code=40311,
            status_code=403,
        )

    normalized_params: dict[str, Any] = {
        "path": dict((params or {}).get("path") or {}),
        "query": dict((params or {}).get("query") or {}),
        "headers": dict((params or {}).get("headers") or {}),
        "body": (params or {}).get("body"),
    }

    if method in WRITE_METHODS and settings.proxy.require_write_confirm and not confirm:
        raise BusinessException(
            "写操作需要二次确认（confirm=true）后方可发送", code=40002, status_code=400
        )

    path = _build_path(endpoint, normalized_params["path"])
    whitelist_service.check(db, environment, method, path)
    _validate_required(endpoint, normalized_params)

    credential = environment_service.load_credential(environment, settings)
    headers = {
        **{str(key): str(value) for key, value in normalized_params["headers"].items()},
        **{str(key): str(value) for key, value in credential.get("headers", {}).items()},
    }
    query = {**normalized_params["query"], **credential.get("query", {})}
    body_bytes, has_body = _build_body(normalized_params["body"])
    if has_body and not any(key.lower() == "content-type" for key in headers):
        headers["content-type"] = "application/json"

    url = f"{environment.base_url.rstrip('/')}{path}"
    started = time.monotonic()
    status_code: int | None = None
    response_headers: dict[str, str] = {}
    body_text = ""

    try:
        async with httpx.AsyncClient(
            timeout=settings.proxy.timeout, follow_redirects=False
        ) as client:
            async with client.stream(
                method, url, params=query, headers=headers, content=body_bytes
            ) as response:
                status_code = response.status_code
                response_headers = dict(response.headers)
                collected = bytearray()
                async for chunk in response.aiter_bytes():
                    collected.extend(chunk)
                    if len(collected) > settings.proxy.max_response_bytes:
                        raise ResponseTooLarge
                encoding = response.encoding or "utf-8"
                body_text = bytes(collected).decode(encoding, errors="replace")
    except ResponseTooLarge as exc:
        latency_ms = int((time.monotonic() - started) * 1000)
        _record_audit(db, user, environment, endpoint, normalized_params, None, latency_ms)
        raise BusinessException(
            f"响应体超过 {settings.proxy.max_response_bytes} 字节限制，已中止接收",
            code=41302,
            status_code=413,
        ) from exc
    except httpx.TimeoutException as exc:
        latency_ms = int((time.monotonic() - started) * 1000)
        _record_audit(db, user, environment, endpoint, normalized_params, None, latency_ms)
        raise BusinessException(
            f"试调用超时（{settings.proxy.timeout:g}s），请检查目标服务或调大超时配置",
            code=50402,
            status_code=504,
        ) from exc
    except httpx.HTTPError as exc:
        latency_ms = int((time.monotonic() - started) * 1000)
        _record_audit(db, user, environment, endpoint, normalized_params, None, latency_ms)
        raise BusinessException(
            f"上游服务请求失败: {desensitize.desensitize_text(str(exc))}",
            code=50202,
            status_code=502,
        ) from exc

    latency_ms = int((time.monotonic() - started) * 1000)
    masked_body = desensitize.desensitize_body(body_text)
    masked_headers = desensitize.desensitize_headers(response_headers)
    logger.info(
        "proxy invoke user=%s env=%s %s %s -> %s (%sms)",
        user.username,
        environment.name,
        method,
        path,
        status_code,
        latency_ms,
    )
    logger.debug("proxy invoke response body: %s", masked_body)

    audit = _record_audit(
        db, user, environment, endpoint, normalized_params, status_code, latency_ms
    )
    return {
        "status_code": status_code,
        "latency_ms": latency_ms,
        "headers": masked_headers,
        "body": masked_body,
        "content_type": response_headers.get("content-type"),
        "audit_id": audit.id,
    }


def list_audits(
    db: Session,
    *,
    user_id: int | None,
    env_id: int | None,
    page: int,
    page_size: int,
) -> tuple[list[tuple[ProxyAudit, str | None, str | None]], int]:
    stmt = (
        select(ProxyAudit, User.username, Environment.name)
        .outerjoin(User, User.id == ProxyAudit.user_id)
        .outerjoin(Environment, Environment.id == ProxyAudit.env_id)
    )
    if user_id is not None:
        stmt = stmt.where(ProxyAudit.user_id == user_id)
    if env_id is not None:
        stmt = stmt.where(ProxyAudit.env_id == env_id)

    total = db.execute(
        select(func.count()).select_from(stmt.order_by(None).subquery())
    ).scalar_one()
    rows = db.execute(
        stmt.order_by(ProxyAudit.id.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return [(row[0], row[1], row[2]) for row in rows], total
