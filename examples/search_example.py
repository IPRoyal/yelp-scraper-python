"""Search results: two pages of one search, through one sticky session in San Francisco.

Saves the businesses to output/sf-coffee.csv and output/sf-coffee.json.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from output import write_csv, write_json  # noqa: E402
from proxy_config import load_dotenv_if_present  # noqa: E402
from yelp_parser import SEARCH_FIELDS, search_url  # noqa: E402
from yelp_scraper import ProxySessions, YelpScraper  # noqa: E402


def main() -> None:
    load_dotenv_if_present()
    # Exit IPs in San Francisco (ignored with PROXY_URL). Both pages go out from one IP.
    with YelpScraper(ProxySessions(country="us", city="San Francisco")) as scraper:
        businesses = scraper.search(search_url("coffee", "San Francisco, CA"), max_pages=2)

    for item in businesses[:5]:
        print(f"{item['rating']}  {item['review_count']:>5} reviews  {item['name']}  ({item['neighborhoods']})")
    write_csv(businesses, "output/sf-coffee.csv", SEARCH_FIELDS)
    write_json(businesses, "output/sf-coffee.json")
    print(f"{len(businesses)} businesses saved to output/sf-coffee.csv and output/sf-coffee.json")


if __name__ == "__main__":
    main()
