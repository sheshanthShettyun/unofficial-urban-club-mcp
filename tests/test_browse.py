from src.order.services.browse import BrowseHit, as_uc_url, parse_hits


def test_as_uc_url_forms():
    full = "https://www.urbancompany.com/pune-fan-repair"
    assert as_uc_url(full) == full
    assert as_uc_url("/pune-fan-repair") == full
    assert as_uc_url("pune-fan-repair") == full


def test_parse_hits_dedupes_and_drops_entries_without_url():
    raw = [
        {"text": "Fan repair", "href": "https://x/pune-fan"},
        {"text": "Fan repair", "href": "https://x/pune-fan"},
        {"text": "Add | Fan repair | ₹149", "href": None},
        {"text": "", "href": "https://x/y"},
    ]
    assert parse_hits(raw) == [BrowseHit(name="Fan repair", url="https://x/pune-fan")]
