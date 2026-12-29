from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

from attestation_analyser.errors import PackageNotFoundError
from attestation_analyser.log import log
from attestation_analyser.model import Artifact
from attestation_analyser.net import get_session

BASE_URL = "https://rubygems.org"

# Support via "gem push" from 3.6.0 (2024-12-16) or via release-gem Action 1.1.0
# (2024-11-20)
ATTESTATION_SUPPORT_DATE = datetime(2024, 11, 20, tzinfo=UTC)


@dataclass(frozen=True)
class RubyGemsPackageMetadata:
    number: str
    sha256: str
    filename: str  # "<name>-<number>[-<suffix]"
    created_at: datetime  # converted to UTC
    download_url: str
    extra: dict = field(default_factory=dict)


def _parse_compact_info_response(res: str) -> dict[str, str]:
    """Returns a mapping from full checksum to "<version>[-<suffix>]"."""
    # Docs: https://guides.rubygems.org/rubygems-org-compact-index-api/#info-file-format
    lines = res.splitlines()
    lines = lines[lines.index("---") + 1 :]
    checksum_to_version: dict[str, str] = {}
    for line in lines:
        left, right = line.split("|", 1)
        version = left.split(" ", 1)[0]
        requirements = right.split(",")
        checksum = next(
            r[len("checksum:") :] for r in requirements if r.startswith("checksum:")
        )
        checksum_to_version[checksum.lower()] = version
    return checksum_to_version


def get_gems(
    package_name: str,
) -> tuple[dict[str, list[RubyGemsPackageMetadata]], set[str]]:
    """Query RubyGems.org API + Compact Index API for a package and return gem metadata
    grouped by release version ("number") plus sha256s of gems served but missing from
    the Compact Index.

    Querying the Compact Index API is only necessary to get the identifiers for
    content-addressable gems (2026-11) independent of hash prefix length, which are
    required to reliably query the attestation endpoint."""

    session = get_session()

    # Query RubyGems.org API.
    res = session.get(f"{BASE_URL}/api/v1/versions/{package_name}.json")
    if res.status_code == 404:
        raise PackageNotFoundError(
            f"RubyGems.org API returned 404 for package {package_name}"
        )
    res.raise_for_status()
    entries = res.json()

    # Query RubyGems.org Compact Index API and parse result.
    res = session.get(f"{BASE_URL}/info/{package_name}")
    if res.status_code == 404:
        raise PackageNotFoundError(
            f"RubyGems.org Compact Index API returned 404 for package {package_name}"
        )
    res.raise_for_status()
    checksum_to_version = _parse_compact_info_response(res.text)

    gems_per_version_number = defaultdict(list)

    # Iterate over gems from version API.
    # Ignores artifacts served by info endpoint but not by versions endpoint, which
    # should not happen anyway or only include very recent updates from between the
    # requests.
    unresolved: set[str] = set()
    for entry in entries:
        sha = entry["sha"].lower()
        index_version = checksum_to_version.pop(sha, None)

        if index_version is None:
            unresolved.add(sha)
            log.warning(
                f"Gem name='{package_name}', version='{entry['number']}', sha='{sha}' "
                "found in Versions API but not in Compact Index API. Skipping..."
            )
            continue

        # Sanity checks (compare data from index API to versions API)
        row_version_nr, _, row_version_suffix = index_version.partition("-")
        if entry.get("ruby_abi"):
            suffix_ok = bool(row_version_suffix) and sha.startswith(row_version_suffix)
        elif entry["platform"] == "ruby":
            suffix_ok = not row_version_suffix
        else:
            suffix_ok = row_version_suffix == entry["platform"]
        if row_version_nr != entry["number"] or not suffix_ok:
            log.warning(
                f"Gem '{package_name}': Compact Index indentifier '{index_version}' "
                f"does not match Versions API (number='{entry['number']}', platform="
                f"'{entry['platform']}', ruby_abi='{entry.get('ruby_abi')}', "
                f"sha='{sha}')"
            )

        assert row_version_nr == entry["number"]
        if entry.get("ruby_abi"):
            assert entry["sha"].startswith(row_version_suffix)
        elif entry["platform"] == "ruby":
            assert not row_version_suffix
        else:
            assert entry["platform"] == row_version_suffix

        full_name = f"{package_name}-{index_version}"

        gems_per_version_number[entry["number"]].append(
            RubyGemsPackageMetadata(
                number=entry["number"],
                sha256=sha,
                filename=full_name,
                created_at=datetime.fromisoformat(entry["created_at"]).astimezone(UTC),
                download_url=f"{BASE_URL}/gems/{full_name}.gem",
                extra={
                    "platform": entry.get("platform"),
                    "ruby_abi": entry.get("ruby_abi"),
                    "rubygems_version": entry.get("rubygems_version"),
                    "ruby_version": entry.get("ruby_version"),
                    # NOTE: Not safe to mutate! MutableDict only recognizes top-level
                    # changes.
                    "metadata": entry.get("metadata") or {},
                },
            )
        )

    return gems_per_version_number, unresolved


def get_latest_version(package_name: str) -> str:
    """Query RubyGems.org API for latest version of the package."""

    session = get_session()
    res = session.get(f"{BASE_URL}/api/v1/versions/{package_name}/latest.json")
    res.raise_for_status()
    return res.json()["version"]


def get_attestations(artifact: Artifact) -> list[dict]:
    """Query the attestation endpoint of the RubyGems.org API for a given artifact."""

    session = get_session()
    res = session.get(f"{BASE_URL}/api/v1/attestations/{artifact.name}.json")
    if res.status_code == 404:
        return []
    res.raise_for_status()
    return res.json()
