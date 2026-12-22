# Urban Company MCP – Design

Date: 2026-12-22
Status: draft for approval

## Intent and why

Build an MCP server that lets a user book home services on Urban Company
(urbancompany.com, formerly UrbanClap) by describing a problem in natural
language – "my ceiling fan stopped working", "TV, AC and fridge are broken, book
all three" – and have the agent find the right service, the right package and
options, add it to the cart, pick address and slot, and take it all the way to
the UPI payment step, where it **stops** and hands the QR to the user.

The reference implementation is `hereisSwapnil/blinkit-mcp` (analyzed
2026-12-22): a FastMCP server driving blinkit.com in Playwright, with phone/OTP
login, persisted storage-state session, a `BlinkitOrder` facade over domain
services, and stdout-captured tool output. This project borrows that shape but
Urban Company is a services marketplace (appointments, professionals, slots),
not a grocery cart, so the domain services differ substantially.

Urban Company publishes **no public customer API** (verified via apis.io and
the api-evangelist profile). The only access path is browser automation of the
consumer website.

## Goals

- Natural-language → service matching using a local catalog of Urban Company's
  service tree (category → service → package → problem/variant options).
- Enumerate options for a problem before booking ("is there fan cleaning?",
  "cheapest AC service") without hitting the live site per question.
- Book at-home services end to end: select service, options, quantity, add to
  cart; one or many services per cart; address; slot; payment method.
- Multi-service carts (three different problems booked in one checkout).
- Hard payment boundary: select UPI and surface the QR/intent, never approve.
- Persisted OTP login session, re-usable across runs.
- Re-crawl command to refresh the catalog.

## Non-goals (MVP)

- Completing any payment (no final Pay/confirm click, no UPI approval).
- Managing existing bookings (track, reschedule, cancel) – phase 2.
- In-store/pickup services and subscription products (househelp) – phase 2.
- The partner portal or professional-side features.
- Mobile app automation; website only.
- Multi-user/multi-session hosting.

## Anti-goals

- Never performing an irreversible purchase during development or testing.
- Never storing OTPs or payment credentials; only the browser session state.
- Not bypassing auth or access controls – the user logs in themselves.

## Constraints

- No public API: all interaction is DOM/UI automation via Playwright.
- Selectors are hashed CSS-module class names plus English UI text; expect
  brittleness and centralize selectors.
- Catalog is city-dependent (serviceability by city/pincode). Default city:
  Pune (the user's active session city; user-configurable). The catalog format
  is per-city from day one, but MVP ships Pune only unless the user says
  otherwise.
- Addresses: MVP lists and selects **saved** addresses only; adding a new
  address is out of scope.
- The user runs it with their own account on their own machine.
- Python ≥ 3.12, FastMCP (`mcp` package), Playwright, Chromium.

## Approaches considered

Ways of getting the service knowledge:

1. **Full catalog crawl → static index → live booking.** Extractor walks the
   whole site per city into JSON; MCP matches offline and books live.
2. **Live-only navigation.** Use the site search/category pages per request.
3. **Hybrid.** Crawl the service tree + packages; resolve variants live.

Option 2 cannot reliably enumerate "every combination" and is slow per query.
Option 3 answers only partially: many variants render only after entering a
flow. The user's requirement is complete enumeration, so **option 1 was chosen,
staged**: the crawler starts shallow (tree + packages) so the MCP is usable
early, and deepens (variants/add-ons) in the background. Crawl cost is machine
time, not user time.

Decision: **A (full crawl), staged**. Crawl depth selectable
(`tree | packages | variants`), default staged.

## Architecture

Mirror blinkit-mcp's layering, with a catalog subsystem added:

```
main.py                      entry point (stdio; optional SSE)
src/
  server.py                  FastMCP tools; global UrbanCompanyContext
  auth/service.py            login, OTP, session persistence, browser lifecycle
  catalog/
    crawl.py                 Playwright crawler (CLI, resumable)
    index.py                 load/query the catalog JSON
    models.py                dataclasses for catalog nodes
  order/
    urban_order.py          facade (like BlinkitOrder) + cart memory
    services/
      base.py                BaseService(page, manager)
      service_select.py      navigate to a service from the catalog
      options.py             select package/problem/variant chips
      cart.py                add/remove/check/clear
      checkout.py            address, slot, payment-to-UPI stop
      history.py             (phase 2)
  utils/geo.py               optional IP geolocation
data/catalog/<city>.json      committed catalog snapshots
test/cli.py                  manual driver
```

Runtime composition:

- `UrbanCompanyContext` singleton owns one Playwright driver, one Chromium,
  one BrowserContext, one Page, one `UrbanOrder` facade (same lazy-restart
  logic as blinkit-mcp).
- Session: storage state at `~/.urbancompany_mcp/cookies/auth.json`.
- Catalog: `data/catalog/<city>.json` in-repo, plus user override at
  `~/.urbancompany_mcp/catalog/<city>.json`.
- Services print progress; tools capture via `redirect_stdout` into the tool
  result (blinkit-mcp idiom), keeping messages concise.

## Catalog data model

```json
{
  "city": "pune",
  "crawled_at": "2026-12-22T15:00:00Z",
  "depth": "variants",
  "categories": [
    {
      "name": "Repairs",
      "url": "https://www.urbancompany.com/pune/repairs",
      "services": [
        {
          "id": "fan-repair-...",
          "name": "Fan Repair",
          "url": "https://www.urbancompany.com/pune/...",
          "packages": [
            {
              "name": "Fan repair",
              "price": "₹199",
              "options": [
                {"name": "Fan type", "values": ["Ceiling fan", "Wall fan"]},
                {"name": "Problem", "values": ["Not working", "Noise"]}
              ]
            }
          ]
        }
      ]
    }
  ]
}
```

IDs are stable slugs derived from URLs; URLs are the source of truth for
navigation.

## Crawler

- Entry: city home → category tiles → category pages → service cards →
  service pages.
- BFS over discovered links matching the city's path prefix, deduped by URL,
  with a visited set persisted for resume.
- Rate limit ~1 request/second, single page reused.
- Depths: `tree` (categories/services), `packages` (package cards + prices),
  `variants` (option chips, add-ons).
- Output written atomically (tmp + rename); raw text optionally cached.
- Run: `uv run python -m src.catalog.crawl --city pune --depth variants`.
- The user's logged-in session may be used for pages that require it, but the
  crawler must work unauthenticated for public pages where possible.

## MCP tools (MVP)

Auth: `check_login`, `login(phone_number)`, `enter_otp(otp)`.

Catalog: `search_services(query)`, `get_service_options(service_id)` – returns
packages, prices, variants; `match_problem(description)` – normalized token
overlap over the catalog returning ranked candidate services, so the LLM can
ask the user to disambiguate.

Cart: `add_to_cart(service_id, package, options, quantity=1)`,
`remove_from_cart(...)`, `check_cart()`, `clear_cart()`.

Location/address: `set_city(city)`, `get_addresses()`, `select_address(index)`.

Checkout: `get_slots()`, `select_slot(slot)`, `proceed_to_payment()`,
`select_payment_method("upi")`, `get_upi_qr()` – returns the QR image content
and the instruction to pay manually. No `pay_now` tool exists in MVP.

## Booking flow

1. `match_problem` / `search_services` → service chosen (LLM, with user
   confirmation when ambiguous).
2. `get_service_options` → package and option values chosen.
3. `add_to_cart` → navigates to the service URL if not already there, selects
   chips, sets quantity, adds. Repeated per problem; cart accumulates.
4. `check_cart` → read the cart drawer (items, total, address).
5. `select_address` → address modal.
6. `get_slots` / `select_slot` → per-service slots if the cart splits them.
7. `proceed_to_payment` → payment page.
8. `select_payment_method("upi")` → UPI tab.
9. `get_upi_qr` → extract QR image; save + open locally for the user; stop.

## Payment boundary

The `checkout` service never clicks the final "Pay"/"Confirm" control. The UPI
tool only selects the method and extracts the QR. This is enforced by code (no
such click exists in the codebase) and by tests that assert the final button is
never targeted.

Reaching the UPI step must not leave anything behind: without payment no
booking is confirmed. If Urban Company holds a slot or creates a pending
order at this step, `checkout.py` backs out (clears the cart, closes the
drawer) and the tool reports what was held. Cancelling an actual pending
booking stays phase 2, but if live testing shows pending orders accumulate,
a minimal `cancel_pending` is pulled into MVP scope. Repeated runs on the same
account must be safe: each run starts by checking for leftovers.

## Session and login

- Phone + OTP (6-digit boxes on the current site; support single-input fallback).
- Default login path is a **headed browser**: the user types the OTP in the
  visible browser. The `enter_otp` tool exists as an optional convenience, but
  OTPs are never logged, stored, or echoed in tool output, and are redacted from
  any captured text.
- Detect logged-in via cookies/localStorage/DOM profile affordances.
- Save `context.storage_state()` after success.
- On session expiry, tools return a clear "run login" message.
- Development verification: live authenticated flows are iterated with the
  user in the loop (they complete the OTP); otherwise the build relies on
  fixture-driven tests plus a user-run smoke checklist.

## Testing

- Unit tests (pytest): catalog parsers on saved fixtures, matcher ranking,
  slug/ID stability, cart formatting.
- Manual driver `test/cli.py` mirroring blinkit-mcp's for live flows.
- Live smoke checklist documented; development uses a real account but stops
  before payment.

## Risks and mitigations

- **Hashed selectors / site changes** → selectors centralized per service,
  multiple fallbacks (text, role, class-prefix), documented in one module.
- **Anti-bot** → normal, human-paced browsing, one request/second crawl,
  reuse the real session.
- **Catalog staleness** → `crawled_at` surfaced by tools; re-crawl command.
- **Cart limits / serviceability** → detect and surface Urban Company's own
  messages; city/pincode check before matching.
- **OTP rate limits** → never retry OTP automatically; user-driven.
- **Payment irreversibility** → hard boundary above; no final-click code.

## Milestones

1. Repo scaffold, auth (login/OTP/session), CLI driver.
2. Crawler v1 (`tree`) + catalog index + lookup tools.
3. Booking: service selection, options, cart add/remove/check.
4. Checkout: address, slots, payment-to-UPI stop.
5. Deep crawl (`packages`, `variants`) and matcher quality.
6. Docs, packaging notes (optional .mcpb), phase-2 list.

## What is left to the builder

- Exact selectors and page structures, discovered live during the crawl.
- Whether a multi-service cart has per-service slots or one slot.
- Whether UPI QR is generated on the web checkout or only a UPI intent/deeplink
  is available; handle both (QR image or intent string).
- Catalog JSON granularity details (id scheme, dedupe rules).
- Test fixture capture strategy.
