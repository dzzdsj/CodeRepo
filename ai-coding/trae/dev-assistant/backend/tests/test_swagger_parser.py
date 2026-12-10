from app.services import swagger_parser

SPEC = {
    "openapi": "3.0.0",
    "info": {"title": "Demo API", "version": "1.0"},
    "paths": {
        "/users/{id}": {
            "parameters": [
                {
                    "name": "id",
                    "in": "path",
                    "required": True,
                    "schema": {"type": "string"},
                    "description": "用户 ID",
                }
            ],
            "get": {
                "summary": "查询用户",
                "description": "按 ID 查询用户详情",
                "parameters": [
                    {
                        "name": "verbose",
                        "in": "query",
                        "schema": {"type": "boolean"},
                        "description": "是否返回详情",
                    }
                ],
                "responses": {
                    "200": {"description": "成功"},
                    "404": {
                        "description": "用户不存在",
                        "content": {"application/json": {"example": {"code": 40401}}},
                    },
                },
            },
            "delete": {
                "summary": "删除用户",
                "responses": {
                    "204": {"description": "已删除"},
                    "500": {"description": "服务异常"},
                },
            },
        },
        "/users": {
            "post": {
                "summary": "创建用户",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {"schema": {"$ref": "#/components/schemas/User"}}
                    },
                },
                "responses": {
                    "201": {"description": "创建成功"},
                    "400": {"description": "参数错误"},
                },
            }
        },
    },
    "components": {"schemas": {"User": {"type": "object"}}},
}


def test_is_swagger():
    assert swagger_parser.is_swagger(SPEC) is True
    assert swagger_parser.is_swagger({"hello": "world"}) is False


def test_parse_endpoints_counts_and_fields():
    endpoints = swagger_parser.parse_endpoints(SPEC)
    assert len(endpoints) == 3

    by_key = {(item["method"], item["path"]): item for item in endpoints}
    get_user = by_key[("GET", "/users/{id}")]
    assert get_user["system"] == "Demo API"
    assert get_user["summary"] == "查询用户"

    params = {param["name"]: param for param in get_user["parameters"]}
    assert params["id"]["in"] == "path"
    assert params["id"]["required"] is True
    assert params["id"]["type"] == "string"
    assert params["verbose"]["type"] == "boolean"

    assert get_user["responses"]["200"] == "成功"
    assert get_user["errors"] == [{"code": "404", "description": "用户不存在"}]
    assert get_user["examples"] == {"status": "404", "body": {"code": 40401}}
    assert "GET /users/{id}" in get_user["text"]
    assert "verbose" in get_user["text"]

    create_user = by_key[("POST", "/users")]
    body = [param for param in create_user["parameters"] if param["in"] == "body"]
    assert body and body[0]["type"] == "User" and body[0]["required"] is True
    assert {"code": "400", "description": "参数错误"} in create_user["errors"]


def test_parse_endpoints_resolves_missing_ref_gracefully():
    spec = {
        "openapi": "3.0.0",
        "paths": {
            "/x": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json": {"schema": {"$ref": "#/components/schemas/Missing"}}
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    endpoints = swagger_parser.parse_endpoints(spec)
    assert endpoints[0]["parameters"][0]["type"] == "Missing"


def test_load_spec_supports_yaml(tmp_path):
    path = tmp_path / "api.yaml"
    path.write_text(
        "openapi: 3.0.0\ninfo:\n  title: YAML API\npaths:\n  /ping:\n    get:\n"
        "      summary: ping\n      responses:\n        '200':\n          description: pong\n",
        encoding="utf-8",
    )
    spec = swagger_parser.load_spec(str(path), "yaml")
    endpoints = swagger_parser.parse_endpoints(spec)
    assert endpoints[0]["path"] == "/ping"
    assert endpoints[0]["system"] == "YAML API"
