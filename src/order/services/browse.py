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

CLICK_TEXT_JS = """
(name) => {
  const target = name.toLowerCase();
  const els = [...document.querySelectorAll('[role="button"], button, a[href], div, p, span')]
    .map(el => ({ el, text: (el.innerText || '').trim().toLowerCase() }))
    .filter(x => x.text && (x.text === target || x.text.startsWith(target)))
    .sort((a, b) => a.el.querySelectorAll('*').length - b.el.querySelectorAll('*').length);
  if (!els.length) return false;
  els[0].el.click();
  return true;
}
"""

PACKAGE_TEXTS_JS = """
() => {
  const out = [];
  const seen = new Set();
  for (const el of document.querySelectorAll('div')) {
    const text = (el.innerText || '').trim().replace(/\\n+/g, ' | ');
    if (!text.includes('₹') || text.length > 400 || seen.has(text)) continue;
    if (!/add|view details/i.test(text)) continue;
    seen.add(text);
    out.push(text.slice(0, 200));
  }
  return out;
}
"""

OPEN_PACKAGE_JS = """
(name) => {
  const target = name.toLowerCase();
  const cards = [...document.querySelectorAll('div')]
    .filter(d => {
      const t = (d.innerText || '').toLowerCase().trim();
      const firstLine = t.split('\\n')[0].trim();
      return firstLine === target && t.includes('₹') && t.length < 800
        && d.querySelector('button, [role="button"]');
    })
    .sort((a, b) => a.innerText.length - b.innerText.length);
  const card = cards[0];
  if (!card) return false;
  const view = [...card.querySelectorAll('button, [role="button"]')]
    .find(b => /view details/i.test(b.innerText || ''));
  if (!view) return false;
  view.click();
  return true;
}
"""

ADD_BUTTON_COORDS_JS = """
(name) => {
  const target = name.toLowerCase();
  const row = [...document.querySelectorAll('div')]
    .filter(d => {
      const t = (d.innerText || '').toLowerCase();
      return t.includes(target) && t.includes('₹') && d.innerText.length < 400;
    })
    .sort((a, b) => a.innerText.length - b.innerText.length)[0];
  if (!row) return null;
  // The Add button is not inside the row itself: walk up until we find it.
  let container = row;
  for (let i = 0; i < 6 && container; i++, container = container.parentElement) {
    const add = [...container.querySelectorAll('[role="button"], button')]
      .find(b => (b.innerText || '').trim().toLowerCase() === 'add');
    if (!add) continue;
    add.scrollIntoView({ block: 'center' });
    const rect = add.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
  }
  return null;
}
"""

SHEET_OPEN_JS = """
(name) => {
  const target = name.toLowerCase();
  return [...document.querySelectorAll('div')].some(d => {
    const t = (d.innerText || '').toLowerCase();
    return t.includes(target) && t.includes('₹') && t.length > 1000 && t.length < 8000
      && [...d.querySelectorAll('[role="button"], button')]
        .some(b => (b.innerText || '').trim().toLowerCase() === 'add');
  });
}
"""

DONE_COORDS_JS = """
() => {
  const els = [...document.querySelectorAll('[role="button"], button')]
    .filter(b => (b.innerText || '').trim().toLowerCase() === 'done');
  const el = els.find(b => {
    const r = b.getBoundingClientRect();
    return r.width && r.height && r.y > window.innerHeight * 0.6;
  });
  if (!el) return null;
  const rect = el.getBoundingClientRect();
  return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
}
"""

STATE_EXTRACT_JS = """
() => {
  const script = [...document.querySelectorAll('script')]
    .find(s => (s.textContent || '').includes('__PRELOADED_ORION_STATE__'));
  if (!script) return null;
  const t = script.textContent;
  let data;
  try {
    data = JSON.parse(t.slice(
      t.indexOf('{', t.indexOf('__PRELOADED_ORION_STATE__')),
      t.lastIndexOf('}') + 1
    ));
  } catch (e) {
    return null;
  }
  const store = data.customerRequestJourney && data.customerRequestJourney.dataStore;
  if (!store) return null;
  const variants = store.variantsData || {};
  const packages = [];
  for (const key of Object.keys(store.packagesData || {})) {
    const p = store.packagesData[key];
    const price = p.price || {};
    packages.push({
      id: key,
      name: (p.base || {}).name || '',
      price: price.totalCost == null ? null : price.totalCost,
      striked: price.strikedOffPrice == null ? null : price.strikedOffPrice,
      duration: price.duration == null ? null : price.duration,
      options: (p.availableVariantOptions || []).map(v => ({
        name: v.lineItemName || '',
        optionKey: v.optionKey || '',
        variantIds: (v.variants || []).map(x => x.variantId),
      })),
      selected: (p.selectedVariants || []).map(v => {
        const d = variants[v.variantId] && variants[v.variantId].details;
        return (d && d.name) || String(v.variantId);
      }),
    });
  }
  return { url: location.href, title: document.title, packages };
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


@dataclass(frozen=True)
class VariantOption:
    name: str
    variant_ids: tuple[int, ...]
    option_key: str = ""


@dataclass(frozen=True)
class LivePackage:
    id: str
    name: str
    price: int | None
    duration: int | None
    options: tuple[VariantOption, ...]
    selected: tuple[str, ...]


def parse_live_packages(raw: dict | None) -> list[LivePackage]:
    """Turn the page's preloaded-state packages into typed records."""
    if not raw:
        return []
    out: list[LivePackage] = []
    for p in raw.get("packages") or []:
        out.append(
            LivePackage(
                id=str(p.get("id") or ""),
                name=(p.get("name") or "").strip(),
                price=p.get("price"),
                duration=p.get("duration"),
                options=tuple(
                    VariantOption(
                        name=o.get("name") or "",
                        variant_ids=tuple(o.get("variantIds") or ()),
                        option_key=o.get("optionKey") or "",
                    )
                    for o in p.get("options") or ()
                ),
                selected=tuple(p.get("selected") or ()),
            )
        )
    return out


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

    async def list_services(self) -> list[BrowseHit]:
        """Anchor-backed services/categories on the current page."""
        raw = await self.page.evaluate(
            """() => [...document.querySelectorAll('a[href]')].map(a => ({
                 text: (a.innerText || '').trim().replace(/\\n+/g, ' | '),
                 href: a.href,
               }))"""
        )
        hits: list[BrowseHit] = []
        seen: set[str] = set()
        for item in raw:
            name, url = item["text"], item["href"]
            if not name or not url or url in seen:
                continue
            seen.add(url)
            hits.append(BrowseHit(name=name, url=url))
        return hits

    async def open_category(self, name: str) -> str:
        """Navigate to the first anchor whose text or URL matches `name`."""
        token = name.lower()
        for hit in await self.list_services():
            if token in hit.name.lower() or token in hit.url.lower():
                await self.page.goto(hit.url, wait_until="domcontentloaded", timeout=60000)
                return self.page.url
        return ""

    async def click_text(self, name: str) -> bool:
        """Click the smallest element whose text equals/starts with `name`."""
        return await self.page.evaluate(CLICK_TEXT_JS, name)

    async def list_packages(self) -> list[str]:
        """Package cards on the current service page (text only)."""
        return await self.page.evaluate(PACKAGE_TEXTS_JS)

    async def open_package(self, name: str) -> dict:
        """Open a package card's details sheet; retries until the sheet is up."""
        for _attempt in range(3):
            opened = await self.page.evaluate(OPEN_PACKAGE_JS, name)
            if not opened:
                return {"opened": False, "sheet": ""}
            try:
                await self.page.wait_for_function(
                    SHEET_OPEN_JS, arg=name, timeout=4000
                )
                break
            except Exception:
                continue
        else:
            return {"opened": False, "sheet": ""}
        sheet = await self.page.evaluate(SHEET_TEXT_JS, name)
        return {"opened": True, "sheet": sheet}

    async def select_option(self, option: str) -> bool:
        """Click an option chip (e.g. 'Regular Ceiling Fan') in the open sheet."""
        return await self.page.evaluate(CLICK_TEXT_JS, option)

    async def add_selected(self, name: str) -> bool:
        """Add the variant row matching `name` to the cart with a real click.

        JS `.click()` does not trigger the site's React Native handlers, so
        this finds the row's Add button and clicks its coordinates with the
        mouse. 'Add' only puts the service in the cart – never a payment.
        """
        coords = await self.page.evaluate(ADD_BUTTON_COORDS_JS, name)
        if not coords:
            return False
        await self.page.mouse.click(coords["x"], coords["y"])
        await self.page.wait_for_timeout(1200)
        # The sheet keeps a mini-cart; Done commits it to the real cart.
        done = await self.page.evaluate(DONE_COORDS_JS)
        if done:
            await self.page.mouse.click(done["x"], done["y"])
            await self.page.wait_for_timeout(1200)
        return True

    async def read_state(self) -> dict | None:
        """Structured page data from the app's preloaded state (no clicking)."""
        return await self.page.evaluate(STATE_EXTRACT_JS)

    async def read_service_page(self, url: str) -> dict:
        await self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
        # Wait for the interactive shell instead of a fixed sleep.
        await self.page.wait_for_selector('[role="button"]', timeout=15000)
        return await self.page.evaluate(SERVICE_PAGE_JS)
