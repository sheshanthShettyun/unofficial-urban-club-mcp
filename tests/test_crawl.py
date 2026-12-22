import asyncio
import json

from src.catalog.crawl import Crawler, write_catalog
from src.catalog.models import Catalog, Category, OptionGroup, Service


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


DEPTH_PAGES = {
    HOME: {"title": "Pune", "cards": [], "links": [
        {"text": "Repairs", "href": "/pune/repairs"},
    ]},
    f"{HOME}/repairs": {"title": "Repairs", "cards": [
        {"text": "Fan Repair", "href": "/pune/fan-repair"},
    ], "links": []},
    f"{HOME}/fan-repair": {"title": "Fan Repair", "cards": [
        {"text": "Fan repair ₹199", "href": "/pune/fan-repair"},
    ], "links": [], "options": [
        {"name": "Fan type", "values": ["Ceiling fan", "Wall fan"]},
    ]},
}


def fan_repair(catalog: Catalog) -> Service:
    return next(
        service
        for category in catalog.categories
        for service in category.services
        if service.name == "Fan Repair"
    )


def test_tree_depth_records_no_packages():
    catalog = asyncio.run(Crawler(FakeSite(DEPTH_PAGES).fetch, city="pune").crawl(HOME))
    assert fan_repair(catalog).packages == ()


def test_packages_depth_records_package_cards_without_options():
    catalog = asyncio.run(
        Crawler(FakeSite(DEPTH_PAGES).fetch, city="pune", depth="packages").crawl(HOME)
    )
    assert catalog.depth == "packages"
    [package] = fan_repair(catalog).packages
    assert (package.name, package.price) == ("Fan repair", "₹199")
    assert package.options == ()


def test_variants_depth_records_option_chips():
    catalog = asyncio.run(
        Crawler(FakeSite(DEPTH_PAGES).fetch, city="pune", depth="variants").crawl(HOME)
    )
    [package] = fan_repair(catalog).packages
    assert package.options == (
        OptionGroup(name="Fan type", values=("Ceiling fan", "Wall fan")),
    )


def test_write_catalog_round_trips_and_leaves_no_temp_file(tmp_path):
    catalog = Catalog(city="pune", crawled_at="x", depth="tree", categories=(
        Category(name="Repairs", url=HOME, services=(
            Service(id="pune-fan-repair", name="Fan Repair", url=f"{HOME}/fan-repair"),
        )),
    ))
    path = tmp_path / "nested" / "pune.json"
    write_catalog(catalog, path)
    assert json.loads(path.read_text(encoding="utf-8")) == catalog.to_dict()
    assert [entry.name for entry in path.parent.iterdir()] == ["pune.json"]
