from src.order.services.api import choose_route, package_payload

STATE = {
    "categoryKey": "electrician_density",
    "packages": [{
        "id": "71144#null",
        "name": "Fan repair",
        "options": [{
            "name": "Regular Ceiling Fan",
            "optionKey": "abc123",
            "variantIds": [39313],
        }],
    }],
}


def test_choose_route():
    assert choose_route("api", {"ok": True}) == "done"
    assert choose_route("api", {"ok": False, "error": "x"}) == "error"
    assert choose_route("auto", {"ok": False}) == "fallback"
    assert choose_route("ui", {"ok": False}) == "fallback"


def test_package_payload_builds_body_from_state():
    body = package_payload(STATE, "Fan repair", "Regular Ceiling Fan", "draft1", "group1")
    assert body["draftOrderId"] == "draft1"
    assert body["groupId"] == "group1"
    assert body["categoryKey"] == "electrician_density"
    package = body["packages"][0]
    assert package["id"] == 71144
    assert package["name"] == "Fan repair"
    assert package["variants"] == [{"id": 39313, "quantity": 1}]
    assert package["variantOptions"][0]["optionKey"] == "abc123"
    assert package["variantOptions"][0]["lineItemName"] == "Regular Ceiling Fan"


def test_package_payload_unknown_package_returns_none():
    assert package_payload({"packages": []}, "Fan repair", "Regular", "d", "g") is None


def test_package_payload_option_without_variants_returns_none():
    state = {"packages": [{"id": "1#null", "name": "X", "options": [{"name": "Y", "variantIds": []}]}]}
    assert package_payload(state, "X", "Y", "d", "g") is None
