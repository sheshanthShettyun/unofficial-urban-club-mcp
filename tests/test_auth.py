import asyncio
from pathlib import Path
from src.auth.service import UrbanAuth, is_heavy_asset, redact


class StubPage:
    def __init__(self, authenticated: bool):
        self.authenticated = authenticated
        self.closed = False

    def is_closed(self) -> bool:
        return self.closed

    async def evaluate(self, _js: str) -> bool:
        return self.authenticated


def test_redact_masks_six_digit_codes():
    assert redact("Entered OTP 123456 ok") == "Entered OTP ****** ok"


def test_is_heavy_asset():
    assert is_heavy_asset("image")
    assert is_heavy_asset("font")
    assert not is_heavy_asset("document")
    assert not is_heavy_asset("script")


def test_is_logged_in_true_from_localstorage_probe():
    auth = UrbanAuth(session_path=Path("/tmp/x.json"))
    auth.page = StubPage(True)
    assert asyncio.run(auth.is_logged_in()) is True


def test_is_logged_in_false_when_page_closed():
    auth = UrbanAuth(session_path=Path("/tmp/x.json"))
    auth.page = StubPage(True)
    auth.page.closed = True
    assert asyncio.run(auth.is_logged_in()) is False


def test_login_refuses_headless():
    auth = UrbanAuth(headless=True, session_path=Path("/tmp/x.json"))
    try:
        asyncio.run(auth.login("9000000000"))
    except RuntimeError as exc:
        assert "HEADLESS=false" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")
