"""Facade over the Urban Company order services.

Holds the shared page and cross-service state; Tasks 9-12 attach their services
here as subclasses of :class:`~src.order.services.base.BaseService`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.async_api import Page


class UrbanOrder:
    def __init__(self, page: Page):
        self.page = page

        # State tracking across queries (e.g. search results the LLM has seen).
        self.known_services: dict[str, dict] = {}
        self.current_query: str | None = None
