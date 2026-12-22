"""The parsers, on the captured search page, the hand-built business page and the block page."""

import re

import pytest

from conftest import BASE, SEARCH_URL, fixture_text
from yelp_parser import (
    BUSINESS_FIELDS,
    SEARCH_FIELDS,
    ParseError,
    is_block_page,
    parse_business_page,
    parse_search_page,
    search_url,
    with_start,
)

SEARCH = fixture_text("search_page_excerpt.html")
BUSINESS = fixture_text("business_page_minimal.html")
BLOCK = fixture_text("block_page_403.html")
YELP_SEARCH = "https://www.yelp.com/search?find_desc=coffee&find_loc=San+Francisco%2C+CA"


def test_search_page_organic_results_in_rank_order():
    page = parse_search_page(SEARCH, YELP_SEARCH)
    assert [b["name"] for b in page.businesses] == ["Kissaten HiFi", "Kopê House", "Kopi Kita Coffee", "Binge Coffee House"]
    assert [b["rank"] for b in page.businesses] == [1, 2, 3, 4]
    assert not any(b["is_ad"] for b in page.businesses)


def test_search_page_fields_come_from_the_business_records():
    first = parse_search_page(SEARCH, YELP_SEARCH).businesses[0]
    assert list(first) == SEARCH_FIELDS
    assert first == {
        "rank": 1,
        "biz_id": "ktS5bSngkZWsrqdULGZlrQ",
        "alias": "kissaten-hifi-san-francisco",
        "name": "Kissaten HiFi",
        "rating": 4.3,
        "review_count": 262,
        "price_range": "$",
        "categories": "Cafes; Coffee & Tea; Tea Rooms",
        "address": "189 6th Ave",
        "city": "San Francisco",
        "neighborhoods": "Inner Richmond",
        "phone": None,  # organic results carry no phone number on the search page
        "is_ad": False,
        "url": "https://www.yelp.com/biz/kissaten-hifi-san-francisco",
    }


def test_missing_price_range_comes_out_empty():
    kope = parse_search_page(SEARCH, YELP_SEARCH).businesses[1]
    assert kope["price_range"] is None
    assert kope["categories"] == "Coffee & Tea; Venues & Event Spaces"
    # The URL keeps Yelp's own percent-encoding of the alias.
    assert kope["url"] == "https://www.yelp.com/biz/kop%C3%AA-house-san-francisco"


def test_sponsored_results_on_request():
    page = parse_search_page(SEARCH, YELP_SEARCH, include_ads=True)
    ad = page.businesses[0]
    assert len(page.businesses) == 5
    assert ad["is_ad"] is True and ad["rank"] is None
    assert ad["name"] == "Bluestone Lane Theatre District Coffee Shop"
    assert ad["phone"] == "(718) 374-6858"
    assert ad["categories"] == "Coffee & Tea; Breakfast & Brunch"
    # The plain business page, not the ad redirect.
    assert ad["url"] == "https://www.yelp.com/biz/bluestone-lane-hotel-emblem-san-francisco"


def test_pagination():
    page = parse_search_page(SEARCH, YELP_SEARCH)
    assert (page.total_results, page.per_page, page.start) == (240, 10, 0)
    assert page.next_url == YELP_SEARCH + "&start=10"


def test_next_page_from_the_pagination_block_when_the_link_is_missing():
    html = re.sub(r'<link rel="next"[^>]*>', "", SEARCH)
    assert parse_search_page(html, YELP_SEARCH).next_url == YELP_SEARCH + "&start=10"
    last = html.replace('"startResult":0', '"startResult":230')
    assert parse_search_page(last, YELP_SEARCH).next_url is None


def test_business_urls_follow_the_page_host():
    page = parse_search_page(SEARCH.replace("https://www.yelp.com/search", BASE + "/search"), SEARCH_URL)
    assert page.businesses[0]["url"] == BASE + "/biz/kissaten-hifi-san-francisco"


def test_falls_back_to_the_schema_org_item_list():
    html = re.sub(r'<script type="application/json" data-hypernova-key.*?</script>', "", SEARCH, flags=re.S)
    page = parse_search_page(html, YELP_SEARCH)
    assert [b["name"] for b in page.businesses] == ["Kissaten HiFi", "Kopê House", "Kopi Kita Coffee", "Binge Coffee House"]
    assert page.businesses[2]["price_range"] == "$$"
    assert page.businesses[0]["url"] == "https://www.yelp.com/biz/kissaten-hifi-san-francisco"
    assert page.businesses[0]["rating"] is None  # not in the ItemList


def test_search_page_without_data_is_a_parse_error():
    with pytest.raises(ParseError):
        parse_search_page("<html><body>nothing here</body></html>")


def test_business_page():
    business = parse_business_page(BUSINESS)
    assert list(business) == BUSINESS_FIELDS
    assert business == {
        "alias": "example-coffee-bar-san-francisco",
        "url": "https://www.yelp.com/biz/example-coffee-bar-san-francisco",
        "name": "Example Coffee & Tea Bar",
        "type": "FoodEstablishment",
        "phone": "(415) 555-0100",
        "street": "100 Example St",
        "city": "San Francisco",
        "region": "CA",
        "postal_code": "94103",
        "country": "US",
        "latitude": 37.7749,
        "longitude": -122.4194,
        "rating": 4.5,
        "review_count": 128,
        "price_range": "$$",
        "image_url": "https://example.com/photos/example-coffee-bar.jpg",
    }


def test_business_page_missing_fields_are_none():
    html = re.sub(r',"telephone":"[^"]*"', "", BUSINESS)
    html = re.sub(r',"aggregateRating":\{[^}]*\}', "", html)
    business = parse_business_page(html)
    assert business["phone"] is None
    assert business["rating"] is None and business["review_count"] is None
    assert business["name"] == "Example Coffee & Tea Bar"


def test_business_page_other_local_business_types():
    html = BUSINESS.replace('"@type":"FoodEstablishment"', '"@type":"Dentist"')
    assert parse_business_page(html)["type"] == "Dentist"


def test_business_page_without_data_is_a_parse_error():
    with pytest.raises(ParseError):
        parse_business_page(SEARCH.split("<script type=\"application/ld+json\">")[0] + "</head></html>")


def test_block_page_is_recognised():
    assert is_block_page(BLOCK)
    assert not is_block_page(SEARCH)
    assert not is_block_page(BUSINESS)
    # A page that only loads DataDome's script isn't a block page.
    assert not is_block_page(SEARCH + '<script src="https://ct.captcha-delivery.com/c.js"></script>')


def test_search_url():
    assert search_url("coffee", "San Francisco, CA") == YELP_SEARCH
    assert search_url("pizza", "Dublin", base="https://www.yelp.ie") == "https://www.yelp.ie/search?find_desc=pizza&find_loc=Dublin"
    assert with_start(YELP_SEARCH + "&start=10", 20) == YELP_SEARCH + "&start=20"
    assert with_start(YELP_SEARCH + "&start=10", 0) == YELP_SEARCH
