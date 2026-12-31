import sys
from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy.orm import Session

from attestation_analyser.config import settings
from attestation_analyser.db import open_db
from attestation_analyser.ecosystems.npm import update_package as update_npm_package
from attestation_analyser.ecosystems.pypi import update_package as update_pypi_package
from attestation_analyser.ecosystems.rubygems import (
    update_package as update_rubygems_package,
)
from attestation_analyser.log import log, setup_logging
from attestation_analyser.model import Ecosystem, Ranking
from attestation_analyser.ranking import fetch_ranking_for

app = typer.Typer()


@app.callback()
def _setup(
    verbose: Annotated[
        bool, typer.Option("--verbose", "-v", envvar="ATANA_VERBOSE")
    ] = False,
):
    setup_logging(verbose)
    log.debug(f"Context: {sys.argv[1:]}")


@app.command()
def fetch_ranking(
    ecosystem: Annotated[Ecosystem, typer.Argument(case_sensitive=False)],
    n: Annotated[
        int, typer.Option("--n", "-n", help="Number of packages to include")
    ] = 1000,
    output_path: Annotated[
        Path | None, typer.Option(help="Where to save the resulting ranking file")
    ] = None,
):
    """Download a ranking of the top-n packages of the specified ecosystem by download
    counts."""
    if output_path is None:
        output_path = settings.data_directory / "rankings" / f"{ecosystem}.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    ranking = fetch_ranking_for(ecosystem, n)

    with output_path.open("w") as f:
        f.write(ranking.model_dump_json(indent=2))


RankingOpt = Annotated[Path | None, typer.Option(help="Path to a ranking file")]

PackageOpt = Annotated[
    tuple[Ecosystem, str] | None,
    typer.Option(help="A specific package identified by ecosystem and name"),
]


def resolve_packages(
    ranking_path: Path | None, package: tuple[Ecosystem, str] | None
) -> tuple[Ecosystem, list[str]]:
    if (ranking_path is None) == (package is None):
        raise typer.BadParameter("Provide either --ranking or --package.")
    if ranking_path:
        with open(ranking_path) as f:
            ranking = Ranking.model_validate_json(f.read())
        return (ranking.ecosystem, [e[0] for e in ranking.ranking])
    return (package[0], [package[1]])  # ty: ignore[not-subscriptable]


@app.command()
def update_packages(ranking: RankingOpt = None, package: PackageOpt = None):
    """Update the database with package, release, artifact, and attestation data for the
    specified packages."""
    ecosystem, pkgs = resolve_packages(ranking, package)
    db_path = settings.data_directory / "databases" / f"{ecosystem}.db"
    with open_db(db_path) as engine:
        for package_name in pkgs:
            try:
                with Session(engine) as s, s.begin():
                    match ecosystem:
                        case Ecosystem.rubygems:
                            update_rubygems_package(s, package_name)
                        case Ecosystem.npm:
                            update_npm_package(s, package_name)
                        case Ecosystem.pypi:
                            update_pypi_package(s, package_name)
                log.info(f"Updated package '{package_name}'")
            except Exception:  # noqa: BLE001 : Edge case failures should not crash run
                log.exception(f"Failed to update package '{package_name}'")


@app.command()
def generate_analysis():
    pass


def main() -> None:
    app()
