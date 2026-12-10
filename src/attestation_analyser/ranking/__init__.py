from attestation_analyser.model import Ecosystem, Ranking

from .clickhouse import fetch_pypi_ranking, fetch_rubygems_ranking
from .npm import fetch_npm_ranking


def fetch_ranking_for(ecosystem: Ecosystem, n: int) -> Ranking:
    match ecosystem:
        case Ecosystem.pypi:
            return fetch_pypi_ranking(n)
        case Ecosystem.rubygems:
            return fetch_rubygems_ranking(n)
        case Ecosystem.npm:
            return fetch_npm_ranking(n)


__all__ = ["fetch_ranking_for"]
