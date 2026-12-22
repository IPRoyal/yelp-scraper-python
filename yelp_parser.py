"""Parse Yelp search result pages and business pages.

Search pages carry their data as JSON in two script tags, and the parser
reads those instead of the visible HTML (whose class names change often):

- ``<script type="application/json" data-hypernova-key="...GondolaSearch...">``
  holds the page's result list under
  ``legacyProps.searchAppProps.searchPageProps.mainContentComponentsListProps``:
  sponsored and organic sections with a ``bizId`` and rank per result, and a
  ``pagination`` block.
- ``<script type="application/json" data-apollo-state>`` holds the business
  records (``Business:<bizId>``: name, rating, review count, price range) with
  their categories and addresses as separate ``BusinessCategory`` and
  ``BusinessLocation`` entries.

Both were checked against a search page captured on 2026-12-18. If the
result-list JSON is missing, the parser falls back to the page's schema.org
``ItemList`` (name, URL and price range only).

Business pages are read from their schema.org JSON-LD (a ``LocalBusiness``
type such as ``Restaurant`` or ``FoodEstablishment``). Our business-page
capture got a CAPTCHA page, so this part is checked against a hand-built
fixture only (see tests/fixtures/README.md); ``scripts/live_check.py`` checks
it against a live page.

Any field can be missing, so values are read with ``.get()`` and come out as
``None`` when they aren't there.
"""

from __future__ import annotations

import html as html_lib
import json
from dataclasses import dataclass, field
from typing import Any, Iterator, Optional
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

YELP = "https://www.yelp.com"

# Text in the block page Yelp's bot protection (DataDome) sends instead of the
# real page. Both must be present, so a normal page that loads DataDome's
# script isn't taken for a block page.
BLOCK_MARKERS = ("var dd={", "captcha-delivery.com")

SEARCH_FIELDS = [
    "rank",
    "biz_id",
    "alias",
    "name",
    "rating",
    "review_count",
    "price_range",
    "categories",
    "address",
    "city",
    "neighborhoods",
    "phone",
    "is_ad",
    "url",
]

BUSINESS_FIELDS = [
    "alias",
    "url",
    "name",
    "type",
    "phone",
    "street",
    "city",
    "region",
    "postal_code",
    "country",
    "latitude",
    "longitude",
    "rating",
    "review_count",
    "price_range",
    "image_url",
]


class ParseError(ValueError):
    """The page has no Yelp data where the parser expects it."""


@dataclass
class SearchPage:
    businesses: list[dict] = field(default_factory=list)
    next_url: Optional[str] = None
    total_results: Optional[int] = None
    start: Optional[int] = None
    per_page: Optional[int] = None


def is_block_page(html: str) -> bool:
    """True if the HTML is Yelp's block or CAPTCHA page instead of real content."""
    return all(marker in html for marker in BLOCK_MARKERS)


def search_url(query: str, location: str, start: int = 0, base: str = YELP) -> str:
    """Build a Yelp search URL, e.g. coffee near "San Francisco, CA"."""
    params = {"find_desc": query, "find_loc": location}
    if start:
        params["start"] = str(start)
    return f"{base.rstrip('/')}/search?{urlencode(params)}"


def with_start(url: str, start: int) -> str:
    """Return ``url`` with its ``start`` parameter set (Yelp's paging offset)."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "start"]
    if start:
        query.append(("start", str(start)))
    return urlunsplit(parts._replace(query=urlencode(query)))


def _text(value: Any) -> Any:
    """Undo the HTML escaping Yelp leaves in JSON strings ("Coffee &amp; Tea")."""
    return html_lib.unescape(value) if isinstance(value, str) else value


def _dig(data: Any, *keys: str) -> Any:
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _script_json(tag) -> Any:
    """Parse a JSON script body, with or without the ``<!-- -->`` wrapper."""
    text = (tag.string or "").strip()
    if text.startswith("<!--") and text.endswith("-->"):
        text = text[4:-3]
    return json.loads(text)


def _result_list(soup: BeautifulSoup) -> Optional[list]:
    for tag in soup.find_all("script", attrs={"data-hypernova-key": True}):
        try:
            data = _script_json(tag)
        except (json.JSONDecodeError, TypeError):
            continue
        components = _dig(data, "legacyProps", "searchAppProps", "searchPageProps", "mainContentComponentsListProps")
        if isinstance(components, list):
            return components
    return None


def _apollo_state(soup: BeautifulSoup) -> dict:
    tag = soup.find("script", attrs={"data-apollo-state": True})
    if tag is None or not tag.string:
        return {}
    text = tag.string.strip()
    if text.startswith("<!--") and text.endswith("-->"):
        text = text[4:-3]
    try:
        data = json.loads(html_lib.unescape(text))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _ref(state: dict, value: Any) -> dict:
    """Follow an Apollo ``{"__ref": "Type:id"}`` pointer."""
    if isinstance(value, dict) and "__ref" in value:
        return state.get(value["__ref"]) or {}
    return value if isinstance(value, dict) else {}


def _biz_url(page_url: str, business_url: Optional[str], alias: Optional[str]) -> Optional[str]:
    """The business page URL, without tracking parameters."""
    if business_url and business_url.startswith("/biz/"):
        path = _text(business_url).split("?", 1)[0]
        return urljoin(page_url, path)
    if alias:
        return urljoin(page_url, "/biz/" + quote(alias, safe="-"))
    return None


def _business_row(result: dict, state: dict, page_url: str) -> dict:
    biz_id = result.get("bizId")
    card = result.get("searchResultBusiness") or {}
    record = state.get(f"Business:{biz_id}") or {}
    location = _ref(state, record.get("location"))
    address = location.get("address") or {}

    if record.get("categories"):
        categories = [_ref(state, c).get("title") for c in record["categories"]]
    else:
        categories = [c.get("title") for c in card.get("categories") or [] if isinstance(c, dict)]
    categories = [_text(c) for c in categories if c]

    price = _ref(state, record.get("priceRange")).get("display") if record.get("priceRange") else card.get("priceRange")
    neighborhoods = location.get("neighborhoods") or card.get("neighborhoods") or []
    alias = record.get("alias") or card.get("alias")
    is_ad = bool(result.get("isAd") or card.get("isAd"))
    return {
        "rank": result.get("ranking"),
        "biz_id": biz_id,
        "alias": alias,
        "name": _text(record.get("name") or card.get("name")),
        "rating": record.get("rating", card.get("rating")),
        "review_count": record.get("reviewCount", card.get("reviewCount")),
        "price_range": price or None,
        "categories": "; ".join(categories) or None,
        "address": _text(address.get("addressLine1") or card.get("formattedAddress")) or None,
        "city": _text(address.get("city")),
        "neighborhoods": "; ".join(_text(n) for n in neighborhoods) or None,
        "phone": card.get("phone") or None,
        "is_ad": is_ad,
        # Sponsored results link through Yelp's ad redirect; use the plain page.
        "url": _biz_url(page_url, None if is_ad else result.get("businessUrl"), alias),
    }


def _ld_json(soup: BeautifulSoup) -> Iterator[dict]:
    """Yield every JSON-LD object on the page, including those in lists and @graph."""
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except json.JSONDecodeError:
            continue
        stack = [data]
        while stack:
            item = stack.pop(0)
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                yield item
                if isinstance(item.get("@graph"), list):
                    stack.extend(item["@graph"])


def _ld_item_list(soup: BeautifulSoup, page_url: str) -> list[dict]:
    """Fallback: the schema.org ItemList of a search page (name, URL, price range)."""
    for data in _ld_json(soup):
        items = _dig(data, "mainEntity", "itemListElement")
        if data.get("@type") == "SearchResultsPage" and isinstance(items, list):
            rows = []
            for element in items:
                item = element.get("item") or {}
                url = _text(item.get("url"))
                rows.append(
                    dict.fromkeys(SEARCH_FIELDS)
                    | {
                        "rank": element.get("position"),
                        "alias": urlsplit(url).path.rsplit("/", 1)[-1] if url else None,
                        "name": _text(item.get("name")),
                        "price_range": item.get("priceRange"),
                        "is_ad": False,
                        "url": urljoin(page_url, urlsplit(url).path) if url else None,
                    }
                )
            return rows
    return []


def parse_search_page(html: str, page_url: str = YELP + "/search", include_ads: bool = False) -> SearchPage:
    """Return the businesses and the next-page link from a search results page.

    Sponsored results are left out unless ``include_ads`` is True; they come
    with ``is_ad`` set and no rank.
    """
    soup = BeautifulSoup(html, "html.parser")
    components = _result_list(soup)
    page = SearchPage()

    if components is None:
        page.businesses = _ld_item_list(soup, page_url)
        if not page.businesses:
            raise ParseError("no search results JSON (hypernova or schema.org ItemList) on the page")
    else:
        state = _apollo_state(soup)
        for component in components:
            props = component.get("props") or {}
            if component.get("type") == "pagination":
                page.total_results = props.get("totalResults")
                page.per_page = props.get("resultsPerPage")
                page.start = props.get("startResult")
            if component.get("type") != "searchResultSection":
                continue
            for result in props.get("searchResults") or []:
                if not isinstance(result, dict) or not result.get("bizId"):
                    continue
                row = _business_row(result, state, page_url)
                if row["is_ad"] and not include_ads:
                    continue
                page.businesses.append(row)

    link = soup.find("link", rel="next")
    if link and link.get("href"):
        page.next_url = urljoin(page_url, link["href"])
    elif None not in (page.total_results, page.per_page, page.start):
        following = page.start + page.per_page
        if following < page.total_results:
            page.next_url = with_start(page_url, following)
    return page


_BUSINESS_TYPES = ("LocalBusiness", "Restaurant", "FoodEstablishment")


def _is_business(data: dict) -> bool:
    types = data.get("@type")
    types = types if isinstance(types, list) else [types]
    if any(t in _BUSINESS_TYPES for t in types):
        return True
    # Many schema.org LocalBusiness subtypes (CafeOrCoffeeShop, Dentist, ...):
    # accept any typed object with a name and a postal address or rating.
    return bool(types[0]) and "name" in data and ("address" in data or "aggregateRating" in data)


def parse_business_page(html: str, page_url: Optional[str] = None) -> dict:
    """Return the main facts of a business page."""
    soup = BeautifulSoup(html, "html.parser")
    candidates = [d for d in _ld_json(soup) if _is_business(d)]
    # Yelp marks its business entries with an @id ending in "#localbusiness".
    candidates.sort(key=lambda d: not str(d.get("@id", "")).endswith("#localbusiness"))
    business = candidates[0] if candidates else None
    if business is None:
        raise ParseError("no business data (schema.org JSON-LD) on the page")

    address = business.get("address") or {}
    if isinstance(address, list):
        address = address[0] if address else {}
    rating = business.get("aggregateRating") or {}
    geo = business.get("geo") or {}
    image = business.get("image")
    if isinstance(image, list):
        image = image[0] if image else None
    if isinstance(image, dict):
        image = image.get("url") or image.get("contentUrl")
    types = business.get("@type")
    country = address.get("addressCountry")
    if isinstance(country, dict):
        country = country.get("name")

    canonical = soup.find("link", rel="canonical")
    url = _text(business.get("url")) or (canonical.get("href") if canonical else None) or page_url
    alias = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1] if url and "/biz/" in url else None
    return {
        "alias": alias,
        "url": url,
        "name": _text(business.get("name")),
        "type": types[0] if isinstance(types, list) else types,
        "phone": business.get("telephone"),
        "street": _text(address.get("streetAddress")),
        "city": _text(address.get("addressLocality")),
        "region": _text(address.get("addressRegion")),
        "postal_code": address.get("postalCode"),
        "country": country,
        "latitude": geo.get("latitude"),
        "longitude": geo.get("longitude"),
        "rating": _number(rating.get("ratingValue")),
        "review_count": _number(rating.get("reviewCount") or rating.get("ratingCount")),
        "price_range": business.get("priceRange"),
        "image_url": image,
    }


def _number(value: Any) -> Any:
    """JSON-LD numbers are sometimes strings ("4.5"); return a number when they are."""
    if isinstance(value, str):
        try:
            number = float(value)
        except ValueError:
            return value
        return int(number) if number.is_integer() and "." not in value else number
    return value
