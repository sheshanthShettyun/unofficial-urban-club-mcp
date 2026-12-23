"""Checkout operations: saved addresses, time slots, and the payment-to-UPI stop.

The live checkout is React Native Web with hashed class names, so every
control is found by its visible text or aria label, and clicked at
coordinates measured right before the click. Addresses and slots are read
from the modal/sheet rows the app renders (each option is an unlabeled
``[role="radio"]`` next to its text).

Payment stops at UPI selection plus QR/intent extraction: this module never
clicks a final pay control (the guard in base.py refuses those texts anyway).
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

# Texts that open the saved-address modal (checkout page button, then the
# header address bar on service pages).
ADDRESS_OPEN_TEXTS: tuple[str, ...] = (
    "Select address",
    "Delivering service at",
)

# The address modal is recognised by its title.
ADDRESS_MODAL_HINT = "Saved address"

# Texts that open the time-slot sheet.
SLOT_OPEN_TEXTS: tuple[str, ...] = ("Select time & date",)
SLOT_SHEET_HINT = "When should the professional arrive?"

# The pre-payment control on the checkout page, and the payment step's title.
PROCEED_TO_PAY_TEXT = "Proceed to pay"
PAYMENT_PAGE_HINT = "Select payment method"

# The UPI section's only actionable control on desktop web.
UPI_ENTRY_TEXT = "Add a new UPI ID"
UPI_FORM_HINT = "Add new UPI"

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

# One row per selectable option: the unlabeled radio's nearest ancestor that
# carries text. Works for the address modal and the slot sheet alike.
RADIO_ROWS_JS = """
() => {
  const rows = [];
  for (const el of document.querySelectorAll('[role="radio"]')) {
    const rect = el.getBoundingClientRect();
    if (!rect.width || !rect.height) continue;
    let parent = el.parentElement;
    let text = '';
    for (let i = 0; i < 6 && parent; i++, parent = parent.parentElement) {
      const candidate = (parent.innerText || '').trim();
      if (candidate.length > 3 && candidate.length < 500) { text = candidate; break; }
    }
    rows.push({
      text,
      x: rect.x + rect.width / 2,
      y: rect.y + rect.height / 2,
      checked: el.getAttribute('aria-checked'),
    });
  }
  return rows;
}
"""

# The UPI panel's own payload: a real QR image (large data URI, never a logo
# or the page's 1x1 tracking gifs) or a upi:// intent link/text. Scoped to the
# panel that holds the UPI heading and its controls.
UPI_PAYLOAD_EXTRACT_JS = """
() => {
  const visible = el => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const headings = [...document.querySelectorAll('h1, h2, h3, h4, div, p, span')]
    .filter(el => (el.innerText || '').trim().toUpperCase() === 'UPI' && visible(el))
    .sort((a, b) => a.querySelectorAll('*').length - b.querySelectorAll('*').length);
  let root = document.body;
  for (const heading of headings) {
    let parent = heading;
    for (let i = 0; i < 8 && parent; i++, parent = parent.parentElement) {
      const text = parent.innerText || '';
      if (text.includes('UPI') && /add a new upi|most popular|amount to pay/i.test(text)) {
        root = parent;
        break;
      }
    }
    if (root !== document.body) break;
  }
  const images = [...root.querySelectorAll('img')].filter(visible).map(el => ({
    src: el.getAttribute('src') || '',
    width: el.getBoundingClientRect().width,
    height: el.getBoundingClientRect().height,
  }));
  const qr = images.find(img =>
    img.src.startsWith('data:image') && img.width >= 100 && img.height >= 100);
  if (qr) return {kind: 'image', src: qr.src};
  const link = [...root.querySelectorAll('a[href^="upi://"], [href^="upi://"]')]
    .find(visible);
  if (link) return {kind: 'intent', src: link.getAttribute('href') || ''};
  const match = (root.innerText || '').match(/upi:\\/\\/[^\\s"']+/);
  return match ? {kind: 'intent', src: match[0]} : null;
}
"""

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


def entries_from_rows(rows: list[dict]) -> list[dict]:
    """Enrich radio rows with label/details; drop rows without text.

    Keeping this one filtered list means callers index labels and click
    coordinates of the same entries.
    """
    entries: list[dict] = []
    for row in rows or []:
        lines = [
            line.strip()
            for line in str(row.get("text") or "").splitlines()
            if line.strip()
        ]
        if not lines:
            continue
        entries.append(
            {
                **row,
                "label": lines[0],
                "details": ", ".join(lines[1:]),
            }
        )
    return entries


def rows_to_addresses(rows: list[dict]) -> list[Address]:
    """Split each modal row's text: first line is the label, the rest details."""
    entries = entries_from_rows(rows)
    return addresses_from_raw(
        [{"label": e["label"], "details": e["details"]} for e in entries]
    )


def rows_to_slot_groups(rows: list[dict]) -> list[dict]:
    """Split each slot row's text: first line is the title, the rest slots."""
    groups: list[dict] = []
    for row in rows or []:
        lines = [
            line.strip()
            for line in str(row.get("text") or "").splitlines()
            if line.strip()
        ]
        if not lines:
            continue
        groups.append({"service": lines[0], "slots": lines[1:] or [lines[0]]})
    return groups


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
        if not await self._open_address_modal():
            print("Address modal did not open.")
            return []
        return rows_to_addresses(await self._radio_rows())

    async def select_address(self, index: int) -> str:
        """Click the saved address at `index`, as returned by get_addresses."""
        if not await self._open_address_modal():
            return "Address modal did not open."
        # One filtered list: labels and click coordinates stay aligned even
        # when the modal renders text-less radio rows.
        entries = entries_from_rows(await self._radio_rows())
        if not entries:
            return "No saved addresses found."
        if not 0 <= index < len(entries):
            return f"Address index {index} out of range (0-{len(entries) - 1})."
        chosen = entries[index]
        # The radio itself is unlabeled; click it at its measured position.
        await self.page.mouse.click(chosen["x"], chosen["y"])
        await self.page.wait_for_timeout(800)
        if not await self._click_text("Proceed"):
            return "Could not confirm the address (Proceed button)."
        if not await self._wait_for_text_gone(ADDRESS_MODAL_HINT, 10000):
            return (
                f"Clicked address {index} ({chosen['label']}) but the address "
                "modal stayed open."
            )
        suffix = f" – {chosen['details']}" if chosen["details"] else ""
        return f"Selected address {index}: {chosen['label']}{suffix}"

    async def get_slots(self) -> list[tuple[str, list[str]]]:
        """Open the slot sheet and read its options, grouped per row."""
        if not await self._open_slot_sheet():
            return []
        return parse_slot_groups(rows_to_slot_groups(await self._radio_rows()))

    async def select_slot(self, slot: str) -> str:
        """Click the first slot row matching `slot`, then commit the sheet."""
        groups = await self.get_slots()
        if not groups:
            return "No slots found. Open the cart and wait for the slot section to load."
        wanted = slot.strip().lower()
        chosen: tuple[str, str] | None = None
        for service, slots in groups:
            for candidate in slots:
                lowered = candidate.lower()
                if wanted == lowered or wanted in lowered or lowered in wanted:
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
        if not await self._click_text(service):
            return f"Could not select slot {candidate!r}."
        # The sheet's bottom button commits the slot and returns to checkout.
        if not await self._click_text("Proceed to checkout"):
            return (
                f"Selected slot {candidate!r} but could not commit it "
                "(no Proceed to checkout button)."
            )
        if not await self._wait_for_text_gone(SLOT_SHEET_HINT, 10000):
            return "Clicked Proceed to checkout but the slot sheet stayed open."
        return f"Selected slot for {service}: {candidate}"

    # -- Payment boundary --------------------------------------------------

    async def proceed_to_payment(self) -> str:
        """Open the payment step from the checkout page; never pays."""
        if await self._wait_for_text(PAYMENT_PAGE_HINT, 1000):
            return "Payment step is already open."
        if await self._upi_pay_form_open():
            return "UPI-ID form is open; refusing to click its pay control."
        if not await self._click_text(PROCEED_TO_PAY_TEXT, attempts=2):
            return "No Proceed to pay control found; open the cart or checkout first."
        if await self._wait_for_text(PAYMENT_PAGE_HINT, 15000):
            return "Payment step opened."
        return "Payment step did not open."

    async def select_payment_method(self, method: str = "upi") -> str:
        """Open the UPI section of the payment step; never chooses an app."""
        if method.strip().lower() != "upi":
            return f"Unsupported payment method {method!r}: only 'upi' is allowed here."
        if not await self._wait_for_text(PAYMENT_PAGE_HINT, 1000):
            # Never re-click "Proceed to pay" here: on the UPI form it pays.
            return "Payment step is not open; run proceed_to_payment first."
        if not await self._wait_for_text("UPI", 5000):
            return "UPI option not found in the payment widget."
        # The UPI card is the default section; its only control is UPI-ID entry.
        if await self._click_text(UPI_ENTRY_TEXT, attempts=2):
            if not await self._wait_for_text(UPI_FORM_HINT, 8000):
                return "Clicked 'Add a new UPI ID' but the UPI-ID form did not open."
            apps = await self._upi_apps(self.page)
            suffix = f" Apps offered: {', '.join(apps)}." if apps else ""
            return (
                "UPI selected; UPI-ID entry opened. No UPI app or QR is offered "
                "on the desktop web payment page." + suffix
            )
        return "UPI section is open (no UPI-ID entry control found)."

    async def get_upi_qr(self, save_path: Path | None = None) -> dict:
        """Extract the UPI QR/intent from the UPI panel; never pays.

        `save_path` overrides where a QR image is written (used by the smoke
        script); by default it is payment_qr.png in the working directory.
        """
        root = await self._payment_root()
        found = await self._wait_upi_payload(root)
        if found is None:
            return {"status": "No UPI QR or intent found in the UPI panel."}
        parsed = parse_qr_src(str(found.get("src") or ""))
        if "qr_base64" in parsed:
            return self._save_qr(parsed, save_path)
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

    def _save_qr(self, parsed: dict, save_path: Path | None = None) -> dict:
        """Decode a base64 QR, save it, and open it for scanning."""
        path = Path(save_path) if save_path else Path("payment_qr.png")
        payload = str(parsed["qr_base64"])
        try:
            data = base64.b64decode(payload + "=" * (-len(payload) % 4))
        except Exception as exc:
            return {"status": f"Could not decode the QR image: {exc}"}
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        except OSError as exc:
            return {"status": f"Could not write {path}: {exc}"}
        if save_path is None:
            _open_file(path)
        return {
            "status": (
                f"QR saved to {path.resolve()} and opened for scanning. Scan it "
                "in your UPI app and pay manually – this tool never confirms payment."
            ),
            "path": str(path.resolve()),
            "qr_base64": parsed["qr_base64"],
            "format": parsed.get("format", "png"),
        }

    # -- Page helpers ------------------------------------------------------

    async def _radio_rows(self) -> list[dict]:
        """Visible radio options with their row text and center coordinates."""
        rows = await self.page.evaluate(RADIO_ROWS_JS)
        return rows if isinstance(rows, list) else []

    async def _open_address_modal(self) -> bool:
        """Open the saved-address modal from the checkout page or header bar."""
        if await self._wait_for_text(ADDRESS_MODAL_HINT, 1000):
            return True
        for label in ADDRESS_OPEN_TEXTS:
            if await self._click_text(label, attempts=1):
                break
        return await self._wait_for_text(ADDRESS_MODAL_HINT, 15000)

    async def _open_slot_sheet(self) -> bool:
        """Open the time-slot sheet from the checkout page."""
        if await self._wait_for_text(SLOT_SHEET_HINT, 1000):
            return True
        for label in SLOT_OPEN_TEXTS:
            if await self._click_text(label, attempts=1):
                break
        return await self._wait_for_text(SLOT_SHEET_HINT, 15000)

    # -- Payment helpers ---------------------------------------------------

    async def _payment_root(self):
        """Frame or page to search for payment controls."""
        try:
            widget = self.page.locator(
                "iframe[src*='payment' i], iframe[id*='payment' i], iframe[name*='payment' i]"
            ).first
            if await widget.count():
                handle = await widget.element_handle()
                frame = await handle.content_frame() if handle is not None else None
                if frame is not None:
                    return frame
        except Exception:
            pass
        return self.page

    async def _wait_upi_payload(
        self, root, attempts: int = 8, interval_ms: int = 500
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
