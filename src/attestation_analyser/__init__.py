import sys
from pathlib import Path
from typing import Annotated

import typer

from attestation_analyser.log import log, setup_logging
from attestation_analyser.model import Ecosystem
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
    n: int = 1000,
    output_path: Annotated[Path | None, typer.Option()] = None,
):
    if output_path is None:
        output_path = Path(f"data/rankings/ranking-{ecosystem}.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    ranking = fetch_ranking_for(ecosystem, n)

    with output_path.open("w") as f:
        f.write(ranking.model_dump_json(indent=2))


@app.command()
def fetch_attestations():
    pass


@app.command()
def verify_attestations():
    pass


@app.command()
def generate_analysis():
    pass


def main() -> None:
    app()
