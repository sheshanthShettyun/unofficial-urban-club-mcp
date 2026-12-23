import asyncio

from src.order.services.checkout import (
    CheckoutService,
    addresses_from_raw,
    parse_slot_groups,
    rows_to_addresses,
    rows_to_slot_groups,
)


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


def test_rows_to_addresses_splits_label_from_details():
    rows = [
        {"text": "Home\nD2 wing flat 149, Pune 411043"},
        {"text": "Office\nTower B, Hinjewadi"},
        {"text": ""},
    ]
    out = rows_to_addresses(rows)
    assert [(a.index, a.label, a.details) for a in out] == [
        (0, "Home", "D2 wing flat 149, Pune 411043"),
        (1, "Office", "Tower B, Hinjewadi"),
    ]


def test_rows_to_slot_groups_splits_title_from_slots():
    rows = [
        {"text": "Instant\nIn 25 mins"},
        {"text": "Schedule for later\nSelect your preferred day & time"},
    ]
    groups = parse_slot_groups(rows_to_slot_groups(rows))
    assert groups == [
        ("Instant", ["In 25 mins"]),
        ("Schedule for later", ["Select your preferred day & time"]),
    ]


class _FakeCart:
    async def clear_cart(self) -> str:
        raise RuntimeError("clear failed")

    async def get_cart_items(self) -> str:
        return "Fan Repair x1"


class _FakeManager:
    def __init__(self) -> None:
        self.cart = _FakeCart()


class _BackOutService(CheckoutService):
    def __init__(self) -> None:
        super().__init__(page=None, manager=_FakeManager())
        self.closed = 0

    async def _close_overlays(self) -> None:
        self.closed += 1


def test_back_out_closes_overlays_and_reports_leftovers_when_clear_fails():
    service = _BackOutService()
    out = asyncio.run(service.back_out())
    assert "clear failed" in out
    assert "Leftovers: Fan Repair x1" in out
    assert service.closed == 2
