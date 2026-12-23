"""FastMCP server: the Urban Company tool surface and its shared context.

The browser is lazy. Catalog tools never start it; browser tools start it on
first use, keep it alive across calls, and restart it when the page was
closed. Every browser tool checks the session first, so an expired login
yields one clear message instead of a Playwright traceback.
"""

from __future__ import annotations

import asyncio
import time

from mcp.server.mcpserver import MCPServer

from . import config
from .auth import UrbanAuth
from .catalog.index import CatalogIndex, ServiceMatch
from .order.services.browse import as_uc_url, parse_live_packages
from .order.services.checkout import Address
from .order.urban_order import UrbanOrder
from .utils.text import capture_stdout

mcp = MCPServer("urbancompany-mcp")

SESSION_EXPIRED = "Session expired – run login (HEADLESS=false) to sign in again."

# The default login flow is the user typing the OTP in the visible browser, so
# the login tool polls for the completed login and saves the session when it
# lands. This is bounded waiting inside one tool call – no background task.
LOGIN_TIMEOUT_SECONDS = 300
LOGIN_POLL_SECONDS = 2


class UrbanCompanyContext:
    """Lazy owner of the browser session, order facade and catalog index."""

    def __init__(self) -> None:
        self.auth: UrbanAuth | None = None
        self.order: UrbanOrder | None = None
        self.catalog: CatalogIndex | None = None
        # Unset until set_city: the city is read from the environment at use
        # time, so UC_CITY loaded after import (e.g. from .env) still applies.
        self._catalog_city: str | None = None

    @property
    def catalog_city(self) -> str:
        """City whose catalog is in use; follows UC_CITY until set explicitly."""
        if self._catalog_city is not None:
            return self._catalog_city
        return config.city()

    @catalog_city.setter
    def catalog_city(self, city: str) -> None:
        self._catalog_city = city

    async def ensure_started(self) -> None:
        """Start the browser on first use; restart it after a closed page."""
        if self.auth is None:
            self.auth = UrbanAuth(
                headless=config.headless(), session_path=config.session_path()
            )
        page = self.auth.page
        if page is None or page.is_closed():
            await self.auth.close()
            await self.auth.start_browser()
            self.order = UrbanOrder(self.auth.page)
        elif self.order is None:
            self.order = UrbanOrder(page)

    async def ensure_catalog(self) -> CatalogIndex:
        """Load the catalog for `catalog_city` once; never touches the browser."""
        if self.catalog is None:
            path = config.catalog_path(self.catalog_city)
            if not path.exists():
                raise FileNotFoundError(
                    f"No catalog for {self.catalog_city!r} at {path}. Run the "
                    f"crawler first: uv run python -m src.catalog.crawl "
                    f"--city {self.catalog_city} --depth variants"
                )
            self.catalog = CatalogIndex.load(path)
        return self.catalog


ctx = UrbanCompanyContext()


# -- Formatting and shared tool helpers -------------------------------------


def _lines(*parts: str) -> str:
    """Join the non-empty parts with newlines (captured output + result)."""
    return "\n".join(part.strip() for part in parts if part and part.strip())


def _format_matches(matches: list[ServiceMatch]) -> str:
    return "\n".join(
        f"- {match.name} (id: {match.service_id}) – {match.category}"
        for match in matches
    )


def _format_addresses(addresses: list[Address]) -> str:
    if not addresses:
        return "No saved addresses found."
    lines: list[str] = []
    for address in addresses:
        line = f"- [{address.index}] {address.label}"
        if address.details:
            line += f" – {address.details}"
        lines.append(line)
    return "\n".join(lines)


def _format_slots(groups: list[tuple[str, list[str]]]) -> str:
    if not groups:
        return "No slots found. Open the cart and wait for the slot section to load."
    return "\n".join(f"- {service}: {', '.join(slots)}" for service, slots in groups)


def _city_warning() -> str:
    """Warn when the loaded catalog's city differs from the session's city."""
    catalog_city = ctx.catalog_city.strip().lower()
    session_city = config.city().strip().lower()
    if catalog_city == session_city:
        return ""
    return (
        f"Warning: catalog city {catalog_city!r} differs from the session city "
        f"{session_city!r}; the site may show different services. Change the "
        "address on the site or call set_city to match."
    )


async def _order() -> UrbanOrder | str:
    """The started order facade, or the session-expired message."""
    await ctx.ensure_started()
    if ctx.auth is None or not await ctx.auth.is_logged_in():
        return SESSION_EXPIRED
    if ctx.order is None:
        return SESSION_EXPIRED
    return ctx.order


async def _persist_login() -> bool:
    """Poll (bounded) for a completed browser login, saving the session on success.

    Returns True when the session was logged in and saved, False when the
    window elapsed without a login.
    """
    if ctx.auth is None:
        return False
    deadline = time.monotonic() + LOGIN_TIMEOUT_SECONDS
    while True:
        if await ctx.auth.is_logged_in():
            await ctx.auth.save_session()
            return True
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(LOGIN_POLL_SECONDS)


# -- Auth tools -------------------------------------------------------------


@mcp.tool()
async def check_login() -> str:
    """Report whether the browser session is logged in to Urban Company."""
    with capture_stdout() as out:
        await ctx.ensure_started()
        logged_in = ctx.auth is not None and await ctx.auth.is_logged_in()
        if logged_in and ctx.auth is not None:
            # The user may have finished the OTP in the browser after login
            # returned; persist that session so the next run reuses it.
            await ctx.auth.save_session()
    if logged_in:
        return _lines(out.getvalue(), "Logged in to Urban Company.")
    return _lines(out.getvalue(), "Not logged in – run login with HEADLESS=false.")


@mcp.tool()
async def login(phone_number: str) -> str:
    """Start the phone-number login flow in a visible (HEADLESS=false) browser."""
    auth_missing = False
    with capture_stdout() as out:
        await ctx.ensure_started()
        if ctx.auth is None:
            auth_missing = True
            result = "Auth service unavailable."
            saved = False
        else:
            result = await ctx.auth.login(phone_number)
            saved = await _persist_login()
    if saved:
        return _lines(out.getvalue(), result, "Login successful. Session saved.")
    if auth_missing:
        return _lines(out.getvalue(), result)
    return _lines(
        out.getvalue(),
        result,
        "Session not saved yet: finish the OTP in the browser, then call check_login.",
    )


@mcp.tool()
async def enter_otp(otp: str) -> str:
    """Submit the OTP received on the phone; the OTP is never logged or stored."""
    with capture_stdout() as out:
        await ctx.ensure_started()
        result = (
            await ctx.auth.enter_otp(otp)
            if ctx.auth is not None
            else "Auth service unavailable."
        )
    return _lines(out.getvalue(), result)


# -- Catalog tools (no browser) ---------------------------------------------


async def _live_search_text(query: str) -> str:
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            return order
        hits = await order.search_live(query)
    if not hits:
        return _lines(out.getvalue(), f"No live results for {query!r}.")
    lines = [
        f"[{i}] {hit.name}" + (f"\n    {hit.url}" if hit.url else "")
        for i, hit in enumerate(hits)
    ]
    return _lines(out.getvalue(), *lines)


@mcp.tool()
async def search_services(query: str) -> str:
    """Search Urban Company live for services matching a query."""
    return await _live_search_text(query)


@mcp.tool()
async def get_service_options(service: str) -> str:
    """Read a service's packages and options: pass a URL from search results, or the name of a search-result card."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            return order
        if service.startswith("http") or service.startswith("/"):
            url = as_uc_url(service)
            data = await order.read_service_page(url)
            packages = parse_live_packages(await order.read_state())
            lines = [f"Service page: {data.get('title', '')} ({url})"]
            for pkg in packages:
                line = f"- {pkg.name}"
                if pkg.price is not None:
                    line += f" – ₹{pkg.price}"
                if pkg.duration:
                    line += f" ({pkg.duration} min)"
                if pkg.options:
                    line += " | options: " + "; ".join(o.name for o in pkg.options)
                lines.append(line)
            if not packages:
                lines.append(data.get("text", ""))
            result = _lines(*lines)
        else:
            data = await order.open_result(service)
            result = _lines(
                f"Opened result: {service} ({data.get('url', '')})",
                data.get("sheet", "") or "No options sheet detected.",
            )
    return _lines(out.getvalue(), result)


@mcp.tool()
async def match_problem(description: str) -> str:
    """Search Urban Company live for the service that matches a problem description."""
    return await _live_search_text(description)


@mcp.tool()
async def open_category(name: str) -> str:
    """Open a category by name from the homepage (e.g. 'electrician', 'plumber', 'carpenter')."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            return order
        url = await order.open_category(name)
    if not url:
        return _lines(out.getvalue(), f"No category matched {name!r}.")
    return _lines(out.getvalue(), f"Opened {url}")


@mcp.tool()
async def click_service_tab(name: str) -> str:
    """Click a section tab on a service page (e.g. 'Fan', 'Light', 'Wiring')."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            return order
        clicked = await order.click_text(name)
    return _lines(out.getvalue(), f"Clicked {name!r}." if clicked else f"Could not find {name!r}.")


@mcp.tool()
async def list_packages() -> str:
    """List the package cards on the current service page."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            return order
        packages = await order.list_packages()
    if not packages:
        return _lines(out.getvalue(), "No packages found on this page.")
    return _lines(out.getvalue(), *[f"- {p}" for p in packages])


@mcp.tool()
async def open_package(name: str) -> str:
    """Open a package's details sheet and read its options (e.g. 'Fan repair')."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            return order
        data = await order.open_package(name)
    if not data.get("opened"):
        return _lines(out.getvalue(), f"Could not open package {name!r}.")
    return _lines(out.getvalue(), data.get("sheet") or "Sheet opened but empty.")


@mcp.tool()
async def select_option(option: str) -> str:
    """Select an option chip in the open package sheet (e.g. 'Regular Ceiling Fan')."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            return order
        selected = await order.select_option(option)
    return _lines(out.getvalue(), "Selected." if selected else f"Could not find {option!r}.")


@mcp.tool()
async def add_selected(name: str) -> str:
    """Click Add in the open package sheet. Adds to the cart only – never pays."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            return order
        added = await order.add_selected(name)
    return _lines(out.getvalue(), "Added to cart." if added else "Could not find the Add button.")


@mcp.tool()
async def set_mode(mode: str) -> str:
    """Switch order actions: 'api' (direct web API), 'ui' (browser clicks) or 'auto' (API with UI fallback)."""
    await ctx.ensure_started()
    if ctx.order is None:
        return SESSION_EXPIRED
    return ctx.order.set_mode(mode)



# -- Cart tools -------------------------------------------------------------


@mcp.tool()
async def add_to_cart(
    service: str,
    package: str | None = None,
    options: dict[str, str] | None = None,
    quantity: int = 1,
) -> str:
    """Add a service (URL from search results) to the cart, selecting package/options/quantity."""
    url = as_uc_url(service)
    warning = _city_warning()
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            result = order
        else:
            result = await order.add_to_cart(
                url, package, options, quantity
            )
    return _lines(warning, out.getvalue(), result)


@mcp.tool()
async def remove_from_cart(item_name: str, quantity: int = 1) -> str:
    """Remove `quantity` of the cart item matching `item_name`."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            result = order
        else:
            result = await order.remove_from_cart(item_name, quantity)
    return _lines(out.getvalue(), result)


@mcp.tool()
async def check_cart() -> str:
    """Read the cart drawer: line items, total and address."""
    with capture_stdout() as out:
        order = await _order()
        result = order if isinstance(order, str) else await order.get_cart_items()
    return _lines(out.getvalue(), result)


@mcp.tool()
async def clear_cart() -> str:
    """Remove every item from the cart."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            result = order
        else:
            result = await order.clear_cart()
    return _lines(out.getvalue(), result)


# -- Location and address tools ---------------------------------------------


@mcp.tool()
async def set_city(city: str) -> str:
    """Switch the catalog city; the catalog reloads on the next catalog tool."""
    name = city.strip().lower()
    if not name:
        return "City must not be empty."
    ctx.catalog_city = name
    ctx.catalog = None
    return f"Catalog city set to {name}; it reloads on the next catalog tool."


@mcp.tool()
async def get_addresses() -> str:
    """List saved addresses as 0-based indexes for select_address."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            body = order
        else:
            body = _format_addresses(await order.get_addresses())
    return _lines(out.getvalue(), body)


@mcp.tool()
async def select_address(index: int) -> str:
    """Select the saved address at `index`, as listed by get_addresses."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            result = order
        else:
            result = await order.select_address(index)
    return _lines(out.getvalue(), result)


# -- Checkout and payment-boundary tools -------------------------------------


@mcp.tool()
async def get_slots() -> str:
    """List available time slots, grouped per service in the cart."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            body = order
        else:
            body = _format_slots(await order.get_slots())
    return _lines(out.getvalue(), body)


@mcp.tool()
async def select_slot(slot: str) -> str:
    """Select the time slot matching `slot` for the first service offering it."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            result = order
        else:
            result = await order.select_slot(slot)
    return _lines(out.getvalue(), result)


@mcp.tool()
async def proceed_to_payment() -> str:
    """Open the payment step; never clicks the final pay control."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            result = order
        else:
            result = await order.checkout.proceed_to_payment()
    return _lines(out.getvalue(), result)


@mcp.tool()
async def select_payment_method(method: str = "upi") -> str:
    """Select a payment method (only 'upi'); never chooses a UPI app or pays."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            result = order
        else:
            result = await order.checkout.select_payment_method(method)
    return _lines(out.getvalue(), result)


@mcp.tool()
async def get_upi_qr() -> dict:
    """Extract the UPI QR/intent for manual payment; never confirms payment."""
    with capture_stdout() as out:
        order = await _order()
        if isinstance(order, str):
            result: dict = {"status": order}
        else:
            result = await order.checkout.get_upi_qr()
    captured = out.getvalue().strip()
    if captured:
        result = {**result, "status": _lines(str(result.get("status", "")), captured)}
    return result
