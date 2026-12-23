"""End-to-end smoke test of the Urban Company MCP against the live site.

Drives the real site through the MCP's own service classes and prints one
PASS/FAIL/SKIP line per stage:

  1. auth     cookie gateway session is logged in (no OTP)
  2. discover electrician category -> Fan tab -> packages from page state
  3. add      Fan repair sheet -> Regular Ceiling Fan -> Add -> Done
  4. cart     open the cart and read items/total
  5. address  select the saved address in the modal, then Proceed
  6. slot     select the first available slot
  7. payment  proceed to the payment page and select UPI
  8. qr       extract the UPI QR image or intent string, if the site shows one
  9. STOP     print STOPPED BEFORE PAYMENT and exit

Run with: PYTHONPATH=. uv run python scripts/e2e_smoke.py

It never clicks a final pay/confirm control: the payment boundary is the UPI
QR/intent, which is only ever read, never submitted.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from src.auth.service import UrbanAuth
from src.order.services.browse import parse_live_packages
from src.order.urban_order import UrbanOrder

# Where the QR image (or intent text) is written when the site exposes one.
QR_PATH = Path("/tmp/opencode/upi_qr")

RESULTS: list[tuple[str, str, str]] = []

# A SKIP is only acceptable where the live site offers nothing to act on:
# the QR (no UPI QR/intent before payment – controller-accepted) and the slot
# (no time slots shown). Any other SKIP exits non-zero.
ALLOWED_SKIPS = frozenset({"qr", "slot"})


def report(stage: str, status: str, detail: str = "") -> None:
    """Record and print one stage result: PASS, FAIL or SKIP."""
    RESULTS.append((stage, status, detail))
    print(f"[{status}] {stage}: {detail}", flush=True)


def summarize() -> int:
    """Print the stage summary; exit code 0 unless a stage failed or a SKIP is not allowed."""
    print("-" * 60)
    for stage, status, detail in RESULTS:
        line = f"{status:4}  {stage}"
        if status == "SKIP" and detail:
            line += f" – {detail}"
        print(line)
    failed = [stage for stage, status, _ in RESULTS if status == "FAIL"]
    skipped = [stage for stage, status, _ in RESULTS if status == "SKIP"]
    disallowed = [stage for stage in skipped if stage not in ALLOWED_SKIPS]
    if failed:
        print(f"FAILED stages: {', '.join(failed)}")
        return 1
    if disallowed:
        print(f"Unexpected SKIP (not allowed): {', '.join(disallowed)}")
        return 1
    if skipped:
        print(f"SKIPPED stages (accepted): {', '.join(skipped)}")
    return 0


async def run() -> int:
    auth = UrbanAuth(headless=True)
    await auth.start_browser()
    reached_payment = False
    try:
        order = UrbanOrder(auth.page)

        # 1. auth: the cookie gateway session is already logged in.
        if not await auth.is_logged_in():
            report("auth", "FAIL", "not logged in; run login with HEADLESS=false")
            return 1
        report("auth", "PASS", "cookie gateway session is logged in (no OTP)")

        # 2. discover: electrician -> Fan tab -> packages from the page state.
        url = await order.open_category("electrician")
        if not url:
            report("discover", "FAIL", "no electrician category link on the homepage")
            return 1
        await order.click_text("Fan")
        await auth.page.wait_for_timeout(1500)
        packages = parse_live_packages(await order.read_state())
        fan = next(
            (p for p in packages if p.name.strip().lower() == "fan repair"), None
        )
        if fan is None or len(fan.options) != 3:
            found = "absent" if fan is None else f"{len(fan.options)} options"
            report(
                "discover",
                "FAIL",
                f"Fan repair from {url} has {found}; expected 3 options",
            )
            return 1
        options = ", ".join(option.name for option in fan.options)
        report("discover", "PASS", f"Fan repair ₹{fan.price} – options: {options}")

        # 3. add: open the sheet, select the variant, Add, Done, cart bar.
        opened = await order.open_package("Fan repair")
        if not opened.get("opened"):
            report("add", "FAIL", "the Fan repair sheet did not open")
            return 1
        if not await order.select_option("Regular Ceiling Fan"):
            report("add", "FAIL", "could not select 'Regular Ceiling Fan'")
            return 1
        if not await order.add_selected("Regular Ceiling Fan"):
            report("add", "FAIL", "Add/Done did not produce a cart bar")
            return 1
        report("add", "PASS", "Regular Ceiling Fan added; cart bar visible")

        # 4. cart: open it and read the items and total.
        cart_text = await order.get_cart_items()
        if cart_text.startswith("Cart drawer did not open") or cart_text == (
            "Cart is empty."
        ):
            report("cart", "FAIL", cart_text)
            return 1
        report("cart", "PASS", cart_text.replace("\n", " | ")[:400])

        # 5. address: pick the saved address (unlabeled radio) and Proceed.
        addresses = await order.get_addresses()
        if not addresses:
            report("address", "FAIL", "no saved addresses in the modal")
            return 1
        address_result = await order.select_address(0)
        if not address_result.startswith("Selected address"):
            report("address", "FAIL", address_result)
            return 1
        report("address", "PASS", address_result)

        # 6. slot: first available option, committed from the sheet.
        slot_groups = await order.get_slots()
        if not slot_groups:
            page_text = (await auth.page.inner_text("body"))[:20000]
            if "Arriving in" in page_text:
                report("slot", "PASS", "a time slot was already selected")
            else:
                report("slot", "SKIP", "the site showed no time slots")
        else:
            first_slot = slot_groups[0][1][0]
            slot_result = await order.select_slot(first_slot)
            if not slot_result.startswith("Selected slot"):
                report("slot", "FAIL", slot_result)
                return 1
            report("slot", "PASS", slot_result)

        # 7. payment: proceed to the payment step and open UPI.
        proceed = await order.checkout.proceed_to_payment()
        if "open" not in proceed.lower():
            report("payment", "FAIL", proceed)
            return 1
        upi = await order.checkout.select_payment_method("upi")
        if not upi.startswith("UPI selected") and "UPI section" not in upi:
            report("payment", "FAIL", upi)
            return 1
        report("payment", "PASS", upi)
        # From here on the run has reached the payment boundary.
        reached_payment = True

        # 8. qr: read (never submit) the UPI QR/intent, if the site shows one.
        qr = await order.checkout.get_upi_qr(save_path=QR_PATH.with_suffix(".png"))
        if qr.get("qr_base64"):
            report("qr", "PASS", f"QR image saved to {qr.get('path')}")
        elif qr.get("intent"):
            path = QR_PATH.with_suffix(".txt")
            path.write_text(qr["intent"] + "\n")
            report("qr", "PASS", f"UPI intent saved to {path}: {qr['intent'][:120]}")
        else:
            report("qr", "SKIP", qr.get("status", "no UPI QR or intent"))
        return 0
    finally:
        # 9. STOP: the payment boundary – nothing after this ever pays.
        if reached_payment:
            print("STOPPED BEFORE PAYMENT", flush=True)
        else:
            print("Stopped before the payment boundary; nothing was paid.", flush=True)
        await auth.close()


def main() -> int:
    """Run the stages, then print the summary; non-zero when a stage failed."""
    exit_code = asyncio.run(run())
    return summarize() or exit_code


if __name__ == "__main__":
    sys.exit(main())
