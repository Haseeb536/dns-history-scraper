from __future__ import annotations

import random
from pathlib import Path
from urllib.parse import quote

PROXIES_FILE = "proxies.yaml"


def load_proxy_config(path: str = PROXIES_FILE) -> dict:
    try:
        import yaml
    except ImportError as exc:
        raise ImportError("Install PyYAML: pip install pyyaml") from exc

    config_path = Path(path)
    if not config_path.exists():
        return {"enabled": False}

    with config_path.open(encoding="utf-8") as handle:
        config = yaml.safe_load(handle) or {}

    return config


def parse_proxy_line(line: str) -> tuple[str, str, str, str]:
    host, port, username, password = line.strip().split(":", 3)
    return host, port, username, password


def build_proxy_url(host: str, port: str, username: str, password: str) -> str:
    user = quote(username, safe="-")
    passwd = quote(password, safe="")
    return f"http://{user}:{passwd}@{host}:{port}"


class ProxyRotator:
    def __init__(self, config: dict):
        self.enabled = bool(config.get("enabled", False))
        self.session_count = int(config.get("session_count", 1))
        self.session_prefix = str(config.get("session_prefix", "s"))
        self._entries: list[dict[str, str]] = []
        self._index = 0

        if not self.enabled:
            return

        for line in config.get("proxy_lines", []):
            host, port, username, password = parse_proxy_line(line)
            country = "unknown"
            if "-country-" in username:
                country = username.split("-country-", 1)[1]

            for session_idx in range(self.session_count):
                session_name = f"{self.session_prefix}{session_idx}"
                session_user = f"{username}-session-{session_name}"
                self._entries.append(
                    {
                        "country": country,
                        "session": session_name,
                        "url": build_proxy_url(host, port, session_user, password),
                    }
                )

    @property
    def count(self) -> int:
        return len(self._entries)

    def next(self) -> dict[str, str] | None:
        if not self.enabled or not self._entries:
            return None
        entry = self._entries[self._index % len(self._entries)]
        self._index += 1
        return entry

    def random(self) -> dict[str, str] | None:
        if not self.enabled or not self._entries:
            return None
        return random.choice(self._entries)

    @staticmethod
    def to_requests_proxies(entry: dict[str, str]) -> dict[str, str]:
        url = entry["url"]
        return {"http": url, "https": url}

    def label(self, entry: dict[str, str]) -> str:
        return f"{entry['country']} / session-{entry['session']}"


def proxy_label(entry: dict[str, str] | None) -> str:
    if not entry:
        return "direct"
    return f"{entry['country']} / session-{entry['session']}"
