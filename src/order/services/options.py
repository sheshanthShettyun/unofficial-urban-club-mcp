"""Package and option-chip selection on an Urban Company service page.

The site uses hashed CSS-module class names, so the selectors below match on
class *prefixes* and fall back to role/text lookups. Keep them here: this
module is the single place to tune when the live DOM changes.
"""

from __future__ import annotations

from .base import BaseService

# Package cards on a service page (name + price + a select control).
PACKAGE_CARD_SELECTORS: tuple[str, ...] = (
    "div[class*='PackageCard']",
    "div[class*='package-card']",
    "[data-testid*='package']",
    "div[class*='Package']",
)

# Containers that wrap one option group (a title plus its chips).
OPTION_GROUP_SELECTORS: tuple[str, ...] = (
    "div[class*='OptionGroup']",
    "div[class*='option-group']",
    "[data-testid*='option-group']",
)

# Individual selectable chips inside an option group, most specific first.
CHIP_SELECTORS: tuple[str, ...] = (
    "[role='radio']",
    "button[class*='Chip']",
    "div[class*='Chip']",
    "button",
    "label",
)


def match_chip(chips: list[str], wanted: str) -> int | None:
    """Index of the one chip matching `wanted`, or None.

    Matching is case-insensitive: an exact chip wins; otherwise a unique
    substring match in either direction is accepted. Ambiguity (several
    substring matches) and absence both return None.
    """
    target = wanted.strip().lower()
    if not target:
        return None
    lowered = [chip.strip().lower() for chip in chips]
    if target in lowered:
        return lowered.index(target)
    matches = [
        index
        for index, chip in enumerate(lowered)
        if chip and (target in chip or chip in target)
    ]
    return matches[0] if len(matches) == 1 else None


async def find_package_card(page, package_name: str | None):
    """First package card whose text contains `package_name` (any card if None)."""
    for selector in PACKAGE_CARD_SELECTORS:
        cards = page.locator(selector)
        count = await cards.count()
        if not count:
            continue
        if package_name is None:
            return cards.first
        wanted = package_name.strip().lower()
        for index in range(count):
            card = cards.nth(index)
            if wanted in (await card.inner_text()).lower():
                return card
    return None


class OptionsService(BaseService):
    """Select the package card and the option chips for a service."""

    async def select_package(self, package_name: str | None) -> str:
        """Click the package card matching `package_name` (first card if None)."""
        await self._dismiss_overlays()
        card = await find_package_card(self.page, package_name)
        if card is None:
            label = "any package" if package_name is None else repr(package_name)
            return self._report(f"Warning: no package card found for {label}.")
        text = (await card.inner_text()).strip()
        if not await self._safe_click(card, f"package {text!r}"):
            return self._report(f"Warning: could not select package {text!r}.")
        # Option chips usually render after the package is chosen.
        await self.page.wait_for_timeout(500)
        return self._report(f"Selected package: {text}")

    async def select_options(self, options: dict[str, str]) -> str:
        """Select one chip per `group_name -> wanted` pair; report each outcome."""
        await self._dismiss_overlays()
        lines: list[str] = []
        for group_name, wanted in options.items():
            container = await self._find_option_group(group_name)
            chips, texts = (
                await self._chips(container) if container is not None else (None, [])
            )
            if chips is None:
                lines.append(self._report(f"Warning: option group {group_name!r} not found."))
                continue
            index = match_chip(texts, wanted)
            if index is None:
                lines.append(
                    self._report(
                        f"Warning: no unique chip for {group_name}={wanted!r} among {texts}."
                    )
                )
            elif await self._safe_click(chips.nth(index), f"chip {texts[index]!r}"):
                lines.append(self._report(f"Selected {group_name}: {texts[index]}"))
            else:
                lines.append(
                    self._report(f"Warning: could not click {group_name}: {texts[index]}.")
                )
        return "\n".join(lines)

    @staticmethod
    def _report(line: str) -> str:
        """Print one progress line and hand it back for the joined result."""
        print(line)
        return line

    async def _find_option_group(self, title: str):
        """Locate one option group container by its visible title text."""
        for selector in OPTION_GROUP_SELECTORS:
            group = self.page.locator(selector).filter(has_text=title).first
            if await group.count():
                return group
        heading = self.page.get_by_text(title, exact=True).first
        if not await heading.count():
            return None
        # Chips usually sit beside the title: probe the parent, then grandparent.
        for xpath in ("xpath=..", "xpath=../.."):
            container = heading.locator(xpath)
            _, texts = await self._chips(container)
            if texts:
                return container
        return heading.locator("xpath=../..")

    async def _chips(self, container):
        """The first chip selector that yields elements, plus their texts."""
        for selector in CHIP_SELECTORS:
            chips = container.locator(selector)
            count = await chips.count()
            if not count:
                continue
            texts = [
                (await chips.nth(index).inner_text()).strip() for index in range(count)
            ]
            if any(texts):
                return chips, texts
        return None, []
