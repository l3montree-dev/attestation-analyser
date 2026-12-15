import logging
from logging.handlers import RotatingFileHandler

from rich.logging import RichHandler
from rich.text import Text

from attestation_analyser.config import settings

log = logging.getLogger("attestation_analyser")


class MarkupRemovalFormatter(logging.Formatter):
    def formatMessage(self, record: logging.LogRecord) -> str:
        record.message = Text.from_markup(record.message).plain
        return super().formatMessage(record)


def setup_logging(verbose: bool = False) -> None:
    console_handler = RichHandler(markup=True, show_path=False, show_time=False)
    console_handler.setLevel(logging.DEBUG if verbose else logging.INFO)

    file_handler = RotatingFileHandler(
        settings.log_file, maxBytes=1_000_000, backupCount=3
    )
    file_handler.setLevel(settings.log_file_level)
    file_handler.setFormatter(
        MarkupRemovalFormatter("[%(asctime)s] %(levelname)-8s %(message)s")
    )

    log.setLevel(logging.DEBUG)
    log.handlers = [console_handler, file_handler]
    log.propagate = False
