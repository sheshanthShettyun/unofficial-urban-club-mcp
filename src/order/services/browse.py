"""Live browsing of Urban Company pages: search results and service pages.

The site is React Native Web: class names are meaningless utility hashes, so
everything here is anchored on visible text and roles. The exact DOM queries
live in this module only.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

from ... import config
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

COORDS_FOR_TEXT_JS = """
(text) => {
  const target = text.toLowerCase();
  const els = [...document.querySelectorAll('[role="button"], button, a[href], div, p, span')]
    .map(el => ({ el, text: (el.innerText || '').trim().toLowerCase() }))
    .filter(x => x.text && (x.text === target || x.text.startsWith(target)))
    .sort((a, b) => {
      // Exact labels first, then the smallest element carrying the text.
      const exact = (a.text === target ? 0 : 1) - (b.text === target ? 0 : 1);
      if (exact) return exact;
      return a.el.querySelectorAll('*').length - b.el.querySelectorAll('*').length;
    });
  const el = els.length ? els[0].el : null;
  if (!el) return null;
  el.scrollIntoView({ block: 'center' });
  const r = el.getBoundingClientRect();
  if (!r.width || !r.height || r.y < 0 || r.y > window.innerHeight) return null;
  return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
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
      return firstLine === target && t.includes('₹') && t.length < 800;
    })
    .sort((a, b) => a.innerText.length - b.innerText.length);
  for (const card of cards) {
    const view = [...card.querySelectorAll('button, [role="button"]')]
      .find(b => /view details/i.test(b.innerText || ''));
    if (!view) continue;
    view.scrollIntoView({ block: 'center' });
    const r = view.getBoundingClientRect();
    if (!r.width || !r.height || r.y < 0 || r.y > window.innerHeight) continue;
    return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
  }
  return null;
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

_SHEET_PREDICATE = """
(name) => {
  const target = (name || '').toLowerCase();
  return [...document.querySelectorAll('div')].some(d => {
    const style = getComputedStyle(d);
    const r = d.getBoundingClientRect();
    if (style.position !== 'fixed' || r.height < innerHeight * 0.5 || r.width < 300) {
      return false;
    }
    if (parseInt(style.zIndex || '0', 10) <= 100) return false;
    const t = (d.innerText || '').toLowerCase();
    if (target && !t.includes(target)) return false;
    if (!t.includes('₹')) return false;
    return [...d.querySelectorAll('button, [role="button"]')]
      .some(b => (b.innerText || '').trim().toLowerCase() === 'done');
  });
}
"""

SHEET_OPEN_JS = _SHEET_PREDICATE

SHEET_CLOSED_JS = f"""
(name) => !({_SHEET_PREDICATE})(name)
"""

# Marks the open bottom sheet so later steps can scope to it, and returns a
# bounded slice of its text for the caller.
SHEET_ROOT_JS = """
() => {
  const roots = [...document.querySelectorAll('div')].filter(d => {
    const style = getComputedStyle(d);
    const r = d.getBoundingClientRect();
    if (style.position !== 'fixed' || r.height < innerHeight * 0.5 || r.width < 300) {
      return false;
    }
    if (parseInt(style.zIndex || '0', 10) <= 100) return false;
    if (!(d.innerText || '').includes('₹')) return false;
    return [...d.querySelectorAll('button, [role="button"]')]
      .some(b => (b.innerText || '').trim().toLowerCase() === 'done');
  });
  if (!roots.length) return null;
  roots.sort((a, b) => {
    const za = parseInt(getComputedStyle(a).zIndex || '0', 10);
    const zb = parseInt(getComputedStyle(b).zIndex || '0', 10);
    if (za !== zb) return zb - za;
    return a.innerText.length - b.innerText.length;
  });
  const root = roots[0];
  root.setAttribute('data-uc-sheet', '1');
  return root.innerText.replace(/\\n+/g, ' | ').slice(0, 500);
}
"""

# The variant card in the sheet matching `name`: either an Add button to click
# or a quantity stepper (already in the cart). Coordinates are re-measured on
# every call, right before the click. The ancestor walk stops at the first
# level carrying a control so it never reports a sibling card's stepper.
VARIANT_JS = """
(name) => {
  const root = document.querySelector('[data-uc-sheet]');
  if (!root) return null;
  const target = name.toLowerCase();
  const nameEls = [...root.querySelectorAll('*')]
    .filter(el => (el.innerText || '').trim().toLowerCase() === target)
    .sort((a, b) => a.querySelectorAll('*').length - b.querySelectorAll('*').length);
  for (const el of nameEls) {
    let p = el;
    for (let i = 0; i < 8 && p && p !== root; i++, p = p.parentElement) {
      const buttons = [...p.querySelectorAll('button, [role="button"]')];
      const add = buttons.find(b => (b.innerText || '').trim().toLowerCase() === 'add');
      const qtyEl = [...p.querySelectorAll('[aria-label]')].find(
        e => /items present in your cart is/i.test(e.getAttribute('aria-label') || ''));
      if (!add && !qtyEl) continue;
      if (qtyEl) {
        // A stepper only counts when this level is one card, not the whole row.
        const prices = ((p.innerText || '').match(/₹/g) || []).length;
        if (prices > 2) return null;
        const qty = parseInt((qtyEl.innerText || '').trim(), 10);
        return { kind: 'stepper', qty: isNaN(qty) ? null : qty };
      }
      add.scrollIntoView({ block: 'center' });
      const r = add.getBoundingClientRect();
      if (!r.width || !r.height || r.y < 0 || r.y > window.innerHeight) return null;
      return { kind: 'add', qty: null, x: r.x + r.width / 2, y: r.y + r.height / 2 };
    }
  }
  return null;
}
"""

CART_BAR_JS = """
() => [...document.querySelectorAll('div, p, span, button, a, [role="button"]')]
  .some(el => {
    if (el.closest('script, style, noscript')) return false;
    if (!/^view cart$/i.test((el.innerText || '').trim())) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  })
"""

DONE_COORDS_JS = """
() => {
  const root = document.querySelector('[data-uc-sheet]') || document;
  const els = [...root.querySelectorAll('[role="button"], button')]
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
        """Navigate to the first same-city anchor whose text or URL matches `name`.

        The React shell renders anchors after domcontentloaded, so re-list a
        few times before giving up. Same-city links are preferred: footer
        links to other cities also match a bare token like "ac".
        """
        token = name.lower()
        city = config.city()

        def in_city(url: str) -> bool:
            first = urlparse(url).path.strip("/").split("/")[0].lower()
            return first == city or first.startswith(f"{city}-")

        for _attempt in range(5):
            hits = await self.list_services()
            ordered = [h for h in hits if in_city(h.url)] + [
                h for h in hits if not in_city(h.url)
            ]
            for hit in ordered:
                if token in hit.name.lower() or token in hit.url.lower():
                    url = hit.url
                    if not in_city(url):
                        # Footer link for another city: rewrite the city
                        # prefix to ours instead of following it.
                        parsed = urlparse(url)
                        first = parsed.path.strip("/").split("/")[0]
                        if "-" in first:
                            url = f"{parsed.scheme}://{parsed.netloc}/{city}-{first.split('-', 1)[1]}"
                    await self.page.goto(
                        url, wait_until="domcontentloaded", timeout=60000
                    )
                    # Let the React shell render before callers start clicking.
                    try:
                        await self.page.wait_for_selector('[role="button"]', timeout=15000)
                    except Exception:
                        pass
                    return self.page.url
            await self.page.wait_for_timeout(1000)
        return ""

    async def click_text(self, name: str) -> bool:
        """Click the smallest element whose text equals/starts with `name`."""
        return await self._mouse_click_text(name)

    async def _mouse_click_text(self, text: str) -> bool:
        """Real mouse click at the element's coordinates (JS clicks get lost).

        Coordinates are re-measured before every attempt: React Native Web
        re-renders and a stale position clicks the wrong element.
        """
        for _attempt in range(3):
            coords = await self.page.evaluate(COORDS_FOR_TEXT_JS, text)
            if not coords:
                await self.page.wait_for_timeout(500)
                continue
            await self.page.mouse.click(coords["x"], coords["y"])
            await self.page.wait_for_timeout(800)
            return True
        return False

    async def list_packages(self) -> list[str]:
        """Package cards on the current service page (text only)."""
        return await self.page.evaluate(PACKAGE_TEXTS_JS)

    async def _mark_sheet(self) -> str:
        """Mark the open bottom sheet for later steps; its bounded text or ''."""
        return await self.page.evaluate(SHEET_ROOT_JS) or ""

    async def open_package(self, name: str) -> dict:
        """Open a package card's details sheet; retries until the sheet is up."""
        for _attempt in range(3):
            coords = await self.page.evaluate(OPEN_PACKAGE_JS, name)
            if not coords:
                await self.page.wait_for_timeout(700)
                continue
            await self.page.mouse.click(coords["x"], coords["y"])
            try:
                await self.page.wait_for_function(
                    SHEET_OPEN_JS, arg=name, timeout=5000
                )
            except Exception:
                continue
            await self._mark_sheet()
            sheet = await self.page.evaluate(SHEET_TEXT_JS, name)
            return {"opened": True, "sheet": sheet}
        return {"opened": False, "sheet": ""}

    async def select_option(self, option: str) -> bool:
        """Select the option card matching `option` with a real click.

        Inside an open sheet the card is either an Add button (clicked, then
        verified by the stepper appearing) or an already-added stepper (the
        selection already holds). Both are bounded and re-measured per try.
        Outside a sheet this falls back to a plain text click.
        """
        if not await self._mark_sheet():
            return await self._mouse_click_text(option)
        for _attempt in range(3):
            info = await self.page.evaluate(VARIANT_JS, option)
            if not info:
                await self.page.wait_for_timeout(500)
                continue
            if info["kind"] == "stepper":
                return True
            await self.page.mouse.click(info["x"], info["y"])
            await self.page.wait_for_timeout(800)
            after = await self.page.evaluate(VARIANT_JS, option)
            if after and after["kind"] == "stepper":
                return True
        return False

    async def _click_done(self, name: str) -> bool:
        """Commit the sheet's mini-cart with its Done button and wait for close."""
        for _attempt in range(3):
            done = self.page.locator("[data-uc-sheet]").get_by_role(
                "button", name="Done", exact=True
            ).first
            try:
                if await done.count():
                    await done.click(timeout=5000)
                    await self.page.wait_for_function(
                        SHEET_CLOSED_JS, arg=name, timeout=5000
                    )
                    return True
            except Exception:
                pass
            coords = await self.page.evaluate(DONE_COORDS_JS)
            if coords:
                await self.page.mouse.click(coords["x"], coords["y"])
                try:
                    await self.page.wait_for_function(
                        SHEET_CLOSED_JS, arg=name, timeout=5000
                    )
                    return True
                except Exception:
                    pass
            await self.page.wait_for_timeout(500)
        return False

    async def add_selected(self, name: str) -> bool:
        """Add the variant matching `name` to the cart and wait for the cart bar.

        In an open sheet the variant card is added (or already has a stepper),
        then Done commits the mini-cart. 'Add' and 'Done' only touch the cart –
        never a payment. Returns True once a 'View Cart' entry is visible.
        """
        if await self._mark_sheet():
            if not await self.select_option(name):
                return False
            if not await self._click_done(name):
                return False
        else:
            for _attempt in range(3):
                coords = await self.page.evaluate(ADD_BUTTON_COORDS_JS, name)
                if coords:
                    await self.page.mouse.click(coords["x"], coords["y"])
                    await self.page.wait_for_timeout(1200)
                    break
                await self.page.wait_for_timeout(500)
        try:
            await self.page.wait_for_function(CART_BAR_JS, timeout=10000)
        except Exception:
            return False
        return True

    async def read_state(self) -> dict | None:
        """Structured page data from the app's preloaded state (no clicking)."""
        return await self.page.evaluate(STATE_EXTRACT_JS)

    async def read_service_page(self, url: str) -> dict:
        await self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
        # Wait for the interactive shell instead of a fixed sleep.
        await self.page.wait_for_selector('[role="button"]', timeout=15000)
        return await self.page.evaluate(SERVICE_PAGE_JS)
