"""Fetch Yelp search results and business pages through a proxy.

- One sticky proxy session per search, so the pages of that search go out
  from the same IP. With city targeting, that IP is in the city you set.
- Business pages use the rotating setting: each one opens a new connection
  (or a new browser context), and IPRoyal can hand out a new IP for each.
- A random delay before every request after the first one.
- Retries with exponential backoff on HTTP 403 or 429, Yelp's block or
  CAPTCHA page, or a connection error. Each retry starts a new session: a new
  sticky session ID (so a new IP) and a fresh cookie jar. The scraper never
  answers a CAPTCHA; it reports the block, waits and tries again, then stops.

Two fetchers share that logic: Requests (the default) and headless Chromium
through Playwright (``YelpScraper(..., fetcher=BrowserFetcher())``), for pages
that need JavaScript.

Every wait goes through ``policy.sleep``, so tests can pass a function that
records the delays instead of waiting.
"""

from __future__ import annotations

import logging
import os
import random
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Mapping, Optional, Protocol
from urllib.parse import urljoin

import requests

from proxy_config import new_session_id, proxy_url_from_env, split_proxy_url
from yelp_parser import is_block_page, parse_business_page, parse_search_page

logger = logging.getLogger(__name__)

# Names the tool honestly. Change it with RequestsFetcher(headers=...).
DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; yelp-scraper-python; +https://github.com/IPRoyal/yelp-scraper-python)",
    "Accept-Language": "en-US,en;q=0.9",
}
BLOCK_STATUSES = frozenset({403, 429})


class Blocked(Exception):
    """Yelp refused the request (403, 429 or its block or CAPTCHA page)."""

    def __init__(self, reason: str, status: Optional[int] = None) -> None:
        super().__init__(reason)
        self.status = status


class FetchError(Exception):
    """The page didn't load (connection error, timeout, browser error). Retried."""


class PageError(Exception):
    """Yelp answered with an error that a new IP won't change, such as 404. Not retried."""

    def __init__(self, reason: str, status: Optional[int] = None) -> None:
        super().__init__(reason)
        self.status = status


@dataclass
class RetryPolicy:
    """How long to wait between requests and how to retry.

    The defaults space requests 3 to 8 seconds apart. Retries wait
    ``backoff_base * 2 ** n`` seconds plus up to ``jitter`` seconds, capped at
    ``max_backoff``.
    """

    min_delay: float = 3.0
    max_delay: float = 8.0
    retries: int = 3
    backoff_base: float = 10.0
    max_backoff: float = 120.0
    jitter: float = 3.0
    timeout: float = 30.0
    sleep: Callable[[float], None] = field(default=time.sleep, repr=False)
    uniform: Callable[[float, float], float] = field(default=random.uniform, repr=False)

    def __post_init__(self) -> None:
        if self.min_delay < 0 or self.max_delay < self.min_delay:
            raise ValueError("need 0 <= min_delay <= max_delay")
        if self.retries < 0:
            raise ValueError("retries can't be negative")

    def delay(self) -> float:
        """The random pause between two requests."""
        return self.uniform(self.min_delay, self.max_delay)

    def backoff(self, retry_number: int) -> float:
        """The wait before retry 1, 2, 3, ..."""
        base = min(self.backoff_base * 2 ** (retry_number - 1), self.max_backoff)
        return base + self.uniform(0, self.jitter)


class ProxySessions:
    """Builds the proxy URL for rotating and sticky requests.

    ``rotating()`` has no session in the password, so IPRoyal can pick a new
    IP per connection. ``sticky()`` adds a new 8-character session ID each
    time it's called, so each call means a new IP that then stays for the
    session's lifetime (IPROYAL_LIFETIME, 10m by default). Country, state and
    city targeting apply to both.

    A PROXY_URL override is used as is for both, since its options are
    unknown.
    """

    def __init__(self, env: Optional[Mapping[str, str]] = None, **overrides) -> None:
        self._env = dict(os.environ if env is None else env)
        self._overrides = overrides
        proxy_url_from_env(self._env, **overrides)  # fail early on bad settings

    @property
    def uses_proxy_url(self) -> bool:
        return bool(self._env.get("PROXY_URL", "").strip())

    def rotating(self) -> str:
        return proxy_url_from_env(self._env, **dict(self._overrides, session=None))

    def sticky(self) -> str:
        if self.uses_proxy_url:
            return proxy_url_from_env(self._env)
        lifetime = self._overrides.get("lifetime") or self._env.get("IPROYAL_LIFETIME") or "10m"
        overrides = dict(self._overrides, session=new_session_id(), lifetime=lifetime)
        return proxy_url_from_env(self._env, **overrides)


# ---------------------------------------------------------------- fetchers


class Session(Protocol):
    """One proxy session: one IP (if sticky) and one cookie jar."""

    def get(self, url: str, timeout: float) -> tuple[int, str]: ...

    def close(self) -> None: ...


class RequestsSession:
    def __init__(self, proxy_url: str, headers: Mapping[str, str]) -> None:
        self._session = requests.Session()
        self._session.headers.update(headers)
        self._session.proxies = {"http": proxy_url, "https": proxy_url}

    def get(self, url: str, timeout: float) -> tuple[int, str]:
        try:
            response = self._session.get(url, timeout=timeout)
        except (requests.ConnectionError, requests.Timeout) as exc:
            raise FetchError(f"{type(exc).__name__}: {exc}") from exc
        if "charset" not in response.headers.get("Content-Type", "").lower():
            # Requests falls back to ISO-8859-1 for text/html without a charset;
            # Yelp's pages are UTF-8 (<meta charset="utf-8">).
            response.encoding = "utf-8"
        return response.status_code, response.text

    def close(self) -> None:
        self._session.close()


class RequestsFetcher:
    """Plain HTTP requests with Requests. Fast, no JavaScript."""

    def __init__(self, headers: Optional[Mapping[str, str]] = None) -> None:
        self.headers = dict(headers or DEFAULT_HEADERS)

    def session(self, proxy_url: str) -> RequestsSession:
        return RequestsSession(proxy_url, self.headers)

    def close(self) -> None:
        pass


def playwright_proxy(proxy_url: str) -> dict:
    """http://user:pass@host:port -> {"server": ..., "username": ..., "password": ...}"""
    server, username, password = split_proxy_url(proxy_url)
    proxy = {"server": server}
    if username is not None:
        proxy["username"] = username
        proxy["password"] = password or ""
    return proxy


class BrowserSession:
    def __init__(self, browser, proxy_url: str, settle_ms: int) -> None:
        # A new context has its own proxy credentials and its own cookies.
        self._context = browser.new_context(proxy=playwright_proxy(proxy_url), locale="en-US")
        self._page = self._context.new_page()
        self._settle_ms = settle_ms
        self._closed = False

    def get(self, url: str, timeout: float) -> tuple[int, str]:
        from playwright.sync_api import Error as PlaywrightError

        try:
            response = self._page.goto(url, wait_until="load", timeout=timeout * 1000)
            if self._settle_ms:
                self._page.wait_for_timeout(self._settle_ms)
            return (response.status if response else 0), self._page.content()
        except PlaywrightError as exc:
            raise FetchError(f"browser: {str(exc).splitlines()[0]}") from exc

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._context.close()


class BrowserFetcher:
    """Headless Chromium through Playwright, for pages that need JavaScript.

    One browser for the whole run, one context per proxy session. Needs
    ``pip install -r requirements-browser.txt`` and ``playwright install chromium``.
    """

    def __init__(self, headless: bool = True, settle_ms: int = 2000) -> None:
        self.headless = headless
        self.settle_ms = settle_ms
        self._playwright = None
        self._browser = None

    def session(self, proxy_url: str) -> BrowserSession:
        if self._browser is None:
            from playwright.sync_api import sync_playwright

            self._playwright = sync_playwright().start()
            self._browser = self._playwright.chromium.launch(headless=self.headless)
        return BrowserSession(self._browser, proxy_url, self.settle_ms)

    def close(self) -> None:
        if self._browser is not None:
            self._browser.close()
            self._playwright.stop()
            self._browser = self._playwright = None


# ---------------------------------------------------------------- scraper


class _Pacer:
    """Sleeps a random delay before every request except the first."""

    def __init__(self, policy: RetryPolicy) -> None:
        self.policy = policy
        self._started = False

    def wait(self) -> None:
        if self._started:
            self.policy.sleep(self.policy.delay())
        self._started = True


class YelpScraper:
    def __init__(
        self,
        proxies: ProxySessions,
        policy: Optional[RetryPolicy] = None,
        fetcher: Optional[RequestsFetcher | BrowserFetcher] = None,
    ) -> None:
        self.proxies = proxies
        self.policy = policy or RetryPolicy()
        self.fetcher = fetcher or RequestsFetcher()
        self._pacer = _Pacer(self.policy)

    def close(self) -> None:
        self.fetcher.close()

    def __enter__(self) -> "YelpScraper":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _fetch(self, url: str, new_proxy_url: Callable[[], str], session: Session):
        """GET ``url``, retrying with a new session on a block or fetch error.

        Returns the page HTML and the session that got it, so the caller can
        keep using that session (and its IP) for the next page.
        """
        for attempt in range(self.policy.retries + 1):
            try:
                status, text = session.get(url, self.policy.timeout)
                if status in BLOCK_STATUSES:
                    raise Blocked(f"HTTP {status}", status)
                if is_block_page(text):
                    raise Blocked("block page", status)
                if status >= 400:
                    session.close()
                    raise PageError(f"HTTP {status} on {url}", status)
                return text, session
            except (Blocked, FetchError) as exc:
                session.close()
                if attempt == self.policy.retries:
                    raise
                wait = self.policy.backoff(attempt + 1)
                logger.warning("%s on %s. Retry %d in %.1fs with a new session.", exc, url, attempt + 1, wait)
                self.policy.sleep(wait)
                session = self.fetcher.session(new_proxy_url())
        raise AssertionError("unreachable")

    def search(self, url: str, max_pages: int = 1, include_ads: bool = False) -> list[dict]:
        """Scrape up to ``max_pages`` pages of one search, all through one sticky session."""
        if max_pages < 1:
            raise ValueError("max_pages must be at least 1")
        businesses: list[dict] = []
        session = self.fetcher.session(self.proxies.sticky())
        page_url: Optional[str] = url
        try:
            for page_number in range(1, max_pages + 1):
                self._pacer.wait()
                html, session = self._fetch(page_url, self.proxies.sticky, session)
                page = parse_search_page(html, page_url, include_ads=include_ads)
                businesses.extend(page.businesses)
                logger.info("Page %d: %d businesses", page_number, len(page.businesses))
                if not page.next_url:
                    break
                page_url = urljoin(page_url, page.next_url)
        finally:
            session.close()
        return businesses

    def business(self, url: str) -> dict:
        """Scrape one business page."""
        self._pacer.wait()
        session = self.fetcher.session(self.proxies.rotating())
        try:
            html, session = self._fetch(url, self.proxies.rotating, session)
        finally:
            session.close()
        return parse_business_page(html, url)

    def businesses(self, urls: Iterable[str]) -> list[dict]:
        return [self.business(url) for url in urls]
