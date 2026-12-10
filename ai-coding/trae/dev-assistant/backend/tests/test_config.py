import pytest

from app.core.config import Settings


@pytest.fixture(autouse=True)
def clear_app_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "APP_CONFIG_FILE",
        "APP__NAME",
        "APP__VERSION",
        "APP__ENVIRONMENT",
        "APP__SERVER__HOST",
        "APP__SERVER__PORT",
    ):
        monkeypatch.delenv(name, raising=False)


def test_load_default_yaml() -> None:
    settings = Settings()

    assert settings.name == "dev-assistant"
    assert settings.version == "0.1.0"
    assert settings.environment == "development"
    assert settings.server.host == "0.0.0.0"
    assert settings.server.port == 8000


def test_load_yaml_from_config_file(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_file = tmp_path / "custom.yaml"
    config_file.write_text(
        "name: yaml-app\n"
        "version: 1.2.3\n"
        "environment: test\n"
        "server:\n"
        "  host: 127.0.0.1\n"
        "  port: 9100\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("APP_CONFIG_FILE", str(config_file))

    settings = Settings()

    assert settings.name == "yaml-app"
    assert settings.version == "1.2.3"
    assert settings.environment == "test"
    assert settings.server.host == "127.0.0.1"
    assert settings.server.port == 9100


def test_environment_overrides_yaml(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_file = tmp_path / "custom.yaml"
    config_file.write_text(
        "name: yaml-app\n"
        "environment: test\n"
        "server:\n"
        "  host: 127.0.0.1\n"
        "  port: 9100\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("APP_CONFIG_FILE", str(config_file))
    monkeypatch.setenv("APP__NAME", "env-app")
    monkeypatch.setenv("APP__SERVER__HOST", "0.0.0.0")
    monkeypatch.setenv("APP__SERVER__PORT", "9200")

    settings = Settings()

    assert settings.name == "env-app"
    assert settings.environment == "test"
    assert settings.server.host == "0.0.0.0"
    assert settings.server.port == 9200
