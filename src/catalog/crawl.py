"""Breadth-first catalog crawler.

The fetch function is injected so traversal and catalog assembly stay pure
Python and testable without a browser; the CLI supplies a Playwright-backed
one.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import tempfile
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from dotenv import load_dotenv

from .. import config
from .extract import EXTRACT_JS, ExtractedPage, classify, normalize, same_city
from .models import Catalog, Category, OptionGroup, Package, Service, slug_id

if TYPE_CHECKING:
    from playwright.async_api import Page

Fetch = Callable[[str], Awaitable[dict]]
"""Return the ``EXTRACT_JS``-shaped raw dict for a URL."""

# A card text such as "Fan repair ₹199" is a package: a name plus a price.
_PRICE_RE = re.compile(r"(?:₹|rs\.?|inr)\s*[\d,]+(?:\.\d+)?", re.IGNORECASE)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _path_label(url: str) -> str:
    segment = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    return segment.replace("-", " ").replace("_", " ").title() or url


def _label(page: ExtractedPage) -> str:
    return page.title.strip() or _path_label(page.url)


def _package_from(text: str) -> Package | None:
    match = _PRICE_RE.search(text)
    if match is None:
        return None
    name = f"{text[: match.start()]} {text[match.end() :]}".strip(" \t-–|·")
    return Package(name=" ".join(name.split()) or text.strip(), price=match.group(0).strip())


def _option_groups(raw: dict) -> tuple[OptionGroup, ...]:
    groups: list[OptionGroup] = []
    seen: set[str] = set()
    for item in raw.get("options") or ():
        name = str(item.get("name") or "").strip()
        values = tuple(
            str(value).strip() for value in item.get("values") or () if str(value).strip()
        )
        if not name or not values or name in seen:
            continue
        seen.add(name)
        groups.append(OptionGroup(name=name, values=values))
    return tuple(groups)


@dataclass
class _Service:
    id: str
    name: str
    url: str
    packages: tuple[Package, ...] = ()

    def freeze(self) -> Service:
        return Service(id=self.id, name=self.name, url=self.url, packages=self.packages)


@dataclass
class _Category:
    name: str
    url: str
    services: dict[str, _Service] = field(default_factory=dict)

    def freeze(self) -> Category:
        return Category(
            name=self.name,
            url=self.url,
            services=tuple(service.freeze() for service in self.services.values()),
        )


class Crawler:
    """BFS over one city's pages, assembling a `Catalog` as it goes."""

    def __init__(
        self,
        fetch: Fetch,
        city: str,
        depth: str = "tree",
        delay: float = 0.0,
        max_pages: int = 500,
    ) -> None:
        self.fetch = fetch
        self.city = city
        self.depth = depth
        self.delay = delay
        self.max_pages = max_pages

    async def crawl(self, start_url: str, resume: set[str] | None = None) -> Catalog:
        visited: set[str] = set(resume or ())
        queue: deque[str] = deque()
        if start_url not in visited:
            visited.add(start_url)
            queue.append(start_url)
        categories: dict[str, _Category] = {}
        fetched = 0
        while queue and fetched < self.max_pages:
            url = queue.popleft()
            raw = await self.fetch(url)
            fetched += 1
            page = normalize(raw, url)
            self._record(page, raw, categories)
            for link in (*page.cards, *page.links):
                if same_city(link.url, self.city) and link.url not in visited:
                    visited.add(link.url)
                    queue.append(link.url)
            if self.delay and queue and fetched < self.max_pages:
                await asyncio.sleep(self.delay)
        return Catalog(
            city=self.city,
            crawled_at=_now(),
            depth=self.depth,
            categories=tuple(category.freeze() for category in categories.values()),
        )

    def _record(
        self, page: ExtractedPage, raw: dict, categories: dict[str, _Category]
    ) -> None:
        kind = classify(page, self.city)
        if kind == "category":
            category = categories.setdefault(
                page.url, _Category(name=_label(page), url=page.url)
            )
            for card in page.cards:
                if same_city(card.url, self.city):
                    category.services.setdefault(
                        card.url,
                        _Service(
                            id=slug_id(card.url),
                            name=card.text or _path_label(card.url),
                            url=card.url,
                        ),
                    )
        elif kind == "service":
            service = self._find_service(page.url, categories)
            if service is not None:
                packages = self._packages(page, raw)
                if packages:
                    service.packages = packages

    @staticmethod
    def _find_service(url: str, categories: dict[str, _Category]) -> _Service | None:
        for category in categories.values():
            service = category.services.get(url)
            if service is not None:
                return service
        return None

    def _packages(self, page: ExtractedPage, raw: dict) -> tuple[Package, ...]:
        if self.depth not in ("packages", "variants"):
            return ()
        options = _option_groups(raw) if self.depth == "variants" else ()
        packages: list[Package] = []
        seen: set[tuple[str, str]] = set()
        for card in page.cards:
            package = _package_from(card.text)
            if package is None or (package.name, package.price) in seen:
                continue
            seen.add((package.name, package.price))
            packages.append(Package(name=package.name, price=package.price, options=options))
        return tuple(packages)


def write_catalog(catalog: Catalog, path: Path) -> None:
    """Write `catalog` as JSON to `path`, atomically via a temp file + rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, tmp_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(catalog.to_dict(), stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


BASE_URL = "https://www.urbancompany.com"
DEPTH_CHOICES = ("tree", "packages", "variants")
DELAY = 1.0
"""Seconds between fetches: roughly one request per second, staying polite."""


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse the crawler's command-line arguments."""
    parser = argparse.ArgumentParser(
        prog="crawl", description="Crawl the Urban Company catalog for one city."
    )
    parser.add_argument(
        "--city", default=config.city(), help="city slug (default: %(default)s)"
    )
    parser.add_argument(
        "--depth",
        choices=DEPTH_CHOICES,
        default="tree",
        help="how much detail to record (default: %(default)s)",
    )
    parser.add_argument(
        "--max-pages", type=int, default=500, help="page budget (default: %(default)s)"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="catalog file to write (default: <catalog dir>/<city>.json)",
    )
    return parser.parse_args(argv)


def make_fetch(page: Page) -> Fetch:
    """Return a `Fetch` that navigates `page` and runs `EXTRACT_JS` on it."""

    async def fetch(url: str) -> dict:
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        return await page.evaluate(EXTRACT_JS)

    return fetch


async def main() -> None:
    """Crawl one city's catalog in Chromium, write it, and print a summary."""
    from playwright.async_api import async_playwright

    load_dotenv()
    args = parse_args(sys.argv[1:])
    output = args.output or config.catalog_path(args.city)
    session = config.session_path()
    pages = 0

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=config.headless())
        try:
            context = await browser.new_context(
                storage_state=str(session) if session.exists() else None
            )
            page = await context.new_page()
            fetch = make_fetch(page)

            async def counting_fetch(url: str) -> dict:
                nonlocal pages
                pages += 1
                return await fetch(url)

            catalog = await Crawler(
                counting_fetch,
                city=args.city,
                depth=args.depth,
                delay=DELAY,
                max_pages=args.max_pages,
            ).crawl(f"{BASE_URL}/{args.city}")
        finally:
            await browser.close()

    write_catalog(catalog, output)
    services = sum(len(category.services) for category in catalog.categories)
    print(
        f"Crawled {pages} pages, found {services} services in "
        f"{len(catalog.categories)} categories -> {output}"
    )


if __name__ == "__main__":
    asyncio.run(main())
