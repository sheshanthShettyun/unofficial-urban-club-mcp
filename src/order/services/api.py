"""Direct web-API access for order actions (the "buttons as API" path).

Each public method mirrors a UI action from the order services. Routing
between this and the UI lives in :class:`~src.order.urban_order.UrbanOrder`;
this module only talks HTTP using the browser context's cookies.
"""

from __future__ import annotations

import asyncio
import re

from .base import BaseService
from .browse import STATE_EXTRACT_JS

API_BASE = "https://www.urbanclap.com/api/v2/growth"

# Headers the app's own XHRs carry; captured from the page, not invented.
SESSION_HEADERS = (
    "x-session-id", "x-device-id", "x-device-os", "x-brand-key",
    "x-version-code", "x-version-name", "x-preferred-language",
)

_DRAFT_RE = re.compile(r'"draftOrderId":"([^"]+)"')
_GROUP_RE = re.compile(r'"groupId":"([^"]+)"')


def choose_route(mode: str, api_result: dict) -> str:
    """Decide what to do after trying the API: done, fallback or error."""
    if api_result.get("ok"):
        return "done"
    if mode == "api":
        return "error"
    return "fallback"


def package_payload(
    state: dict,
    package_name: str,
    option_name: str,
    draft_order_id: str,
    group_id: str,
) -> dict | None:
    """Build the updatePackageSelection body from extracted page state."""
    for package in state.get("packages") or []:
        if (package.get("name") or "").lower() != package_name.lower():
            continue
        numeric_id = int(str(package.get("id", "0")).split("#")[0] or 0)
        for option in package.get("options") or []:
            if option_name.lower() not in (option.get("name") or "").lower():
                continue
            variant_ids = option.get("variantIds") or []
            if not variant_ids:
                return None
            variant_id = variant_ids[0]
            return {
                "city_key": None,
                "draftOrderId": draft_order_id,
                "packages": [{
                    "id": numeric_id,
                    "quantity": 1,
                    "variants": [{"id": variant_id, "quantity": 1}],
                    "variantOptions": [{
                        "optionKey": option.get("optionKey") or "",
                        "variants": [{"variantId": variant_id, "quantity": 1}],
                        "quantity": 1,
                        "selection": {},
                        "lineItemName": option.get("name") or "",
                    }],
                    "name": package.get("name") or "",
                    "type": "selectable",
                    "packageType": "service_item",
                    "packageUIType": "DEFAULT",
                }],
                "groupId": group_id,
                "shouldFetchNextPrice": False,
                "productContext": {"carouselMappings": []},
                "source": "seo",
                "useCase": "fluidDesktop",
                "categoryKey": state.get("categoryKey") or "",
            }
    return None


class ApiService(BaseService):
    """Replays the site's own order API using the browser session."""

    def __init__(self, page, manager=None):
        super().__init__(page, manager)
        self.draft_order_id: str | None = None
        self.group_id: str | None = None
        self.session_headers: dict[str, str] = {}
        if hasattr(self.page, "on"):
            self.page.on("response", lambda r: asyncio.ensure_future(self._capture_response(r)))
            self.page.on("request", lambda r: asyncio.ensure_future(self._capture_request(r)))

    async def _capture_response(self, response) -> None:
        if "initiateSeoJourney" not in response.url:
            return
        try:
            text = await response.text()
        except Exception:
            return
        draft = _DRAFT_RE.search(text)
        group = _GROUP_RE.search(text)
        if draft:
            self.draft_order_id = draft.group(1)
            if group:
                self.group_id = group.group(1)

    async def _capture_request(self, request) -> None:
        if "initiateSeoJourney" not in request.url or self.session_headers:
            return
        try:
            headers = await request.all_headers()
        except Exception:
            return
        self.session_headers = {
            k: v for k, v in headers.items() if k in SESSION_HEADERS
        }

    async def ensure_draft(self) -> bool:
        """The draft order id only appears in the page's own journey call."""
        if self.draft_order_id:
            return True
        await self.page.reload(wait_until="domcontentloaded")
        for _ in range(10):
            await self.page.wait_for_timeout(500)
            if self.draft_order_id:
                return True
        return False

    async def add_package(self, package_name: str, option_name: str) -> dict:
        """Add one package variant to the cart via the web API."""
        if not package_name or not option_name:
            return {"ok": False, "error": "package and option names are required"}
        if not await self.ensure_draft():
            return {"ok": False, "error": "draft order id not captured"}
        state = await self.page.evaluate(STATE_EXTRACT_JS)
        payload = package_payload(
            state or {}, package_name, option_name, self.draft_order_id, self.group_id or ""
        )
        if payload is None:
            return {"ok": False, "error": "package/option not found in page state"}
        headers = {
            "content-type": "application/json",
            "origin": "https://www.urbancompany.com",
            **self.session_headers,
        }
        response = await self.page.context.request.post(
            f"{API_BASE}/customerJourney/updatePackageSelection",
            data=payload,
            headers=headers,
        )
        try:
            body = await response.json()
        except Exception:
            body = {}
        error = body.get("err_type") or (body.get("error_obj") or {}).get("err_type") or ""
        return {
            "ok": response.ok and not body.get("isError"),
            "status": response.status,
            "error": error,
        }
