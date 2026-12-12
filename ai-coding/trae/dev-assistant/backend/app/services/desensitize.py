import json
import re
from typing import Any

MASK = "***"

# 字段名黑名单：命中即整体替换，避免任何凭证/敏感字段泄漏
SENSITIVE_FIELDS = {
    "password",
    "passwd",
    "pwd",
    "token",
    "access_token",
    "refresh_token",
    "access_key",
    "secret",
    "secret_key",
    "client_secret",
    "authorization",
    "cookie",
    "set-cookie",
    "phone",
    "mobile",
    "id_card",
    "idcard",
}

_PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)")
_ID_CARD_RE = re.compile(r"(?<![0-9A-Za-z])(\d{4})\d{10}(\d{3}[\dXx])(?![0-9A-Za-z])")
_EMAIL_RE = re.compile(r"([\w.+-])[\w.+-]*@([\w.-]+\.[A-Za-z]{2,})")
_BEARER_RE = re.compile(r"(?i)(bearer\s+)[\w\-.=]+")


def desensitize_text(text: str) -> str:
    if not text:
        return text
    result = _PHONE_RE.sub(r"\1****\2", text)
    result = _ID_CARD_RE.sub(r"\1**********\2", result)
    result = _EMAIL_RE.sub(r"\1***@\2", result)
    result = _BEARER_RE.sub(r"\1" + MASK, result)
    return result


def _desensitize_value(value: Any) -> Any:
    if isinstance(value, str):
        return desensitize_text(value)
    if isinstance(value, list):
        return [_desensitize_value(item) for item in value]
    if isinstance(value, dict):
        return desensitize_object(value)
    return value


def desensitize_object(data: Any) -> Any:
    """递归脱敏：黑名单字段整体替换，其余字符串按正则脱敏。"""
    if isinstance(data, dict):
        result: dict[str, Any] = {}
        for key, value in data.items():
            if str(key).lower() in SENSITIVE_FIELDS:
                result[key] = MASK
            else:
                result[key] = _desensitize_value(value)
        return result
    return _desensitize_value(data)


def desensitize_headers(headers: dict[str, str]) -> dict[str, str]:
    return {
        key: (MASK if key.lower() in SENSITIVE_FIELDS else desensitize_text(str(value)))
        for key, value in headers.items()
    }


def desensitize_body(body: str) -> str:
    """响应体优先按 JSON 脱敏，非 JSON 时退化为文本正则脱敏。"""
    if not body:
        return body
    try:
        parsed = json.loads(body)
    except (TypeError, ValueError):
        return desensitize_text(body)
    return json.dumps(desensitize_object(parsed), ensure_ascii=False)
