from src.order.services.options import match_chip


def test_match_chip_exact_beats_substring():
    chips = ["Wall fan", "Ceiling fan"]
    assert match_chip(chips, "ceiling fan") == 1
    assert match_chip(chips, "Ceiling") == 1


def test_match_chip_returns_none_when_ambiguous_or_missing():
    assert match_chip(["Fan type A", "Fan type B"], "fan type") is None
    assert match_chip(["Wall fan"], "table fan") is None
