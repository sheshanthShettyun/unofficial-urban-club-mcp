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
