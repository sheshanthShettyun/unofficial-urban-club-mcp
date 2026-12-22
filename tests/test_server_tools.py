import asyncio
import json
from types import SimpleNamespace

import pytest

from src import server


EXPECTED = {
    "check_login", "login", "enter_otp", "search_services", "get_service_options",
    "match_problem", "add_to_cart", "remove_from_cart", "check_cart", "clear_cart",
    "set_city", "get_addresses", "select_address", "get_slots", "select_slot",
    "proceed_to_payment", "select_payment_method", "get_upi_qr",
}


@pytest.fixture(autouse=True)
def reset_context(monkeypatch):
    """Isolate the module-level context between tests."""
    monkeypatch.delenv("UC_CITY", raising=False)
    server.ctx.auth = None
    server.ctx.order = None
    server.ctx.catalog = None
    server.ctx._catalog_city = None
    yield


class FakePage:
    def is_closed(self):
        return False


class FakeAuth:
    page = FakePage()

    async def is_logged_in(self):
        return False


class LoggedInAuth(FakeAuth):
    async def is_logged_in(self):
        return True


class LoginAuth(FakeAuth):
    """Fake auth whose browser login completes after a number of polls."""

    def __init__(self, polls_until_logged_in: int | None):
        self.polls_until_logged_in = polls_until_logged_in
        self.polls = 0
        self.saved = 0
        self.login_calls: list[str] = []

    async def login(self, phone_number: str) -> str:
        self.login_calls.append(phone_number)
        return "OTP requested."

    async def is_logged_in(self):
        self.polls += 1
        if self.polls_until_logged_in is None:
            return False
        return self.polls > self.polls_until_logged_in

    async def save_session(self) -> None:
        self.saved += 1


def test_server_exposes_expected_tools():
    names = {t.name for t in asyncio.run(server.mcp.list_tools())}
    assert EXPECTED <= names


def test_no_pay_tool_exists():
    names = {t.name for t in asyncio.run(server.mcp.list_tools())}
    assert not any("pay_now" == n or n == "confirm_payment" for n in names)


def test_search_services_works_without_browser(monkeypatch, tmp_path):
    catalog = {"city": "pune", "crawled_at": "x", "depth": "tree",
               "categories": [{"name": "Repairs", "url": "u", "services": [
                   {"id": "fan", "name": "Fan Repair", "url": "https://www.urbancompany.com/pune/fan-repair"}]}]}
    (tmp_path / "pune.json").write_text(json.dumps(catalog))
    monkeypatch.setenv("UC_CATALOG_DIR", str(tmp_path))
    server.ctx.catalog = None
    out = asyncio.run(server.search_services("fan"))
    assert "Fan Repair" in out and "fan" in out


def test_initial_catalog_city_honors_uc_city(monkeypatch):
    # ctx was created at import time; the city must still come from the
    # environment at first use, after .env has been loaded.
    monkeypatch.setenv("UC_CITY", "mumbai")
    assert server.ctx.catalog_city == "mumbai"


def test_login_tool_persists_session_after_browser_login(monkeypatch):
    # The default flow is the user typing the OTP in the visible browser: the
    # tool must notice the completed login and save the session itself.
    monkeypatch.setattr(server, "LOGIN_TIMEOUT_SECONDS", 1)
    monkeypatch.setattr(server, "LOGIN_POLL_SECONDS", 0)
    auth = LoginAuth(polls_until_logged_in=1)
    server.ctx.auth = auth

    out = asyncio.run(server.login("9000000000"))

    assert auth.login_calls == ["9000000000"]
    assert auth.saved == 1
    assert "Session saved" in out


def test_login_tool_does_not_save_when_login_never_completes(monkeypatch):
    monkeypatch.setattr(server, "LOGIN_TIMEOUT_SECONDS", 0)
    monkeypatch.setattr(server, "LOGIN_POLL_SECONDS", 0)
    auth = LoginAuth(polls_until_logged_in=None)
    server.ctx.auth = auth

    out = asyncio.run(server.login("9000000000"))

    assert auth.saved == 0
    assert "not saved" in out.lower()


def test_check_login_saves_session_for_a_completed_browser_login():
    auth = LoginAuth(polls_until_logged_in=0)
    server.ctx.auth = auth

    out = asyncio.run(server.check_login())

    assert auth.saved == 1
    assert "Logged in" in out


def test_browser_tool_reports_expired_session():
    class FakeOrder:
        async def get_cart_items(self):
            raise AssertionError("the cart must not be touched when logged out")

    server.ctx.auth = FakeAuth()
    server.ctx.order = FakeOrder()

    out = asyncio.run(server.check_cart())

    assert "Session expired" in out
    assert "login" in out


def test_add_to_cart_warns_on_city_mismatch(monkeypatch):
    monkeypatch.setenv("UC_CITY", "pune")
    server.ctx.catalog = SimpleNamespace(
        get=lambda service_id: SimpleNamespace(
            url="https://www.urbancompany.com/pune/fan-repair"
        )
    )
    server.ctx.catalog_city = "delhi"

    calls = []

    class FakeOrder:
        async def add_to_cart(
            self, service_url, package=None, options=None, quantity=1
        ):
            calls.append((service_url, package, options, quantity))
            return "Added to cart."

    server.ctx.auth = LoggedInAuth()
    server.ctx.order = FakeOrder()

    out = asyncio.run(server.add_to_cart("fan", package="Fan repair", quantity=2))

    assert "Warning" in out
    assert "delhi" in out and "pune" in out
    assert "Added to cart." in out
    assert calls == [
        ("https://www.urbancompany.com/pune/fan-repair", "Fan repair", None, 2)
    ]
