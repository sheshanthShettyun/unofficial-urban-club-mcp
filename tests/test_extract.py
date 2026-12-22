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
