"""Facade over the Urban Company order services.

Holds the shared page and cross-service state. Each domain service is created
once here and exposed through thin delegates, so callers (MCP tools, tests)
never touch the services directly. Cart and checkout services attach in
Tasks 10-12.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .services.options import OptionsService
from .services.service_select import ServiceSelectService

if TYPE_CHECKING:
    from playwright.async_api import Page


class UrbanOrder:
    def __init__(self, page: Page):
        self.page = page

        # State tracking across queries (e.g. search results the LLM has seen).
        self.known_services: dict[str, dict] = {}
        self.current_query: str | None = None

        # Domain services share this facade so they can reach each other
        # (e.g. the cart service uses `options` through its manager).
        self.service_select = ServiceSelectService(page, self)
        self.options = OptionsService(page, self)

    # -- Delegates ---------------------------------------------------------

    async def open_service(self, url: str) -> str:
        return await self.service_select.open_service(url)

    async def open_options(self) -> str:
        return await self.service_select.open_options()

    async def select_package(self, package_name: str | None) -> str:
        return await self.options.select_package(package_name)

    async def select_options(self, options: dict[str, str]) -> str:
        return await self.options.select_options(options)
