import datetime as dt
from enum import StrEnum

from pydantic import BaseModel


class Ecosystem(StrEnum):
    pypi = "PyPI"
    npm = "npm"
    rubygems = "RubyGems"


class Ranking(BaseModel):
    ecosystem: Ecosystem
    timestamp: dt.datetime
    criterion: str
    source: str
    ranking: list[tuple[str, int]]
