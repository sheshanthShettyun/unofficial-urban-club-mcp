import asyncio
import pytest
from src.order.services.base import BaseService, UnsafeClickError, is_forbidden_click


class FakeLocator:
    def __init__(self, text: str):
        self.text = text
        self.clicked = False

    async def inner_text(self) -> str:
        return self.text

    async def click(self, **kwargs) -> None:
        self.clicked = True

    async def scroll_into_view_if_needed(self, **kwargs) -> None:
        pass


def test_is_forbidden_click_matrix():
    assert is_forbidden_click("Pay Now")
    assert is_forbidden_click("  CONFIRM PAYMENT ")
    assert not is_forbidden_click("ADD")


def test_safe_click_refuses_final_pay_button():
    locator = FakeLocator("Pay Now")
    service = BaseService(page=None)
    with pytest.raises(UnsafeClickError):
        asyncio.run(service._safe_click(locator, "pay"))
    assert locator.clicked is False


def test_safe_click_allows_normal_button():
    locator = FakeLocator("ADD")
    service = BaseService(page=None)
    assert asyncio.run(service._safe_click(locator, "add")) is True
    assert locator.clicked is True
