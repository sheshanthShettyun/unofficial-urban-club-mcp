import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "test"))
from cli import parse_option_pairs  # noqa: E402


def test_parse_option_pairs():
    assert parse_option_pairs(["Fan type=Ceiling fan", "Problem=Not working"]) == {
        "Fan type": "Ceiling fan", "Problem": "Not working"}


def test_parse_option_pairs_splits_on_first_equals():
    assert parse_option_pairs(["Note=left=right"]) == {"Note": "left=right"}


def test_parse_option_pairs_rejects_missing_equals():
    with pytest.raises(ValueError):
        parse_option_pairs(["Fan type"])
