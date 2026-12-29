import datetime as dt
from enum import StrEnum

from pydantic import BaseModel
from sqlalchemy import (
    JSON,
    Column,
    Enum,
    ForeignKey,
    Table,
    UniqueConstraint,
    and_,
    or_,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    declared_attr,
    mapped_column,
    relationship,
)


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


class Base(DeclarativeBase):
    @declared_attr.directive
    def __tablename__(cls) -> str:
        return cls.__name__.lower()


# --------------------------------------------------------------------------------------
# Package > Release > Artifact <-> Attestation model for language ecosystems
# Mapping of ecosystems:
# - PyPI: Package = Project, Release = Version, Artifact = Distribution File
# - RubyGems: Release = Gems with identical version
# - npm: Each Release only has one tarball / Artifact


class UsageFlag(StrEnum):
    deprecated = "deprecated"  # npm (version), PyPI (project)
    yanked = "yanked"  # PyPI (file)
    archived = "archived"  # PyPI (project)
    quarantined = "quarantined"  # PyPI (project)


class Package(Base):
    id: Mapped[int] = mapped_column(primary_key=True)

    # NOTE: Currently not really needed but in case we switch to pg at some point...
    ecosystem: Mapped[Ecosystem] = mapped_column(Enum(Ecosystem, native_enum=False))

    # Used to identify the packages, can't change automatically but separate from id so
    # that it can be changed manually without extra effort.
    name: Mapped[str]

    releases: Mapped[list[Release]] = relationship(
        back_populates="package", foreign_keys="Release.package_id"
    )

    # Release the registry marks as latest
    latest_release_id: Mapped[int | None] = mapped_column(
        ForeignKey("release.id", use_alter=True, name="fk_package_latest_release")
    )
    latest_release: Mapped[Release | None] = relationship(
        foreign_keys=[latest_release_id], post_update=True
    )

    # See docs/unavailability-and-usage-flags.md
    unavailable: Mapped[bool] = mapped_column(default=False)
    usage_flag: Mapped[UsageFlag | None] = mapped_column(
        Enum(UsageFlag, native_enum=False), default=None
    )

    # When the entries for this package, including the related releases, artifacts, and
    # attestations where last updated / checked against the registry.
    package_update_date: Mapped[dt.datetime | None] = mapped_column(default=None)

    __table_args__ = (UniqueConstraint("ecosystem", "name"),)

    def refresh_unavailable(self) -> None:
        self.unavailable = not any(
            not a.unavailable for r in self.releases for a in r.artifacts
        )

    @hybrid_property
    def has_unflagged_artifact(self) -> bool:
        return self.usage_flag is None and any(
            not a.unavailable and a.usage_flag is None
            for r in self.releases
            for a in r.artifacts
        )

    @has_unflagged_artifact.inplace.expression
    @classmethod
    def _has_unflagged_artifact_expr(cls):
        return and_(
            cls.usage_flag.is_(None),
            cls.releases.any(
                Release.artifacts.any(
                    and_(Artifact.unavailable.is_(False), Artifact.usage_flag.is_(None))
                )
            ),
        )


class Release(Base):
    id: Mapped[int] = mapped_column(primary_key=True)

    package_id: Mapped[int] = mapped_column(ForeignKey(column="package.id"))
    package: Mapped[Package] = relationship(
        back_populates="releases", foreign_keys=[package_id]
    )

    version: Mapped[str]

    artifacts: Mapped[list[Artifact]] = relationship(back_populates="release")

    __table_args__ = (UniqueConstraint("package_id", "version"),)


# https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md
# allows for multiple subjects (i.e. one attestation can cover multiple artifacts)
attestation_mapping = Table(
    "attestation_mapping",
    Base.metadata,
    Column("artifact_id", ForeignKey("artifact.id"), primary_key=True),
    Column("attestation_id", ForeignKey("attestation.id"), primary_key=True),
)


class Artifact(Base):
    id: Mapped[int] = mapped_column(primary_key=True)

    name: Mapped[str]

    publish_date: Mapped[dt.datetime | None]

    release_id: Mapped[int] = mapped_column(ForeignKey(column="release.id"))
    release: Mapped[Release] = relationship(back_populates="artifacts")

    attestations: Mapped[list[Attestation]] = relationship(
        secondary=attestation_mapping, back_populates="artifacts"
    )

    unavailable: Mapped[bool] = mapped_column(default=False)
    usage_flag: Mapped[UsageFlag | None] = mapped_column(
        Enum(UsageFlag, native_enum=False), default=None
    )

    @hybrid_property
    def is_flagged(self) -> bool:
        return (
            self.usage_flag is not None or self.release.package.usage_flag is not None
        )

    @is_flagged.inplace.expression
    @classmethod
    def _is_flagged_expr(cls):
        return or_(
            cls.usage_flag.is_not(None),
            cls.release.has(Release.package.has(Package.usage_flag.is_not(None))),
        )

    # All known digests (normalized to lowercase hex)
    digests: Mapped[dict[str, str]] = mapped_column(
        MutableDict.as_mutable(JSON), default=dict
    )

    download_url: Mapped[str | None] = mapped_column(default=None)

    # Ecosystem-specific data
    extra: Mapped[dict] = mapped_column(MutableDict.as_mutable(JSON), default=dict)

    # Whether the artifact (or its release) names a source repo that supports trusted
    # publishing with the respective ecosystem.
    # True/False if specified, None if not specified or if unapplicable to ecosystem
    # Note that this typically is just a declaration by the publisher and not verified
    # by the registry.
    repo_tp_support: Mapped[bool | None] = mapped_column(default=None)

    # Date of last query for attestations of this artifact.
    attestation_update_date: Mapped[dt.datetime | None] = mapped_column(default=None)

    __table_args__ = (UniqueConstraint("release_id", "name"),)

    def merge_digests(self, digests: dict[str, str]) -> list[str]:
        """Add new digests if they don't conflict, otherwise return conflicting
        algorithms."""
        changed = sorted(
            a
            for a in digests.keys() & self.digests.keys()
            if digests[a] != self.digests[a]
        )
        if not changed:
            self.digests.update(digests)
        return changed


class Attestation(Base):
    id: Mapped[int] = mapped_column(primary_key=True)

    artifacts: Mapped[list[Artifact]] = relationship(
        secondary=attestation_mapping, back_populates="attestations"
    )

    raw_file: Mapped[str]
    raw_type: Mapped[str]
