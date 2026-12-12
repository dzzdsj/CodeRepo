import json
from typing import Any
from urllib.parse import urlparse

from app.models.api_endpoint import ApiEndpoint

SUPPORTED_LANGS = ("curl", "postman", "java", "python")
DEFAULT_BASE_URL = "https://api.example.com"
AUTH_HEADER_VALUE = "Bearer <YOUR_TOKEN>"


def _sample_scalar(param: dict[str, Any], index: int) -> Any:
    param_type = str(param.get("type") or "").lower()
    if param_type in {"integer", "int", "number", "long", "int64", "int32"}:
        return index + 1
    if param_type in {"boolean", "bool"}:
        return True
    return param.get("name") or f"value{index + 1}"


def _collect_params(endpoint: ApiEndpoint) -> tuple[dict[str, Any], dict[str, str], Any]:
    path_params: dict[str, Any] = {}
    query_params: dict[str, str] = {}
    body: Any = None
    for index, param in enumerate(endpoint.parameters or []):
        location = str(param.get("in") or "").lower()
        name = str(param.get("name") or f"param{index + 1}")
        if location == "path":
            path_params[name] = _sample_scalar(param, index)
        elif location in {"query", "formdata"}:
            sample = _sample_scalar(param, index)
            query_params[name] = str(sample).lower() if isinstance(sample, bool) else str(sample)
        elif location == "body":
            schema_type = str(param.get("type") or "").lower()
            if schema_type in {"array"}:
                body = [{"field": "value"}]
            else:
                body = {"field": "value"}
    return path_params, query_params, body


def _build_url(base_url: str, path: str, path_params: dict[str, Any], query: dict[str, str]) -> str:
    resolved_path = path
    for name, value in path_params.items():
        resolved_path = resolved_path.replace(f"{{{name}}}", str(value))
    url = resolved_path if resolved_path.startswith(("http://", "https://")) else (
        f"{(base_url or DEFAULT_BASE_URL).rstrip('/')}/{resolved_path.lstrip('/')}"
    )
    if query:
        pairs = "&".join(f"{key}={value}" for key, value in query.items())
        url = f"{url}{'&' if '?' in url else '?'}{pairs}"
    return url


def _request_headers(has_body: bool) -> list[tuple[str, str]]:
    headers = [("Authorization", AUTH_HEADER_VALUE)]
    if has_body:
        headers.append(("Content-Type", "application/json"))
    return headers


def _body_text(body: Any) -> str:
    return json.dumps(body, ensure_ascii=False)


def _curl(endpoint: ApiEndpoint, url: str, headers: list[tuple[str, str]], body: Any) -> str:
    lines = [f"curl -X {endpoint.method} '{url}'"]
    for key, value in headers:
        lines.append(f"  -H '{key}: {value}'")
    if body is not None:
        lines.append(f"  -d '{_body_text(body)}'")
    return " \\\n".join(lines)


def _postman(
    endpoint: ApiEndpoint, url: str, headers: list[tuple[str, str]], body: Any, query: dict[str, str]
) -> str:
    parsed = urlparse(url)
    request: dict[str, Any] = {
        "method": endpoint.method,
        "header": [{"key": key, "value": value} for key, value in headers],
        "url": {
            "raw": url,
            "protocol": parsed.scheme,
            "host": parsed.hostname.split(".") if parsed.hostname else [],
            "path": [part for part in parsed.path.split("/") if part],
            "query": [{"key": key, "value": value} for key, value in query.items()],
        },
    }
    if body is not None:
        request["body"] = {"mode": "raw", "raw": _body_text(body)}
    collection = {
        "info": {
            "name": f"{endpoint.method} {endpoint.path}",
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
        },
        "item": [
            {
                "name": endpoint.summary or f"{endpoint.method} {endpoint.path}",
                "request": request,
            }
        ],
    }
    return json.dumps(collection, ensure_ascii=False, indent=2)


def _java(endpoint: ApiEndpoint, url: str, headers: list[tuple[str, str]], body: Any) -> str:
    has_body = body is not None
    lines = ["OkHttpClient client = new OkHttpClient();"]
    if has_body:
        escaped = _body_text(body).replace("\\", "\\\\").replace('"', '\\"')
        lines.append('MediaType mediaType = MediaType.parse("application/json");')
        lines.append(f'RequestBody body = RequestBody.create("{escaped}", mediaType);')

    lines.append("Request request = new Request.Builder()")
    lines.append(f'    .url("{url}")')
    for key, value in headers:
        lines.append(f'    .addHeader("{key}", "{value}")')
    method = endpoint.method.lower()
    if method in {"get", "head", "delete"}:
        lines.append(f"    .{method}()")
    else:
        lines.append(f"    .{method}(body)")
    lines.append("    .build();")
    lines.extend(
        [
            "try (Response response = client.newCall(request).execute()) {",
            "    System.out.println(response.code());",
            "    System.out.println(response.body().string());",
            "}",
        ]
    )
    return "\n".join(lines)


def _python(endpoint: ApiEndpoint, url: str, headers: list[tuple[str, str]], body: Any) -> str:
    lines = ["import requests", "", "resp = requests.request("]
    lines.append(f'    "{endpoint.method}",')
    lines.append(f'    "{url}",')
    header_dict = "{" + ", ".join(f'"{key}": "{value}"' for key, value in headers) + "}"
    lines.append(f"    headers={header_dict},")
    if body is not None:
        lines.append(f"    json={_body_text(body)},")
    lines.append("    timeout=30,")
    lines.append(")")
    lines.append("print(resp.status_code, resp.text)")
    return "\n".join(lines)


def generate(endpoint: ApiEndpoint, lang: str, base_url: str | None = None) -> str:
    normalized = (lang or "").lower()
    if normalized not in SUPPORTED_LANGS:
        raise ValueError(f"不支持的示例语言: {lang}")

    path_params, query_params, body = _collect_params(endpoint)
    url = _build_url(base_url or DEFAULT_BASE_URL, endpoint.path, path_params, query_params)
    headers = _request_headers(body is not None)

    if normalized == "curl":
        return _curl(endpoint, url, headers, body)
    if normalized == "postman":
        return _postman(endpoint, url, headers, body, query_params)
    if normalized == "java":
        return _java(endpoint, url, headers, body)
    return _python(endpoint, url, headers, body)
