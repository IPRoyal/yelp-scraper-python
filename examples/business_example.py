"""Business pages: address, phone and rating for the top results of a search.

    python examples/business_example.py "https://www.yelp.com/biz/..."

With no URL, it takes the first three results of a one-page search for
coffee in Chicago. The search uses one sticky session; each business page
uses the rotating setting, so it can go out from a different Chicago IP.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from proxy_config import load_dotenv_if_present  # noqa: E402
from yelp_parser import search_url  # noqa: E402
from yelp_scraper import ProxySessions, YelpScraper  # noqa: E402


def main() -> None:
    load_dotenv_if_present()
    with YelpScraper(ProxySessions(country="us", city="chicago")) as scraper:
        if len(sys.argv) > 1:
            urls = sys.argv[1:]
        else:
            results = scraper.search(search_url("coffee", "Chicago, IL"), max_pages=1)
            urls = [item["url"] for item in results[:3]]
        for url in urls:
            print(json.dumps(scraper.business(url), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
