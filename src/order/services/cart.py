"""Cart operations on the Urban Company checkout page.

"View Cart" opens the checkout journey (``/journey/checkout``), a React
Native Web page with hashed class names. Everything here is anchored on
visible text and on the page's line-item rows, and every click is a real
mouse click at coordinates measured right before it.

The cart never pays: this module only adds/removes items and reads the bill.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .base import BaseService
from .options import OptionsService

CHECKOUT_URL_MARKER = "/journey/checkout"

# Labels that open the checkout page from a service page.
CART_OPEN_TEXTS: tuple[str, ...] = ("View Cart", "Go to Cart")

# ADD control on a service page (before the item is in the cart).
ADD_BUTTON_SELECTORS: tuple[str, ...] = (
    "button[class*='AddButton']",
    "div[class*='AddToCart'] button",
    "button:has-text('Add')",
)

# Quantity stepper controls.
PLUS_BUTTON_SELECTORS: tuple[str, ...] = (
    ".icon-plus",
    "button[class*='Plus']",
    "[class*='Stepper'] button:text-is('+')",
    "button:text-is('+')",
)

# The whole checkout page text, bounded. Parsed in Python by
# `parse_checkout_text` so the extraction is testable without a browser.
CHECKOUT_TEXT_JS = "() => (document.body.innerText || '').slice(0, 30000)"

# The decrement control of a line item: its aria-label reads
# "<item> Total item count will become<N>", N being the count after the
# click. The smallest N is the minus button (0 removes the item).
ITEM_DECREMENT_JS = """
(name) => {
  const target = (name || '').toLowerCase();
  const controls = [...document.querySelectorAll('[role="button"], button')]
    .map(el => {
      const label = (el.getAttribute('aria-label') || '').toLowerCase();
      const match = label.match(/total item count will become(\\d+)/);
      const rect = el.getBoundingClientRect();
      return { label, target: match ? parseInt(match[1], 10) : null, rect };
    })
    .filter(x => x.target !== null && x.rect.width && x.rect.height &&
                 (!target || x.label.includes(target)));
  if (!controls.length) return null;
  controls.sort((a, b) => a.target - b.target);
  const control = controls[0];
  return {
    x: control.rect.x + control.rect.width / 2,
    y: control.rect.y + control.rect.height / 2,
    label: control.label,
    becomes: control.target,
  };
}
"""

_PRICE_RE = re.compile(r"^₹\s*([\d,]+)")


@dataclass(frozen=True)
class CartItem:
    name: str
    variant: str = ""
    price: str = ""
    quantity: int = 1


def format_cart(items: list[CartItem], total: str = "", address: str = "") -> str:
    """Render cart items as one line each, then total/address when known."""
    if not items:
        return "Cart is empty."
    lines: list[str] = []
    for item in items:
        line = f"• {item.name}"
        if item.variant:
            line += f" ({item.variant})"
        if item.price:
            line += f" – {item.price}"
        line += f" – Qty: {item.quantity}"
        lines.append(line)
    if total:
        lines.append(f"Total: {total}")
    if address:
        lines.append(f"Address: {address}")
    return "\n".join(lines)


def parse_checkout_text(raw: str) -> dict:
    """Extract line items, bill and address from the checkout page text.

    The page renders each line item as a name followed by its prices
    (current first, struck-through second), then a "Total bill" block and
    an "Amount to pay" block. Stepper digits and "Add" labels are noise.
    """
    lines = [line.strip() for line in (raw or "").splitlines() if line.strip()]
    items: list[dict] = []
    pending: dict | None = None
    total_prices: list[str] = []
    amount_to_pay = ""
    address_lines: list[str] = []
    mode = "items"
    collecting_address = False

    for line in lines:
        low = line.lower()
        if collecting_address:
            if low in ("edit", "slot") or low.startswith("send booking"):
                collecting_address = False
            else:
                address_lines.append(line.lstrip("-–• ").strip())
            continue
        if low == "address":
            collecting_address = True
            continue
        if low == "total bill":
            if pending and pending["prices"]:
                items.append(pending)
            pending = None
            mode = "total"
            continue
        if low == "amount to pay":
            mode = "amount"
            continue
        price = _PRICE_RE.match(line)
        if price:
            value = f"₹{price.group(1)}"
            if mode == "total":
                total_prices.append(value)
            elif mode == "amount" and not amount_to_pay:
                amount_to_pay = value
            elif pending is not None:
                pending["prices"].append(value)
            continue
        if mode != "items":
            continue
        if low == "add" or line.isdigit():
            continue
        if pending and pending["prices"]:
            items.append(pending)
        pending = {"name": line, "prices": []}
    if pending and pending["prices"]:
        items.append(pending)

    address = " – ".join(address_lines[:3]) if address_lines else ""
    if address.lower().startswith("select address"):
        address = ""
    return {
        "items": items,
        "total": total_prices[0] if total_prices else "",
        "amount_to_pay": amount_to_pay,
        "address": address,
    }


class CartService(BaseService):
    """Add, remove, read and clear the Urban Company cart."""

    # -- Public operations -------------------------------------------------

    async def add_to_cart(
        self,
        service_url: str,
        package: str | None = None,
        options: dict[str, str] | None = None,
        quantity: int = 1,
    ) -> str:
        """Go to the service page, pick package/options, then ADD `quantity`."""
        if self.page.url.rstrip("/") != service_url.rstrip("/"):
            await self.page.goto(
                service_url, wait_until="domcontentloaded", timeout=60000
            )
        await self._dismiss_overlays()

        options_service = (
            self.manager.options
            if self.manager is not None
            else OptionsService(self.page)
        )
        lines: list[str] = []
        if package is not None:
            lines.append(await options_service.select_package(package))
        if options:
            lines.append(await options_service.select_options(options))

        add_button = await self._first_visible(ADD_BUTTON_SELECTORS)
        if add_button is None:
            lines.append("Warning: ADD button not found on the service page.")
            return "\n".join(lines)
        if not await self._safe_click(add_button, "ADD button"):
            lines.append("Warning: could not click ADD.")
            return "\n".join(lines)
        await self.page.wait_for_timeout(800)

        added = 1
        while added < quantity:
            plus_button = await self._first_visible(PLUS_BUTTON_SELECTORS)
            if plus_button is None or not await self._safe_click(
                plus_button, f"+ button ({added + 1}/{quantity})"
            ):
                break
            added += 1
            await self.page.wait_for_timeout(400)

        label = package or "service"
        if added < quantity:
            lines.append(
                f"Warning: added only {added} of {quantity} x {label}."
            )
        else:
            lines.append(f"Added to cart: {label} (Qty: {added}).")
        return "\n".join(lines)

    async def open_cart(self) -> bool:
        """Open the checkout page ("View Cart") and wait for the bill."""
        if await self._on_checkout_page():
            return True
        for label in CART_OPEN_TEXTS:
            if await self._click_text(label, attempts=2):
                break
        else:
            return False
        return await self._wait_for_text("Amount to pay", 20000) or await (
            self._wait_for_text("Total bill", 5000)
        )

    async def get_cart_items(self) -> str:
        """Read the checkout page and format its items, total and address."""
        data = await self._cart_data()
        if data is None:
            return "Cart drawer did not open."
        items = [
            CartItem(
                name=str(item.get("name") or ""),
                price=(item.get("prices") or [""])[0],
            )
            for item in data.get("items") or []
            if item.get("name")
        ]
        if not items:
            return "Cart is empty."
        total = data.get("amount_to_pay") or data.get("total") or ""
        if data.get("total") and data.get("amount_to_pay"):
            total = f"{data['amount_to_pay']} (bill {data['total']})"
        return format_cart(items, total, str(data.get("address") or ""))

    async def remove_from_cart(self, item_name: str, quantity: int = 1) -> str:
        """Decrement the checkout line item matching `item_name`."""
        if quantity < 1:
            return "Nothing to remove: quantity must be at least 1."
        if not await self.open_cart():
            return "Cart drawer did not open."
        removed = 0
        for _ in range(quantity):
            before = await self._cart_data()
            if before is None:
                break
            if await self._decrement_item(item_name) is None:
                break
            await self.page.wait_for_timeout(1200)
            after = await self._cart_data()
            if after is not None and len(after.get("items") or []) >= len(
                before.get("items") or []
            ):
                return (
                    f"Could not remove {item_name!r}: the site opened the item "
                    "sheet instead of decrementing the cart."
                )
            removed += 1
        if removed == 0:
            return f"Could not remove {item_name!r} from cart."
        return f"Removed {removed} x {item_name!r} from cart."

    async def clear_cart(self) -> str:
        """Remove every line item by decrementing (bounded, honest about blocks)."""
        if not await self.open_cart():
            return "Cart drawer did not open."
        removed = 0
        for _ in range(30):
            data = await self._cart_data()
            if data is None or not (data.get("items") or []):
                return (
                    f"Cart cleared ({removed} item(s) removed)."
                    if removed
                    else "Cart is already empty."
                )
            count_before = len(data["items"])
            if await self._decrement_item() is None:
                return f"Could not remove item from cart ({removed} removed so far)."
            await self.page.wait_for_timeout(1200)
            data = await self._cart_data()
            if data is not None and len(data["items"]) >= count_before:
                return (
                    "Could not remove items on the checkout page: its line-item "
                    "steppers open the item sheet instead of removing. "
                    f"({removed} removed so far)."
                )
            removed += 1
        return f"Stopped after 30 removals ({removed} removed); cart may not be empty."

    # -- Page helpers ------------------------------------------------------

    async def _on_checkout_page(self) -> bool:
        """True when the checkout journey (the cart) is already open."""
        if CHECKOUT_URL_MARKER in (self.page.url or ""):
            return True
        return await self._wait_for_text("Amount to pay", 500)

    async def _checkout_text(self) -> str:
        """The checkout page's visible text, bounded."""
        return await self.page.evaluate(CHECKOUT_TEXT_JS)

    async def _cart_data(self) -> dict | None:
        """Parse the checkout page into items/bill/address."""
        if not await self.open_cart():
            return None
        data = parse_checkout_text(await self._checkout_text())
        if not data["items"] and not data["amount_to_pay"]:
            return None
        return data

    async def _decrement_item(self, name: str = "") -> dict | None:
        """Click the minus control of `name` (any item when empty)."""
        coords = await self.page.evaluate(ITEM_DECREMENT_JS, name)
        if not coords:
            return None
        await self.page.mouse.click(coords["x"], coords["y"])
        await self.page.wait_for_timeout(1200)
        return coords

    async def _first_visible(self, selectors: tuple[str, ...], root=None):
        """First visible locator among `selectors`, or None."""
        root = root if root is not None else self.page
        for selector in selectors:
            locator = root.locator(selector)
            count = await locator.count()
            for index in range(count):
                candidate = locator.nth(index)
                try:
                    if await candidate.is_visible():
                        return candidate
                except Exception:
                    continue
        return None
