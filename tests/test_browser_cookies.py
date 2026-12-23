import sqlite3
from pathlib import Path

from src.auth.browser_cookies import find_cookie_db, read_domain_cookies


def make_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, name TEXT, value TEXT,"
        " host TEXT, path TEXT, expiry INTEGER, isSecure INTEGER, isHttpOnly INTEGER)"
    )
    rows = [
        ("session", "uc-token", ".urbancompany.com", "/", 1900000000, 1, 1),
        ("city", "pune", "www.urbancompany.com", "/", 0, 0, 0),
        ("api_session", "api-token", ".urbanclap.com", "/", 1900000000, 1, 1),
        ("foreign", "nope", ".example.com", "/", 1900000000, 0, 0),
    ]
    conn.executemany(
        "INSERT INTO moz_cookies (name, value, host, path, expiry, isSecure, isHttpOnly)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    conn.close()


def test_reads_only_the_target_domains(tmp_path):
    db = tmp_path / "cookies.sqlite"
    make_db(db)
    cookies = read_domain_cookies(db)
    assert {c["name"] for c in cookies} == {"session", "city", "api_session"}
    token = next(c for c in cookies if c["name"] == "session")
    assert token["domain"] == ".urbancompany.com"
    assert token["httpOnly"] is True and token["secure"] is True
    assert token["expires"] == 1900000000


def test_find_cookie_db_returns_none_without_profiles(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert find_cookie_db() is None
