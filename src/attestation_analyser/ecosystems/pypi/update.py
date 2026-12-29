import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime

from packaging.utils import parse_sdist_filename, parse_wheel_filename
from packaging.version import InvalidVersion, Version
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from attestation_analyser.ecosystems.pypi.api import (
    PyPIFile,
    PyPIRelease,
    get_attestations,
    get_latest_version,
    get_project,
    get_release,
)
from attestation_analyser.ecosystems.pypi.normalization import normalize_project_name
from attestation_analyser.errors import PackageNotFoundError
from attestation_analyser.log import log
from attestation_analyser.model import (
    Artifact,
    Attestation,
    Ecosystem,
    Package,
    Release,
    UsageFlag,
)
from attestation_analyser.util import get_host


def update_package(db: Session, package_name: str):
    package_name = normalize_project_name(package_name)
    log.debug(f"Updating PyPI package '{package_name}'")

    # Get package from DB if already tracked, including releases and artifacts.
    package = db.scalars(
        select(Package)
        .where(Package.ecosystem == Ecosystem.pypi, Package.name == package_name)
        .options(selectinload(Package.releases).selectinload(Release.artifacts))
    ).one_or_none()

    # Query Index API (for files, versions, state) and JSON API (for latest version).
    try:
        project = get_project(package_name)
    except PackageNotFoundError:
        if package is None:
            raise
        project = None

    quarantined = project is not None and project.status == "quarantined"
    files = {} if project is None or quarantined else project.files
    latest = get_latest_version(package_name) if files else None

    # Create package if not yet tracked.
    if package is None:
        package = Package(ecosystem=Ecosystem.pypi, name=package_name)
        db.add(package)

    releases = {r.version: r for r in package.releases}
    artifacts = {a.name: a for r in package.releases for a in r.artifacts}

    # Update tracked artifacts based on filename changes from Index API.
    for name, artifact in artifacts.items():
        if name in files:
            _update_artifact(artifact, files[name])
        else:
            artifact.unavailable = True

    # Add new files. Only these require querying of the release endpoint.
    new_files = files.keys() - artifacts.keys()
    if project and new_files:
        for version, release_metadata, filenames in _releases_for_files(
            package_name, new_files, project.versions
        ):
            if version not in releases:
                releases[version] = Release(package=package, version=version)
            repo_tp_support = _check_tp_support(release_metadata.project_urls)

            for name in filenames:
                artifact = Artifact(
                    name=name,
                    release=releases[version],
                    publish_date=files[name].upload_time,
                    digests=release_metadata.digests[name],
                    repo_tp_support=repo_tp_support,
                )
                db.add(artifact)
                log.debug(f"Tracking new artifact '{name}'")
                _update_artifact(artifact, files[name])

    # Update the package itself.
    release = releases.get(latest)
    package.latest_release = (
        release
        if release and any(not a.unavailable for a in release.artifacts)
        else None
    )
    if project:
        package.usage_flag = (
            None if project.status == "active" else UsageFlag(project.status)
        )
    package.refresh_unavailable()
    package.package_update_date = datetime.now(UTC)


def _releases_for_files(
    package_name: str, filenames: set[str], versions: list[str]
) -> Iterator[tuple[str, PyPIRelease, set[str]]]:
    """Yield versions that need to be updated based on the set of changed filenames.

    Tries to read the version from each filename. If this doesn't work (e.g. legacy
    format), searches the other releases (newest first) until a release is found for
    every filename in the set.
    """

    # Set of versions that can be derived from the given filenames.
    guesses = {_version_from_filename(f) for f in filenames} - {None}

    def priority(version_str: str) -> tuple[bool, Version]:
        # Returns (whether version matches one of guesses, version itself or Version(0))
        parsed = _version_from_version_str(version_str)
        return parsed in guesses, parsed or Version("0")

    # Copy set of filenames to not modify caller's set.
    missing = set(filenames)

    # Iterate over all versions, sorted like this:
    # - First all versions derived from the filenames,
    # - Then all other versions, sorted descending.
    # Stop iteration as soon as we have found the version for each of the filenames.
    for version in sorted(versions, key=priority, reverse=True):
        try:
            release = get_release(package_name, version)
        except PackageNotFoundError:
            continue

        if found := missing & release.digests.keys():
            yield version, release, found
            missing -= found
        if not missing:
            return

    log.warning(f"No release found for files of '{package_name}': {sorted(missing)}")


def _update_artifact(artifact: Artifact, file: PyPIFile):
    artifact.unavailable = False
    artifact.usage_flag = UsageFlag.yanked if file.yanked else None
    artifact.download_url = file.download_url

    # Detect digest changes (Index API only has sha256).
    if file.sha256 and artifact.merge_digests({"sha256": file.sha256}):
        log.warning(
            f"Digest of '{artifact.name}' changed: "
            f"{artifact.digests['sha256']} -> {file.sha256}"
        )

    # Query for attestations.
    # NOTE: PEP 740 leaves it to the index to permit adding attestations after
    #       publishing, but PyPI's current implementation focuses on attestation
    #       attachment during publishing.
    #       We therefore for now only query attestations once and not every time an
    #       artifact is updated, but might have to change this in the future.
    # https://docs.pypi.org/attestations/producing-attestations
    if file.provenance_url and artifact.attestation_update_date is None:
        _update_attestations(artifact, file.provenance_url)


def _version_from_version_str(version_str: str) -> Version | None:
    # Try to derive a Version object from a version string.
    try:
        return Version(version_str)
    except InvalidVersion:
        return None


def _version_from_filename(filename: str) -> Version | None:
    # Try to derive a Version object from a filename.
    parse = parse_wheel_filename if filename.endswith(".whl") else parse_sdist_filename
    try:
        return parse(filename)[1]
    except ValueError:
        return None


TP_SUPPORTED_PROVIDERS = ["github.com", "gitlab.com"]
# https://packaging.python.org/en/latest/specifications/well-known-project-urls/
URL_LABELS_SOURCE = {"source", "repository", "sourcecode", "github"}
URL_LABELS_ISSUES = {"issues", "bugs", "issue", "tracker", "issuetracker", "bugtracker"}


def _check_tp_support(project_urls: dict[str, str]) -> bool | None:
    # NOTE: This is always just an approximation, because the publisher can set the
    # links freely and they are not verified.
    urls = {
        re.sub(r"[\W_]", "", label).lower(): url for label, url in project_urls.items()
    }

    # If a source repo is given, interpret this strictly.
    if source_labels := URL_LABELS_SOURCE & urls.keys():
        return any(
            get_host(urls[label]) in TP_SUPPORTED_PROVIDERS for label in source_labels
        )

    # Fallback: matching homepage or issue tracker is fine too, but non-matching doesn't
    # imply unsupported provider.
    fallback = [urls.get(label) for label in {"homepage"} | URL_LABELS_ISSUES]
    if any(get_host(url) in TP_SUPPORTED_PROVIDERS for url in fallback):
        return True

    return None


def _update_attestations(artifact: Artifact, url: str):
    provenance = get_attestations(url)
    if provenance is None:
        log.warning(f"Attestations of '{artifact.name}' linked but not found: {url}")
        return
    # TODO for later: Extract more data, extract publisher
    count = 0
    for bundle in provenance["attestation_bundles"]:
        for attestation in bundle["attestations"]:
            artifact.attestations.append(
                Attestation(
                    raw_file=json.dumps(attestation), raw_type="PEP740_ATTESTATION"
                )
            )
            count += 1

    log.debug(f"Found {count} attestations")
    artifact.attestation_update_date = datetime.now(UTC)
