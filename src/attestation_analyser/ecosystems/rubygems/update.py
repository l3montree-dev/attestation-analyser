import json
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from attestation_analyser.ecosystems.rubygems.api import (
    ATTESTATION_SUPPORT_DATE,
    RubyGemsPackageMetadata,
    get_attestations,
    get_gems,
    get_latest_version,
)
from attestation_analyser.errors import PackageNotFoundError
from attestation_analyser.log import log
from attestation_analyser.model import (
    Artifact,
    Attestation,
    Ecosystem,
    Package,
    Release,
)
from attestation_analyser.util import get_host


def update_package(db: Session, package_name: str):
    log.debug(f"Updating RubyGems package '{package_name}'")

    # Get package from DB if already tracked.
    package = db.scalars(
        select(Package).where(
            Package.ecosystem == Ecosystem.rubygems, Package.name == package_name
        )
    ).one_or_none()

    # Query API for up-to-date package / release / artifact data.
    try:
        gems_by_number, unresolved = get_gems(package_name)
    except PackageNotFoundError:
        if package is None:
            raise

        # Package tracked before but no longer served by API, set to unavailable.
        package.unavailable = True
        # Propagate that down to the artifacts so that they are set to unavailable too.
        _update_releases(db, package, {}, set())

        package.latest_release = None
        package.package_update_date = datetime.now(UTC)
        log.debug("Package no longer available")
        return

    # Create package if not yet tracked.
    if package is None:
        package = Package(ecosystem=Ecosystem.rubygems, name=package_name)
        db.add(package)
        db.flush()
        log.debug(f"Tracking new package '{package_name}'")
    else:
        log.debug(f"Already tracking package '{package_name}'")

    releases = _update_releases(db, package, gems_by_number, unresolved)

    latest = get_latest_version(package_name)
    release = releases.get(latest)
    package.latest_release = (
        release
        if release and any(not a.unavailable for a in release.artifacts)
        else None
    )

    package.refresh_unavailable()
    # NOTE: A very new package with only unresolved gems would turn up as unavailable
    # here but that is okay for us and not worth overriding package.unavailable here.
    package.package_update_date = datetime.now(UTC)


def _update_releases(
    db: Session,
    package: Package,
    gems_by_number: dict[str, list[RubyGemsPackageMetadata]],
    unresolved: set[str],
):
    releases = {
        r.version: r
        for r in db.scalars(
            select(Release)
            .where(Release.package_id == package.id)
            .options(selectinload(Release.artifacts))
        )
    }

    # Set artifacts of releases tracked in DB but no longer served to unavailable.
    for number in releases.keys() - gems_by_number.keys():
        _update_artifacts(db, releases[number], [], unresolved)
        log.debug(f"Artifacts of release '{number}' unavailable")

    # Create / Update releases served by API.
    for number, gem_artifacts in gems_by_number.items():
        release = releases.get(number)
        if release is None:
            release = Release(package=package, version=number)
            db.add(release)
            releases[number] = release
            log.debug(f"Tracking new release '{number}'")
        else:
            log.debug(f"Already tracking release '{number}'")

        _update_artifacts(db, release, gem_artifacts, unresolved)

    return releases


def _update_artifacts(
    db: Session,
    release: Release,
    metadata: list[RubyGemsPackageMetadata],
    unresolved: set[str],
):
    artifacts = {a.name: a for a in release.artifacts}

    # Set artifacts tracked in DB but no longer served by API as unavailable.
    served = {m.filename for m in metadata}
    for name, artifact in artifacts.items():
        if artifact.digests.get("sha256") in unresolved:
            # Artifact is still listed by Versions API.
            artifact.unavailable = False
        elif name not in served:
            artifact.unavailable = True

    # Create / Update artifacts served by API.
    for m in metadata:
        artifact = artifacts.get(m.filename)
        if artifact is None:
            artifact = Artifact(
                name=m.filename,
                publish_date=m.created_at,
                release=release,
                digests={"sha256": m.sha256},
                download_url=m.download_url,
                extra=m.extra,
                repo_tp_support=_check_tp_support(m),
            )
            db.add(artifact)
            log.debug(f"Tracking new artifact '{m.filename}'")

            # Query for attestations
            # (RubyGems only allows uploading attestations during initial publish, so
            # they can't be added afterwards or changed. Thus we only need to query for
            # newly tracked artifacts published after availability of attestations in
            # the RubyGems ecosystem.)
            if m.created_at >= ATTESTATION_SUPPORT_DATE:
                _update_attestations(artifact)
            else:
                log.debug("Skipping attestation check because of publish date")

        else:
            log.debug(f"Already tracking artifact '{m.filename}'")
            artifact.unavailable = False
            artifact.download_url = m.download_url

            # RubyGems artifacts are somewhat immutable (version numbers can't be
            # reused, even after yanking), so we do not need to check for updates to
            # artifact attributes. (https://guides.rubygems.org/versioning/)
            # This also applies to repo_tp_support:
            # https://blog.rubygems.org/2019/03/08/and-then-there-was-one-metadata-links.html
            # But to be safe we check for changes in the digest:
            new_digests = {"sha256": m.sha256}
            if artifact.merge_digests(new_digests):
                log.warning(
                    f"Digest of '{m.filename}' changed: "
                    f"{artifact.digests} -> {new_digests}"
                )


def _update_attestations(artifact: Artifact):
    attestations = get_attestations(artifact)
    if len(attestations) > 0:
        for bundle in attestations:
            artifact.attestations.append(
                Attestation(raw_file=json.dumps(bundle), raw_type="SIGSTORE_BUNDLE")
            )
    log.debug(f"Found {len(attestations)} attestations")
    artifact.attestation_update_date = datetime.now(UTC)


# RubyGems currently only supports GitHub for Trusted Publishing.
TP_SUPPORTED_PROVIDERS = ["github.com"]


def _check_tp_support(m: RubyGemsPackageMetadata) -> bool | None:
    # NOTE: This is always just an approximation, because the publisher can set the
    # links freely and they are not verified. Only GitHub repos (github.com) are
    # detected, e.g. if the publisher were to link a GitHub Pages page, this would be
    # interpreted as unsupported.

    metadata = m.extra.get("metadata") or {}

    # If a source_code_uri is given, interpret this strictly.
    if source_host := get_host(metadata.get("source_code_uri")):
        return source_host in TP_SUPPORTED_PROVIDERS

    # Fallback: matching homepage is fine too, but non-matching doesn't imply
    # unsupported provider.
    if get_host(metadata.get("homepage_uri")) in TP_SUPPORTED_PROVIDERS:
        return True

    return None
