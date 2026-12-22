"""Base service for Urban Company order flows, with the payment click guard.

Every click on a control that could complete a payment or place an order is
refused here, before any attempt (normal, force or JS) is made.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..urban_order import UrbanOrder

# Button texts that trigger an irreversible payment/order action. Matching is
# substring-based after lowercasing, so "Pay Now (₹499)" is refused too.
FORBIDDEN_CLICK_TEXTS: tuple[str, ...] = (
    "pay now",
    "confirm payment",
    "make payment",
    "complete payment",
    "place order",
)


class UnsafeClickError(RuntimeError):
    """Raised when a click would trigger a final payment/order action."""


def is_forbidden_click(text: str) -> bool:
    """True when the element text names a final payment or order action."""
    normalized = text.lower().strip()
    return any(forbidden in normalized for forbidden in FORBIDDEN_CLICK_TEXTS)


class BaseService:
    def __init__(self, page, manager: "UrbanOrder | None" = None):
        self.page = page
        self.manager = manager

    async def _dismiss_overlays(self) -> None:
        """Dismiss popups using close-only controls, through the payment guard.

        Only close affordances are targeted: a generic "first button of any
        Modal/Overlay" can be the final pay control (possibly an icon button
        with no text for the guard to inspect), so those selectors are
        deliberately absent. Every click goes through `_safe_click`, which
        raises `UnsafeClickError` before touching a payment control.
        """
        for selector in [
            "button[aria-label='close']",
            "button[aria-label='Close']",
            "button:has-text('✕')",
            "button:has-text('×')",
        ]:
            try:
                locator = self.page.locator(selector).first
                if not await locator.count() or not await locator.is_visible():
                    continue
            except Exception:
                continue
            await self._safe_click(
                locator, f"overlay close control {selector!r}", timeout=2000
            )
            await self.page.wait_for_timeout(300)

    async def _safe_click(
        self, locator, description: str = "element", timeout: int = 10000
    ) -> bool:
        """Click with fallbacks, refusing payment/order buttons first.

        Ladder: normal click -> force click -> JavaScript click. Returns True on
        the first success, False when every attempt failed.
        """
        try:
            text = await locator.inner_text()
        except Exception:
            text = ""
        if is_forbidden_click(text):
            raise UnsafeClickError(
                f"Refusing to click {description}: {text!r} would trigger a payment."
            )

        try:
            await locator.scroll_into_view_if_needed(timeout=5000)
            await self.page.wait_for_timeout(300)
        except Exception:
            pass

        # Attempt 1: normal click
        try:
            await locator.click(timeout=timeout)
            return True
        except Exception as exc:
            print(f"Normal click failed on {description}: {exc}")

        # Attempt 2: force click (bypasses actionability checks)
        try:
            await locator.click(force=True, timeout=5000)
            print(f"Force click succeeded on {description}.")
            return True
        except Exception as exc:
            print(f"Force click failed on {description}: {exc}")

        # Attempt 3: JavaScript click (last resort)
        try:
            await locator.evaluate("el => el.click()")
            print(f"JS click succeeded on {description}.")
            return True
        except Exception as exc:
            print(f"JS click failed on {description}: {exc}")

        return False
