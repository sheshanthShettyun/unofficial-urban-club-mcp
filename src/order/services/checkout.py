"""Checkout operations: saved addresses and time slots.

Addresses and slots are read with one injected JS snippet each. The site uses
hashed CSS-module class names, so the selectors below match on class *prefixes*
with text fallbacks. Keep them here: this module is the single place to tune
when the live DOM changes.
"""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseService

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


class CheckoutService(BaseService):
    """Read and select saved addresses and per-service time slots."""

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
