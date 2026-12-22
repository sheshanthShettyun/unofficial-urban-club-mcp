"""Live browsing of Urban Company pages: search results and service pages.

The site is React Native Web: class names are meaningless utility hashes, so
everything here is anchored on visible text and roles. The exact DOM queries
live in this module only.
"""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseService

BASE_URL = "https://www.urbancompany.com"
SEARCH_BAR_TEXT = "Search for a service"
SEARCH_INPUT_PLACEHOLDER = "Look for services"

OPEN_SEARCH_JS = f"""
(() => {{
  const target = {SEARCH_BAR_TEXT!r};
  const candidates = [...document.querySelectorAll('div, p, span')]
    .filter(el => (el.textContent || '').trim() === target);
  const el = candidates.sort(
    (a, b) => a.querySelectorAll('*').length - b.querySelectorAll('*').length
  )[0];
  if (!el) return false;
  el.click();
  return true;
}})()
"""

SEARCH_JS = """
async (query) => {
  const input = document.querySelector('input[placeholder="Look for services"]');
  if (!input) return false;
  const setter = Object.getOwnPropertyDescriptor(
    window.HTMLInputElement.prototype, 'value'
  ).set;
  setter.call(input, query);
  input.dispatchEvent(new Event('input', { bubbles: true }));
  return true;
}
"""

COLLECT_TEXTS_JS = """
() => {
  const texts = [];
  for (const el of document.querySelectorAll('[role="button"], a[href]')) {
    const text = (el.innerText || '').trim().replace(/\\n+/g, ' | ');
    if (text) texts.push(text.slice(0, 200));
  }
  return texts;
}
"""

OPEN_RESULT_JS = """
async (name) => {
  const target = name.toLowerCase();
  const cards = [...document.querySelectorAll('[role="button"]')]
    .filter(el => (el.innerText || '').toLowerCase().includes(target))
    .sort((a, b) => a.innerText.length - b.innerText.length);
  const card = cards[0];
  if (!card) return false;
  card.click();
  return true;
}
"""

SHEET_TEXT_JS = """
(name) => {
  const target = name.toLowerCase();
  const holders = [...document.querySelectorAll('div')]
    .filter(d => {
      const t = (d.innerText || '').toLowerCase();
      return t.includes(target) && t.includes('₹') && t.includes('add') && t.length < 2000;
    })
    .sort((a, b) => a.innerText.length - b.innerText.length);
  return holders[0] ? holders[0].innerText.slice(0, 800) : '';
}
"""

SERVICE_PAGE_JS = """
() => {
  const text = document.body.innerText || '';
  const buttons = [...document.querySelectorAll('[role="button"], button, a[href]')]
    .map(el => ({
      text: (el.innerText || '').trim().replace(/\\n+/g, ' | ').slice(0, 120),
      href: el.href || null,
    }))
    .filter(x => x.text);
  return {
    url: location.href,
    title: document.title,
    text: text.slice(0, 3000),
    buttons: buttons.slice(0, 80),
  };
}
"""


@dataclass(frozen=True)
class BrowseHit:
    name: str
    url: str


def as_uc_url(service: str) -> str:
    """Normalize a service reference to a full Urban Company URL."""
    service = service.strip()
    if service.startswith("http://") or service.startswith("https://"):
        return service
    if service.startswith("/"):
        return BASE_URL + service
    return f"{BASE_URL}/{service.lstrip('/')}"


def new_texts(before: set[str], now: list[str]) -> list[str]:
    """Texts that appeared since `before` (the overlay's own result cards)."""
    return [text for text in now if text not in before]


class BrowseService(BaseService):
    """Drives the live site: site search and service-page reading."""

    async def search(self, query: str) -> list[BrowseHit]:
        input_selector = f'input[placeholder="{SEARCH_INPUT_PLACEHOLDER}"]'
        if not self.page.url.startswith(BASE_URL):
            await self.page.goto(BASE_URL, wait_until="domcontentloaded", timeout=60000)
        await self.page.wait_for_selector(f"text={SEARCH_BAR_TEXT}", timeout=15000)
        await self._dismiss_overlays()
        # The bar exists before hydration attaches its handler: click, and
        # retry once if the search input does not appear.
        for attempt in range(2):
            await self.page.evaluate(OPEN_SEARCH_JS)
            try:
                await self.page.wait_for_selector(input_selector, timeout=5000)
                break
            except Exception:
                if attempt == 1:
                    raise
        token = (query.split() or [query])[0].lower()
        before = set(await self.page.evaluate(COLLECT_TEXTS_JS))
        # The overlay can appear before its result handler is wired: retype
        # and re-collect, bounded to ~9s, then return what we have.
        for _attempt in range(3):
            await self.page.evaluate(SEARCH_JS, query)
            for _ in range(6):
                now = await self.page.evaluate(COLLECT_TEXTS_JS)
                matching = [
                    text for text in new_texts(before, now) if token in text.lower()
                ]
                if matching:
                    return [BrowseHit(name=text, url="") for text in matching]
                await self.page.wait_for_timeout(500)
        return []

    async def open_result(self, name: str) -> dict:
        """Click the search result containing `name`, then read its sheet."""
        clicked = await self.page.evaluate(OPEN_RESULT_JS, name)
        if not clicked:
            return {"clicked": False, "url": self.page.url, "sheet": ""}
        await self.page.wait_for_timeout(1500)
        sheet = await self.page.evaluate(SHEET_TEXT_JS, name)
        return {"clicked": True, "url": self.page.url, "sheet": sheet}

    async def read_service_page(self, url: str) -> dict:
        await self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
        # Wait for the interactive shell instead of a fixed sleep.
        await self.page.wait_for_selector('[role="button"]', timeout=15000)
        return await self.page.evaluate(SERVICE_PAGE_JS)
