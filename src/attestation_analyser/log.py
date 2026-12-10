import logging

log = logging.getLogger("attestation_analyser")


def setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(format="%(message)s")
    log.setLevel(logging.DEBUG if verbose else logging.INFO)
