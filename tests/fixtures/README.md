# Test fixtures

Captured on 2026-12-18:

- `block_page_403.html`: `GET https://www.yelp.com/search?find_desc=coffee&find_loc=San+Francisco%2C+CA` with a plain request (curl, no proxy, User-Agent `Mozilla/5.0 (compatible; yelp-scraper-python; +https://github.com/IPRoyal/yelp-scraper-python)`). Yelp answered with HTTP 403, the headers `Server: DataDome` and `X-DataDome: protected`, and this page. Four values in its inline `dd` object (`cid`, `hsh`, `e` and `cookie`, per-visitor tokens) are replaced with `REDACTED`; the rest is unchanged. The retry tests use it as the block page.
- `search_page_excerpt.html`: the same URL, opened in a regular browser, where it loaded. An excerpt of the page's three data scripts, with the values as captured:
  - the result list (`<script data-hypernova-key="...GondolaSearch...">`): the "Sponsored Results" label, the sponsored section with its first result, the organic section label, the organic section with its first 4 of 10 results, and the `pagination` block. Each result keeps `bizId`, `searchResultBusiness` (trimmed to the fields the parser reads), `ranking`, `isAd` and `businessUrl`. Every other component and key is left out, including the request headers and cookies the page carries.
  - the business records (`<script data-apollo-state>`): the `Business`, `BusinessCategory` and `BusinessLocation` entries of those 5 businesses, trimmed to the keys the parser reads plus `alternateNames`; still HTML-escaped as on the page.
  - the schema.org `SearchResultsPage` JSON-LD: its first 4 `ItemList` entries, without their `image` objects (which name the photo uploaders) and without the `hasPart`, `breadcrumb` and `isPartOf` keys.
  - the `<link rel="canonical">` and `<link rel="next">` tags.

  The HTML around the scripts is a minimal wrapper. On the full page, the organic section held 10 results, the pagination block said 240 results at 10 per page, and the page also had two `themedAds` carousels, which the parser skips.

Hand-built:

- `business_page_minimal.html`: not a capture. Opening a business page (`https://www.yelp.com/biz/kissaten-hifi-san-francisco`) in the same browser on 2026-12-18 got a CAPTCHA page (HTTP 403), so there's no real business page to test against, and no more Yelp pages were loaded. This page follows the schema.org layout the parser reads (a `FoodEstablishment` JSON-LD object with `address`, `telephone`, `aggregateRating`, `priceRange`, `geo` and `image`, as the field names are defined on schema.org), with a made-up business, a 555 phone number and an example.com image. The `@id` ending in `#localbusiness` matches the entries on the captured search page. Run `python scripts/live_check.py` to check the business parser against a live page through your proxy.
