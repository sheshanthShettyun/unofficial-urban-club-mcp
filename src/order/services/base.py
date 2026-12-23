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

# Labels that are safe only in one context: "Proceed to pay" advances checkout
# to the payment step, but the same label on the UPI-ID form sends a collect
# request. The guard refuses it while the UPI-ID form is open.
CONDITIONAL_PAYMENT_TEXTS: tuple[str, ...] = ("proceed to pay",)
UPI_FORM_MARKERS: tuple[str, ...] = ("Add new UPI",)
UPI_ID_INPUT = "input[placeholder*='@upi']"


class UnsafeClickError(RuntimeError):
    """Raised when a click would trigger a final payment/order action."""


def is_forbidden_click(text: str) -> bool:
    """True when the element text names a final payment or order action."""
    normalized = text.lower().strip()
    return any(forbidden in normalized for forbidden in FORBIDDEN_CLICK_TEXTS)


def is_conditional_payment_click(text: str) -> bool:
    """True when the label is a payment trigger outside its one safe context."""
    normalized = text.lower().strip()
    return any(item in normalized for item in CONDITIONAL_PAYMENT_TEXTS)


# Coordinates of the smallest *visible* element whose text equals the wanted
# label (exact) or starts with it (prefix mode). Measured right before every
# click: React Native Web re-renders and a stale position would click the
# wrong element.
TEXT_COORDS_JS = """
(args) => {
  const target = args.text.toLowerCase();
  const exactOnly = args.exact !== false;
  const els = [...document.querySelectorAll(
      '[role="button"], button, a[href], input, label, div, p, span, h1, h2, h3, h4'
    )]
    .map(el => ({ el, text: (el.innerText || '').trim().toLowerCase(), rect: el.getBoundingClientRect() }))
    .filter(x => x.text && x.rect.width && x.rect.height &&
                 (x.text === target || (!exactOnly && x.text.startsWith(target))))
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

    async def _text_coords(self, text: str, exact: bool = True) -> dict | None:
        """Center coordinates of the smallest visible element labelled `text`."""
        return await self.page.evaluate(
            TEXT_COORDS_JS, {"text": text, "exact": exact}
        )

    async def _upi_pay_form_open(self) -> bool:
        """True when the UPI-ID form (whose pay button is a collect request) is open."""
        try:
            input_el = self.page.locator(UPI_ID_INPUT).first
            if await input_el.count() and await input_el.is_visible():
                return True
        except Exception:
            pass
        for marker in UPI_FORM_MARKERS:
            if await self._wait_for_text(marker, 300):
                return True
        return False

    async def _click_text(
        self, text: str, attempts: int = 3, exact: bool = True
    ) -> bool:
        """Real mouse click on the element labelled `text`, re-measured per try.

        Exact matching by default, so "Proceed" can never prefix-match
        "Proceed to pay". Refuses outright when the requested label names a
        final payment or order action; the guard also re-checks the element's
        own text and the UPI-form context so a generic label cannot smuggle
        in a collect/payment trigger.
        """
        if is_forbidden_click(text):
            raise UnsafeClickError(
                f"Refusing to click {text!r}: it would trigger a payment."
            )
        for _ in range(attempts):
            coords = await self._text_coords(text, exact=exact)
            if coords:
                matched = str(coords.get("text") or "")
                if is_forbidden_click(matched):
                    raise UnsafeClickError(
                        f"Refusing to click {text!r}: matched "
                        f"{matched!r}, a payment control."
                    )
                if is_conditional_payment_click(matched) and await self._upi_pay_form_open():
                    raise UnsafeClickError(
                        f"Refusing to click {matched!r}: the UPI-ID form is "
                        "open, so it would send a collect request."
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
        if is_conditional_payment_click(text) and await self._upi_pay_form_open():
            raise UnsafeClickError(
                f"Refusing to click {description}: {text!r} on the UPI-ID form "
                "would send a collect request."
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
