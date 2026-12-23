import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def city() -> str:
    return os.environ.get("UC_CITY", "pune")


def catalog_dir() -> Path:
    return Path(os.environ.get("UC_CATALOG_DIR", str(BASE_DIR / "data" / "catalog")))


def catalog_path(city_name: str | None = None) -> Path:
    return catalog_dir() / f"{city_name or city()}.json"


def session_path() -> Path:
    raw = os.environ.get("UC_SESSION_PATH", "~/.urbancompany_mcp/cookies/auth.json")
    return Path(raw).expanduser()


def headless() -> bool:
    return os.environ.get("HEADLESS", "true").lower() == "true"


def serve_sse() -> bool:
    return os.environ.get("SERVE_HTTPS", "").lower() == "true"


def cookie_db() -> Path | None:
    raw = os.environ.get("UC_COOKIE_DB")
    return Path(raw).expanduser() if raw else None


def import_browser_cookies() -> bool:
    return os.environ.get("UC_COOKIE_IMPORT", "true").lower() == "true"


MODES = ("api", "ui", "auto")


def mode() -> str:
    value = os.environ.get("UC_MODE", "auto").lower()
    return value if value in MODES else "auto"
