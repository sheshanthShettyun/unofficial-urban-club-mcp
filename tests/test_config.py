from pathlib import Path
from src import config


def test_city_defaults_to_pune(monkeypatch):
    monkeypatch.delenv("UC_CITY", raising=False)
    assert config.city() == "pune"


def test_catalog_path_uses_city_override(monkeypatch, tmp_path):
    monkeypatch.setenv("UC_CATALOG_DIR", str(tmp_path))
    assert config.catalog_path("mumbai") == tmp_path / "mumbai.json"


def test_session_path_expands_home(monkeypatch, tmp_path):
    monkeypatch.setenv("UC_SESSION_PATH", str(tmp_path / "auth.json"))
    assert config.session_path() == tmp_path / "auth.json"


def test_headless_and_sse_flags(monkeypatch):
    monkeypatch.setenv("HEADLESS", "false")
    monkeypatch.setenv("SERVE_HTTPS", "true")
    assert config.headless() is False
    assert config.serve_sse() is True


def test_mode_default_and_validation(monkeypatch):
    monkeypatch.delenv("UC_MODE", raising=False)
    assert config.mode() == "auto"
    monkeypatch.setenv("UC_MODE", "banana")
    assert config.mode() == "auto"
    monkeypatch.setenv("UC_MODE", "API")
    assert config.mode() == "api"
