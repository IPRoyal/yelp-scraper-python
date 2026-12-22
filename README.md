# Yelp Scraper in Python With City-Targeted Proxies

<a href="https://iproyal.com/residential-proxies/?utm_source=Github&utm_medium=Repo&utm_campaign=repos&utm_content=yelp-scraper-python&utm_term=readme-product"><img width="2180" height="550" alt="IPRoyal residential proxies" src="https://github.com/user-attachments/assets/c857fdbc-882d-4089-af87-cfa93408311d"></a>

[![tests](https://github.com/IPRoyal/yelp-scraper-python/actions/workflows/test.yml/badge.svg)](https://github.com/IPRoyal/yelp-scraper-python/actions/workflows/test.yml)

Scrape Yelp search results and business information using Python's Requests and BeautifulSoup libraries. By default, all traffic is routed through IPRoyal residential proxies, with exit IP addresses in the same city as the one being searched.

It parses the embedded JSON from Yelp's search result page and follows a single search across its pages on a single sticky session. All data is saved to both CSV and JSON files, including name, rating, review count, categories, address, and URL.

Business pages add the phone number, complete address, and latitude and longitude. Each business page is fetched through a new rotating IP from the same city.

The scraper waits some time between requests. If it encounters a 403, 429, or Yelp's block page, it backs off and retries with a new session.

A single configuration option switches the scraper to any other HTTP proxy.

This repo goes with the guide [How to Scrape Yelp Data: A Step-by-Step Tutorial](https://iproyal.com/blog/how-to-scrape-yelp-data/?utm_source=Github&utm_medium=Repo&utm_campaign=repos&utm_content=yelp-scraper-python&utm_term=readme-blog).

## Yelp's terms of service

Yelp's [Terms of Service](https://www.yelp.com/static?country=US&p=tos) cover automated access to the website, which includes web scraping. The [robots.txt](https://www.yelp.com/robots.txt) file specifies which crawlers are allowed and which paths they can visit.

Make sure to review both documents and check that your intended usage is permitted before using this code to scrape Yelp. Yelp's sites for other countries link their own terms.

Yelp has an official way to get structured data about businesses: the [Yelp Places API](https://docs.developer.yelp.com/docs/places-intro) (formerly known as Yelp Fusion). It provides business search, business details, and reviews endpoints.

The Yelp Places API is not free. It has several monthly subscription plans and a 30-day trial.

## Quick start

Python 3.10 or newer.

```bash
git clone https://github.com/IPRoyal/yelp-scraper-python.git
cd yelp-scraper-python
pip install -r requirements.txt
cp .env.example .env        # then add your proxy username and password
python scrape.py --city "San Francisco" search coffee --location "San Francisco, CA" --pages 2
```

The businesses go to `output/search.csv` and `output/search.json`, one row per business. This row comes from the search page we captured on 2026-12-18:

```json
{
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
  "phone": null,
  "is_ad": false,
  "url": "https://www.yelp.com/biz/kissaten-hifi-san-francisco"
}
```

Then scrape business pages for the phone number and the rest of the address:

```bash
python scrape.py --city "San Francisco" business "https://www.yelp.com/biz/kissaten-hifi-san-francisco"
```

| Option | What it does |
|---|---|
| `search coffee --location "Chicago, IL"` | Search Yelp for a term in a place |
| `search URL` | Scrape a Yelp search URL, such as one copied from your browser |
| `--pages 3` | Follow up to 3 result pages of 10 (default 1) |
| `--include-ads` | Keep sponsored results, marked `is_ad` (left out by default) |
| `--site https://www.yelp.ie` | Search another Yelp site (default `www.yelp.com`) |
| `business URL [URL ...]` | Scrape one or more business pages |
| `--country us` | Exit country for this run (overrides `IPROYAL_COUNTRY`) |
| `--city chicago` | Exit city for this run (overrides `IPROYAL_CITY`, needs a country) |
| `--state illinois` | US state for this run (overrides `IPROYAL_STATE`, needs country `us`) |
| `--browser` | Load pages in headless Chromium instead of Requests (see below) |
| `--out output/sf` | Output path without extension; writes `.csv` and `.json` |
| `--retries 3` | Retries per page after a block |
| `--min-delay 3 --max-delay 8` | Random pause between requests, in seconds |
| `-v` | Log each page and retry |

Options that apply to every command go before it: `python scrape.py --city chicago search pizza --location "Chicago, IL"`. To run the guide's search, Dublin on Yelp's Irish site, use `python scrape.py --country ie --city dublin search coffee --location Dublin --site https://www.yelp.ie`.

## Which proxy this uses and why

By default, the scraper is configured to work with [IPRoyal residential proxies](https://iproyal.com/residential-proxies/?utm_source=Github&utm_medium=Repo&utm_campaign=repos&utm_content=yelp-scraper-python&utm_term=readme-product). All three things our scraper needs come through a single endpoint, `geo.iproyal.com`, and all of them are set in the password string ([location docs](https://docs.iproyal.com/proxies/residential/proxy/location), [rotation docs](https://docs.iproyal.com/proxies/residential/proxy/rotation)):

- **City targeting:** `--city` or `IPROYAL_CITY` adds `_city-` to the password, next to the `_country-` the docs ask for, so the exit IP sits in the city you search. City values are lower-case names without spaces, so the scraper sends "San Francisco" as `city-sanfrancisco`. IPRoyal's API lists the codes (`GET /access/countries`).
- **Sticky sessions:** each search gets its own 8-character session ID, so the pages of that search go out from one IP. The session keeps its IP for `IPROYAL_LIFETIME` (10 minutes by default; 1 second to 7 days).
- **Rotation:** business pages use the rotating setting, with no session in the password but the same city. Each business page opens a new connection, and IPRoyal can hand out a new IP for each one.

`proxy_config.py` takes the parameters from `.env` and creates the final password string, so the scraper never sees anything other than the finished proxy URL. In the `.env.example` file, we've set the country to `us` and left the city blank. If the city is not provided, the exit IP could be in any location within the specified country.

## How it works

### The data in the page

Yelp search result pages contain their data within two script tags in JSON format. Our parser ([`yelp_parser.py`](yelp_parser.py)) reads these using BeautifulSoup and the `json` module instead of the rendered HTML:

| What | Where it is |
|---|---|
| The result list, in rank order | `<script data-hypernova-key="…GondolaSearch…">`, under `legacyProps.searchAppProps.searchPageProps.mainContentComponentsListProps`: sections of type `searchResultSection`, each with `searchResults` (`bizId`, `ranking`, `isAd`, `businessUrl`) |
| Name, rating, review count, price range | `<script data-apollo-state>`, the `Business:<bizId>` entry (HTML-escaped JSON) |
| Categories and address | The `BusinessCategory` and `BusinessLocation` entries that the business entry points to |
| Next page | `<link rel="next">`, or the `pagination` block (`totalResults`, `resultsPerPage`, `startResult`) |
| Business pages | The schema.org JSON-LD object for the business (`address`, `telephone`, `aggregateRating`, `geo`) |

All search paths are taken from the page captured on 2026-12-18.

If the results list is not found, the parser falls back to the schema.org `ItemList` on the page. It's less informative, as it only includes the name, URL, and price range.

Our attempt at capturing a business page resulted in a CAPTCHA page, so the business page parser was tested against a hand-built page, and `scripts/live_check.py` checks it against a live one.

Yelp's search data has no phone numbers for organic results, so for those the `phone` field is always empty. Sponsored results and business pages do include phone numbers.

Any other field may also be missing, so all fields are read with the `.get()` method. Missing values come out as empty strings in the CSV file and `null` in the JSON file.

### Search fields

`rank`, `biz_id`, `alias`, `name`, `rating`, `review_count`, `price_range`, `categories`, `address`, `city`, `neighborhoods`, `phone`, `is_ad`, `url`

### Business fields

`alias`, `url`, `name`, `type`, `phone`, `street`, `city`, `region`, `postal_code`, `country`, `latitude`, `longitude`, `rating`, `review_count`, `price_range`, `image_url`

### Delays and retries

[`yelp_scraper.py`](yelp_scraper.py) handles the requests:

- **A pause before every request** after the first, 3 to 8 seconds at random.
- **A retry on a block:** HTTP 403 or 429, a page with the markers of Yelp's block page (checked whatever the status code), or a connection error or timeout. Other errors, such as a 404, stop at once.
- **Backoff:** 10, 20, 40 seconds, and so on, plus up to 3 seconds at random, capped at 120 seconds. Three retries by default, then it stops with an error.
- **A new session for each retry:** a new sticky session ID (so a new IP) and a fresh cookie jar. On a search, the pages after the retry stay on the new session.

Please note that the scraper will not solve any CAPTCHAs. In other words, if a CAPTCHA appears, it's considered a block.

If the scraper keeps failing after retries, you should consider slowing down or stopping. You should also recheck Yelp's terms of service.

### Requests or a browser

Yelp uses DataDome's bot protection. When we made a simple request from our own IP address (without a proxy) on 2026-12-18, DataDome returned its 403 block page for a search.

Opening the same page in a regular desktop web browser worked fine, but we received a CAPTCHA page when opening the first business page.

Our scraper has two fetchers, Requests and `--browser`, and both share the same logic for sessions, delays, retries, and block checks. By default, we use Requests, as it's the fastest option.

`--browser` makes the scraper load every page in headless Chromium through Playwright. It's useful if some pages require JavaScript rendering, similar to the guide's Selenium fallback:

```bash
pip install -r requirements-browser.txt
playwright install chromium
python scrape.py --browser --city "San Francisco" search coffee --location "San Francisco, CA"
```

Each proxy session has its own browser context, where the proxy's username and password are set, with its own cookie jar.

We have not measured how often Yelp returns its pages instead of the block page with either fetcher. The live check shows which fetcher was able to get a page.

### In your own code

```python
from output import write_csv
from yelp_parser import SEARCH_FIELDS, search_url
from yelp_scraper import ProxySessions, RetryPolicy, YelpScraper

with YelpScraper(ProxySessions(country="us", city="chicago"), RetryPolicy(retries=2)) as scraper:
    businesses = scraper.search(search_url("pizza", "Chicago, IL"), max_pages=2)
    details = scraper.businesses(item["url"] for item in businesses[:3])
write_csv(businesses, "output/chicago.csv", SEARCH_FIELDS)
```

`ProxySessions()` with no arguments takes everything from `.env`. Pass `fetcher=BrowserFetcher()` to `YelpScraper` for the browser.

## Examples

| Script | What it does |
|---|---|
| [`search_example.py`](examples/search_example.py) | Two pages of a coffee search in San Francisco on one sticky San Francisco session, saved to CSV and JSON |
| [`business_example.py`](examples/business_example.py) | The details of business pages (pass URLs, or it takes the top three results of a Chicago search), each on a rotating Chicago IP |
| [`city_targeting.py`](examples/city_targeting.py) | Prints the exit city for San Francisco, Chicago, and Dublin, using [ipinfo.io](https://ipinfo.io/). It doesn't touch Yelp. |

## Changes from the guide's code

- The guide finds business names by CSS class (`css-1x1e1r2` on `h3` in one snippet, `y-css-1x1e1r2` on `a` in the next). The scraper reads the JSON in the page instead, which also gives the rating, review count, categories, and address.
- The guide's Selenium fallback is a Playwright fallback here (`--browser`). The guide's browser runs without a proxy; here each browser context gets the proxy server, username, and password, which Playwright takes as settings.
- The guide searches yelp.ie for Dublin; the defaults use yelp.com, and `--site https://www.yelp.ie` runs the guide's search. The page layout was checked on yelp.com only.
- The scraper follows the next-page link from the page itself and can leave out sponsored results.
- Results go to CSV and JSON with the standard library, so pandas isn't needed. Load the CSV into pandas if you want a DataFrame.
- Every request goes through a proxy with a timeout, pauses, retries, and a User-Agent that names the tool, and errors exit with a message and a non-zero code instead of an empty result.

## Using another proxy

Set `PROXY_URL` in `.env` and the scraper uses it for every request instead of the IPRoyal settings:

```bash
PROXY_URL=http://user:pass@proxy.example.com:8080
```

Since sessions and targeting are password options in IPRoyal, using `PROXY_URL` means all requests go through the provided URL without any modifications. A retry still creates a new connection and a new cookie jar.

The scraper uses the HTTP port for the connection. If you want to use SOCKS5 with the Requests library, set `IPROYAL_SCHEME=socks5` and install `requests[socks]`.

The `--browser` fetcher has only been tested with the HTTP port.

## Tests

```bash
pip install -r requirements-dev.txt
playwright install chromium
pytest
```

All 74 tests run offline, without a proxy account or an internet connection. A local mock proxy requests credentials, records what the scraper sends, and returns saved pages. This allows us to test the following:

- the parser reads the captured search page, the hand-built business page, sponsored results, the fallback list, and missing fields
- the pages of one search share one sticky session, each search gets a new one, and business pages rotate in the same city
- 403, 429, and the block page lead to a backoff and a new session, and the scraper stops after the last retry
- city targeting, `PROXY_URL`, and the CLI's CSV and JSON output work
- the `--browser` fetcher does the same in headless Chromium, with one context per session

[`tests/fixtures/README.md`](tests/fixtures/README.md) explains the source of each saved page and which one was created by hand.

If Playwright or its Chromium isn't installed, the browser tests are skipped.

All of the tests also run on every push to the repository through the [`test.yml`](.github/workflows/test.yml) workflow, where the browser tests are required to pass.

Live tests run through IPRoyal. They verify that `city-sanfrancisco` exits in San Francisco and `city-dublin` in Dublin, that a sticky session keeps the same IP address, and that both parsers can read live Yelp search and business pages with each fetcher:

```bash
python scripts/live_check.py
```

On GitHub it runs by hand from the Actions tab ([`live-check.yml`](.github/workflows/live-check.yml)) with the `IPROYAL_USERNAME` and `IPROYAL_PASSWORD` secrets.

## Project layout

```
scrape.py               command line: search or business, CSV and JSON out
yelp_scraper.py         sticky sessions per search, delays, retries, Requests and browser fetchers
yelp_parser.py          reads the search page JSON and the business page JSON-LD
output.py               CSV and JSON writers
proxy_config.py         builds the proxy URL from .env (IPRoyal options or PROXY_URL)
examples/               search, business page and city targeting scripts
scripts/live_check.py   live run through IPRoyal
tests/                  offline tests with a local mock proxy and saved pages
```

## Read the full guide

The guide also discusses the types of data available on Yelp, the legal questions around scraping the website, popular libraries used for the task, and practices for scraping large amounts of data: [How to Scrape Yelp Data: A Step-by-Step Tutorial](https://iproyal.com/blog/how-to-scrape-yelp-data/?utm_source=Github&utm_medium=Repo&utm_campaign=repos&utm_content=yelp-scraper-python&utm_term=readme-blog).

## License

[MIT](LICENSE)
