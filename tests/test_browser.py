"""The --browser fetcher: headless Chromium through the mock proxy.

Needs Playwright and its Chromium (requirements-browser.txt, then
``playwright install chromium``). If either is missing the tests are skipped,
unless REQUIRE_BROWSERS=1 is set, as it is in CI, where they must run.
"""

import os
import re

import pytest

from conftest import BLOCK_PAGE, BUSINESS_PAGE, BUSINESS_URL, LAST_PAGE, PAGE_1, PAGE_2_URL, SEARCH_URL
from yelp_scraper import BrowserFetcher, ProxySessions, RetryPolicy, YelpScraper, playwright_proxy

REQUIRED = os.environ.get("REQUIRE_BROWSERS") == "1"
if not REQUIRED:
    pytest.importorskip("playwright")

STICKY = re.compile(r"^pass321_country-us_session-([A-Za-z0-9]{8})_lifetime-10m$")


@pytest.fixture
def browser_scraper(iproyal_env, no_sleep):
    scraper = YelpScraper(
        ProxySessions(iproyal_env()),
        RetryPolicy(sleep=no_sleep, uniform=lambda a, b: a),
        BrowserFetcher(settle_ms=0),
    )
    try:
        yield scraper
    finally:
        scraper.close()


def run(fn, *args, **kwargs):
    from playwright.sync_api import Error

    try:
        return fn(*args, **kwargs)
    except Error as exc:
        if "Executable doesn't exist" in str(exc) and not REQUIRED:
            pytest.skip(f"Chromium for Playwright isn't installed: {str(exc).splitlines()[0]}")
        raise


def page_requests(mock_proxy):
    return [r for r in mock_proxy.seen if "yelp.test" in r["url"]]


def test_search_pages_share_one_browser_context_and_session(mock_proxy, browser_scraper):
    mock_proxy.queue(200, PAGE_1)
    mock_proxy.queue(200, LAST_PAGE)

    businesses = run(browser_scraper.search, SEARCH_URL, max_pages=3)

    assert [b["name"] for b in businesses[:4]] == ["Kissaten HiFi", "Kopê House", "Kopi Kita Coffee", "Binge Coffee House"]
    assert len(businesses) == 8
    seen = page_requests(mock_proxy)
    assert [r["url"] for r in seen] == [SEARCH_URL, PAGE_2_URL]
    ids = {STICKY.match(r["password"]).group(1) for r in seen}
    assert len(ids) == 1
    # Chromium first asked without credentials, got the 407, then sent them.
    assert mock_proxy.challenges >= 1


def test_block_page_gets_a_new_context_and_session(mock_proxy, browser_scraper, no_sleep):
    mock_proxy.queue(403, BLOCK_PAGE)
    mock_proxy.queue(200, LAST_PAGE)

    assert len(run(browser_scraper.search, SEARCH_URL)) == 4

    seen = page_requests(mock_proxy)
    assert len(seen) == 2
    assert STICKY.match(seen[0]["password"]).group(1) != STICKY.match(seen[1]["password"]).group(1)
    assert no_sleep.calls == [10.0]


def test_business_page_in_the_browser_uses_the_rotating_setting(mock_proxy, browser_scraper):
    mock_proxy.queue(200, BUSINESS_PAGE)
    business = run(browser_scraper.business, BUSINESS_URL)
    assert business["phone"] == "(415) 555-0100"
    assert [r["password"] for r in page_requests(mock_proxy)] == ["pass321_country-us"]


def test_playwright_proxy_dict():
    assert playwright_proxy("http://user:pass_country-us@geo.iproyal.com:12321") == {
        "server": "http://geo.iproyal.com:12321",
        "username": "user",
        "password": "pass_country-us",
    }
    assert playwright_proxy("http://10.0.0.1:8080") == {"server": "http://10.0.0.1:8080"}
