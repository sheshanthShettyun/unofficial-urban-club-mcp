# Urban Company MCP

An MCP server that books home services on
[urbancompany.com](https://www.urbancompany.com/) through a real browser:
it matches a problem described in natural language to a service in an offline
catalog, fills the cart, picks an address and a time slot, and walks checkout
up to the UPI payment step – then stops and hands you the QR/intent to pay
yourself.

It never completes a payment, never stores OTPs or payment credentials, and
only uses addresses you already saved on the site.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)
- Chromium, installed through Playwright

## Install

```bash
uv sync
uv run playwright install chromium
```

## Configuration

Copy `.env.sample` to `.env` and adjust as needed:

| Variable | Default | Meaning |
| --- | --- | --- |
| `HEADLESS` | `true` | Run the browser headless. Set `false` for login: the OTP is typed in the visible window. |
| `UC_CITY` | `pune` | City whose catalog is used. |
| `UC_CATALOG_DIR` | `data/catalog` | Directory holding `<city>.json` catalog files. |
| `UC_SESSION_PATH` | `~/.urbancompany_mcp/cookies/auth.json` | Saved browser session (storage state). |
| `SERVE_HTTPS` | unset | Use the SSE transport instead of stdio when `true`. |

## Build the catalog

Catalog tools (`search_services`, `get_service_options`, `match_problem`) are
offline and need `data/catalog/<city>.json` first:

```bash
uv run python -m src.catalog.crawl --city pune --depth tree
uv run python -m src.catalog.crawl --city pune --depth packages
uv run python -m src.catalog.crawl --city pune --depth variants
```

- `--depth` controls detail: `tree` (categories and services), `packages`
  (prices), `variants` (option chips).
- `--max-pages` caps the crawl (default 500), `--output` overrides the file.
- The crawler reuses the saved login session when present, writes the catalog
  atomically, and prints a summary. Re-crawl whenever the catalog looks stale.

## Run the MCP server

```bash
uv run python main.py                    # stdio
SERVE_HTTPS=true uv run python main.py   # SSE
```

Register it with your MCP client (Claude Desktop, opencode, …):

```json
{
  "mcpServers": {
    "urbancompany": {
      "command": "uv",
      "args": [
        "--directory", "/absolute/path/to/urbancompany-mcp",
        "run", "python", "main.py"
      ],
      "env": {
        "HEADLESS": "true",
        "UC_CITY": "pune"
      }
    }
  }
}
```

Set `HEADLESS` to `false` while logging in, then switch back to `true`.

### Tools

- Auth: `check_login`, `login(phone_number)`, `enter_otp(otp)`.
- Catalog: `search_services(query)`, `get_service_options(service_id)`,
  `match_problem(description)`.
- Cart: `add_to_cart(service_id, package, options, quantity)`,
  `remove_from_cart(item_name, quantity)`, `check_cart`, `clear_cart`.
- Location/address: `set_city(city)`, `get_addresses`, `select_address(index)`.
- Checkout: `get_slots`, `select_slot(slot)`, `proceed_to_payment`,
  `select_payment_method(method)`, `get_upi_qr`.

## Payment boundary

The server stops at UPI selection plus QR/intent extraction. It **never**
clicks a final "Pay Now"/"Confirm payment" control – no such click exists in
the code, and every click passes through a guard that refuses those button
texts. It never chooses a UPI app, approves a payment, or stores payment
credentials. You pay manually in your own UPI app.

Reaching the UPI step does not confirm a booking. If the site leaves a pending
order behind, cancel it on the site; `backout` closes dialogs and clears the
cart.

## Manual CLI driver

`test/cli.py` exercises the same services as the MCP tools, without an MCP
client:

```bash
uv run python test/cli.py login 9876543210   # headed browser; finish the OTP there
uv run python test/cli.py otp 123456         # only when an OTP input is already open
uv run python test/cli.py catalog "fan repair"
uv run python test/cli.py options <service_id>
uv run python test/cli.py add <service_id> --package "Fan repair" --option "Fan type=Ceiling fan"
uv run python test/cli.py cart
uv run python test/cli.py addresses
uv run python test/cli.py slot "Today 4 PM"
uv run python test/cli.py pay     # proceed to payment + select UPI only
uv run python test/cli.py qr      # extract the QR/intent; never pays
uv run python test/cli.py backout # close dialogs and clear the cart
```

`--option` is repeatable and splits on the first `=`. `login` requires a
headed browser (`HEADLESS=false`).

## Smoke checklist (live account, manual)

Run this against your own account and stop before paying:

- [ ] Crawl a shallow catalog: `uv run python -m src.catalog.crawl --city pune --depth tree --max-pages 20` writes `data/catalog/pune.json` with at least one category.
- [ ] Log in with `HEADLESS=false` (the OTP is typed in the browser and never printed); `check_login` reports the session.
- [ ] `match_problem` returns a plausible service for a real problem; `get_service_options` shows its packages, prices and options.
- [ ] `add_to_cart` adds the service; `check_cart` lists it with a total.
- [ ] `get_addresses` lists saved addresses; `select_address` selects one.
- [ ] `get_slots` shows per-service slots; `select_slot` selects one.
- [ ] `proceed_to_payment` opens the payment widget.
- [ ] `select_payment_method("upi")` opens UPI – no app is chosen.
- [ ] `get_upi_qr` returns the QR/intent; scan it, confirm the payee and amount in your UPI app, then **stop** (do not pay).
- [ ] `backout` clears the cart and closes dialogs; no pending order is left behind.

## Testing

```bash
uv run pytest -v
```

Unit tests run against saved fixtures and fakes; nothing touches the live
site.

## Project layout

```
main.py                 entry point (stdio; SSE when SERVE_HTTPS=true)
src/
  server.py             MCP tools and the shared UrbanCompanyContext
  config.py             environment-driven settings
  auth/service.py       browser lifecycle, phone/OTP login, session persistence
  catalog/crawl.py      Playwright catalog crawler (CLI)
  catalog/index.py      load and query the catalog JSON
  catalog/models.py     catalog dataclasses and slug ids
  order/urban_order.py  order facade over the domain services
  order/services/       service selection, options, cart, checkout
  utils/text.py         stdout capture for tool output
test/cli.py             manual CLI driver
```

History, rescheduling and cancellations are phase-2 features and are not part
of this MVP.
