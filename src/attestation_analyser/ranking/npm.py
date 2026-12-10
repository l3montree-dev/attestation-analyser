import datetime
import json
import tarfile
import tempfile
from collections import Counter
from pathlib import Path

import requests_cache

from attestation_analyser.model import Ecosystem, Ranking

session = requests_cache.CachedSession(
    allowable_methods=["GET"], expire_after=datetime.timedelta(days=3)
)


def fetch_npm_ranking(n: int):
    """Download ranking of top-n npm packages with most downloads from npm, collected over a rolling 30-day-window over the last two months."""
    # Get latest version number of the download-counts package.
    res = session.get("https://registry.npmjs.org/download-counts")
    res.raise_for_status()
    latest_version = res.json()["dist-tags"]["latest"]

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_dir = Path(tmp_dir)

        # Download download-counts package archive.
        download_url = f"http://registry.npmjs.org/download-counts/-/download-counts-{latest_version}.tgz"
        res = session.get(download_url)
        res.raise_for_status()
        archive = tmp_dir / "download-counts.tgz"
        archive.write_bytes(res.content)

        # Decompress counts.json from archive.
        with tarfile.open(archive) as tgz:
            tgz.extract("package/counts.json", (tmp_dir / "extracted"))

        # Load and return sorted counts.
        with (tmp_dir / "extracted" / "package/counts.json").open() as f:
            raw = json.load(f)
        return Ranking(
            ecosystem=Ecosystem.npm,
            timestamp=datetime.datetime.now(),
            criterion="Packages with the most downloads from npm, approximately over the last two month",
            source="download-counts package on npm",
            ranking=Counter(raw).most_common(n),
        )
