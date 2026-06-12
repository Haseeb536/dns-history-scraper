from curl_cffi import requests
import sys
import time
import random
from pathlib import Path

from cookie_store import ensure_cookies, resolve_flaresolverr_url
from proxy_loader import ProxyRotator, load_proxy_config, proxy_label

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

BASE_URL = "https://dnshistory.org/historical-dns-records/ns/"
SITE_ORIGIN = "https://dnshistory.org/"
INPUT_FILE = "domains.txt"
SUCCESS_FILE = "success.txt"
FAILED_FILE = "failed.txt"
DEFAULT_IMPERSONATE = "chrome131"


class DnsHistoryScraper:
    def __init__(
        self,
        cookies: dict[str, str],
        user_agent: str,
        proxy_entry: dict[str, str] | None = None,
    ):
        self.user_agent = user_agent
        self.proxy_entry = proxy_entry
        self.session = requests.Session()
        self._apply_session(cookies, user_agent)

    def _apply_session(self, cookies: dict[str, str], user_agent: str) -> None:
        self.user_agent = user_agent
        self.session.headers.update(
            {
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
                "Referer": SITE_ORIGIN,
                "User-Agent": user_agent,
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "same-origin",
            }
        )
        self.session.cookies.clear()
        for name, value in cookies.items():
            self.session.cookies.set(name, value, domain=".dnshistory.org")

    def check_domain(self, domain: str) -> str:
        url = BASE_URL + domain
        print(f"\n[*] Checking: {domain}")
        print(f"    Proxy: {proxy_label(self.proxy_entry)}")

        last_status: int | None = None
        for attempt in range(3):
            try:
                print(f"    Attempt {attempt + 1}/3")
                time.sleep(random.uniform(1, 3))

                kwargs: dict = {
                    "impersonate": DEFAULT_IMPERSONATE,
                    "timeout": 45,
                    "allow_redirects": True,
                }
                if self.proxy_entry:
                    kwargs["proxies"] = ProxyRotator.to_requests_proxies(self.proxy_entry)

                response = self.session.get(url, **kwargs)
                last_status = response.status_code
                print(f"    Status: {response.status_code}, Size: {len(response.text)} bytes")

                if response.status_code == 200:
                    text = response.text.lower()
                    if "domaincontrol" in text:
                        print("    ✅ Found 'domaincontrol'")
                        return "success"
                    if "record: ns" in text:
                        print("    ⚠️ Found 'Record: NS' but no 'domaincontrol'")
                        return "failed"
                    print("    ❌ Neither keyword found")
                    return "unknown"

                if response.status_code == 403:
                    print("    ❌ Blocked (403) - cookies expired or proxy mismatch")
                    return "blocked"

                time.sleep(random.uniform(3, 6))

            except Exception as e:
                print(f"    Error: {type(e).__name__}: {str(e)[:100]}")
                time.sleep(random.uniform(3, 6))

        return "blocked" if last_status == 403 else "error"


def main():
    print("=" * 60)
    print("DNS HISTORY SCRAPER - HTTP only (curl_cffi)")
    print("=" * 60)

    try:
        import curl_cffi

        print(f"[*] curl_cffi version: {curl_cffi.__version__}")
    except Exception:
        pass

    proxy_config = load_proxy_config()
    proxy_rotator = ProxyRotator(proxy_config)
    flaresolverr_url = resolve_flaresolverr_url(proxy_config)

    if proxy_rotator.enabled:
        print(f"[*] Proxies: {proxy_rotator.count} endpoints (Netherlands first, then Uganda)")
    else:
        print("[*] Proxies disabled")
    print(f"[*] Auto cookie fetch: FlareSolverr at {flaresolverr_url}")

    try:
        cookies, user_agent, proxy_entry, source = ensure_cookies(proxy_rotator, flaresolverr_url)
        print(f"[*] Cookie source: {source}")
        print(f"[*] Cookies: {', '.join(sorted(cookies))}")
        print(f"[*] User-Agent: {user_agent[:70]}...")
    except RuntimeError as e:
        print(f"\n[ERROR] {e}")
        return

    try:
        with open(INPUT_FILE, encoding="utf-8") as f:
            domains = [line.strip() for line in f if line.strip()]
    except FileNotFoundError:
        with open(INPUT_FILE, "w", encoding="utf-8") as f:
            f.write("ajisg.com\nexample.com\n")
        domains = ["ajisg.com", "example.com"]

    print(f"\n[*] Domains ({len(domains)}): {', '.join(domains)}")
    scraper = DnsHistoryScraper(cookies, user_agent, proxy_entry)
    results = {}

    for i, domain in enumerate(domains, 1):
        print(f"\n{'=' * 40}\n[{i}/{len(domains)}] {domain}\n{'=' * 40}")
        result = scraper.check_domain(domain)
        results[domain] = result

        if result == "success":
            with open(SUCCESS_FILE, "a", encoding="utf-8") as f:
                f.write(f"{domain}\n")
        elif result == "failed":
            with open(FAILED_FILE, "a", encoding="utf-8") as f:
                f.write(f"{domain}\n")
        elif result == "blocked":
            print("\n[*] Blocked — auto-refreshing cookies via FlareSolverr...")
            try:
                cookies, user_agent, proxy_entry, _ = ensure_cookies(
                    proxy_rotator,
                    flaresolverr_url,
                    force_refresh=True,
                )
                scraper = DnsHistoryScraper(cookies, user_agent, proxy_entry)
                result = scraper.check_domain(domain)
                results[domain] = result
                if result == "success":
                    with open(SUCCESS_FILE, "a", encoding="utf-8") as f:
                        f.write(f"{domain}\n")
                elif result == "failed":
                    with open(FAILED_FILE, "a", encoding="utf-8") as f:
                        f.write(f"{domain}\n")
                elif result == "blocked":
                    print("\n[ERROR] Still blocked after cookie refresh.")
                    break
            except RuntimeError as exc:
                print(f"\n[ERROR] {exc}")
                break
            continue

        if i < len(domains):
            time.sleep(random.uniform(2, 5))

    print("\n" + "=" * 60)
    print("RESULTS")
    print("=" * 60)
    for domain, result in results.items():
        mark = "✅" if result == "success" else "⚠️" if result == "failed" else "❌"
        print(f"  {mark} {domain}: {result}")


if __name__ == "__main__":
    main()
