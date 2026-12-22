"""Sticky sessions, city targeting, pacing and retries, through the local mock proxy."""

import re

import pytest

from conftest import BLOCK_PAGE, BUSINESS_PAGE, BUSINESS_URL, LAST_PAGE, PAGE_1, PAGE_2_URL, SEARCH_URL
from yelp_scraper import DEFAULT_HEADERS, Blocked, PageError, ProxySessions, RetryPolicy, YelpScraper

STICKY = re.compile(r"^pass321_country-us(?:_city-[a-z]+)?_session-([A-Za-z0-9]{8})_lifetime-10m$")


def policy(sleep, **kwargs):
    # uniform() returns the lower bound, so delays are predictable.
    return RetryPolicy(sleep=sleep, uniform=lambda low, high: low, **kwargs)


def session_id(record):
    match = STICKY.match(record["password"])
    assert match, record["password"]
    return match.group(1)


def test_pages_of_one_search_share_one_sticky_session(mock_proxy, iproyal_env, no_sleep):
    mock_proxy.queue(200, PAGE_1)
    mock_proxy.queue(200, LAST_PAGE)
    scraper = YelpScraper(ProxySessions(iproyal_env()), policy(no_sleep))

    businesses = scraper.search(SEARCH_URL, max_pages=5)

    assert len(businesses) == 8
    assert [r["url"] for r in mock_proxy.seen] == [SEARCH_URL, PAGE_2_URL]
    assert session_id(mock_proxy.seen[0]) == session_id(mock_proxy.seen[1])
    assert no_sleep.calls == [3.0]  # one pause, before page 2


def test_max_pages_stops_paging(mock_proxy, iproyal_env, no_sleep):
    mock_proxy.queue(200, PAGE_1)
    scraper = YelpScraper(ProxySessions(iproyal_env()), policy(no_sleep))
    assert len(scraper.search(SEARCH_URL, max_pages=1)) == 4
    assert len(mock_proxy.seen) == 1


def test_each_search_gets_its_own_session(mock_proxy, iproyal_env, no_sleep):
    mock_proxy.queue(200, LAST_PAGE)
    mock_proxy.queue(200, LAST_PAGE)
    scraper = YelpScraper(ProxySessions(iproyal_env()), policy(no_sleep))
    scraper.search(SEARCH_URL)
    scraper.search(SEARCH_URL)
    assert session_id(mock_proxy.seen[0]) != session_id(mock_proxy.seen[1])


def test_city_targeting_goes_into_the_password(mock_proxy, iproyal_env, no_sleep):
    mock_proxy.queue(200, LAST_PAGE)
    mock_proxy.queue(200, BUSINESS_PAGE)
    scraper = YelpScraper(ProxySessions(iproyal_env(IPROYAL_CITY="San Francisco")), policy(no_sleep))
    scraper.search(SEARCH_URL)
    scraper.business(BUSINESS_URL)
    search, business = mock_proxy.seen
    assert re.match(r"^pass321_country-us_city-sanfrancisco_session-[A-Za-z0-9]{8}_lifetime-10m$", search["password"])
    # Business pages rotate, in the same city.
    assert business["password"] == "pass321_country-us_city-sanfrancisco"


def test_403_retries_with_a_new_session(mock_proxy, iproyal_env, no_sleep):
    mock_proxy.queue(403, BLOCK_PAGE)
    mock_proxy.queue(200, LAST_PAGE)
    scraper = YelpScraper(ProxySessions(iproyal_env()), policy(no_sleep))

    assert len(scraper.search(SEARCH_URL)) == 4
    assert len(mock_proxy.seen) == 2
    assert session_id(mock_proxy.seen[0]) != session_id(mock_proxy.seen[1])
    assert no_sleep.calls == [10.0]  # the first backoff


def test_block_page_with_200_also_retries(mock_proxy, iproyal_env, no_sleep):
    mock_proxy.queue(200, BLOCK_PAGE)
    mock_proxy.queue(200, LAST_PAGE)
    scraper = YelpScraper(ProxySessions(iproyal_env()), policy(no_sleep))
    assert len(scraper.search(SEARCH_URL)) == 4
    assert len(mock_proxy.seen) == 2


def test_429_on_page_two_keeps_paging_on_the_new_session(mock_proxy, iproyal_env, no_sleep):
    mock_proxy.queue(200, PAGE_1)
    mock_proxy.queue(429, b"")
    mock_proxy.queue(200, LAST_PAGE)
    scraper = YelpScraper(ProxySessions(iproyal_env()), policy(no_sleep))

    assert len(scraper.search(SEARCH_URL, max_pages=3)) == 8
    first, blocked, retried = (session_id(r) for r in mock_proxy.seen)
    assert first == blocked != retried
    assert mock_proxy.seen[2]["url"] == PAGE_2_URL
    assert no_sleep.calls == [3.0, 10.0]  # pause before page 2, then one backoff


def test_gives_up_after_the_last_retry(mock_proxy, iproyal_env, no_sleep):
    for _ in range(3):
        mock_proxy.queue(403, BLOCK_PAGE)
    scraper = YelpScraper(ProxySessions(iproyal_env()), policy(no_sleep, retries=2))
    with pytest.raises(Blocked) as exc:
        scraper.search(SEARCH_URL)
    assert exc.value.status == 403
    assert len(mock_proxy.seen) == 3
    assert no_sleep.calls == [10.0, 20.0]
    assert len({session_id(r) for r in mock_proxy.seen}) == 3


def test_404_is_not_retried(mock_proxy, iproyal_env, no_sleep):
    mock_proxy.queue(404, b"not found")
    scraper = YelpScraper(ProxySessions(iproyal_env()), policy(no_sleep))
    with pytest.raises(PageError) as exc:
        scraper.business(BUSINESS_URL)
    assert exc.value.status == 404
    assert len(mock_proxy.seen) == 1
    assert no_sleep.calls == []


def test_cookies_stay_within_a_session_and_reset_on_retry(mock_proxy, iproyal_env, no_sleep):
    mock_proxy.queue(200, PAGE_1, headers={"Set-Cookie": "visit=1; Path=/"})
    mock_proxy.queue(403, b"", headers={"Set-Cookie": "flag=1; Path=/"})
    mock_proxy.queue(200, LAST_PAGE)
    scraper = YelpScraper(ProxySessions(iproyal_env()), policy(no_sleep))
    scraper.search(SEARCH_URL, max_pages=2)
    assert [r["cookie"] for r in mock_proxy.seen] == [None, "visit=1", None]


def test_business_uses_the_rotating_setting(mock_proxy, iproyal_env, no_sleep):
    mock_proxy.queue(403, BLOCK_PAGE)
    mock_proxy.queue(200, BUSINESS_PAGE)
    scraper = YelpScraper(ProxySessions(iproyal_env()), policy(no_sleep))

    business = scraper.business(BUSINESS_URL)

    assert business["name"] == "Example Coffee & Tea Bar"
    # No session in the password: IPRoyal can pick a new IP per connection.
    assert [r["password"] for r in mock_proxy.seen] == ["pass321_country-us"] * 2
    assert [r["url"] for r in mock_proxy.seen] == [BUSINESS_URL] * 2


def test_pause_between_businesses(mock_proxy, iproyal_env, no_sleep):
    for _ in range(3):
        mock_proxy.queue(200, BUSINESS_PAGE)
    scraper = YelpScraper(ProxySessions(iproyal_env()), RetryPolicy(min_delay=3, max_delay=8, sleep=no_sleep))
    assert len(scraper.businesses([BUSINESS_URL] * 3)) == 3
    assert len(no_sleep.calls) == 2
    assert all(3 <= d <= 8 for d in no_sleep.calls)


def test_proxy_url_override_is_used_as_is(mock_proxy, no_sleep):
    mock_proxy.queue(403, b"")
    mock_proxy.queue(200, LAST_PAGE)
    env = {"PROXY_URL": mock_proxy.url("other", "secret")}
    YelpScraper(ProxySessions(env), policy(no_sleep)).search(SEARCH_URL)
    assert [(r["username"], r["password"]) for r in mock_proxy.seen] == [("other", "secret")] * 2


def test_sends_the_default_headers(mock_proxy, iproyal_env, no_sleep):
    mock_proxy.queue(200, LAST_PAGE)
    YelpScraper(ProxySessions(iproyal_env()), policy(no_sleep)).search(SEARCH_URL)
    assert mock_proxy.seen[0]["user_agent"] == DEFAULT_HEADERS["User-Agent"]
    assert "yelp-scraper-python" in DEFAULT_HEADERS["User-Agent"]


def test_backoff_doubles_and_caps():
    pol = RetryPolicy(backoff_base=10, max_backoff=60, jitter=0, uniform=lambda a, b: a)
    assert [pol.backoff(n) for n in (1, 2, 3, 4, 5)] == [10, 20, 40, 60, 60]


def test_bad_settings_are_rejected():
    with pytest.raises(ValueError):
        RetryPolicy(min_delay=5, max_delay=2)
    with pytest.raises(ValueError):
        YelpScraper(ProxySessions({"PROXY_URL": "http://u:p@127.0.0.1:1"})).search(SEARCH_URL, max_pages=0)
