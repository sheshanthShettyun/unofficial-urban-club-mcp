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


# Coordinates of the smallest *visible* element whose text equals (or starts
# with) the wanted label. Measured right before every click: React Native Web
# re-renders and a stale position would click the wrong element.
TEXT_COORDS_JS = """
(text) => {
  const target = text.toLowerCase();
  const els = [...document.querySelectorAll(
      '[role="button"], button, a[href], input, label, div, p, span, h1, h2, h3, h4'
    )]
    .map(el => ({ el, text: (el.innerText || '').trim().toLowerCase(), rect: el.getBoundingClientRect() }))
    .filter(x => x.text && x.rect.width && x.rect.height &&
                 (x.text === target || x.text.startsWith(target)))
    .sort((a, b) => {
      const exact = (a.text === target ? 0 : 1) - (b.text === target ? 0 : 1);
      if (exact) return exact;
      return a.el.querySelectorAll('*').length - b.el.querySelectorAll('*').length;
    });
  const best = els.length ? els[0] : null;
  if (!best) return null;
  best.el.scrollIntoView({ block: 'center' });
  const r = best.el.getBoundingClientRect();
  if (!r.width || !r.height) return null;
  return { x: r.x + r.width / 2, y: r.y + r.height / 2, text: (best.el.innerText || '').slice(0, 80) };
}
"""


class BaseService:
    def __init__(self, page, manager: "UrbanOrder | None" = None):
        self.page = page
        self.manager = manager

    # -- Text-anchored helpers --------------------------------------------
    # The live site is React Native Web with hashed classes, so controls are
    # found by their visible text and clicked at measured coordinates.

    async def _text_coords(self, text: str) -> dict | None:
        """Center coordinates of the smallest visible element labelled `text`."""
        return await self.page.evaluate(TEXT_COORDS_JS, text)

    async def _click_text(self, text: str, attempts: int = 3) -> bool:
        """Real mouse click on the element labelled `text`, re-measured per try.

        Refuses outright when the requested label names a final payment or
        order action; the guard also re-checks the element's own text so a
        generic label cannot smuggle in a pay button.
        """
        if is_forbidden_click(text):
            raise UnsafeClickError(
                f"Refusing to click {text!r}: it would trigger a payment."
            )
        for _ in range(attempts):
            coords = await self._text_coords(text)
            if coords:
                if is_forbidden_click(str(coords.get("text") or "")):
                    raise UnsafeClickError(
                        f"Refusing to click {text!r}: matched "
                        f"{coords.get('text')!r}, a payment control."
                    )
                await self.page.mouse.click(coords["x"], coords["y"])
                await self.page.wait_for_timeout(800)
                return True
            await self.page.wait_for_timeout(500)
        return False

    async def _wait_for_text(self, text: str, timeout_ms: int = 15000) -> bool:
        """True once `text` appears in the page's visible text (bounded)."""
        try:
            await self.page.wait_for_function(
                "(text) => (document.body.innerText || '')"
                ".toLowerCase().includes(text.toLowerCase())",
                arg=text,
                timeout=timeout_ms,
            )
            return True
        except Exception:
            return False

    async def _wait_for_text_gone(self, text: str, timeout_ms: int = 15000) -> bool:
        """True once `text` leaves the page's visible text (bounded)."""
        try:
            await self.page.wait_for_function(
                "(text) => !(document.body.innerText || '')"
                ".toLowerCase().includes(text.toLowerCase())",
                arg=text,
                timeout=timeout_ms,
            )
            return True
        except Exception:
            return False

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
