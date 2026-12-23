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


class FakeOverlayLocator:
    """Locator that exists (or not) with some visible text."""

    def __init__(self, text: str | None):
        self.text = text
        self.clicked = False

    @property
    def first(self):
        return self

    async def count(self) -> int:
        return 0 if self.text is None else 1

    async def is_visible(self) -> bool:
        return self.text is not None

    async def inner_text(self) -> str:
        return self.text or ""

    async def click(self, **kwargs) -> None:
        self.clicked = True

    async def scroll_into_view_if_needed(self, **kwargs) -> None:
        pass


class FakeOverlayPage:
    """Page where only `visible_selector` (or every selector) matches."""

    def __init__(self, text: str, visible_selector: str | None = None):
        self.text = text
        self.visible_selector = visible_selector
        self.locators: dict[str, FakeOverlayLocator] = {}

    def locator(self, selector: str):
        if selector not in self.locators:
            matches = self.visible_selector is None or selector == self.visible_selector
            self.locators[selector] = FakeOverlayLocator(
                self.text if matches else None
            )
        return self.locators[selector]

    async def wait_for_timeout(self, ms: int) -> None:
        pass


def test_dismiss_overlays_refuses_payment_control():
    page = FakeOverlayPage("Pay Now")
    service = BaseService(page=page)
    with pytest.raises(UnsafeClickError):
        asyncio.run(service._dismiss_overlays())
    assert all(not locator.clicked for locator in page.locators.values())


def test_dismiss_overlays_clicks_close_control():
    page = FakeOverlayPage("Close")
    service = BaseService(page=page)
    asyncio.run(service._dismiss_overlays())
    assert any(locator.clicked for locator in page.locators.values())


def test_dismiss_overlays_skips_generic_modal_buttons():
    # A bare "first button in any Modal/Overlay" click could be the final pay
    # control (an icon button has no text for the guard to inspect), so those
    # broad selectors must not be used at all.
    page = FakeOverlayPage("Pay Now", visible_selector="div[class*='Modal'] button")
    service = BaseService(page=page)
    asyncio.run(service._dismiss_overlays())
    assert all(not locator.clicked for locator in page.locators.values())


def test_click_text_refuses_final_payment_label():
    service = BaseService(page=None)
    with pytest.raises(UnsafeClickError):
        asyncio.run(service._click_text("Pay Now"))
