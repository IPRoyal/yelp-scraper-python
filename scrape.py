"""Scrape Yelp search results or business pages and save them as CSV and JSON.

    python scrape.py --city "San Francisco" search coffee --location "San Francisco, CA" --pages 2
    python scrape.py search "https://www.yelp.com/search?find_desc=coffee&find_loc=Chicago%2C+IL"
    python scrape.py business "https://www.yelp.com/biz/..."

Proxy settings come from .env (see .env.example). --country, --state and
--city override IPROYAL_COUNTRY, IPROYAL_STATE and IPROYAL_CITY for this run.
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Optional, Sequence

from output import write_csv, write_json
from proxy_config import ProxyConfigError, load_dotenv_if_present
from yelp_parser import BUSINESS_FIELDS, SEARCH_FIELDS, ParseError, search_url
from yelp_scraper import Blocked, BrowserFetcher, FetchError, PageError, ProxySessions, RetryPolicy, YelpScraper


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scrape Yelp through a proxy.")
    parser.add_argument("--country", help="Two-letter exit country, e.g. us (IPRoyal option, ignored with PROXY_URL)")
    parser.add_argument("--state", help="US state for the exit IP, e.g. illinois (IPRoyal option, needs country us)")
    parser.add_argument("--city", help='City for the exit IP, e.g. chicago or "San Francisco" (IPRoyal option, needs a country)')
    parser.add_argument("--browser", action="store_true", help="Load pages in headless Chromium (Playwright) instead of Requests")
    parser.add_argument("--out", help="Output path without extension (default: output/search or output/businesses)")
    parser.add_argument("--retries", type=int, default=3, help="Retries per page after a block (default 3)")
    parser.add_argument("--min-delay", type=float, default=3.0, help="Shortest pause between requests, seconds")
    parser.add_argument("--max-delay", type=float, default=8.0, help="Longest pause between requests, seconds")
    parser.add_argument("-v", "--verbose", action="store_true", help="Log each page and retry")

    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser("search", help="Scrape search results")
    search.add_argument("query", help="What to search for (e.g. coffee), or a full Yelp search URL")
    search.add_argument("--location", help='Where to search, e.g. "San Francisco, CA" (not needed with a URL)')
    search.add_argument("--site", default="https://www.yelp.com", help="Yelp site to search, e.g. https://www.yelp.ie (default www.yelp.com)")
    search.add_argument("--pages", type=int, default=1, help="How many result pages to follow (default 1)")
    search.add_argument("--include-ads", action="store_true", help="Keep sponsored results (marked is_ad)")
    business = commands.add_parser("business", help="Scrape one or more business pages")
    business.add_argument("urls", nargs="+", help="Yelp business URLs (https://www.yelp.com/biz/...)")
    return parser


def main(argv: Optional[Sequence[str]] = None, env=None, policy: Optional[RetryPolicy] = None, fetcher=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(message)s")
    if env is None:
        load_dotenv_if_present()

    if args.command == "search":
        if args.query.startswith(("http://", "https://")):
            url = args.query
        elif args.location:
            url = search_url(args.query, args.location, base=args.site)
        else:
            parser.error("search needs --location, or a full Yelp search URL")

    targeting = (("country", args.country), ("state", args.state), ("city", args.city))
    overrides = {key: value for key, value in targeting if value}
    policy = policy or RetryPolicy(retries=args.retries, min_delay=args.min_delay, max_delay=args.max_delay)
    if fetcher is None and args.browser:
        fetcher = BrowserFetcher()
    try:
        with YelpScraper(ProxySessions(env, **overrides), policy, fetcher) as scraper:
            if args.command == "search":
                rows = scraper.search(url, max_pages=args.pages, include_ads=args.include_ads)
                fields, out = SEARCH_FIELDS, args.out or "output/search"
            else:
                rows = scraper.businesses(args.urls)
                fields, out = BUSINESS_FIELDS, args.out or "output/businesses"
    except ProxyConfigError as exc:
        print(f"Proxy settings: {exc}", file=sys.stderr)
        return 2
    except Blocked as exc:
        print(f"Yelp refused the request after {policy.retries} retries ({exc}).", file=sys.stderr)
        return 1
    except (FetchError, PageError) as exc:
        print(f"Couldn't load the page: {exc}", file=sys.stderr)
        return 1
    except ParseError as exc:
        print(f"Couldn't read the page: {exc}", file=sys.stderr)
        return 1

    write_csv(rows, out + ".csv", fields)
    write_json(rows, out + ".json")
    print(f"Saved {len(rows)} rows to {out}.csv and {out}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
