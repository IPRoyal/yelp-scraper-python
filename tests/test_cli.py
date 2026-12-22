"""The command line: CSV and JSON output, targeting flags, exit codes."""

import csv
import json

import pytest

from conftest import BLOCK_PAGE, BUSINESS_PAGE, BUSINESS_URL, LAST_PAGE, SEARCH_URL
from scrape import main
from yelp_parser import BUSINESS_FIELDS, SEARCH_FIELDS
from yelp_scraper import RetryPolicy


def fast(no_sleep, retries=3):
    return RetryPolicy(retries=retries, sleep=no_sleep, uniform=lambda a, b: a)


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_search_writes_csv_and_json(mock_proxy, iproyal_env, no_sleep, tmp_path, capsys):
    mock_proxy.queue(200, LAST_PAGE)
    out = tmp_path / "results" / "sf"

    code = main(["--out", str(out), "search", SEARCH_URL], env=iproyal_env(), policy=fast(no_sleep))

    assert code == 0
    assert "Saved 4 rows" in capsys.readouterr().out
    rows = read_csv(f"{out}.csv")
    assert list(rows[0]) == SEARCH_FIELDS
    assert rows[0]["name"] == "Kissaten HiFi"
    assert rows[0]["review_count"] == "262"
    assert rows[1]["price_range"] == ""  # missing in the capture
    data = json.loads((tmp_path / "results" / "sf.json").read_text(encoding="utf-8"))
    assert len(data) == 4
    assert data[1]["name"] == "Kopê House"
    assert data[1]["price_range"] is None


def test_query_and_location_build_the_search_url(mock_proxy, iproyal_env, no_sleep, tmp_path):
    mock_proxy.queue(200, LAST_PAGE)
    argv = ["--out", str(tmp_path / "x"), "search", "coffee", "--location", "Austin, TX", "--site", "http://yelp.test"]
    main(argv, env=iproyal_env(), policy=fast(no_sleep))
    assert mock_proxy.seen[0]["url"] == "http://yelp.test/search?find_desc=coffee&find_loc=Austin%2C+TX"


def test_search_without_location_is_a_usage_error(iproyal_env, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["search", "coffee"], env=iproyal_env())
    assert exc.value.code == 2
    assert "--location" in capsys.readouterr().err


def test_include_ads_flag(mock_proxy, iproyal_env, no_sleep, tmp_path):
    mock_proxy.queue(200, LAST_PAGE)
    out = tmp_path / "ads"
    main(["--out", str(out), "search", SEARCH_URL, "--include-ads"], env=iproyal_env(), policy=fast(no_sleep))
    rows = read_csv(f"{out}.csv")
    assert len(rows) == 5
    assert rows[0]["is_ad"] == "True"


def test_country_and_city_flags(mock_proxy, iproyal_env, no_sleep, tmp_path):
    mock_proxy.queue(200, LAST_PAGE)
    env = iproyal_env(IPROYAL_COUNTRY="")
    main(["--country", "us", "--city", "Chicago", "--out", str(tmp_path / "x"), "search", SEARCH_URL], env=env, policy=fast(no_sleep))
    assert mock_proxy.seen[0]["password"].startswith("pass321_country-us_city-chicago_session-")


def test_business_command(mock_proxy, iproyal_env, no_sleep, tmp_path):
    mock_proxy.queue(200, BUSINESS_PAGE)
    out = tmp_path / "businesses"
    assert main(["--out", str(out), "business", BUSINESS_URL], env=iproyal_env(), policy=fast(no_sleep)) == 0
    rows = read_csv(f"{out}.csv")
    assert list(rows[0]) == BUSINESS_FIELDS
    assert rows[0]["phone"] == "(415) 555-0100"


def test_blocked_exits_with_1(mock_proxy, iproyal_env, no_sleep, tmp_path, capsys):
    for _ in range(2):
        mock_proxy.queue(403, BLOCK_PAGE)
    code = main(["--out", str(tmp_path / "x"), "search", SEARCH_URL], env=iproyal_env(), policy=fast(no_sleep, retries=1))
    assert code == 1
    assert "refused" in capsys.readouterr().err
    assert not (tmp_path / "x.csv").exists()


def test_city_without_country_exits_with_2(iproyal_env, tmp_path, capsys):
    env = iproyal_env(IPROYAL_COUNTRY="")
    assert main(["--city", "chicago", "--out", str(tmp_path / "x"), "search", SEARCH_URL], env=env) == 2
    assert "city targeting needs a country" in capsys.readouterr().err


def test_missing_credentials_exit_with_2(tmp_path, capsys):
    assert main(["--out", str(tmp_path / "x"), "search", SEARCH_URL], env={}) == 2
    assert "IPROYAL_USERNAME" in capsys.readouterr().err
