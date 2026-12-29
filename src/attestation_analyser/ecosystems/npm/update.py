import json
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from attestation_analyser.ecosystems.npm.api import (
    NpmPackageMetadata,
    get_attestations,
    get_packages_and_latest_version,
)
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
    log.debug(f"Updating npm package '{package_name}'")

    # Get package from DB if already tracked.
    package = db.scalars(
        select(Package).where(
            Package.ecosystem == Ecosystem.npm, Package.name == package_name
        )
    ).one_or_none()

    # Query API for up-to-data package / release data.
    try:
        packages_by_version, latest = get_packages_and_latest_version(package_name)
    except PackageNotFoundError:
        if package is None:
            raise

        # Package tracked before but no longer served by API, set to unavailable.
        package.unavailable = True
        # Propagate that down to the artifacts so that they are set to unavailable too.
        _update_releases_and_artifacts(db, package, {})

        package.latest_release = None
        package.package_update_date = datetime.now(UTC)
        log.debug("Package no longer available")
        return

    # Create package if not yet tracked.
    if package is None:
        package = Package(ecosystem=Ecosystem.npm, name=package_name)
        db.add(package)
        db.flush()
        log.debug(f"Tracking new package '{package_name}'")
    else:
        log.debug(f"Already tracking package '{package_name}'")

    releases = _update_releases_and_artifacts(db, package, packages_by_version)

    package.latest_release = (
        releases.get(latest) if latest in packages_by_version else None
    )

    package.refresh_unavailable()
    package.package_update_date = datetime.now(UTC)


def _update_releases_and_artifacts(
    db: Session, package: Package, packages_by_version: dict[str, NpmPackageMetadata]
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
    for version in releases.keys() - packages_by_version.keys():
        for artifact in releases[version].artifacts:  # (this will only be one for npm)
            artifact.unavailable = True
        log.debug(f"Artifacts of release '{version}' unavailable")

    # Create / Update releases and artifacts served by API.
    # With npm, there is always one artifact per release, i.e. artifact- and
    # release-level are identical.
    for version, npm_artifact in packages_by_version.items():
        release = releases.get(version)
        if release is None:
            release = Release(package=package, version=version)
            db.add(release)
            releases[version] = release
            log.debug(f"Tracking new release '{version}'")

        artifact = next(iter(release.artifacts), None)
        if artifact is None:
            artifact = Artifact(
                name=npm_artifact.filename,
                publish_date=npm_artifact.time,
                release=release,
                digests=npm_artifact.digests,
                download_url=npm_artifact.download_url,
                extra=npm_artifact.extra,
                repo_tp_support=_check_tp_support(npm_artifact),
            )
            db.add(artifact)
        else:
            if artifact.merge_digests(npm_artifact.digests):
                log.warning(
                    f"Digest of '{artifact.name}' changed: "
                    f"{artifact.digests} -> {npm_artifact.digests}"
                )

        artifact.unavailable = False
        artifact.usage_flag = UsageFlag.deprecated if npm_artifact.deprecated else None
        artifact.download_url = npm_artifact.download_url

        # Query for attestations
        # (npm generates provenance attestation during publish. attestation_url only set
        # when there are attestations. Thus we would only need to query for newly
        # tracked packages with this url given. However, since we get this signal for
        # free and only send the request for existing attestations anyway, we can rely
        # on attestation_update_date to retry failed earlier tries.)
        if npm_artifact.attestation_url and artifact.attestation_update_date is None:
            _update_attestations(artifact, npm_artifact.attestation_url)

    return releases


def _update_attestations(artifact: Artifact, url: str):
    bundles = get_attestations(url)
    if bundles is None:
        log.warning(f"Attestations of '{artifact.name}' linked but not found: {url}")
        return
    for bundle in bundles:
        # TODO: Make more elaborate
        artifact.attestations.append(
            Attestation(raw_file=json.dumps(bundle), raw_type="SIGSTORE_BUNDLE")
        )
    log.debug(f"Found {len(bundles)} attestations")
    artifact.attestation_update_date = datetime.now(UTC)


# https://docs.npmjs.com/generating-provenance-statements
TP_SUPPORTED_PROVIDERS = ["github.com", "gitlab.com"]


def _check_tp_support(m: NpmPackageMetadata) -> bool | None:
    # NOTE: This is always just an approximation, because the publisher can set the
    # repository freely and it is not verified.
    repo_url: str = m.extra.get("repo_url") or ""
    repo_url = repo_url.strip().removeprefix("git+")

    if not repo_url:
        return None

    return get_host(repo_url) in TP_SUPPORTED_PROVIDERS
