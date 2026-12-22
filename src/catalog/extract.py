"""Page extraction and normalization.

`EXTRACT_JS` is evaluated in the browser by the crawler; everything else here
is pure Python so it can be tested without a browser.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

EXTRACT_JS = """
(() => {
  const toLink = (a) => ({
    text: (a.textContent || "").replace(/\\s+/g, " ").trim(),
    href: a.getAttribute("href") || "",
  });
  const anchors = Array.from(document.querySelectorAll("a[href]"));
  return {
    title: document.title,
    cards: anchors.filter((a) => (a.textContent || "").trim()).map(toLink),
    links: anchors.map(toLink),
  };
})()
"""

# Heuristic inputs for `classify`, kept together so the rules live in one place.
CATEGORY_SEGMENTS = frozenset({
    "repairs", "cleaning", "beauty", "installation", "painting", "plumbing",
    "pest-control", "carpentry", "disinfection", "movers",
})
MANY_CARDS = 5
PRICE_RE = re.compile(r"[₹$]|\brs\.?\s*\d", re.IGNORECASE)


@dataclass(frozen=True)
class Link:
    text: str
    url: str


@dataclass(frozen=True)
class ExtractedPage:
    url: str
    title: str
    cards: tuple[Link, ...]
    links: tuple[Link, ...]


def _clean_links(items: list[dict], base_url: str) -> tuple[Link, ...]:
    seen: set[str] = set()
    links: list[Link] = []
    for item in items:
        href = str(item.get("href") or "").strip()
        if href in ("", "#") or href.startswith("javascript:"):
            continue
        url = urljoin(base_url, href)
        if url in seen:
            continue
        seen.add(url)
        links.append(Link(text=str(item.get("text") or ""), url=url))
    return tuple(links)


def normalize(raw: dict, url: str) -> ExtractedPage:
    """Turn an `EXTRACT_JS` result into an `ExtractedPage` relative to `url`."""
    return ExtractedPage(
        url=url,
        title=str(raw.get("title") or ""),
        cards=_clean_links(raw.get("cards", []), url),
        links=_clean_links(raw.get("links", []), url),
    )


def same_city(url: str, city: str) -> bool:
    """True when the URL belongs to the city's site section.

    Urban Company uses both `/{city}/...` and `/{city}-<slug>` URL shapes.
    """
    city = city.strip("/").lower()
    if not city:
        return False
    path = urlparse(url).path.lower().strip("/")
    if not path:
        return False
    first = path.split("/")[0]
    return first == city or first.startswith(f"{city}-")


def classify(page: ExtractedPage, city: str | None = None) -> str:
    """Classify a page as "home", "category", "service" or "other".

    Heuristic (the only place the rules live):
    - home: the path is "/" or the bare city page (`/{city}`); without a
      city, a single dash-free segment is treated as home.
    - category: the last path segment names a category, or the page shows
      many cards and none of them carry a price.
    - service: any other non-home page that shows cards.
    - other: everything else.
    """
    segments = [segment for segment in urlparse(page.url).path.lower().split("/") if segment]
    if not segments:
        return "home"
    city = (city or "").strip("/").lower()
    if city:
        if len(segments) == 1 and segments[0] == city:
            return "home"
    elif len(segments) == 1 and "-" not in segments[0]:
        return "home"
    if segments[-1] in CATEGORY_SEGMENTS:
        return "category"
    if len(page.cards) >= MANY_CARDS and not any(PRICE_RE.search(link.text) for link in page.cards):
        return "category"
    if page.cards:
        return "service"
    return "other"
