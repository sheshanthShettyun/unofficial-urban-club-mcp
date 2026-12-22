"""Cart operations on Urban Company service pages and in the cart drawer.

The site uses hashed CSS-module class names, so the selectors below match on
class *prefixes* and fall back to role/text lookups. Keep them here: this
module is the single place to tune when the live DOM changes.
"""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseService
from .options import OptionsService

# The cart drawer/sidebar that lists the items, total and delivery address.
CART_DRAWER_SELECTORS: tuple[str, ...] = (
    "div[class*='CartDrawer']",
    "div[class*='CartSidebar']",
    "div[class*='CartModal']",
    "div[class*='CartWrapper']",
    "div[class*='CartContainer']",
)

# Controls that open the cart drawer, most specific first.
CART_BUTTON_SELECTORS: tuple[str, ...] = (
    "div[class*='CartButton']",
    "button[class*='CartButton']",
    "a[href*='cart']",
    "button[aria-label*='cart' i]",
    "button:has-text('View Cart')",
    "button:has-text('Go to Cart')",
    "button:has-text('Cart')",
)

# One card per line item inside the drawer.
CART_ITEM_SELECTORS: tuple[str, ...] = (
    "div[class*='CartItem']",
    "div[class*='CartProduct']",
    "div[class*='ServiceCard']",
    "div[class*='ProductCard']",
)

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

MINUS_BUTTON_SELECTORS: tuple[str, ...] = (
    ".icon-minus",
    "button[class*='Minus']",
    "[class*='Stepper'] button:text-is('-')",
    "button:text-is('-')",
    "button:text-is('−')",
)

# Remove/delete controls, tried before falling back to the minus stepper.
REMOVE_BUTTON_SELECTORS: tuple[str, ...] = (
    "button[aria-label*='remove' i]",
    "button[class*='Remove']",
    "button[class*='Delete']",
    "button:has-text('Remove')",
) + MINUS_BUTTON_SELECTORS

# One evaluate call scraping the drawer: items plus total and address.
CART_EXTRACT_JS = """(drawer) => {
    const text = (el) => (el && el.innerText ? el.innerText.trim() : "");
    const cards = drawer.querySelectorAll(
        "div[class*='CartItem'], div[class*='CartProduct'], " +
        "div[class*='ServiceCard'], div[class*='ProductCard']"
    );
    const items = [];
    cards.forEach((card) => {
        const name = text(card.querySelector(
            "div[class*='Title'], div[class*='Name'], p[class*='Title'], a"
        ));
        if (!name) return;
        const variant = text(card.querySelector(
            "div[class*='Variant'], span[class*='Variant']"
        ));
        const price = text(card.querySelector(
            "div[class*='Price'], span[class*='Price']"
        ));
        let quantity = 1;
        const qtyEl = card.querySelector(
            "div[class*='Quantity'], span[class*='Quantity'], input"
        );
        if (qtyEl) {
            const parsed = parseInt(qtyEl.innerText || qtyEl.value || "", 10);
            if (!isNaN(parsed)) quantity = parsed;
        }
        items.push({name, variant, price, quantity});
    });
    const total = text(drawer.querySelector(
        "div[class*='TotalPrice'], div[class*='NetPrice'], div[class*='Total']"
    ));
    const address = text(drawer.querySelector(
        "div[class*='Address'], div[class*='Delivery'], div[class*='ListStrip']"
    ));
    return {items, total, address, raw: (drawer.innerText || "").slice(0, 500)};
}"""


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


def _items_from_raw(raw: list[dict]) -> list[CartItem]:
    """Map the drawer's raw item dicts to CartItem, skipping nameless entries."""
    items: list[CartItem] = []
    for entry in raw:
        name = str(entry.get("name", "")).strip()
        if not name:
            continue
        try:
            quantity = int(entry.get("quantity", 1) or 1)
        except (TypeError, ValueError):
            quantity = 1
        items.append(
            CartItem(
                name=name,
                variant=str(entry.get("variant", "")).strip(),
                price=str(entry.get("price", "")).strip(),
                quantity=quantity,
            )
        )
    return items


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

    async def remove_from_cart(self, item_name: str, quantity: int = 1) -> str:
        """Click remove (or minus) on the drawer item matching `item_name`."""
        if quantity < 1:
            return "Nothing to remove: quantity must be at least 1."
        drawer = await self._open_cart()
        if drawer is None:
            return "Cart drawer did not open."
        card = await self._find_item_card(drawer, item_name)
        if card is None:
            return f"Item {item_name!r} not found in cart."

        removed = 0
        for _ in range(quantity):
            # Re-resolve after each click: the drawer re-renders the item.
            card = await self._find_item_card(drawer, item_name)
            if card is None:
                break
            control = await self._remove_control(card)
            if control is None or not await self._safe_click(
                control, f"remove {item_name!r}"
            ):
                break
            removed += 1
            await self.page.wait_for_timeout(600)

        if removed == 0:
            return f"Could not remove {item_name!r} from cart."
        return f"Removed {removed} x {item_name!r} from cart."

    async def get_cart_items(self) -> str:
        """Read the cart drawer and format its items, total and address."""
        data = await self._cart_data()
        if data is None:
            return "Cart drawer did not open."
        items = _items_from_raw(data.get("items") or [])
        if not items:
            raw = str(data.get("raw") or "").strip()
            if not raw:
                return "Cart is empty."
            return f"Could not parse cart items; drawer text:\n{raw}"
        return format_cart(
            items,
            str(data.get("total") or ""),
            str(data.get("address") or ""),
        )

    async def clear_cart(self) -> str:
        """Remove items until the cart is empty, bounded to 20 removals."""
        removed = 0
        for _ in range(20):
            drawer = await self._open_cart()
            if drawer is None:
                return "Cart drawer did not open."
            card = await self._first_item_card(drawer)
            if card is None:
                if removed:
                    return f"Cart cleared ({removed} item(s) removed)."
                return "Cart is already empty."
            control = await self._remove_control(card)
            if control is None or not await self._safe_click(control, "remove button"):
                return f"Could not remove item from cart ({removed} removed so far)."
            removed += 1
            await self.page.wait_for_timeout(800)
        return f"Stopped after 20 removals ({removed} removed); cart may not be empty."

    # -- Page helpers ------------------------------------------------------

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

    async def _open_cart(self):
        """The visible cart drawer, clicking the cart button to open it if needed."""
        drawer = await self._first_visible(CART_DRAWER_SELECTORS)
        if drawer is not None:
            return drawer
        await self._dismiss_overlays()
        cart_button = await self._first_visible(CART_BUTTON_SELECTORS)
        if cart_button is None:
            return None
        if not await self._safe_click(cart_button, "cart button"):
            return None
        await self.page.wait_for_timeout(1500)
        return await self._first_visible(CART_DRAWER_SELECTORS)

    async def _cart_data(self) -> dict | None:
        """Open the drawer and scrape it with one injected JS snippet."""
        drawer = await self._open_cart()
        if drawer is None:
            return None
        try:
            data = await drawer.evaluate(CART_EXTRACT_JS)
        except Exception as exc:
            print(f"Cart extraction failed: {exc}")
            return None
        return data if isinstance(data, dict) else None

    async def _first_item_card(self, drawer):
        """First line-item card inside the drawer, or None."""
        for selector in CART_ITEM_SELECTORS:
            cards = drawer.locator(selector)
            if await cards.count():
                return cards.first
        return None

    async def _find_item_card(self, drawer, item_name: str):
        """Drawer item card whose text contains `item_name` (case-insensitive)."""
        wanted = item_name.strip().lower()
        if not wanted:
            return None
        for selector in CART_ITEM_SELECTORS:
            cards = drawer.locator(selector)
            count = await cards.count()
            for index in range(count):
                card = cards.nth(index)
                try:
                    text = (await card.inner_text()).lower()
                except Exception:
                    continue
                if wanted in text:
                    return card
        return None

    async def _remove_control(self, card):
        """The visible remove/delete (or minus) control of one item card."""
        for selector in REMOVE_BUTTON_SELECTORS:
            control = card.locator(selector).first
            try:
                if await control.count() and await control.is_visible():
                    return control
            except Exception:
                continue
        return None
