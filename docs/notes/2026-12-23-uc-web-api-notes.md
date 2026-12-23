# Urban Company web API notes (2026-12-23)

Findings from live traffic captured on the logged-in web app.

## Endpoints observed

All under `https://www.urbanclap.com/api/v2/growth`:

| Endpoint | Role |
|---|---|
| `POST /customerJourney/initiateSeoJourney` | page-load journey init; response contains `draftOrderId` and `groupId` |
| `POST /customerJourney/updatePackageSelection` | **Add to cart** |
| `POST /customerJourney/getPackagesDataInPersistentCart` | cart read |
| `POST /customerJourney/getAddonsWidgets` | add-ons |
| `POST /qna/getPackageViewDetailsScreen` | open package details sheet |
| `POST /qna/updateScreenOnVariantModification` | variant selection |
| `POST /search/discoverySearch` | site search |

## Add-to-cart request

`POST /customerJourney/updatePackageSelection`, JSON body:

```json
{
  "city_key": null,
  "draftOrderId": "<from initiateSeoJourney response>",
  "packages": [{
    "id": 71144, "quantity": 1,
    "variants": [{"id": 39313, "quantity": 1}],
    "variantOptions": [{
      "optionKey": "<from packagesData availableVariantOptions>",
      "variants": [{"variantId": 39313, "quantity": 1}],
      "quantity": 1, "selection": {}, "lineItemName": "Regular Ceiling Fan"
    }],
    "name": "Fan repair", "type": "selectable",
    "packageType": "service_item", "packageUIType": "DEFAULT"
  }],
  "groupId": "<from state dataStore.groupId>",
  "coordinates": {"lat": 18.518146, "long": 73.947123},
  "shouldFetchNextPrice": false,
  "productContext": {"carouselMappings": []},
  "source": "seo", "useCase": "fluidDesktop",
  "categoryKey": "electrician_density"
}
```

Headers: `content-type: application/json`, `origin: https://www.urbancompany.com`,
`x-brand-key: urbanCompany`, `x-device-os: desktop_web`,
`x-version-code: 4.273.58`, `x-version-name: web_v4.273.58`,
`x-preferred-language: english`, `x-session-id` and `x-device-id` from the
page's own requests.

## Where the values come from

- package `id`, variant id, `optionKey`, `lineItemName`: preloaded state
  `dataStore.packagesData` (already parsed by `src/order/services/browse.py`).
- `groupId`, `categoryKey`: `dataStore.groupId`, `dataStore.metaData.categoryKey`.
- `draftOrderId`: only in the `initiateSeoJourney` response of the page's own
  load (regex `"draftOrderId":"([^"]+)"` on the response text). It is a
  client-side Mongo-style ObjectId; minting our own is rejected
  (`Entity not found: draft_order`).

## Replay status

Replaying `updatePackageSelection` through Playwright's
`context.request` with Zen-profile cookies reached
`{"err_type":"authorization_failure"}` – the draft id and headers are
accepted, but auth is rejected. Cookies include `_uc_user_token` and
`_uca_session_id`. Next suspects: cookie partitioning (CHIPS), a runtime
auth value not present in captured headers, or a session/device binding.

## Working fallback

UI automation: category page → Fan tab → package sheet → Add (real mouse
click) → Done → View Cart → checkout. Works when the app's pointer handlers
accept the click. The cookie gateway (`src/auth/browser_cookies.py`) makes
the browser session logged in without an OTP.
