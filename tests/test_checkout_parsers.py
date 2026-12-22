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
