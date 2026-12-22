import asyncio

import pytest

from src.catalog.crawl import make_fetch, parse_args
from src.catalog.extract import EXTRACT_JS


def test_parse_args_defaults():
    args = parse_args(["--city", "pune"])
    assert args.city == "pune" and args.depth == "tree" and args.max_pages == 500


def test_parse_args_rejects_bad_depth():
    with pytest.raises(SystemExit):
        parse_args(["--depth", "everything"])


class FakePage:
    def __init__(self, result: dict):
        self.result = result
        self.goto_calls: list[tuple[str, dict]] = []
        self.evaluate_calls: list[str] = []

    async def goto(self, url: str, **kwargs) -> None:
        self.goto_calls.append((url, kwargs))

    async def evaluate(self, expression: str) -> dict:
        self.evaluate_calls.append(expression)
        return self.result


def test_make_fetch_navigates_then_extracts():
    raw = {"title": "Pune", "cards": [], "links": []}
    page = FakePage(raw)
    url = "https://www.urbancompany.com/pune"

    assert asyncio.run(make_fetch(page)(url)) == raw
    assert page.goto_calls == [
        (url, {"wait_until": "domcontentloaded", "timeout": 60000})
    ]
    assert page.evaluate_calls == [EXTRACT_JS]
