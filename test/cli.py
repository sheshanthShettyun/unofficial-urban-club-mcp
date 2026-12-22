"""Manual CLI driver for live Urban Company flows.

Each subcommand opens the same shared context the MCP server uses
(`src.server.ctx`), ensures the browser or catalog it needs, calls the domain
service, and prints the captured progress plus the result. It never clicks a
final payment control: `pay` only proceeds to the payment step and selects
UPI, and `qr` only extracts the QR/intent for you to pay manually.

Run `uv run python test/cli.py --help` for the command list.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

# Allow importing from src when run as a plain script.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.server import SESSION_EXPIRED, ctx  # noqa: E402
from src.utils.text import capture_stdout  # noqa: E402

# The login modal lives in the browser window: wait for the user to finish it.
LOGIN_TIMEOUT_SECONDS = 300
LOGIN_POLL_SECONDS = 2


def parse_option_pairs(pairs: list[str]) -> dict[str, str]:
    """Split "Name=Value" strings on the first '=' into a dict.

    Raises ValueError when a pair has no '=' or an empty name.
    """
    options: dict[str, str] = {}
    for pair in pairs:
        name, separator, value = pair.partition("=")
        if not separator or not name.strip():
            raise ValueError(f"Option {pair!r} is not in 'Name=Value' form.")
        options[name.strip()] = value.strip()
    return options


def _flush(captured: io.StringIO, result: object | None = None) -> None:
    """Print captured service output, then the result when non-empty."""
    text = captured.getvalue().strip()
    if text:
        print(text)
    if result is None:
        return
    rendered = str(result).strip()
    if rendered:
        print(rendered)


async def _order():
    """The started, logged-in order facade, or None after printing why not."""
    await ctx.ensure_started()
    if ctx.auth is None or not await ctx.auth.is_logged_in():
        print(SESSION_EXPIRED)
        return None
    if ctx.order is None:
        print(SESSION_EXPIRED)
        return None
    return ctx.order


# -- Auth commands -----------------------------------------------------------


async def _login(phone: str) -> None:
    await ctx.ensure_started()
    if ctx.auth is None:
        print("Auth service unavailable.")
        return
    try:
        with capture_stdout() as out:
            result = await ctx.auth.login(phone)
    except RuntimeError as exc:  # headless browser: login needs a visible one
        print(exc)
        return
    _flush(out, result)
    if await ctx.auth.is_logged_in():
        await ctx.auth.save_session()
        print("Already logged in; session saved.")
        return
    print(
        f"Waiting up to {LOGIN_TIMEOUT_SECONDS // 60} minutes for you to finish "
        "the OTP in the browser window..."
    )
    deadline = time.monotonic() + LOGIN_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        await asyncio.sleep(LOGIN_POLL_SECONDS)
        if await ctx.auth.is_logged_in():
            await ctx.auth.save_session()
            print("Login successful. Session saved.")
            return
    print("Login was not completed; the session was not saved.")


async def _otp(code: str) -> None:
    await ctx.ensure_started()
    if ctx.auth is None:
        print("Auth service unavailable.")
        return
    with capture_stdout() as out:
        result = await ctx.auth.enter_otp(code)
    _flush(out, result)


# -- Catalog commands (no browser) -------------------------------------------


async def _catalog(query: str) -> None:
    catalog = await ctx.ensure_catalog()
    matches = catalog.search(query)
    if not matches:
        print(f"No services matched {query!r}. Try a broader query.")
        return
    for match in matches:
        print(f"- {match.name} (id: {match.service_id}) – {match.category}")


async def _options(service_id: str) -> None:
    catalog = await ctx.ensure_catalog()
    service = catalog.get(service_id)
    if service is None:
        print(f"Unknown service id {service_id!r}. Use `catalog` to find one.")
        return
    print(f"{service.name} – {service.url}")
    if not service.packages:
        print("No packages recorded; re-crawl with --depth packages or variants.")
    for package in service.packages:
        line = f"- {package.name}"
        if package.price:
            line += f" – {package.price}"
        print(line)
        for option in package.options:
            print(f"  - {option.name}: {', '.join(option.values)}")


# -- Cart and checkout commands ----------------------------------------------


async def _add(service_id: str, package: str | None, option_pairs: list[str]) -> None:
    catalog = await ctx.ensure_catalog()
    service = catalog.get(service_id)
    if service is None:
        print(f"Unknown service id {service_id!r}. Use `catalog` to find one.")
        return
    try:
        options = parse_option_pairs(option_pairs)
    except ValueError as exc:
        print(exc)
        return
    order = await _order()
    if order is None:
        return
    with capture_stdout() as out:
        result = await order.add_to_cart(service.url, package, options)
    _flush(out, result)


async def _cart() -> None:
    order = await _order()
    if order is None:
        return
    with capture_stdout() as out:
        result = await order.get_cart_items()
    _flush(out, result)


async def _addresses() -> None:
    order = await _order()
    if order is None:
        return
    with capture_stdout() as out:
        addresses = await order.get_addresses()
    _flush(out)
    if not addresses:
        print("No saved addresses found.")
        return
    for address in addresses:
        line = f"- [{address.index}] {address.label}"
        if address.details:
            line += f" – {address.details}"
        print(line)


async def _slot(slot: str) -> None:
    order = await _order()
    if order is None:
        return
    with capture_stdout() as out:
        result = await order.select_slot(slot)
    _flush(out, result)


async def _pay() -> None:
    """Proceed to payment and select UPI – never clicks a final pay control."""
    order = await _order()
    if order is None:
        return
    with capture_stdout() as out:
        proceed = await order.checkout.proceed_to_payment()
        select = await order.checkout.select_payment_method("upi")
    _flush(out, "\n".join(part for part in (proceed, select) if part))


async def _qr() -> None:
    order = await _order()
    if order is None:
        return
    with capture_stdout() as out:
        result = await order.checkout.get_upi_qr()
    _flush(out)
    if result.get("status"):
        print(result["status"])
    if result.get("intent"):
        print(f"Intent: {result['intent']}")


async def _backout() -> None:
    order = await _order()
    if order is None:
        return
    with capture_stdout() as out:
        result = await order.checkout.back_out()
    _flush(out, result)


# -- Argument parsing and dispatch -------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description=(
            "Manual driver for Urban Company flows. It stops at UPI and never pays."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)

    login = commands.add_parser(
        "login", help="start the phone login flow (needs HEADLESS=false)"
    )
    login.add_argument("phone", help="phone number")

    otp = commands.add_parser("otp", help="submit the OTP code")
    otp.add_argument("code", help="OTP received on the phone")

    catalog = commands.add_parser("catalog", help="search the offline catalog")
    catalog.add_argument("query", help="free-text query")

    options = commands.add_parser(
        "options", help="show packages and options for a service id"
    )
    options.add_argument("service_id")

    add = commands.add_parser("add", help="add a service to the cart")
    add.add_argument("service_id")
    add.add_argument("--package", default=None, help="package name to select")
    add.add_argument(
        "--option",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help='option chip to select, e.g. --option "Fan type=Ceiling fan" (repeatable)',
    )

    commands.add_parser("cart", help="show the cart drawer")
    commands.add_parser("addresses", help="list saved addresses")
    slot = commands.add_parser("slot", help="select a time slot")
    slot.add_argument("slot", help="slot text, e.g. 'Today 4 PM'")
    commands.add_parser("pay", help="open payment and select UPI (never pays)")
    commands.add_parser("qr", help="extract the UPI QR/intent (never pays)")
    commands.add_parser("backout", help="close dialogs and clear the cart")
    return parser


async def run(args: argparse.Namespace) -> None:
    try:
        match args.command:
            case "login":
                await _login(args.phone)
            case "otp":
                await _otp(args.code)
            case "catalog":
                await _catalog(args.query)
            case "options":
                await _options(args.service_id)
            case "add":
                await _add(args.service_id, args.package, args.option)
            case "cart":
                await _cart()
            case "addresses":
                await _addresses()
            case "slot":
                await _slot(args.slot)
            case "pay":
                await _pay()
            case "qr":
                await _qr()
            case "backout":
                await _backout()
            case _:  # pragma: no cover - argparse rejects unknown commands
                raise SystemExit(f"Unknown command {args.command!r}.")
    finally:
        if ctx.auth is not None:
            await ctx.auth.close()


def main(argv: list[str] | None = None) -> None:
    load_dotenv()
    args = build_parser().parse_args(argv)
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
