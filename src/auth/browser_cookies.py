"""Import Urban Company cookies from a Firefox-family browser profile.

Zen and Firefox store cookies unencrypted in ``cookies.sqlite``. Reading only
the Urban Company domain lets the MCP reuse an existing browser login instead
of asking for an OTP again (the "gateway" behaviour).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

DOMAIN_SUFFIXES = ("urbancompany.com", "urbanclap.com")

PROFILE_GLOBS = (
    "~/.config/zen/*/cookies.sqlite",
    "~/.mozilla/firefox/*/cookies.sqlite",
)


def find_cookie_db() -> Path | None:
    """First Firefox-family cookies database found in the usual profiles."""
    for pattern in PROFILE_GLOBS:
        for path in sorted(Path("~").expanduser().glob(pattern.removeprefix("~/"))):
            if path.is_file():
                return path
    return None


def read_domain_cookies(
    db_path: Path, domain_suffixes: tuple[str, ...] = DOMAIN_SUFFIXES
) -> list[dict]:
    """Playwright cookie dicts for the given domains from a Firefox cookies DB.

    Opens the database immutable and read-only so a running browser cannot
    block or corrupt the read.
    """
    uri = f"file:{db_path}?mode=ro&immutable=1"
    where = " OR ".join(["host LIKE ?"] * len(domain_suffixes))
    params = tuple(f"%{suffix}" for suffix in domain_suffixes)
    with sqlite3.connect(uri, uri=True) as conn:
        rows = conn.execute(
            "SELECT host, path, name, value, expiry, isSecure, isHttpOnly "
            f"FROM moz_cookies WHERE {where}",
            params,
        ).fetchall()
    cookies = []
    for host, path, name, value, expiry, secure, http_only in rows:
        # Playwright accepts -1 (session) or a sane unix seconds value only.
        expires = int(expiry) if expiry and 0 < expiry < 4102444800 else -1
        cookies.append(
            {
                "name": name,
                "value": value,
                "domain": host,
                "path": path or "/",
                "expires": expires,
                "secure": bool(secure),
                "httpOnly": bool(http_only),
                "sameSite": "Lax",
            }
        )
    return cookies
