"""Facade over the Urban Company order services.

Holds the shared page and cross-service state. Each domain service is created
once here and exposed through thin delegates, so callers (MCP tools, tests)
never touch the services directly.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .. import config
from .services.api import ApiService, choose_route
from .services.browse import BrowseService
from .services.cart import CartService
from .services.checkout import Address, CheckoutService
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
        self.browse = BrowseService(page, self)
        self.api = ApiService(page, self)
        self.cart = CartService(page, self)
        self.checkout = CheckoutService(page, self)

        # "api", "ui" or "auto" (API first, UI fallback).
        self.mode = config.mode()

    def set_mode(self, mode: str) -> str:
        mode = mode.lower()
        if mode not in config.MODES:
            return f"Unknown mode {mode!r}; use one of {', '.join(config.MODES)}."
        self.mode = mode
        return f"Order mode set to {mode}."

    # -- Delegates ---------------------------------------------------------

    async def open_service(self, url: str) -> str:
        return await self.service_select.open_service(url)

    async def search_live(self, query: str) -> list:
        return await self.browse.search(query)

    async def read_service_page(self, url: str) -> dict:
        return await self.browse.read_service_page(url)

    async def open_result(self, name: str) -> dict:
        return await self.browse.open_result(name)

    async def open_category(self, name: str) -> str:
        return await self.browse.open_category(name)

    async def click_text(self, name: str) -> bool:
        return await self.browse.click_text(name)

    async def list_packages(self) -> list[str]:
        return await self.browse.list_packages()

    async def open_package(self, name: str) -> dict:
        return await self.browse.open_package(name)

    async def select_option(self, option: str) -> bool:
        return await self.browse.select_option(option)

    async def add_selected(self, name: str) -> bool:
        return await self.browse.add_selected(name)

    async def read_state(self) -> dict | None:
        return await self.browse.read_state()

    async def open_options(self) -> str:
        return await self.service_select.open_options()

    async def select_package(self, package_name: str | None) -> str:
        return await self.options.select_package(package_name)

    async def select_options(self, options: dict[str, str]) -> str:
        return await self.options.select_options(options)

    async def add_to_cart(
        self,
        service_url: str,
        package: str | None = None,
        options: dict[str, str] | None = None,
        quantity: int = 1,
    ) -> str:
        if self.mode in ("api", "auto") and package:
            option_name = next(iter(options.values()), "") if options else ""
            result = await self.api.add_package(package, option_name)
            route = choose_route(self.mode, result)
            if route == "done":
                return "Added to cart via web API."
            if route == "error":
                return f"Web API add failed: {result.get('error') or result}."
            print(f"Web API add failed ({result.get('error') or result}); falling back to UI.")
        return await self.cart.add_to_cart(service_url, package, options, quantity)

    async def remove_from_cart(self, item_name: str, quantity: int = 1) -> str:
        return await self.cart.remove_from_cart(item_name, quantity)

    async def get_cart_items(self) -> str:
        return await self.cart.get_cart_items()

    async def clear_cart(self) -> str:
        return await self.cart.clear_cart()

    async def get_addresses(self) -> list[Address]:
        return await self.checkout.get_addresses()

    async def select_address(self, index: int) -> str:
        return await self.checkout.select_address(index)

    async def get_slots(self) -> list[tuple[str, list[str]]]:
        return await self.checkout.get_slots()

    async def select_slot(self, slot: str) -> str:
        return await self.checkout.select_slot(slot)
