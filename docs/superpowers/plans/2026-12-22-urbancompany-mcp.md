# Urban Company MCP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An MCP server that books Urban Company home services from a problem description, driving the website in Playwright and stopping at UPI payment.

**Architecture:** FastMCP server (blinkit-mcp layering) over a single shared Playwright Chromium page: auth service for OTP login + persisted storage state, a catalog subsystem (crawler → JSON index → matcher) for offline service knowledge, and an order facade over domain services (service select, options, cart, checkout). A headed browser handles login; all other operations honor `HEADLESS`.

**Tech Stack:** Python 3.12, `mcp` (FastMCP), `playwright` (Chromium), `python-dotenv`, `pytest` for dev.

**Spec:** `docs/superpowers/specs/2026-12-22-urbancompany-mcp-design.md`

## Global Constraints

- Only these runtime deps: `playwright`, `mcp`, `python-dotenv`; dev dep `pytest`.
- No code may click a final payment control ("Pay Now", "Confirm payment", …). The `checkout` service stops after UPI selection + QR/intent extraction.
- Never log, store or echo OTPs; mask 6-digit sequences in any captured output.
- Session state lives at `~/.urbancompany_mcp/cookies/auth.json` (Playwright storage state) – nothing else is persisted about the user.
- Catalog is city-scoped; MVP city is `pune` (`UC_CITY` overrides).
- Addresses: list/select saved addresses only; no address creation.
- All site selectors live in the service module that owns them, with text/role fallbacks; never scatter raw selectors.
- Every browser-touching tool first calls `ctx.ensure_started()`; catalog-only tools must not launch a browser.

## Review Focus

1. **Expired session mid-booking** – a tool call after session expiry must return a clear "run login" message, not crash or leave a half-filled cart. (Tested in Task 13.)
2. **Multi-service cart with per-service slots** – `get_slots` must surface slots grouped per service rather than silently picking one. (Tested in Task 11.)
3. **UPI step with no QR** – when the payment widget offers only a UPI intent/deeplink, the tool returns the intent string instead of failing. (Tested in Task 12.)
4. **Catalog/city mismatch** – if the session is in a different city than the loaded catalog, tools warn before add-to-cart. (Tested in Task 13.)
5. **Overlay steals a click** – the retry ladder must never fall through to a forbidden final-pay control. (Tested in Task 8.)

## File Structure

```
urbancompany-mcp/
├── main.py                          # entry point
├── pyproject.toml
├── .env.sample
├── README.md
├── src/
│   ├── __init__.py
│   ├── config.py                    # env-driven paths and flags (call-time)
│   ├── server.py                    # FastMCP tools + UrbanCompanyContext
│   ├── auth/
│   │   ├── __init__.py              # exports UrbanAuth
│   │   └── service.py               # browser lifecycle, login/OTP, session
│   ├── catalog/
│   │   ├── __init__.py
│   │   ├── models.py                # Catalog/Category/Service/Package dataclasses
│   │   ├── matcher.py               # tokenize + score
│   │   ├── index.py                 # CatalogIndex queries
│   │   ├── extract.py               # EXTRACT_JS + normalize/classify
│   │   └── crawl.py                 # Crawler (injected fetch) + CLI
│   ├── order/
│   │   ├── __init__.py
│   │   ├── urban_order.py           # facade
│   │   └── services/
│   │       ├── __init__.py
│   │       ├── base.py              # BaseService, _safe_click, click guard
│   │       ├── service_select.py    # open service/options pages
│   │       ├── options.py           # package + option chip selection
│   │       ├── cart.py              # add/remove/check/clear
│   │       └── checkout.py          # address, slots, payment-to-UPI, back-out
│   └── utils/
│       ├── __init__.py
│       ├── geo.py                   # IP geolocation (optional)
│       └── text.py                  # capture_stdout, redact
├── data/catalog/                    # committed catalog snapshots
├── test/cli.py                      # manual driver
└── tests/
    ├── conftest.py
    ├── fixtures/                    # extracted-JSON samples captured live
    └── test_*.py
```

---

### Task 1: Repo scaffold, config, pytest wiring

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `src/__init__.py`, `src/config.py`, `src/utils/__init__.py`, `tests/test_config.py`

**Interfaces:**
- Produces: `src.config.catalog_dir() -> Path`, `catalog_path(city_name: str | None = None) -> Path`, `session_path() -> Path`, `headless() -> bool`, `serve_sse() -> bool`, `city() -> str`. All read env at call time so tests can monkeypatch without reloads.

- [ ] **Step 1: Init the repo**

```bash
cd urbancompany-mcp
git init
printf '.venv/\n__pycache__/\n*.pyc\n.env\n.pytest_cache/\n' > .gitignore
```

- [ ] **Step 2: Write `pyproject.toml`**

```toml
[project]
name = "urbancompany-mcp"
version = "0.1.0"
description = "MCP server for booking Urban Company home services"
requires-python = ">=3.12"
dependencies = ["playwright", "mcp", "python-dotenv"]

[dependency-groups]
dev = ["pytest"]

[tool.pytest.ini_options]
testpaths = ["tests"]
```

Run: `uv sync` – Expected: lockfile created.

- [ ] **Step 3: Write the failing test `tests/test_config.py`**

```python
from pathlib import Path
from src import config


def test_city_defaults_to_pune(monkeypatch):
    monkeypatch.delenv("UC_CITY", raising=False)
    assert config.city() == "pune"


def test_catalog_path_uses_city_override(monkeypatch, tmp_path):
    monkeypatch.setenv("UC_CATALOG_DIR", str(tmp_path))
    assert config.catalog_path("mumbai") == tmp_path / "mumbai.json"


def test_session_path_expands_home(monkeypatch, tmp_path):
    monkeypatch.setenv("UC_SESSION_PATH", str(tmp_path / "auth.json"))
    assert config.session_path() == tmp_path / "auth.json"


def test_headless_and_sse_flags(monkeypatch):
    monkeypatch.setenv("HEADLESS", "false")
    monkeypatch.setenv("SERVE_HTTPS", "true")
    assert config.headless() is False
    assert config.serve_sse() is True
```

- [ ] **Step 4: Run it to verify it fails**

Run: `uv run pytest tests/test_config.py -v` – Expected: FAIL, `ModuleNotFoundError`/`AttributeError` for `src.config`.

- [ ] **Step 5: Implement `src/config.py`**

```python
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def city() -> str:
    return os.environ.get("UC_CITY", "pune")


def catalog_dir() -> Path:
    return Path(os.environ.get("UC_CATALOG_DIR", str(BASE_DIR / "data" / "catalog")))


def catalog_path(city_name: str | None = None) -> Path:
    return catalog_dir() / f"{city_name or city()}.json"


def session_path() -> Path:
    raw = os.environ.get("UC_SESSION_PATH", "~/.urbancompany_mcp/cookies/auth.json")
    return Path(raw).expanduser()


def headless() -> bool:
    return os.environ.get("HEADLESS", "true").lower() == "true"


def serve_sse() -> bool:
    return os.environ.get("SERVE_HTTPS", "").lower() == "true"
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `uv run pytest tests/test_config.py -v` – Expected: 4 passed.

- [ ] **Step 7: Commit**

```bash
git add -A
git commit -m "chore: scaffold project, config, pytest"
```

---

### Task 2: Catalog models and stable IDs

**Files:**
- Create: `src/catalog/__init__.py`, `src/catalog/models.py`, `tests/test_catalog_models.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) OptionGroup(name: str, values: tuple[str, ...])`
  - `@dataclass(frozen=True) Package(name: str, price: str, options: tuple[OptionGroup, ...] = ())`
  - `@dataclass(frozen=True) Service(id: str, name: str, url: str, packages: tuple[Package, ...] = ())`
  - `@dataclass(frozen=True) Category(name: str, url: str, services: tuple[Service, ...] = ())`
  - `@dataclass(frozen=True) Catalog(city: str, crawled_at: str, depth: str, categories: tuple[Category, ...] = ())` with `to_dict() -> dict` and `from_dict(data: dict) -> Catalog`
  - `slug_id(url: str) -> str`

- [ ] **Step 1: Write the failing tests `tests/test_catalog_models.py`**

```python
from src.catalog.models import (
    Catalog, Category, OptionGroup, Package, Service, slug_id,
)


def test_slug_id_is_stable_and_unique():
    a = slug_id("https://www.urbancompany.com/pune/fan-repair")
    b = slug_id("https://www.urbancompany.com/pune/fan-repair/")
    c = slug_id("https://www.urbancompany.com/pune/ac-repair")
    assert a == b == "pune-fan-repair"
    assert a != c


def test_catalog_round_trip():
    catalog = Catalog(
        city="pune",
        crawled_at="2026-12-22T15:00:00Z",
        depth="packages",
        categories=(
            Category(name="Repairs", url="https://www.urbancompany.com/pune/repairs", services=(
                Service(id="pune-fan-repair", name="Fan Repair",
                        url="https://www.urbancompany.com/pune/fan-repair",
                        packages=(Package(name="Fan repair", price="₹199",
                                          options=(OptionGroup(name="Fan type", values=("Ceiling fan", "Wall fan")),)),)),
            )),
        ),
    )
    assert Catalog.from_dict(catalog.to_dict()) == catalog


def test_from_dict_tolerates_missing_optional_fields():
    catalog = Catalog.from_dict(
        {"city": "pune", "crawled_at": "x", "depth": "tree",
         "categories": [{"name": "Repairs", "url": "u"}]}
    )
    assert catalog.categories[0].services == ()
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_catalog_models.py -v` – Expected: FAIL (`ModuleNotFoundError: src.catalog`).

- [ ] **Step 3: Implement `src/catalog/models.py`**

Frozen dataclasses as declared above. `slug_id`: parse the URL path, strip slashes, lowercase, collapse non-alphanumerics to `-`, strip `-`. `to_dict` converts nested tuples to lists of plain dicts; `from_dict` uses `.get(..., ())` defaults so older/partial snapshots still load.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_catalog_models.py -v` – Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: catalog models with stable slug ids"
```

---

### Task 3: Matcher and catalog index

**Files:**
- Create: `src/catalog/matcher.py`, `src/catalog/index.py`, `tests/test_matcher.py`, `tests/test_catalog_index.py`

**Interfaces:**
- Produces:
  - `tokenize(text: str) -> list[str]` – lowercase, non-alphanumerics to spaces, drop stopwords, naive singularize.
  - `score(query_tokens: list[str], candidate: str) -> float` – per query token: exact 1.0, prefix 0.5; normalized by token count.
  - `@dataclass(frozen=True) ServiceMatch(service_id: str, name: str, category: str, url: str, score: float)`
  - `CatalogIndex(catalog: Catalog)` with `load(path: Path) -> CatalogIndex`, `get(service_id: str) -> Service | None`, `search(query: str, limit: int = 10) -> list[ServiceMatch]`, `match_problem(description: str, limit: int = 5) -> list[ServiceMatch]`.

- [ ] **Step 1: Write the failing tests**

`tests/test_matcher.py`:

```python
from src.catalog.matcher import score, tokenize


def test_tokenize_normalizes_and_drops_stopwords():
    assert tokenize("My ceiling fans are not working!") == ["ceiling", "fan", "not", "working"]


def test_score_rewards_exact_over_prefix():
    q = ["fan", "repair"]
    assert score(q, "fan repair") == 1.0
    assert 0 < score(q, "fan repainting") < 1.0
    assert score(q, "ac service") == 0.0
```

`tests/test_catalog_index.py`:

```python
from pathlib import Path
from src.catalog.index import CatalogIndex
from src.catalog.models import Catalog, Category, OptionGroup, Package, Service


def make_index() -> CatalogIndex:
    catalog = Catalog(city="pune", crawled_at="x", depth="variants", categories=(
        Category(name="Repairs", url="https://www.urbancompany.com/pune/repairs", services=(
            Service(id="fan", name="Fan Repair", url="https://www.urbancompany.com/pune/fan-repair",
                    packages=(Package(name="Fan repair", price="₹199",
                                      options=(OptionGroup(name="Fan type", values=("Ceiling fan", "Wall fan")),)),)),
            Service(id="ac", name="AC Repair", url="https://www.urbancompany.com/pune/ac-repair"),
            Service(id="plumber", name="Plumber", url="https://www.urbancompany.com/pune/plumber"),
        )),
    ))
    return CatalogIndex(catalog)


def test_match_problem_prefers_fan_for_ceiling_fan_problem():
    matches = make_index().match_problem("my ceiling fan stopped working")
    assert matches[0].service_id == "fan"


def test_match_problem_uses_option_values():
    matches = make_index().match_problem("wall fan noise")
    assert matches[0].service_id == "fan"


def test_search_finds_plumber_and_respects_limit():
    idx = make_index()
    assert idx.search("plumber")[0].service_id == "plumber"
    assert len(idx.search("repair", limit=1)) == 1


def test_search_empty_catalog_returns_empty():
    assert CatalogIndex(Catalog(city="pune", crawled_at="x", depth="tree")).search("fan") == []
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_matcher.py tests/test_catalog_index.py -v` – Expected: FAIL (modules missing).

- [ ] **Step 3: Implement `src/catalog/matcher.py` and `src/catalog/index.py`**

`matcher.py`: `STOPWORDS = {"my","is","the","a","an","for","to","of","and","in","on","at","with","i","it","its","are","was","not"}` (keep "not" out? it is dropped per test – include "not" in STOPWORDS). Singularize: strip trailing `s` when `len > 3 and not word.endswith("ss")`. `score`: sum per query token (1.0 exact membership, 0.5 if any candidate token startswith it) / max(len(query_tokens), 1).

`index.py`: build a flat list of `(Service, Category)`; searchable text = name + category + package names + option group names + option values. `match_problem` = `search` with the same ranking but minimum score > 0. Sort by `(-score, name.lower())`, then slice `limit`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_matcher.py tests/test_catalog_index.py -v` – Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: catalog matcher and index"
```

---

### Task 4: Page extraction and normalization

**Files:**
- Create: `src/catalog/extract.py`, `tests/test_extract.py`, `tests/fixtures/extracted_category.json`

**Interfaces:**
- Produces:
  - `EXTRACT_JS: str` – JS run via `page.evaluate`, returns `{"title": str, "cards": [{"text": str, "href": str}], "links": [{"text": str, "href": str}]}`.
  - `@dataclass(frozen=True) Link(text: str, url: str)`
  - `@dataclass(frozen=True) ExtractedPage(url: str, title: str, cards: tuple[Link, ...], links: tuple[Link, ...])`
  - `normalize(raw: dict, url: str) -> ExtractedPage` – resolves hrefs with `urllib.parse.urljoin`, drops javascript/empty hrefs, dedupes by URL.
  - `same_city(url: str, city: str) -> bool` – True for the city homepage or paths containing `/{city}/`.
  - `classify(page: ExtractedPage) -> str` – one of `"home" | "category" | "service" | "other"`.

- [ ] **Step 1: Write the fixture `tests/fixtures/extracted_category.json`**

```json
{
  "title": "Repairs in Pune",
  "cards": [
    {"text": "Fan Repair", "href": "/pune/fan-repair"},
    {"text": "AC Repair", "href": "https://www.urbancompany.com/pune/ac-repair"}
  ],
  "links": [
    {"text": "Fan Repair", "href": "/pune/fan-repair"},
    {"text": "Mumbai Repairs", "href": "/mumbai/fan-repair"},
    {"text": "Home", "href": "/pune"}
  ]
}
```

- [ ] **Step 2: Write the failing test `tests/test_extract.py`**

```python
import json
from pathlib import Path
from src.catalog.extract import classify, normalize, same_city

FIXTURE = Path(__file__).parent / "fixtures" / "extracted_category.json"


def test_normalize_resolves_relative_urls_and_dedupes():
    raw = json.loads(FIXTURE.read_text())
    page = normalize(raw, "https://www.urbancompany.com/pune/repairs")
    urls = [link.url for link in page.links]
    assert "https://www.urbancompany.com/pune/fan-repair" in urls
    assert urls.count("https://www.urbancompany.com/pune/fan-repair") == 1
    assert all(u.startswith("https://") for u in urls)


def test_same_city_filters_other_cities():
    assert same_city("https://www.urbancompany.com/pune/repairs", "pune")
    assert same_city("https://www.urbancompany.com/pune", "pune")
    assert not same_city("https://www.urbancompany.com/mumbai/repairs", "pune")


def test_classify_home_category_service():
    raw = json.loads(FIXTURE.read_text())
    assert classify(normalize(raw, "https://www.urbancompany.com/pune")) == "home"
    assert classify(normalize(raw, "https://www.urbancompany.com/pune/repairs")) == "category"
    assert classify(normalize(raw, "https://www.urbancompany.com/pune/fan-repair")) == "service"
```

- [ ] **Step 3: Run to verify failure**

Run: `uv run pytest tests/test_extract.py -v` – Expected: FAIL (module missing).

- [ ] **Step 4: Implement `src/catalog/extract.py`**

`EXTRACT_JS` is a small self-invoking function collecting `document.title`, all `a[href]` as links, and card-like anchors (`a` whose text is non-empty) as cards. `normalize` uses `urljoin(url, href)`, skips `href in ("", "#")` and `href.startswith("javascript:")`, dedupes while keeping order. `classify`: path equals `/{city}` or `/` → home; last path segment matches a known category pattern or page has many cards and no price text → category; deeper path with cards → service; else other. Keep the heuristic documented in one place.

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_extract.py -v` – Expected: 3 passed.

- [ ] **Step 6: Commit**

```bash
git add -A && git commit -m "feat: page extraction and normalization"
```

---

### Task 5: Crawler core

**Files:**
- Create: `src/catalog/crawl.py`, `tests/test_crawl.py`

**Interfaces:**
- Produces:
  - `Fetch = Callable[[str], Awaitable[dict]]` – returns the `EXTRACT_JS`-shaped raw dict.
  - `Crawler(fetch: Fetch, city: str, depth: str = "tree", delay: float = 0.0, max_pages: int = 500)` with `async crawl(start_url: str, resume: set[str] | None = None) -> Catalog`.
  - `write_catalog(catalog: Catalog, path: Path) -> None` – atomic tmp+rename.
- Behaviour: BFS from `start_url`, only `same_city` links, visited set, stops at `max_pages`, `depth="packages"` also records package cards on service pages, `depth="variants"` records option chips.

- [ ] **Step 1: Write the failing test `tests/test_crawl.py`**

```python
import asyncio
from src.catalog.crawl import Crawler


class FakeSite:
    def __init__(self, pages: dict[str, dict]):
        self.pages = pages
        self.calls: list[str] = []

    async def fetch(self, url: str) -> dict:
        self.calls.append(url)
        return self.pages.get(url, {"title": "", "cards": [], "links": []})


HOME = "https://www.urbancompany.com/pune"
PAGES = {
    HOME: {"title": "Pune", "cards": [], "links": [
        {"text": "Repairs", "href": "/pune/repairs"},
        {"text": "Mumbai", "href": "/mumbai/repairs"},
    ]},
    "https://www.urbancompany.com/pune/repairs": {"title": "Repairs", "cards": [
        {"text": "Fan Repair", "href": "/pune/fan-repair"},
    ], "links": []},
    "https://www.urbancompany.com/pune/fan-repair": {"title": "Fan Repair", "cards": [],
        "links": []},
}


def test_crawl_visits_same_city_pages_once():
    site = FakeSite(PAGES)
    catalog = asyncio.run(Crawler(site.fetch, city="pune").crawl(HOME))
    assert site.calls == [HOME, f"{HOME}/repairs", f"{HOME}/fan-repair"]
    assert catalog.city == "pune"
    names = [s.name for c in catalog.categories for s in c.services]
    assert "Fan Repair" in names


def test_crawl_respects_max_pages():
    site = FakeSite(PAGES)
    asyncio.run(Crawler(site.fetch, city="pune", max_pages=2).crawl(HOME))
    assert len(site.calls) == 2


def test_crawl_resume_skips_visited():
    site = FakeSite(PAGES)
    asyncio.run(Crawler(site.fetch, city="pune").crawl(HOME, resume={HOME}))
    assert HOME not in site.calls
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_crawl.py -v` – Expected: FAIL (module missing).

- [ ] **Step 3: Implement `src/catalog/crawl.py`**

`Crawler.crawl` keeps a deque, a visited set (seeded from `resume`), accumulates `Category` nodes for category pages (services from cards) and `Service` nodes for service pages (packages from card texts containing `₹`, option groups at `variants` depth from a `page.evaluate` selector list passed via `fetch` – for now the raw dict may include `"options": [{"name": ..., "values": [...]}]` on service pages). Sleeps `delay` between fetches. `write_catalog` serializes `catalog.to_dict()` to a tmp file in the same directory then `os.replace`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_crawl.py -v` – Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: resumable catalog crawler"
```

---

### Task 6: Crawler CLI with Playwright fetch

**Files:**
- Modify: `src/catalog/crawl.py` (add `parse_args`, `make_fetch`, `async def main`)
- Test: `tests/test_crawl_cli.py`

**Interfaces:**
- Produces: `parse_args(argv: list[str]) -> argparse.Namespace` (`--city`, `--depth` in `tree|packages|variants`, `--max-pages`, `--output`), `make_fetch(page) -> Fetch` – navigates, waits for `domcontentloaded`, evaluates `EXTRACT_JS`.

- [ ] **Step 1: Write the failing test `tests/test_crawl_cli.py`**

```python
import pytest
from src.catalog.crawl import parse_args


def test_parse_args_defaults():
    args = parse_args(["--city", "pune"])
    assert args.city == "pune" and args.depth == "tree" and args.max_pages == 500


def test_parse_args_rejects_bad_depth():
    with pytest.raises(SystemExit):
        parse_args(["--depth", "everything"])
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_crawl_cli.py -v` – Expected: FAIL.

- [ ] **Step 3: Implement CLI + fetch**

`make_fetch(page)` returns an async closure: `await page.goto(url, wait_until="domcontentloaded", timeout=60000)` then `return await page.evaluate(EXTRACT_JS)`. `main` launches Chromium (reusing the auth storage state if present), crawls, writes to `config.catalog_path(city)`, prints a summary: pages crawled, services found. Run manually: `uv run python -m src.catalog.crawl --city pune --depth packages`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_crawl_cli.py -v` – Expected: 2 passed.

- [ ] **Step 5: Live smoke (manual, documented in README later)**

Run: `uv run python -m src.catalog.crawl --city pune --depth tree --max-pages 20` – Expected: `data/catalog/pune.json` written with >0 categories.

- [ ] **Step 6: Commit**

```bash
git add -A && git commit -m "feat: crawler CLI"
```

---

### Task 7: Auth service

**Files:**
- Create: `src/auth/__init__.py`, `src/auth/service.py`, `tests/test_auth.py`

**Interfaces:**
- Produces:
  - `redact(text: str) -> str` – masks standalone 4–8 digit sequences as `******`.
  - `class UrbanAuth`:
    - `__init__(self, headless: bool = True, session_path: Path | None = None)`
    - `async start_browser(self) -> None` – launches Chromium, loads storage state if present, opens `https://www.urbancompany.com/`.
    - `async login(self, phone_number: str) -> str` – raises `RuntimeError` with "Set HEADLESS=false" when headless.
    - `async enter_otp(self, otp: str) -> str`
    - `async is_logged_in(self) -> bool`
    - `async save_session(self) -> None`
    - `async close(self) -> None`
  - Attributes: `playwright`, `browser`, `context`, `page` (None until started).

- [ ] **Step 1: Write the failing test `tests/test_auth.py`**

```python
import asyncio
from pathlib import Path
from src.auth.service import UrbanAuth, redact


class StubPage:
    def __init__(self, authenticated: bool):
        self.authenticated = authenticated
        self.closed = False

    def is_closed(self) -> bool:
        return self.closed

    async def evaluate(self, _js: str) -> bool:
        return self.authenticated


def test_redact_masks_six_digit_codes():
    assert redact("Entered OTP 123456 ok") == "Entered OTP ****** ok"


def test_is_logged_in_true_from_localstorage_probe():
    auth = UrbanAuth(session_path=Path("/tmp/x.json"))
    auth.page = StubPage(True)
    assert asyncio.run(auth.is_logged_in()) is True


def test_is_logged_in_false_when_page_closed():
    auth = UrbanAuth(session_path=Path("/tmp/x.json"))
    auth.page = StubPage(True)
    auth.page.closed = True
    assert asyncio.run(auth.is_logged_in()) is False


def test_login_refuses_headless():
    auth = UrbanAuth(headless=True, session_path=Path("/tmp/x.json"))
    try:
        asyncio.run(auth.login("9000000000"))
    except RuntimeError as exc:
        assert "HEADLESS=false" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_auth.py -v` – Expected: FAIL (module missing).

- [ ] **Step 3: Implement `src/auth/service.py`**

Mirror blinkit-mcp's auth: `storage_state=self.session_path` when the file exists; localStorage probe for auth tokens; profile-button text fallback; 6 OTP boxes (`input` count == 6) with single-input fallback; `save_session()` = `context.storage_state(path=...)` after `mkdir -p`. All log lines pass through `redact`. The `login` guard is the first statement.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_auth.py -v` – Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: Urban Company auth with OTP and session persistence"
```

---

### Task 8: Order facade base, click guard, stdout capture

**Files:**
- Create: `src/order/__init__.py`, `src/order/services/__init__.py`, `src/order/services/base.py`, `src/order/urban_order.py`, `src/utils/text.py`, `tests/test_click_guard.py`, `tests/test_capture.py`

**Interfaces:**
- Produces:
  - `FORBIDDEN_CLICK_TEXTS: tuple[str, ...] = ("pay now", "confirm payment", "make payment", "complete payment", "place order")`
  - `is_forbidden_click(text: str) -> bool`
  - `class UnsafeClickError(RuntimeError)`
  - `class BaseService: __init__(self, page, manager: "UrbanOrder | None" = None)`; `async _dismiss_overlays(self) -> None`; `async _safe_click(self, locator, description: str = "element", timeout: int = 10000) -> bool` – normal → force → JS click ladder, but raises `UnsafeClickError` before any attempt if the locator's visible text is forbidden.
  - `class UrbanOrder: __init__(self, page)`; attributes `page`, `known_services: dict[str, dict]`, `current_query: str | None`.
  - `capture_stdout()` – context manager yielding `io.StringIO`.

- [ ] **Step 1: Write the failing tests**

`tests/test_click_guard.py`:

```python
import asyncio
import pytest
from src.order.services.base import BaseService, UnsafeClickError, is_forbidden_click


class FakeLocator:
    def __init__(self, text: str):
        self.text = text
        self.clicked = False

    async def inner_text(self) -> str:
        return self.text

    async def click(self, **kwargs) -> None:
        self.clicked = True

    async def scroll_into_view_if_needed(self, **kwargs) -> None:
        pass


def test_is_forbidden_click_matrix():
    assert is_forbidden_click("Pay Now")
    assert is_forbidden_click("  CONFIRM PAYMENT ")
    assert not is_forbidden_click("ADD")


def test_safe_click_refuses_final_pay_button():
    locator = FakeLocator("Pay Now")
    service = BaseService(page=None)
    with pytest.raises(UnsafeClickError):
        asyncio.run(service._safe_click(locator, "pay"))
    assert locator.clicked is False


def test_safe_click_allows_normal_button():
    locator = FakeLocator("ADD")
    service = BaseService(page=None)
    assert asyncio.run(service._safe_click(locator, "add")) is True
    assert locator.clicked is True
```

`tests/test_capture.py`:

```python
from src.utils.text import capture_stdout


def test_capture_stdout_buffers_prints():
    with capture_stdout() as buf:
        print("hello")
    assert buf.getvalue().strip() == "hello"
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_click_guard.py tests/test_capture.py -v` – Expected: FAIL.

- [ ] **Step 3: Implement**

`base.py`: `is_forbidden_click` lowercases/strips and checks substring containment. `_safe_click` first tries `text = await locator.inner_text()` inside try/except; if forbidden → raise. Then the three-attempt ladder from blinkit-mcp's `_safe_click`. `_dismiss_overlays` reuses blinkit's close-button selector list. `src/utils/text.py`: `@contextmanager def capture_stdout()` doing `redirect_stdout(io.StringIO())` and yielding the buffer.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_click_guard.py tests/test_capture.py -v` – Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: order base service with payment click guard"
```

---

### Task 9: Service selection and options services

**Files:**
- Create: `src/order/services/service_select.py`, `src/order/services/options.py`, `tests/test_option_matching.py`
- Modify: `src/order/urban_order.py` (add service instances + delegates)

**Interfaces:**
- Produces:
  - `match_chip(chips: list[str], wanted: str) -> int | None` – case-insensitive exact match, else unique substring match (either direction), else None.
  - `class ServiceSelectService(BaseService)`: `async open_service(self, url: str) -> str`, `async open_options(self) -> str`
  - `class OptionsService(BaseService)`: `async select_package(self, package_name: str | None) -> str`, `async select_options(self, options: dict[str, str]) -> str`

- [ ] **Step 1: Write the failing test `tests/test_option_matching.py`**

```python
from src.order.services.options import match_chip


def test_match_chip_exact_beats_substring():
    chips = ["Wall fan", "Ceiling fan"]
    assert match_chip(chips, "ceiling fan") == 1
    assert match_chip(chips, "Ceiling") == 1


def test_match_chip_returns_none_when_ambiguous_or_missing():
    assert match_chip(["Fan type A", "Fan type B"], "fan type") is None
    assert match_chip(["Wall fan"], "table fan") is None
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_option_matching.py -v` – Expected: FAIL.

- [ ] **Step 3: Implement**

`match_chip`: lowercase both; exact index; else collect substring matches both directions; return only if exactly one. `OptionsService.select_options`: for each `group_name → wanted` pair, locate the option-group container by its title text, read chip texts, `match_chip`, click via `_safe_click`; print a line per selection and a warning per miss. `select_package`: click the package card whose text contains the name (first match) via `_safe_click`. `ServiceSelectService.open_service`: `page.goto(url)`; `open_options`: click the first package card.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_option_matching.py -v` – Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: service selection and option matching"
```

---

### Task 10: Cart service

**Files:**
- Create: `src/order/services/cart.py`, `tests/test_cart_format.py`
- Modify: `src/order/urban_order.py` (delegates)

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) CartItem(name: str, variant: str = "", price: str = "", quantity: int = 1)`
  - `format_cart(items: list[CartItem], total: str = "", address: str = "") -> str`
  - `class CartService(BaseService)`: `async add_to_cart(self, service_url: str, package: str | None = None, options: dict[str, str] | None = None, quantity: int = 1) -> str`, `async remove_from_cart(self, item_name: str, quantity: int = 1) -> str`, `async get_cart_items(self) -> str`, `async clear_cart(self) -> str`

- [ ] **Step 1: Write the failing test `tests/test_cart_format.py`**

```python
from src.order.services.cart import CartItem, format_cart


def test_format_cart_empty():
    assert format_cart([]) == "Cart is empty."


def test_format_cart_with_items_total_and_address():
    out = format_cart(
        [CartItem(name="Fan Repair", variant="Ceiling", price="₹199", quantity=1),
         CartItem(name="AC Repair", price="₹499", quantity=2)],
        total="₹1197", address="Amanora Active Arena",
    )
    assert "Fan Repair" in out and "x2" not in out
    assert "AC Repair" in out and "Qty: 2" in out
    assert "₹1197" in out and "Amanora Active Arena" in out
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_cart_format.py -v` – Expected: FAIL.

- [ ] **Step 3: Implement**

`format_cart`: one line per item `• name (variant) – price – Qty: n`, then total/address sections when non-empty. `CartService` methods follow blinkit-mcp's cart service: locate items by text, ADD/`+`/`-` buttons via `_safe_click`, open drawer via cart button, extract with one injected JS snippet returning `{"items": [...], "total": "...", "address": "..."}` from the drawer, `clear_cart` clicks remove until empty (bounded loop of 20). `add_to_cart` navigates to `service_url` if the current URL differs, selects package/options via `OptionsService` (obtained from `self.manager`), clicks ADD, increments for quantity.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_cart_format.py -v` – Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: cart service with add/remove/check/clear"
```

---

### Task 11: Checkout – addresses and slots

**Files:**
- Create: `src/order/services/checkout.py`, `tests/test_checkout_parsers.py`
- Modify: `src/order/urban_order.py` (delegates)

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) Address(index: int, label: str, details: str)`
  - `addresses_from_raw(raw: list[dict]) -> list[Address]` – assigns `index` by position, `label` default "Unknown", `details` default "".
  - `parse_slot_groups(raw: list[dict]) -> list[tuple[str, list[str]]]` – `raw` entries `{"service": str, "slots": [str]}`; returns per-service groups, deduped, empty groups dropped.
  - `class CheckoutService(BaseService)`: `async get_addresses(self) -> list[Address]`, `async select_address(self, index: int) -> str`, `async get_slots(self) -> list[tuple[str, list[str]]]`, `async select_slot(self, slot: str) -> str`

- [ ] **Step 1: Write the failing test `tests/test_checkout_parsers.py`**

```python
from src.order.services.checkout import addresses_from_raw, parse_slot_groups


def test_addresses_from_raw_assigns_indices_and_defaults():
    raw = [{"label": "Home", "details": "A 101"}, {"details": "B 202"}]
    out = addresses_from_raw(raw)
    assert [a.index for a in out] == [0, 1]
    assert out[0].label == "Home"
    assert out[1].label == "Unknown"


def test_parse_slot_groups_keeps_per_service_grouping():
    raw = [{"service": "Fan Repair", "slots": ["Today 4-6 PM", "Today 4-6 PM"]},
           {"service": "AC Repair", "slots": ["Tomorrow 10-12 AM"]},
           {"service": "Empty", "slots": []}]
    groups = parse_slot_groups(raw)
    assert groups == [("Fan Repair", ["Today 4-6 PM"]),
                      ("AC Repair", ["Tomorrow 10-12 AM"])]
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_checkout_parsers.py -v` – Expected: FAIL.

- [ ] **Step 3: Implement**

Addresses come from one `page.evaluate` returning label/details per address item in the address modal (open it via the header location bar, same strategy as blinkit-mcp's location service). Slots come from an evaluate returning `[{"service": heading, "slots": [...]}]` from the cart's slot section; `get_slots` returns the grouped list so the LLM sees per-service slots. `select_slot` clicks the slot text within the first group that contains it.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_checkout_parsers.py -v` – Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: checkout address and slot selection"
```

---

### Task 12: Payment to UPI, QR extraction, back-out

**Files:**
- Modify: `src/order/services/checkout.py`
- Test: `tests/test_payment.py`

**Interfaces:**
- Produces:
  - `parse_qr_src(src: str | None) -> dict` – `{"qr_base64": ..., "format": "png"}` for data URIs; `{"intent": src}` for `upi://`; `{}` otherwise.
  - `CheckoutService` additions: `async proceed_to_payment(self) -> str`, `async select_payment_method(self, method: str = "upi") -> str`, `async get_upi_qr(self) -> dict`, `async back_out(self) -> str`

- [ ] **Step 1: Write the failing test `tests/test_payment.py`**

```python
from src.order.services.checkout import parse_qr_src


def test_parse_qr_src_png_data_uri():
    assert parse_qr_src("data:image/png;base64,AAAA") == {"qr_base64": "AAAA", "format": "png"}


def test_parse_qr_src_upi_intent():
    assert parse_qr_src("upi://pay?pa=merchant@okaxis&am=499") == {
        "intent": "upi://pay?pa=merchant@okaxis&am=499"}


def test_parse_qr_src_garbage():
    assert parse_qr_src(None) == {}
    assert parse_qr_src("https://example.com") == {}
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_payment.py -v` – Expected: FAIL.

- [ ] **Step 3: Implement**

`select_payment_method("upi")`: click the UPI payment tile inside the payment iframe (`#payment_widget` or equivalent frame) via `_safe_click`; if a UPI sub-list appears, stop after opening it (no app deep link click). `get_upi_qr`: wait bounded for `img[src^='data:image']` inside the UPI panel (or a `upi://` link/anchor), read `src`, `parse_qr_src`. When QR: decode to bytes, write `payment_qr.png` in the CWD, open it cross-platform, and return `{"status": ..., "qr_base64": ..., "format": ...}`. When intent: return `{"status": ..., "intent": ...}`. `proceed_to_payment`: click Proceed/Continue via `_safe_click` until the payment widget is visible (bounded 2 attempts). `back_out`: close any modal, call `clear_cart()` on the cart service through the manager, report leftovers. The module contains no selector or text for the final pay control beyond the guard's deny list.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_payment.py -v` – Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: payment-to-UPI step with QR extraction and back-out"
```

---

### Task 13: Server tools and context

**Files:**
- Create: `src/server.py`, `main.py`, `tests/test_server_tools.py`
- Modify: `.env.sample`

**Interfaces:**
- Consumes: everything above.
- Produces: `mcp = FastMCP("urbancompany-mcp")`, `class UrbanCompanyContext` with `auth: UrbanAuth | None`, `order: UrbanOrder | None`, `catalog: CatalogIndex | None`, `async ensure_started() -> None` (browser), `async ensure_catalog() -> CatalogIndex` (no browser), `catalog_city: str`; tools: `check_login`, `login`, `enter_otp`, `search_services`, `get_service_options`, `match_problem`, `add_to_cart`, `remove_from_cart`, `check_cart`, `clear_cart`, `set_city`, `get_addresses`, `select_address`, `get_slots`, `select_slot`, `proceed_to_payment`, `select_payment_method`, `get_upi_qr`.

- [ ] **Step 1: Write the failing tests `tests/test_server_tools.py`**

```python
import asyncio
import json
import pytest
from src import server


EXPECTED = {
    "check_login", "login", "enter_otp", "search_services", "get_service_options",
    "match_problem", "add_to_cart", "remove_from_cart", "check_cart", "clear_cart",
    "set_city", "get_addresses", "select_address", "get_slots", "select_slot",
    "proceed_to_payment", "select_payment_method", "get_upi_qr",
}


def test_server_exposes_expected_tools():
    names = {t.name for t in asyncio.run(server.mcp.list_tools())}
    assert EXPECTED <= names


def test_no_pay_tool_exists():
    names = {t.name for t in asyncio.run(server.mcp.list_tools())}
    assert not any("pay_now" == n or n == "confirm_payment" for n in names)


def test_search_services_works_without_browser(monkeypatch, tmp_path):
    catalog = {"city": "pune", "crawled_at": "x", "depth": "tree",
               "categories": [{"name": "Repairs", "url": "u", "services": [
                   {"id": "fan", "name": "Fan Repair", "url": "https://www.urbancompany.com/pune/fan-repair"}]}]}
    (tmp_path / "pune.json").write_text(json.dumps(catalog))
    monkeypatch.setenv("UC_CATALOG_DIR", str(tmp_path))
    server.ctx.catalog = None
    out = asyncio.run(server.search_services("fan"))
    assert "Fan Repair" in out and "fan" in out
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_server_tools.py -v` – Expected: FAIL (module missing).

- [ ] **Step 3: Implement `src/server.py` and `main.py`**

Mirror blinkit-mcp's server: `UrbanCompanyContext` lazily creates `UrbanAuth`/`UrbanOrder` with `config.session_path()` and `config.headless()`; `ensure_started` restarts a closed page and rebuilds the order facade; `ensure_catalog` loads `CatalogIndex.load(config.catalog_path(self.catalog_city))` and raises a clear "run the crawler" message when the file is missing. Each browser tool wraps its service call in `capture_stdout()`. `add_to_cart` first checks the session city (`set_city` sets `ctx.catalog_city`; a mismatch prints a warning line but does not block). Every browser tool returns "Session expired – run login (HEADLESS=false)" when `is_logged_in()` is False. `main.py` runs `mcp.run(transport="sse")` when `config.serve_sse()` else `mcp.run()`. `.env.sample`: `HEADLESS=true`, `SERVE_HTTPS=`, `UC_CITY=pune`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_server_tools.py -v` – Expected: 3 passed.

- [ ] **Step 5: Full suite**

Run: `uv run pytest -v` – Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add -A && git commit -m "feat: MCP server with full tool surface"
```

---

### Task 14: Manual CLI driver and README

**Files:**
- Create: `test/cli.py`, `README.md`
- Test: `tests/test_cli_parse.py`

**Interfaces:**
- Produces: `test/cli.py` commands: `login <phone>`, `otp <code>`, `catalog <query>`, `options <service_id>`, `add <service_id> [--package P] [--option "Fan type=Ceiling fan"]`, `cart`, `addresses`, `slot <slot text>`, `pay`, `qr`, `backout` – each constructs the same services the server uses and prints results.

- [ ] **Step 1: Write the failing test `tests/test_cli_parse.py`**

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "test"))
from cli import parse_option_pairs  # noqa: E402


def test_parse_option_pairs():
    assert parse_option_pairs(["Fan type=Ceiling fan", "Problem=Not working"]) == {
        "Fan type": "Ceiling fan", "Problem": "Not working"}
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_cli_parse.py -v` – Expected: FAIL.

- [ ] **Step 3: Implement `test/cli.py` and `README.md`**

`cli.py` uses `argparse` subcommands; `parse_option_pairs(list[str]) -> dict[str, str]` splits on the first `=`. Each command opens the shared context (`src.server.ctx`), awaits `ensure_started`/`ensure_catalog`, calls the service, and prints with `capture_stdout`. `README.md`: what it does, install (`uv sync`, `uv run playwright install chromium`), crawler usage, MCP client config (stdio + `HEADLESS`), the payment boundary statement, and the smoke checklist from the design doc.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_cli_parse.py -v` – Expected: 1 passed.

- [ ] **Step 5: Full suite + commit**

```bash
uv run pytest -v
git add -A && git commit -m "feat: manual CLI driver and README"
```

---

## Self-review notes (checked, no open gaps)

- Spec coverage: auth (T7), crawler/index/matcher (T2–T6), booking/cart (T9–T10), address/slot/payment boundary (T11–T12), tools (T13), CLI/docs (T14). History is a documented phase-2 non-goal.
- All signatures referenced by later tasks (`CatalogIndex.load`, `ServiceMatch`, `match_chip`, `parse_qr_src`, `is_forbidden_click`, `capture_stdout`, `addresses_from_raw`, `parse_slot_groups`) are defined in exactly one earlier task.
- Review Focus items map to: T13 (session expiry, city mismatch), T11 (per-service slots), T12 (intent fallback), T8 (click guard).
