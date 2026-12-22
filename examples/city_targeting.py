"""City targeting: _country- plus _city-, checked with an IP lookup.

This one doesn't touch Yelp. It prints the exit IP's country and city for
each setting, using ipinfo.io's public JSON endpoint as the lookup.
"""

import json
import os
import sys

import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from proxy_config import load_dotenv_if_present, proxy_url_from_env  # noqa: E402

GEO_CHECK_URL = "https://ipinfo.io/json"
TARGETS = [("us", "San Francisco"), ("us", "Chicago"), ("ie", "Dublin")]


def main() -> None:
    load_dotenv_if_present()
    env = dict(os.environ)
    env.pop("PROXY_URL", None)  # targeting is an IPRoyal password option
    for country, city in TARGETS:
        proxy_url = proxy_url_from_env(env, country=country, state=None, city=city, session=None)
        response = requests.get(GEO_CHECK_URL, proxies={"http": proxy_url, "https": proxy_url}, timeout=30)
        info = json.loads(response.text)
        print(f"Asked for {city}, {country.upper()}: got {info.get('city')}, {info.get('country')} ({info.get('ip')})")


if __name__ == "__main__":
    main()
