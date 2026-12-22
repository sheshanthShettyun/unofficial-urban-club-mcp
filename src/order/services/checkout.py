"""Checkout operations: saved addresses, time slots, and the payment-to-UPI stop.

Addresses and slots are read with one injected JS snippet each. Payment stops
at UPI selection plus QR/intent extraction: this module never clicks a final
pay control (the guard in base.py refuses those texts anyway). The site uses
hashed CSS-module class names, so the selectors below match on class *prefixes*
with text fallbacks. Keep them here: this module is the single place to tune
when the live DOM changes.
"""

from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .base import BaseService, UnsafeClickError

# Header location bar that opens the saved-address modal.
LOCATION_BAR_SELECTORS: tuple[str, ...] = (
    "div[class*='LocationBar']",
    "div[class*='LocationStrip']",
    "button[class*='Location']",
    "div[class*='AddressBar']",
    "button[class*='Address']",
    "header [class*='Address']",
    "header [class*='Location']",
)

# The saved-address modal/drawer itself.
ADDRESS_MODAL_SELECTORS: tuple[str, ...] = (
    "div[class*='AddressModal']",
    "div[class*='AddressDrawer']",
    "div[class*='AddressList']",
    "div[role='dialog']",
)

# One entry per saved address inside the modal. Combined into ADDRESS_ITEMS_CSS
# so the Python locator and the injected JS see the same elements in order.
ADDRESS_ITEM_SELECTORS: tuple[str, ...] = (
    "div[class*='AddressItem']",
    "div[class*='AddressCard']",
    "li[class*='AddressItem']",
    "div[class*='AddressList'] > div",
)
ADDRESS_ITEMS_CSS = ":is(" + ", ".join(ADDRESS_ITEM_SELECTORS) + ")"

# One evaluate call scraping the modal: the first line of an entry is its
# label, the remaining lines are the address details.
ADDRESS_EXTRACT_JS = """(itemsSelector) => {
    const text = (el) => (el && el.innerText ? el.innerText.trim() : "");
    return Array.from(document.querySelectorAll(itemsSelector))
        .map((el) => {
            const lines = text(el).split("\\n").map((line) => line.trim()).filter(Boolean);
            if (!lines.length) return null;
            return {label: lines[0], details: lines.slice(1).join(", ")};
        })
        .filter(Boolean);
}"""

# Containers that wrap one service's slot chips, most specific first.
SLOT_SECTION_SELECTORS: tuple[str, ...] = (
    "div[class*='SlotSection']",
    "div[class*='SlotGroup']",
    "div[class*='SlotContainer']",
    "div[class*='SlotWrapper']",
    "div[class*='ServiceSlot']",
)

# Heading naming the service a slot group belongs to.
SLOT_HEADING_SELECTORS: tuple[str, ...] = (
    "div[class*='ServiceName']",
    "div[class*='Heading']",
    "h2",
    "h3",
    "h4",
    "p[class*='Title']",
    "span[class*='Title']",
)

# Individual slot chips inside a group, most specific first.
SLOT_CHIP_SELECTORS: tuple[str, ...] = (
    "button[class*='Slot']",
    "div[class*='SlotChip']",
    "div[class*='SlotItem']",
    "label[class*='Slot']",
    "[role='radio']",
    "button",
    "li",
)

# One evaluate call scraping the slot section: [{"service": heading, "slots": [...]}].
SLOT_EXTRACT_JS = """(args) => {
    const {groupSelectors, headingSelectors, chipSelectors} = args;
    const text = (el) => (el && el.innerText ? el.innerText.trim() : "");
    for (const groupSelector of groupSelectors) {
        const groups = Array.from(document.querySelectorAll(groupSelector));
        if (!groups.length) continue;
        return groups.map((group) => {
            let heading = "";
            for (const selector of headingSelectors) {
                const el = group.querySelector(selector);
                if (el && text(el)) { heading = text(el); break; }
            }
            let slots = [];
            for (const selector of chipSelectors) {
                slots = Array.from(group.querySelectorAll(selector))
                    .map(text)
                    .filter((slot) => slot && slot !== heading);
                if (slots.length) break;
            }
            return {service: heading, slots};
        });
    }
    return [];
}"""

# Payment widget: the hosted payment step is usually an iframe, sometimes inline.
PAYMENT_WIDGET_SELECTORS: tuple[str, ...] = (
    "iframe#payment_widget",
    "#payment_widget",
    "iframe[src*='payment' i]",
    "iframe[id*='payment' i]",
    "iframe[name*='payment' i]",
    "div[class*='PaymentWidget']",
    "div[class*='PaymentContainer']",
    "div[class*='PaymentSection']",
)

# Controls that advance checkout to the payment step (never the final pay).
PROCEED_BUTTON_SELECTORS: tuple[str, ...] = (
    "button[class*='Proceed']:not([disabled])",
    "button[class*='Continue']:not([disabled])",
    "button:has-text('Proceed'):not([disabled])",
    "button:has-text('Continue'):not([disabled])",
    "[role='button']:has-text('Proceed')",
    "[role='button']:has-text('Continue')",
)

# UPI tile/tab inside the payment widget, most specific first.
UPI_TILE_SELECTORS: tuple[str, ...] = (
    "[data-testid*='upi' i]",
    "[role='radio']:has-text('UPI')",
    "[role='tab']:has-text('UPI')",
    "button:has-text('UPI')",
    "label:has-text('UPI')",
    "[class*='UPI']",
    "[class*='Upi']",
    "li:has-text('UPI')",
)

# UPI app names: detected in the sub-list, never clicked (no app deep link).
UPI_APP_HINTS: tuple[str, ...] = (
    "Google Pay",
    "PhonePe",
    "Paytm",
    "BHIM",
    "Amazon Pay",
    "WhatsApp Pay",
)

# Close-only controls used when backing out (never a generic modal button).
CLOSE_BUTTON_SELECTORS: tuple[str, ...] = (
    "button[aria-label='close']",
    "button[aria-label='Close']",
    "button:has-text('✕')",
    "button:has-text('×')",
)

# One evaluate call per poll: the first UPI QR image or upi:// intent found in
# the payment frame/document.
UPI_PAYLOAD_EXTRACT_JS = """() => {
    const img = document.querySelector("img[src^='data:image']");
    if (img) {
        const src = img.getAttribute("src") || "";
        if (src) return {kind: "image", src};
    }
    const link = document.querySelector("a[href^='upi://'], [href^='upi://']");
    if (link) {
        const href = link.getAttribute("href") || link.href || "";
        if (href) return {kind: "intent", src: href};
    }
    const text = document.body ? document.body.innerText : "";
    const match = text.match(/upi:\\/\\/[^\\s"']+/);
    return match ? {kind: "intent", src: match[0]} : null;
}"""

_DATA_URI_RE = re.compile(
    r"^data:image/(?P<format>[a-zA-Z0-9.+-]+);base64,(?P<data>.+)$", re.DOTALL
)


@dataclass(frozen=True)
class Address:
    """One saved address as listed in the address modal (0-based index)."""

    index: int
    label: str
    details: str


def addresses_from_raw(raw: list[dict]) -> list[Address]:
    """Map modal entries to Address rows, indexing by position."""
    addresses: list[Address] = []
    for index, entry in enumerate(raw):
        label = str(entry.get("label") or "").strip() or "Unknown"
        details = str(entry.get("details") or "").strip()
        addresses.append(Address(index=index, label=label, details=details))
    return addresses


def parse_slot_groups(raw: list[dict]) -> list[tuple[str, list[str]]]:
    """Group slot entries per service, dropping duplicates and empty groups."""
    groups: list[tuple[str, list[str]]] = []
    for entry in raw:
        service = str(entry.get("service") or "").strip() or "Unknown"
        slots: list[str] = []
        for slot in entry.get("slots") or []:
            text = str(slot).strip()
            if text and text not in slots:
                slots.append(text)
        if slots:
            groups.append((service, slots))
    return groups


def parse_qr_src(src: str | None) -> dict:
    """Classify a payment src: base64 QR data URI, UPI intent, or nothing."""
    if not src:
        return {}
    value = src.strip()
    match = _DATA_URI_RE.match(value)
    if match:
        return {
            "qr_base64": match.group("data"),
            "format": match.group("format").lower(),
        }
    if value.lower().startswith("upi://"):
        return {"intent": value}
    return {}


def _open_file(path: Path) -> None:
    """Open `path` with the platform's default viewer, best effort."""
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception as exc:
        print(f"Could not open {path}: {exc}")


class CheckoutService(BaseService):
    """Read and select saved addresses and slots; drive payment up to UPI."""

    # -- Public operations -------------------------------------------------

    async def get_addresses(self) -> list[Address]:
        """Open the address modal and list its saved addresses (0-based)."""
        modal = await self._open_address_modal()
        if modal is None:
            print("Address modal did not open.")
            return []
        raw = await self.page.evaluate(ADDRESS_EXTRACT_JS, ADDRESS_ITEMS_CSS)
        return addresses_from_raw(raw if isinstance(raw, list) else [])

    async def select_address(self, index: int) -> str:
        """Click the saved address at `index`, as returned by get_addresses."""
        addresses = await self.get_addresses()
        if not addresses:
            return "No saved addresses found."
        if not 0 <= index < len(addresses):
            return f"Address index {index} out of range (0-{len(addresses) - 1})."
        chosen = addresses[index]
        modal = await self._open_address_modal()
        if modal is None:
            return "Address modal did not open."
        probe = chosen.details or chosen.label
        item = modal.locator(ADDRESS_ITEMS_CSS).filter(has_text=probe).first
        if not await item.count():
            item = modal.get_by_text(chosen.label, exact=False).first
        if not await item.count():
            return f"Could not find address {index} ({chosen.label}) in the modal."
        if not await self._safe_click(item, f"address {index} ({chosen.label})"):
            return f"Could not select address {index} ({chosen.label})."
        await self.page.wait_for_timeout(800)
        suffix = f" – {chosen.details}" if chosen.details else ""
        return f"Selected address {index}: {chosen.label}{suffix}"

    async def get_slots(self) -> list[tuple[str, list[str]]]:
        """Read the cart's slot section, grouped per service."""
        await self._dismiss_overlays()
        raw = await self.page.evaluate(
            SLOT_EXTRACT_JS,
            {
                "groupSelectors": list(SLOT_SECTION_SELECTORS),
                "headingSelectors": list(SLOT_HEADING_SELECTORS),
                "chipSelectors": list(SLOT_CHIP_SELECTORS),
            },
        )
        return parse_slot_groups(raw if isinstance(raw, list) else [])

    async def select_slot(self, slot: str) -> str:
        """Click `slot` inside the first service group that offers it."""
        groups = await self.get_slots()
        if not groups:
            return "No slots found. Open the cart and wait for the slot section to load."
        wanted = slot.strip().lower()
        chosen: tuple[str, str] | None = None
        for service, slots in groups:
            for candidate in slots:
                lowered = candidate.lower()
                if wanted == lowered or wanted in lowered:
                    chosen = (service, candidate)
                    break
            if chosen is not None:
                break
        if chosen is None:
            available = "; ".join(
                f"{service}: {', '.join(slots)}" for service, slots in groups
            )
            return f"Slot {slot!r} not found. Available – {available}"
        service, candidate = chosen
        root = await self._slot_group(service)
        if root is None:
            root = self.page
        target = root.get_by_text(candidate, exact=True).first
        if not await target.count():
            target = root.get_by_text(candidate).first
        if not await target.count():
            return f"Could not locate slot {candidate!r} to click."
        if not await self._safe_click(target, f"slot {candidate!r}"):
            return f"Could not select slot {candidate!r}."
        await self.page.wait_for_timeout(500)
        return f"Selected slot for {service}: {candidate}"

    # -- Payment boundary --------------------------------------------------

    async def proceed_to_payment(self) -> str:
        """Click Proceed/Continue until the payment widget shows (max 2 tries)."""
        if await self._payment_widget() is not None:
            return "Payment widget is already open."
        for attempt in (1, 2):
            button = await self._first_visible(PROCEED_BUTTON_SELECTORS)
            if button is None:
                return (
                    "No Proceed/Continue control found; "
                    "open the cart or checkout first."
                )
            if not await self._safe_click(button, f"Proceed/Continue ({attempt}/2)"):
                return "Could not click Proceed/Continue."
            await self.page.wait_for_timeout(1500)
            if await self._payment_widget() is not None:
                return "Payment step opened."
        return "Payment widget did not appear after 2 attempts."

    async def select_payment_method(self, method: str = "upi") -> str:
        """Open the UPI option in the payment widget; never chooses an app."""
        if method.strip().lower() != "upi":
            return f"Unsupported payment method {method!r}: only 'upi' is allowed here."
        root = await self._payment_root()
        tile = await self._first_visible(UPI_TILE_SELECTORS, root)
        if tile is None:
            return "UPI option not found in the payment widget."
        if not await self._safe_click(tile, "UPI payment tile"):
            return "Could not open the UPI option."
        await self.page.wait_for_timeout(1200)
        apps = await self._upi_apps(root)
        if apps:
            return (
                "UPI selected; app list opened ("
                + ", ".join(apps)
                + "). Not choosing an app – use get_upi_qr and pay manually."
            )
        return "UPI selected. Use get_upi_qr to fetch the QR/intent."

    async def get_upi_qr(self) -> dict:
        """Extract the UPI QR/intent from the payment widget; never pays."""
        root = await self._payment_root()
        found = await self._wait_upi_payload(root)
        if found is None:
            return {"status": "No UPI QR or intent found. Open the UPI option first."}
        parsed = parse_qr_src(str(found.get("src") or ""))
        if "qr_base64" in parsed:
            return self._save_qr(parsed)
        if "intent" in parsed:
            return {
                "status": (
                    "UPI intent extracted; open it in your UPI app and pay "
                    "manually – this tool never confirms payment."
                ),
                "intent": parsed["intent"],
            }
        return {"status": "Payment widget showed no usable UPI QR or intent."}

    async def back_out(self) -> str:
        """Close dialogs, clear the cart through the manager, report leftovers."""
        lines: list[str] = []
        await self._close_overlays()
        cart = self.manager.cart if self.manager is not None else None
        try:
            if cart is None:
                lines.append("Cart service unavailable; could not clear the cart.")
            else:
                lines.append(await cart.clear_cart())
        except Exception as exc:
            lines.append(f"Clearing the cart failed: {exc}")
        finally:
            # Always close the dialogs, even when clearing the cart blew up.
            await self._close_overlays()
        if cart is not None:
            try:
                lines.append(f"Leftovers: {await cart.get_cart_items()}")
            except Exception as exc:
                lines.append(f"Reading leftovers failed: {exc}")
        return "\n".join(lines)

    def _save_qr(self, parsed: dict) -> dict:
        """Decode a base64 QR, save it as payment_qr.png, and open it."""
        path = Path("payment_qr.png")
        payload = str(parsed["qr_base64"])
        try:
            data = base64.b64decode(payload + "=" * (-len(payload) % 4))
        except Exception as exc:
            return {"status": f"Could not decode the QR image: {exc}"}
        try:
            path.write_bytes(data)
        except OSError as exc:
            return {"status": f"Could not write {path}: {exc}"}
        _open_file(path)
        return {
            "status": (
                f"QR saved to {path.resolve()} and opened for scanning. Scan it "
                "in your UPI app and pay manually – this tool never confirms payment."
            ),
            "qr_base64": parsed["qr_base64"],
            "format": parsed.get("format", "png"),
        }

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

    async def _open_address_modal(self):
        """The visible address modal, opening it from the header bar if needed."""
        modal = await self._first_visible(ADDRESS_MODAL_SELECTORS)
        if modal is not None:
            return modal
        await self._dismiss_overlays()
        bar = await self._first_visible(LOCATION_BAR_SELECTORS)
        if bar is None:
            return None
        if not await self._safe_click(bar, "location bar"):
            return None
        await self.page.wait_for_timeout(1500)
        return await self._first_visible(ADDRESS_MODAL_SELECTORS)

    async def _slot_group(self, service: str):
        """Container of the slot group headed by `service`, or None."""
        if not service:
            return None
        for selector in SLOT_SECTION_SELECTORS:
            group = self.page.locator(selector).filter(has_text=service).first
            if await group.count():
                return group
        return None

    # -- Payment helpers ---------------------------------------------------

    async def _payment_widget(self):
        """The visible payment widget (iframe or inline element), or None."""
        return await self._first_visible(PAYMENT_WIDGET_SELECTORS)

    async def _payment_root(self):
        """Frame or page to search for payment controls."""
        widget = await self._payment_widget()
        if widget is not None:
            try:
                handle = await widget.element_handle()
                frame = await handle.content_frame() if handle is not None else None
            except Exception:
                frame = None
            if frame is not None:
                return frame
        return self.page

    async def _wait_upi_payload(
        self, root, attempts: int = 20, interval_ms: int = 500
    ) -> dict | None:
        """Poll `root` for a UPI QR image or intent link (bounded)."""
        for _ in range(attempts):
            try:
                found = await root.evaluate(UPI_PAYLOAD_EXTRACT_JS)
            except Exception:
                found = None
            if isinstance(found, dict) and found.get("src"):
                return found
            await self.page.wait_for_timeout(interval_ms)
        return None

    async def _upi_apps(self, root) -> list[str]:
        """UPI app names offered in the sub-list (detected, never clicked)."""
        try:
            body = root.locator("body").first
            text = await body.inner_text(timeout=3000) if await body.count() else ""
        except Exception:
            return []
        lowered = text.lower()
        return [app for app in UPI_APP_HINTS if app.lower() in lowered]

    async def _close_overlays(self) -> None:
        """Close dialogs with Escape and close-only controls (never a pay button)."""
        try:
            await self.page.keyboard.press("Escape")
            await self.page.wait_for_timeout(300)
        except Exception:
            pass
        for selector in CLOSE_BUTTON_SELECTORS:
            try:
                control = self.page.locator(selector).first
                if await control.count() and await control.is_visible():
                    await self._safe_click(control, "close control", timeout=2000)
            except UnsafeClickError:
                raise
            except Exception:
                continue
