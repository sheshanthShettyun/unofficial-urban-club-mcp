from src.order.services.browse import as_uc_url, new_texts


def test_as_uc_url_forms():
    full = "https://www.urbancompany.com/pune-fan-repair"
    assert as_uc_url(full) == full
    assert as_uc_url("/pune-fan-repair") == full
    assert as_uc_url("pune-fan-repair") == full


def test_new_texts_returns_only_appeared_texts():
    assert new_texts({"a", "b"}, ["b", "c", "d"]) == ["c", "d"]
