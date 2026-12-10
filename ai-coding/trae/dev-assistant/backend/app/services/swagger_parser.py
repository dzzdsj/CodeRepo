import json
from pathlib import Path
from typing import Any

import yaml

HTTP_METHODS = ("get", "post", "put", "delete", "patch", "head", "options")


def load_spec(file_path: str, file_type: str) -> dict[str, Any]:
    raw = Path(file_path).read_text(encoding="utf-8", errors="replace")
    if file_type.lower() in {"yaml", "yml"}:
        data = yaml.safe_load(raw)
    else:
        data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("OpenAPI 文档格式不正确")
    return data


def is_swagger(spec: dict[str, Any]) -> bool:
    return "openapi" in spec or "swagger" in spec


def _resolve_ref(spec: dict[str, Any], ref: str) -> dict[str, Any]:
    if not ref.startswith("#/"):
        return {}
    node: Any = spec
    for part in ref[2:].split("/"):
        if not isinstance(node, dict) or part not in node:
            return {}
        node = node[part]
    return node if isinstance(node, dict) else {}


def _schema_type(schema: dict[str, Any] | None) -> str | None:
    if not schema:
        return None
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    if "type" in schema:
        return str(schema["type"])
    if "properties" in schema:
        return "object"
    return None


def _normalize_parameter(spec: dict[str, Any], param: dict[str, Any]) -> dict[str, Any]:
    if "$ref" in param:
        param = {**_resolve_ref(spec, param["$ref"]), **{k: v for k, v in param.items() if k != "$ref"}}
    return {
        "name": param.get("name"),
        "in": param.get("in"),
        "required": bool(param.get("required", False)),
        "type": param.get("type") or _schema_type(param.get("schema")),
        "description": param.get("description"),
    }


def _request_body_parameters(spec: dict[str, Any], body: dict[str, Any]) -> list[dict[str, Any]]:
    content = body.get("content") or {}
    schema = {}
    for media in content.values():
        if isinstance(media, dict) and media.get("schema"):
            schema = media["schema"]
            break
    return [
        {
            "name": "body",
            "in": "body",
            "required": bool(body.get("required", False)),
            "type": _schema_type(schema),
            "description": body.get("description"),
        }
    ]


def _response_example(responses: dict[str, Any]) -> dict[str, Any]:
    ordered = sorted(
        responses.items(),
        key=lambda item: (not str(item[0]).startswith("2"), str(item[0])),
    )
    for code, response in ordered:
        content = (response or {}).get("content") or {}
        for media in content.values():
            if isinstance(media, dict) and "example" in media:
                return {"status": str(code), "body": media["example"]}
    return {}


def parse_endpoints(spec: dict[str, Any]) -> list[dict[str, Any]]:
    system = ((spec.get("info") or {}).get("title")) or None
    base_path = spec.get("basePath") or ""
    endpoints: list[dict[str, Any]] = []

    for raw_path, path_item in (spec.get("paths") or {}).items():
        if not isinstance(path_item, dict):
            continue
        shared_params = path_item.get("parameters") or []
        for method in HTTP_METHODS:
            operation = path_item.get(method)
            if not isinstance(operation, dict):
                continue

            parameters = [
                _normalize_parameter(spec, param)
                for param in [*shared_params, *(operation.get("parameters") or [])]
            ]
            if operation.get("requestBody"):
                parameters.extend(
                    _request_body_parameters(spec, operation["requestBody"])
                )

            responses = {
                str(code): (response or {}).get("description") or ""
                for code, response in (operation.get("responses") or {}).items()
            }
            errors = [
                {"code": code, "description": description}
                for code, description in responses.items()
                if code.startswith("4") or code.startswith("5")
            ]
            examples = _response_example(operation.get("responses") or {})

            path = f"{base_path}{raw_path}" if base_path else raw_path
            endpoint = {
                "system": system,
                "method": method.upper(),
                "path": path,
                "summary": operation.get("summary"),
                "description": operation.get("description"),
                "parameters": parameters,
                "responses": responses,
                "errors": errors,
                "examples": examples,
            }
            endpoint["text"] = build_endpoint_text(endpoint)
            endpoints.append(endpoint)

    return endpoints


def build_endpoint_text(endpoint: dict[str, Any]) -> str:
    lines = [f"{endpoint['method']} {endpoint['path']}"]
    if endpoint.get("summary"):
        lines.append(f"摘要: {endpoint['summary']}")
    if endpoint.get("description"):
        lines.append(f"说明: {endpoint['description']}")
    parameters = endpoint.get("parameters") or []
    if parameters:
        parts = []
        for param in parameters:
            required = "必填" if param.get("required") else "可选"
            parts.append(
                f"{param.get('name')}({param.get('in')},{param.get('type') or 'unknown'},{required})"
                f" {param.get('description') or ''}".strip()
            )
        lines.append("参数: " + "; ".join(parts))
    responses = endpoint.get("responses") or {}
    if responses:
        lines.append(
            "响应: " + "; ".join(f"{code} {description}".strip() for code, description in responses.items())
        )
    return "\n".join(lines)
