from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from attestation_analyser.model import Ecosystem, Package, Release


def get_tracked_package(db: Session, ecosystem: Ecosystem, name: str) -> Package | None:
    """Load a package and loads the related releases and artifacts eagerly. Does not
    load the attestations eagerly to avoid unnecessarily loading large raw_file values.
    """
    return db.scalars(
        select(Package)
        .where(Package.ecosystem == ecosystem, Package.name == name)
        .options(selectinload(Package.releases).selectinload(Release.artifacts))
    ).one_or_none()
