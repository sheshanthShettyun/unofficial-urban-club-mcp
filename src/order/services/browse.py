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

COLLECT_RESULTS_JS = """
() => {
  const seen = new Set();
  const out = [];
  for (const el of document.querySelectorAll('[role="button"], a[href]')) {
    const text = (el.innerText || '').trim().replace(/\\n+/g, ' | ');
    if (!text || seen.has(text)) continue;
    seen.add(text);
    out.push({ text: text.slice(0, 200), href: el.href || null });
  }
  return out.slice(0, 40);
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


def parse_hits(raw: list[dict]) -> list[BrowseHit]:
    """Keep entries that carry both text and a URL, deduped by name."""
    hits: list[BrowseHit] = []
    seen: set[str] = set()
    for item in raw:
        name = (item.get("text") or "").strip()
        url = item.get("href") or ""
        if not name or not url or name in seen:
            continue
        seen.add(name)
        hits.append(BrowseHit(name=name, url=url))
    return hits


class BrowseService(BaseService):
    """Drives the live site: site search and service-page reading."""

    async def search(self, query: str) -> list[BrowseHit]:
        await self._dismiss_overlays()
        await self.page.evaluate(OPEN_SEARCH_JS)
        await self.page.wait_for_selector(
            f'input[placeholder="{SEARCH_INPUT_PLACEHOLDER}"]', timeout=10000
        )
        await self.page.evaluate(SEARCH_JS, query)
        # Wait for real result anchors instead of a fixed sleep.
        await self.page.wait_for_selector('a[href*="-"]', timeout=10000)
        raw = await self.page.evaluate(COLLECT_RESULTS_JS)
        return parse_hits(raw)

    async def read_service_page(self, url: str) -> dict:
        await self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
        # Wait for the interactive shell instead of a fixed sleep.
        await self.page.wait_for_selector('[role="button"]', timeout=15000)
        return await self.page.evaluate(SERVICE_PAGE_JS)
