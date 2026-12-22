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
