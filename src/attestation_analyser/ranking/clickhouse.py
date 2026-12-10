import datetime as dt

import requests_cache
from dateutil.relativedelta import relativedelta

from attestation_analyser.log import log
from attestation_analyser.model import Ecosystem, Ranking

CLICKHOUSE_URL = "https://sql-clickhouse.clickhouse.com"
CLICKHOUSE_QUERY_PARAMS = {"user": "demo", "default_format": "JSON"}

session = requests_cache.CachedSession(
    allowable_methods=["GET", "POST"], expire_after=dt.timedelta(days=3)
)


def _query(query: str):
    """Fetch result set or raise on error."""
    res = session.post(CLICKHOUSE_URL, params=CLICKHOUSE_QUERY_PARAMS, data=query)
    res.raise_for_status()
    # TODO: Make error handling more graceful
    log.debug(f'Fetched clickhouse query "{query}" (cached={res.from_cache})')
    return res.json()["data"]


def fetch_pypi_ranking(n: int):
    """Download ranking of top-n Python projects with most downloads from PyPI last month."""
    # TODO: Clickhouse limits requests to 10K, if we ever want to support more we have to collect the results with LIMIT + OFFSET
    if n > 10_000:
        raise ValueError("n currently limited to 10000 for PyPI and RubyGems")

    today = dt.date.today()
    last_months_first = today.replace(day=1) - relativedelta(months=1)

    data = _query(
        "SELECT project, sum(count) AS download_count FROM pypi.pypi_downloads_per_month "
        f"WHERE month = '{last_months_first}' "
        f"GROUP BY project ORDER BY download_count DESC LIMIT {n}"
    )

    return Ranking(
        ecosystem=Ecosystem.pypi,
        timestamp=dt.datetime.now(),
        criterion="Packages with the most downloads from PyPI last month",
        source="PyPI via Clickhouse",
        ranking=[(package["project"], package["download_count"]) for package in data],
    )


def fetch_rubygems_ranking(n: int):
    """Download ranking of top-n Ruby gems with most downloads from RubyGems last month."""
    # TODO: Clickhouse limits requests to 10K, if we ever want to support more we have to collect the results with LIMIT + OFFSET
    if n > 10_000:
        raise ValueError("n currently limited to 10000 for PyPI and RubyGems")

    today = dt.date.today()
    last_months_first = today.replace(day=1) - relativedelta(months=1)
    this_months_first = today.replace(day=1)

    data = _query(
        "SELECT gem, sum(count) as download_count FROM rubygems.downloads_per_day "
        f"WHERE date >= '{last_months_first}' AND date < '{this_months_first}' "
        f"GROUP BY gem ORDER BY download_count DESC LIMIT {n}"
    )

    return Ranking(
        ecosystem=Ecosystem.rubygems,
        timestamp=dt.datetime.now(),
        criterion="Gems with the most downloads from RubyGems last month",
        source="RubyGems via Clickhouse",
        ranking=[(package["gem"], package["download_count"]) for package in data],
    )
