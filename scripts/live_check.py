"""Live check through IPRoyal residential proxies.

Run it before publishing and after any change:

    python scripts/live_check.py

It needs IPROYAL_USERNAME and IPROYAL_PASSWORD (a sub-user with a small
traffic cap is enough). Read Yelp's Terms of Service first: the last two
checks load one Yelp search page and one business page.

1. country-us + city-sanfrancisco exits in San Francisco, and country-ie +
   city-dublin in Dublin (ipinfo.io)
2. a sticky session keeps one IP for three requests (icanhazip)
3. the search parser reads a live Yelp search page, with Requests and, if
   Playwright is installed, with headless Chromium; it reports which one
   got the page and which got a block page
4. the business parser reads a live Yelp business page (its fixture is
   hand-built, so this is the only check against Yelp's real layout)

Exits with 1 if any check fails.
"""

import json
import os
import sys

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from proxy_config import city_code, load_dotenv_if_present, new_session_id, proxy_url_from_env  # noqa: E402
from yelp_parser import search_url  # noqa: E402
from yelp_scraper import BrowserFetcher, ProxySessions, RetryPolicy, YelpScraper  # noqa: E402

IP_URL = "https://ipv4.icanhazip.com"
GEO_URL = "https://ipinfo.io/json"
SEARCH_URL = search_url("coffee", "San Francisco, CA")
CITIES = [("us", "San Francisco"), ("ie", "Dublin")]


def get(url: str, proxy_url: str) -> str:
    response = requests.get(url, proxies={"http": proxy_url, "https": proxy_url}, timeout=30)
    response.raise_for_status()
    return response.text.strip()


def try_yelp(name: str, fetcher, env: dict, failures: list) -> bool:
    """Search, then the first business page. True if both parsed."""
    policy = RetryPolicy(retries=1)
    with YelpScraper(ProxySessions(env, country="us", state=None, city="San Francisco"), policy, fetcher) as scraper:
        try:
            businesses = scraper.search(SEARCH_URL, max_pages=1)
            print(f"{name} search: {len(businesses)} businesses, first: {businesses[0]['name'] if businesses else None}")
            if not businesses:
                failures.append(f"{name}: search page parsed with no businesses")
                return False
            business = scraper.business(businesses[0]["url"])
            print(f"{name} business:", json.dumps({k: business[k] for k in ("name", "phone", "street", "rating", "review_count")}, ensure_ascii=False))
            if not business.get("name") or business.get("rating") is None:
                failures.append(f"{name}: business page parsed without a name or rating")
                return False
            return True
        except Exception as exc:  # report it, then decide below
            print(f"{name}: {type(exc).__name__}: {exc}")
            return False


def main() -> int:
    load_dotenv_if_present()
    env = dict(os.environ)
    env.pop("PROXY_URL", None)
    failures = []

    for country, city in CITIES:
        info = json.loads(get(GEO_URL, proxy_url_from_env(env, country=country, state=None, city=city, session=None)))
        print(f"country-{country} city-{city_code(city)}:", info.get("country"), info.get("city"))
        if info.get("country") != country.upper() or city_code(info.get("city") or "") != city_code(city):
            failures.append(f"city-{city_code(city)} exited in {info.get('city')}, {info.get('country')}")

    sticky = proxy_url_from_env(env, country="us", state=None, city="San Francisco", session=new_session_id(), lifetime="5m")
    ips = [get(IP_URL, sticky) for _ in range(3)]
    print("sticky, 3 requests:", ", ".join(ips))
    if len(set(ips)) != 1:
        failures.append("sticky session returned more than one IP")

    yelp_ok = try_yelp("requests", None, env, failures)
    try:
        import playwright  # noqa: F401
    except ImportError:
        print("browser: Playwright isn't installed, skipped")
    else:
        yelp_ok = try_yelp("browser", BrowserFetcher(), env, failures) or yelp_ok
    if not yelp_ok:
        failures.append("Yelp: neither fetcher got and parsed a search page and a business page")

    if failures:
        print("\nFAILED:\n- " + "\n- ".join(failures))
        return 1
    print("\nAll live checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
