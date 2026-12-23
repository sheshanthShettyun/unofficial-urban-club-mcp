import json
from pathlib import Path

from src.order.services.browse import as_uc_url, new_texts, parse_live_packages

FIXTURE = Path(__file__).parent / "fixtures" / "live_packages.json"


def test_as_uc_url_forms():
    full = "https://www.urbancompany.com/pune-fan-repair"
    assert as_uc_url(full) == full
    assert as_uc_url("/pune-fan-repair") == full
    assert as_uc_url("pune-fan-repair") == full


def test_new_texts_returns_only_appeared_texts():
    assert new_texts({"a", "b"}, ["b", "c", "d"]) == ["c", "d"]


def test_parse_live_packages_from_real_fixture():
    raw = json.loads(FIXTURE.read_text())
    packages = parse_live_packages(raw)
    fan = next(p for p in packages if p.name == "Fan repair")
    assert fan.price == 229
    assert [o.name for o in fan.options] == [
        "Regular Ceiling Fan",
        "Decorative Ceiling Fan",
        "Wall Fan",
    ]
    assert fan.options[0].variant_ids == (39313,)
    assert fan.selected == ("Regular fan repair",)


def test_parse_live_packages_none():
    assert parse_live_packages(None) == []
