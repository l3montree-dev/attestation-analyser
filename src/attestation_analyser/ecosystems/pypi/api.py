from dataclasses import dataclass
from datetime import UTC, datetime

from attestation_analyser.errors import PackageNotFoundError
from attestation_analyser.net import get_session

BASE_URL = "https://pypi.org"


@dataclass(frozen=True)
class PyPIFile:
    filename: str
    sha256: str | None
    download_url: str
    upload_time: datetime
    yanked: bool
    provenance_url: str | None


@dataclass(frozen=True)
class PyPIProject:
    files: dict[str, PyPIFile]
    versions: list[str]
    status: str  # NOTE PEP 792


@dataclass(frozen=True)
class PyPIRelease:
    digests: dict[str, dict[str, str]]  # filename -> {algorithm: lowercase hex}
    project_urls: dict[str, str]


def get_project(package_name: str) -> PyPIProject:
    """Query Index API for a project and return the distribution files, versions and the
    status of that package."""

    session = get_session()
    res = session.get(
        f"{BASE_URL}/simple/{package_name}/",
        headers={"Accept": "application/vnd.pypi.simple.v1+json"},
    )
    if res.status_code == 404:
        raise PackageNotFoundError(f"PyPI API returned 404 for package {package_name}")
    res.raise_for_status()
    index = res.json()
    files = {}
    for f in index["files"]:
        sha256 = f["hashes"].get("sha256")
        files[f["filename"]] = PyPIFile(
            filename=f["filename"],
            sha256=sha256.lower() if sha256 else None,
            download_url=f["url"],
            upload_time=datetime.fromisoformat(f["upload-time"]).astimezone(UTC),
            yanked=bool(f.get("yanked")),
            provenance_url=f.get("provenance"),
        )
    return PyPIProject(
        files=files,
        versions=index["versions"],
        status=index.get("project-status", {}).get("status", "active"),
    )


def get_latest_version(package_name: str) -> str | None:
    """Query the JSON API for the latest version of a project."""

    session = get_session()
    res = session.get(f"{BASE_URL}/pypi/{package_name}/json")
    if res.status_code == 404:
        raise PackageNotFoundError(
            f"PyPI API returned 404 for package '{package_name}'"
        )
    res.raise_for_status()
    return res.json()["info"].get("version")


def get_release(package_name: str, version: str) -> PyPIRelease:
    """Query the JSON API for the files and project urls of a specific release."""

    session = get_session()
    res = session.get(f"{BASE_URL}/pypi/{package_name}/{version}/json")
    if res.status_code == 404:
        raise PackageNotFoundError(
            f"PyPI API returned 404 for release '{package_name}/{version}'"
        )
    res.raise_for_status()
    data = res.json()
    info = data["info"]

    return PyPIRelease(
        digests={
            f["filename"]: {a: d.lower() for a, d in f["digests"].items()}
            for f in data["urls"]
        },
        project_urls=info.get("project_urls") or {},
    )


def get_attestations(url: str):
    """Query the Integrity API for the provenance object of a specific artifact."""

    session = get_session()
    res = session.get(url)
    if res.status_code == 404:
        return None
    res.raise_for_status()
    return res.json()
