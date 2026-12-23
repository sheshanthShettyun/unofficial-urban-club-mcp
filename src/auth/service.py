"""Urban Company authentication: browser lifecycle, phone/OTP login, session persistence.

The browser is a real Playwright Chromium instance; the login flow is headed
(the user can see the page and enter the OTP themselves). Everything printed
here goes through :func:`redact` so OTPs never reach captured output.
"""

from __future__ import annotations

import re
from pathlib import Path

from playwright.async_api import async_playwright

from .. import config
from .browser_cookies import find_cookie_db, read_domain_cookies

HOME_URL = "https://www.urbancompany.com/"

# Standalone runs of 4-8 digits are OTPs (or OTP-sized codes); mask them.
_DIGIT_RUN = re.compile(r"(?<!\d)\d{4,8}(?!\d)")

HEAVY_ASSET_TYPES = frozenset({"image", "media", "font"})


def is_heavy_asset(resource_type: str) -> bool:
    """True for resource types the text-driven logic never needs."""
    return resource_type in HEAVY_ASSET_TYPES


async def _block_heavy_assets(route) -> None:
    if is_heavy_asset(route.request.resource_type):
        await route.abort()
    else:
        await route.continue_()



def redact(text: str) -> str:
    """Mask standalone 4-8 digit sequences (OTPs) in captured output."""
    return _DIGIT_RUN.sub("******", text)


class UrbanAuth:
    def __init__(self, headless: bool = True, session_path: Path | None = None):
        self.headless = headless
        self.session_path = Path(session_path) if session_path else config.session_path()
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None

    def _log(self, message: str) -> None:
        print(redact(message))

    async def start_browser(self) -> None:
        """Launch Chromium, reuse the saved storage state if present, open the site."""
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(headless=self.headless)
        if self.session_path.exists():
            self._log(f"Loading session from {self.session_path}")
            self.context = await self.browser.new_context(
                storage_state=str(self.session_path)
            )
        else:
            self._log("No existing session found. Starting fresh.")
            self.context = await self.browser.new_context()

        self.page = await self.context.new_page()
        # Reuse the user's browser login when one exists (cookie gateway).
        db = config.cookie_db() or (
            find_cookie_db() if config.import_browser_cookies() else None
        )
        if db and db.exists():
            cookies = read_domain_cookies(db)
            if cookies:
                await self.context.add_cookies(cookies)
                self._log(
                    f"Imported {len(cookies)} Urban Company cookies from {db.parent.name}."
                )
        if self.headless:
            # The logic is text-driven; images/media/fonts only cost time.
            await self.page.route("**/*", _block_heavy_assets)
        try:
            await self.page.goto(
                HOME_URL, timeout=60000, wait_until="domcontentloaded"
            )
            self._log("Opened urbancompany.com")
        except Exception as exc:
            self._log(
                f"Warning: navigation to Urban Company failed: {exc}. Continuing anyway."
            )

    async def login(self, phone_number: str) -> str:
        """Start the phone-number login flow; returns a status message."""
        if self.headless:
            raise RuntimeError(
                "Login needs a visible browser: set HEADLESS=false and retry."
            )

        # 1. Open the login modal via whichever affordance the header shows.
        try:
            login_text = self.page.locator("text=/^(Login|Log in|Sign in)$/i").first
            if await login_text.count() > 0 and await login_text.is_visible():
                await login_text.click()
                self._log("Clicked the login button.")
            else:
                profile = self.page.locator(
                    "[class*='Profile'], [class*='Account']"
                ).first
                if await profile.count() > 0:
                    await profile.click()
                    self._log("Clicked the profile button.")
                else:
                    self._log(
                        "Could not find a login button; assuming the login modal is already open."
                    )
        except Exception as exc:
            self._log(f"Error opening the login modal: {exc}")

        # 2. Fill the phone number and submit.
        try:
            self._log("Waiting for the phone number input...")
            phone_input = await self.page.wait_for_selector(
                "input[type='tel'], input[name*='mobile'], input[name*='phone'], input[type='text']",
                state="visible",
                timeout=30000,
            )
            if phone_input:
                await phone_input.click()
                await phone_input.fill(phone_number)
                self._log("Filled in the phone number.")
                await self.page.wait_for_timeout(500)

                for label in ("Continue", "Next", "Get OTP", "Send OTP"):
                    button = self.page.locator(f"text='{label}'").first
                    if await button.count() > 0 and await button.is_visible():
                        await button.click()
                        self._log(f"Clicked '{label}'.")
                        break
                else:
                    await self.page.keyboard.press("Enter")
                    self._log("Pressed Enter to submit the phone number.")
        except Exception as exc:
            self._log(f"Error entering the phone number: {exc}")

        return (
            "OTP requested. Enter it in the browser window, "
            "or call enter_otp with the code."
        )

    async def enter_otp(self, otp: str) -> str:
        """Fill the OTP (6 boxes or a single input) and report the login result."""
        try:
            self._log("Waiting for the OTP input...")
            await self.page.wait_for_selector("input", timeout=30000)

            inputs = self.page.locator("input")
            count = await inputs.count()

            if count == 6:
                self._log("Detected 6 OTP boxes.")
                for i, digit in enumerate(otp):
                    if i >= 6:
                        break
                    await inputs.nth(i).fill(digit)
                    await self.page.wait_for_timeout(100)
            else:
                self._log(f"Detected {count} input(s); using the single-input fallback.")
                otp_input = self.page.locator(
                    "input[autocomplete='one-time-code'], input[data-testid*='otp'], "
                    "input[name*='otp'], input[id*='otp']"
                ).first
                if await otp_input.count() > 0 and await otp_input.is_visible():
                    await otp_input.fill(otp)
                else:
                    await inputs.first.fill(otp)

            self._log("Entered the OTP; waiting for the site to respond...")
            await self.page.keyboard.press("Enter")
            await self.page.wait_for_timeout(3000)

            if await self.is_logged_in():
                await self.save_session()
                return "Login successful. Session saved."
            return "OTP submitted. Waiting for the site to confirm the login."
        except Exception as exc:
            self._log(f"Error entering the OTP: {exc}")
            return "Could not enter the OTP; check the browser window and retry."

    async def is_logged_in(self) -> bool:
        """True when the page shows an authenticated session (localStorage then DOM)."""
        if not self.page or self.page.is_closed():
            return False

        try:
            authenticated = await self.page.evaluate(
                """
                () => {
                    try {
                        for (const key of Object.keys(localStorage)) {
                            const k = key.toLowerCase();
                            if (!(k.includes('auth') || k.includes('token') ||
                                  k.includes('user') || k.includes('session'))) continue;
                            const value = localStorage.getItem(key) || '';
                            if (!value) continue;
                            try {
                                const parsed = JSON.parse(value);
                                if (parsed && (parsed.accessToken || parsed.token ||
                                               parsed.phone || parsed.phoneNumber ||
                                               parsed.userId || parsed.id)) return true;
                            } catch (e) {
                                if (value.length > 10) return true;
                            }
                        }
                    } catch (e) {}
                    return false;
                }
                """
            )
            if authenticated:
                return True

            profile_btn = self.page.locator(
                "[class*='Profile'], [class*='Account']"
            )
            if await profile_btn.count() > 0:
                btn_text = (await profile_btn.first.inner_text()).strip()
                if btn_text:
                    return "login" not in btn_text.lower()

            if await self.page.is_visible("text=My Account") or await self.page.is_visible(
                "text=Logout"
            ):
                return True
            return False
        except Exception:
            return False

    async def save_session(self) -> None:
        """Persist the browser storage state so later runs reuse the login."""
        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        await self.context.storage_state(path=str(self.session_path))
        self._log(f"Session saved to {self.session_path}")

    async def close(self) -> None:
        """Close the browser and stop Playwright."""
        if self.browser:
            await self.browser.close()
        if self.playwright:
            await self.playwright.stop()
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
