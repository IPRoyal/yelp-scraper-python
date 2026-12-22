import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "examples"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mock_proxy import MockProxy  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")

# Plain-HTTP targets, so clients send them to the proxy as-is instead of
# opening a CONNECT tunnel. The mock proxy answers them itself.
BASE = "http://yelp.test"
SEARCH_URL = BASE + "/search?find_desc=coffee&find_loc=San+Francisco%2C+CA"
PAGE_2_URL = SEARCH_URL + "&start=10"
BUSINESS_URL = BASE + "/biz/example-coffee-bar-san-francisco"


def fixture_bytes(name: str) -> bytes:
    with open(os.path.join(FIXTURES, name), "rb") as f:
        return f.read()


def fixture_text(name: str) -> str:
    return fixture_bytes(name).decode("utf-8")


# The captured page links to www.yelp.com; point it at the test host.
PAGE_1 = fixture_bytes("search_page_excerpt.html").replace(b"https://www.yelp.com/search", BASE.encode() + b"/search")
# A last page: no next link, and the pagination block says there's nothing after it.
LAST_PAGE = (
    PAGE_1.replace(b'<link rel="next" href="http://yelp.test/search?find_desc=coffee&find_loc=San+Francisco%2C+CA&start=10">\n', b"")
    .replace(b'"startResult":0', b'"startResult":230')
)
BLOCK_PAGE = fixture_bytes("block_page_403.html")
BUSINESS_PAGE = fixture_bytes("business_page_minimal.html")


@pytest.fixture
def mock_proxy():
    with MockProxy() as proxy:
        yield proxy


@pytest.fixture
def iproyal_env(mock_proxy):
    """IPRoyal-style settings that point at the local mock proxy."""

    def make(**extra):
        env = {
            "IPROYAL_USERNAME": "user123",
            "IPROYAL_PASSWORD": "pass321",
            "IPROYAL_HOST": "127.0.0.1",
            "IPROYAL_PORT": str(mock_proxy.port),
            "IPROYAL_COUNTRY": "us",
        }
        env.update(extra)
        return env

    return make


class RecordingSleep:
    """Records the delays it is asked for instead of waiting."""

    def __init__(self) -> None:
        self.calls = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


@pytest.fixture
def no_sleep():
    return RecordingSleep()
