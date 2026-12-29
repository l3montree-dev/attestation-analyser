import base64
from dataclasses import dataclass, field
from datetime import UTC, datetime

from attestation_analyser.errors import PackageNotFoundError
from attestation_analyser.log import log
from attestation_analyser.net import get_session

BASE_URL = "https://registry.npmjs.org"

# https://github.com/npm/registry/blob/main/docs/responses/package-metadata.md#dist
# https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Subresource_Integrity#setting_the_integrity_attribute
# Algorithms allowed by SRI (strongest to weakest)
INTEGRITY_ALGORITHMS = ["sha512", "sha384", "sha256"]


@dataclass(frozen=True)
class NpmPackageMetadata:
    version: str
    filename: str  # tarball name, "<name \wo scope>-<version>.tgz"
    digests: dict[str, str]  # algorithm -> lowercase hex
    download_url: str
    deprecated: bool
    attestation_url: str | None
    time: datetime | None
    extra: dict = field(default_factory=dict)


def _decode_integrity(integrity_raw: str) -> dict[str, str]:
    """Return {algorithm: hex digest} for all hashes in SRI string."""
    # Not sure whether npm actually ever sends multiple digests but to be safe...
    hashes: dict[str, str] = {}
    for item in integrity_raw.split():
        algorithm, _, encoded_hash = item.partition("-")
        hashes[algorithm] = encoded_hash.split("?", 1)[0]
    return {
        algorithm: base64.b64decode(encoded_hash).hex()
        for algorithm in INTEGRITY_ALGORITHMS
        if (encoded_hash := hashes.get(algorithm))
    }


def get_packages_and_latest_version(
    package_name: str,
) -> tuple[dict[str, NpmPackageMetadata], str | None]:
    """Query npm for a package and return both a mapping from release versions to
    package metadata as well as the latest version identifier as provided by the
    registry."""

    session = get_session()

    # https://github.com/npm/registry/blob/main/docs/responses/package-metadata.md
    res = session.get(f"{BASE_URL}/{package_name}")
    if res.status_code == 404:
        raise PackageNotFoundError(f"npm API returned 404 for package {package_name}")
    res.raise_for_status()
    data: dict = res.json()

    latest_version: str | None = data.get("dist-tags", {}).get("latest")

    versions_raw = data.get("versions")
    if not versions_raw:
        raise PackageNotFoundError(f"npm API lists no versions for {package_name}")

    versions: dict[str, NpmPackageMetadata] = {}

    for version_number, version_info in versions_raw.items():
        dist = version_info["dist"]

        digests = {
            "sha1": dist["shasum"].lower(),
            **_decode_integrity(dist.get("integrity") or ""),
        }

        # Extract attestation_info. If not given, no npm provenance, so we don't have
        # to query the attestation endpoint.
        attestation_info = dist.get("attestations", {})

        # Extract publish date from global time object.
        time_raw = data.get("time", {}).get(version_number)

        # Extract repo (will be used to check for trusted publishing support).
        repo_url = None
        repo_raw = version_info.get("repository")
        if isinstance(repo_raw, dict):
            repo_url = repo_raw.get("url")
        elif isinstance(repo_raw, str):
            repo_url = repo_raw

        # Actual trusted publisher, e.g. "github", i.e. this field indicates that TP
        # was actually used and not just that it's possible. But not really documented
        # so absence may not mean that TP was not used (?).
        trusted_publisher = (
            version_info.get("_npmUser", {}).get("trustedPublisher", {}).get("id")
        )

        versions[version_number] = NpmPackageMetadata(
            version=version_number,
            filename=dist["tarball"].rsplit("/", 1)[-1],
            digests=digests,
            download_url=dist["tarball"],
            deprecated=bool(version_info.get("deprecated")),
            attestation_url=attestation_info.get("url"),
            time=datetime.fromisoformat(time_raw).astimezone(UTC) if time_raw else None,
            extra={"repo_url": repo_url, "trusted_publisher": trusted_publisher},
        )

    log.debug(f"Aggregated {len(versions)} versions, latest version: {latest_version}")
    return versions, latest_version


def get_attestations(url: str) -> list[dict] | None:
    # TODO for later: Maybe already return predicateType
    session = get_session()
    res = session.get(url)
    if res.status_code == 404:
        return None
    res.raise_for_status()
    return [a["bundle"] for a in res.json()["attestations"]]
