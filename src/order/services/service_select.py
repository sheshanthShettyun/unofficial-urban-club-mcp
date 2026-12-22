"""Navigate to a catalog service page and open its options."""

from __future__ import annotations

from .base import BaseService
from .options import OptionsService


class ServiceSelectService(BaseService):
    """Open a service URL and start the package/options flow."""

    async def open_service(self, url: str) -> str:
        """Navigate to `url`, dismissing any overlays that block the page."""
        await self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
        await self._dismiss_overlays()
        message = f"Opened service: {url}"
        print(message)
        return message

    async def open_options(self) -> str:
        """Click the first package card to reveal the option chips."""
        return await OptionsService(self.page, self.manager).select_package(None)
