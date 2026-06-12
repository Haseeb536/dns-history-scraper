"""HTTP-only cookie loading: auto-fetch via FlareSolverr, cache in cookies.json."""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from curl_cffi import requests

from proxy_loader import ProxyRotator

COOKIES_JSON = "cookies.json"
SITE_ORIGIN = "https://dnshistory.org/"
TEST_URL = "https://dnshistory.org/historical-dns-records/ns/example.com"
DEFAULT_IMPERSONATE = "chrome131"
DEFAULT_FLARESOLVERR_URL = "http://localhost:8191/v1"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
EXPIRY_BUFFER_SECONDS = 300


def _utc_now() -> float:
    return time.time()


def _format_ts(ts: float | None) -> str:
    if not ts:
        return "unknown"
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def resolve_flaresolverr_url(config: dict) -> str:
    url = (
        os.getenv("FLARESOLVERR_URL")
        or config.get("flaresolverr_url")
        or DEFAULT_FLARESOLVERR_URL
    )
    return str(url).strip().rstrip("/")


def parse_cf_clearance_expiry(value: str) -> float | None:
    match = re.match(r"^[A-Za-z0-9_-]+-(\d+)-", value)
    if match:
        return float(match.group(1))
    return None


def is_store_expired(store: dict) -> bool:
    expires_at = store.get("expires_at")
    if not expires_at:
        return False
    return _utc_now() >= float(expires_at) - EXPIRY_BUFFER_SECONDS


def load_cookie_store(path: str = COOKIES_JSON) -> dict | None:
    store_path = Path(path)
    if not store_path.exists():
        return None
    with store_path.open(encoding="utf-8") as handle:
        return json.load(handle)


def save_cookie_store(
    cookies: dict[str, str],
    user_agent: str,
    proxy_entry: dict[str, str] | None,
    expires_at: float | None = None,
    path: str = COOKIES_JSON,
) -> None:
    fetched_at = _utc_now()
    if expires_at is None and "cf_clearance" in cookies:
        expires_at = parse_cf_clearance_expiry(cookies["cf_clearance"])
    if expires_at is None:
        expires_at = fetched_at + 1800

    payload: dict = {
        "user_agent": user_agent,
        "fetched_at": fetched_at,
        "expires_at": expires_at,
        "cookies": cookies,
    }
    if proxy_entry:
        payload["proxy"] = {
            "country": proxy_entry["country"],
            "session": proxy_entry["session"],
            "url": proxy_entry["url"],
        }

    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)


def validate_with_requests(
    cookies: dict[str, str],
    user_agent: str,
    proxy_entry: dict[str, str] | None,
) -> bool:
    if "cf_clearance" not in cookies:
        return False

    session = requests.Session()
    session.headers.update(
        {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": SITE_ORIGIN,
            "User-Agent": user_agent,
        }
    )
    for name, value in cookies.items():
        session.cookies.set(name, value, domain=".dnshistory.org")

    kwargs: dict = {
        "impersonate": DEFAULT_IMPERSONATE,
        "timeout": 30,
        "allow_redirects": True,
    }
    if proxy_entry:
        kwargs["proxies"] = ProxyRotator.to_requests_proxies(proxy_entry)

    try:
        response = session.get(TEST_URL, **kwargs)
        return response.status_code == 200
    except Exception:
        return False


def flaresolverr_available(flaresolverr_url: str) -> bool:
    try:
        response = requests.post(
            flaresolverr_url,
            json={"cmd": "sessions.list"},
            timeout=10,
        )
        data = response.json()
        return data.get("status") == "ok"
    except Exception:
        return False


def fetch_cookies_flaresolverr(
    proxy_entry: dict[str, str] | None,
    flaresolverr_url: str,
) -> tuple[dict[str, str], str]:
    payload: dict = {
        "cmd": "request.get",
        "url": SITE_ORIGIN,
        "maxTimeout": 120000,
    }
    if proxy_entry:
        payload["proxy"] = {"url": proxy_entry["url"]}

    response = requests.post(flaresolverr_url, json=payload, timeout=130)
    data = response.json()
    if data.get("status") != "ok":
        raise RuntimeError(data.get("message", "FlareSolverr request failed"))

    solution = data["solution"]
    cookies = {item["name"]: item["value"] for item in solution.get("cookies", [])}
    user_agent = solution.get("userAgent", DEFAULT_USER_AGENT)
    if "cf_clearance" not in cookies:
        raise RuntimeError("FlareSolverr did not return cf_clearance")
    return cookies, user_agent


def _try_cached_cookies() -> tuple[dict[str, str], str, dict[str, str] | None] | None:
    store = load_cookie_store()
    if not store:
        return None
    if is_store_expired(store):
        print(f"[*] Cached cookies expired at {_format_ts(store.get('expires_at'))}")
        return None

    cookies = store.get("cookies", store)
    user_agent = store.get("user_agent") or DEFAULT_USER_AGENT
    proxy = store.get("proxy")
    if "cf_clearance" not in cookies:
        return None

    if validate_with_requests(cookies, user_agent, proxy):
        print(f"[*] Using cached cookies (valid until {_format_ts(store.get('expires_at'))})")
        return cookies, user_agent, proxy
    return None


def _fetch_via_flaresolverr(
    proxy_rotator: ProxyRotator,
    flaresolverr_url: str,
) -> tuple[dict[str, str], str, dict[str, str] | None]:
    if not flaresolverr_available(flaresolverr_url):
        raise RuntimeError(
            "FlareSolverr is not running.\n\n"
            "Start it once (Docker required):\n"
            "  docker run -d --name flaresolverr -p 8191:8191 "
            "ghcr.io/flaresolverr/flaresolverr:latest\n\n"
            f"Then rerun this script. API URL: {flaresolverr_url}"
        )

    attempts = min(proxy_rotator.count, 6) if proxy_rotator.enabled else 1
    last_error = "unknown error"

    for attempt in range(attempts):
        proxy_entry = proxy_rotator.next() if proxy_rotator.enabled else None
        label = proxy_rotator.label(proxy_entry) if proxy_entry else "direct"
        print(f"[*] Auto-fetching cookies via FlareSolverr ({attempt + 1}/{attempts}) — {label}")

        try:
            cookies, user_agent = fetch_cookies_flaresolverr(proxy_entry, flaresolverr_url)
            if validate_with_requests(cookies, user_agent, proxy_entry):
                save_cookie_store(cookies, user_agent, proxy_entry)
                print(f"[*] Cookies cached to {COOKIES_JSON}")
                return cookies, user_agent, proxy_entry
            last_error = "cookies fetched but HTTP validation failed"
            print(f"    ❌ {last_error}")
        except Exception as exc:
            last_error = str(exc)
            print(f"    ❌ {last_error}")

    raise RuntimeError(f"Could not auto-fetch valid cookies: {last_error}")


def ensure_cookies(
    proxy_rotator: ProxyRotator,
    flaresolverr_url: str | None = None,
    force_refresh: bool = False,
) -> tuple[dict[str, str], str, dict[str, str] | None, str]:
    url = flaresolverr_url or DEFAULT_FLARESOLVERR_URL

    if force_refresh and Path(COOKIES_JSON).exists():
        Path(COOKIES_JSON).unlink()
        print("[*] Cleared expired cookie cache")

    if not force_refresh:
        cached = _try_cached_cookies()
        if cached:
            return *cached, "cache"

    cookies, user_agent, proxy_entry = _fetch_via_flaresolverr(proxy_rotator, url)
    return cookies, user_agent, proxy_entry, "flaresolverr"
