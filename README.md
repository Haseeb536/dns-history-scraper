# DNS History Scraper

A small Python tool that checks historical NS records on [dnshistory.org](https://dnshistory.org) for a list of domains — and tells you which ones used GoDaddy (`domaincontrol` in their NS history).

Built for batch checks when you have many domains and don't want to click through the site one by one.

---

## What it does

1. Reads domain names from `domains.txt` (one per line)
2. Handles Cloudflare protection automatically via [FlareSolverr](https://github.com/FlareSolverr/FlareSolverr) (HTTP only — no browser automation in this script)
3. Optionally routes traffic through residential proxies (configurable)
4. For each domain, looks at the NS history page and classifies it:
   - **Success** — `domaincontrol` found (typical GoDaddy NS)
   - **Failed** — NS records exist but no `domaincontrol`
   - **Blocked / error** — Cloudflare or network issue
5. Appends results to `success.txt` and `failed.txt`

---

## Why proxies?

dnshistory.org sits behind Cloudflare. Cookies (`cf_clearance`) are tied to the IP that solved the challenge. If you use proxies, the scraper fetches cookies through the **same proxy session** it uses for scraping, so everything stays consistent.

Proxies are optional — set `enabled: false` in your config to run without them (direct connection).

---

## Requirements

- Python 3.10+
- [Docker](https://www.docker.com/) (for FlareSolverr — one-time setup)

---

## Quick start

### 1. Clone & install

```bash
git clone https://github.com/Haseeb536/dns-history-scraper.git
cd dns-history-scraper
pip install -r requirements.txt
```

### 2. Start FlareSolverr

```bash
docker run -d --name flaresolverr -p 8191:8191 ghcr.io/flaresolverr/flaresolverr:latest
```

This runs in the background and solves Cloudflare challenges when the script asks. Your scraper only talks to it over HTTP.

### 3. Configure proxies (optional)

```bash
cp proxies.example.yaml proxies.yaml
```

Edit `proxies.yaml` with your own proxy credentials. **Do not commit this file** — it's already in `.gitignore`.

### 4. Add your domains

Edit `domains.txt`:

```
example.com
mydomain.org
another-site.net
```

### 5. Run

```bash
python scrapper.py
```

On the first run (or when cookies expire), the script asks FlareSolverr for fresh cookies and caches them in `cookies.json`. Later runs reuse the cache until it expires.

---

## Project layout

```
dns-history-scraper/
├── scrapper.py          # Main entry point
├── cookie_store.py      # Cookie cache + FlareSolverr integration
├── proxy_loader.py      # Proxy rotation from YAML config
├── domains.txt          # Your domain list
├── proxies.example.yaml # Proxy config template (copy → proxies.yaml)
├── cookies.example.json # Cookie cache shape (auto-generated at runtime)
├── requirements.txt
└── README.md
```

---

## Configuration

| File | Purpose |
|------|---------|
| `domains.txt` | Domains to check |
| `proxies.yaml` | Proxy settings (create from `proxies.example.yaml`) |
| `cookies.json` | Auto-generated cookie cache (gitignored) |
| `success.txt` | Domains where `domaincontrol` was found |
| `failed.txt` | Domains with NS records but no `domaincontrol` |

Environment variable `FLARESOLVERR_URL` overrides the FlareSolverr URL in `proxies.yaml` (default: `http://localhost:8191/v1`).

---

## How cookie auto-fetch works

```
┌─────────────┐     HTTP      ┌──────────────┐     browser    ┌──────────────┐
│  scrapper   │ ────────────► │ FlareSolverr │ ─────────────► │ dnshistory   │
│  (curl_cffi)│ ◄──────────── │  (Docker)    │ ◄───────────── │  (Cloudflare)│
└─────────────┘   cookies     └──────────────┘                └──────────────┘
       │
       ▼
  cookies.json (cached until expiry)
       │
       ▼
  Scrape all domains via HTTP + proxy
```

The script itself never opens a browser — FlareSolverr does that in its container.

---

## Troubleshooting

| Problem | What to try |
|---------|-------------|
| `FlareSolverr is not running` | Start the Docker container (see step 2) |
| `Blocked (403)` | Delete `cookies.json` and rerun; cookies may have expired |
| Proxy errors | Check `proxies.yaml` credentials; try another country line |
| Slow first run | FlareSolverr can take up to ~2 minutes on the first challenge |

---

## Disclaimer

Use responsibly. Respect [dnshistory.org](https://dnshistory.org) terms of service and rate limits. This tool is for legitimate research and domain auditing — not for abuse.

---

## Author

[Haseeb536](https://github.com/Haseeb536)
