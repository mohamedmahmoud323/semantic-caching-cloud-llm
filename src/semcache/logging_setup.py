"""JSON application logs on stdout (optional) and, optionally, in a file for CloudWatch.

Events carry counts, timings and error types; never question or answer text.
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

LOGGER = "semcache"


class JsonFormatter(logging.Formatter):
    def format(self, record):
        entry = {
            "time": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "event": record.getMessage(),
        }
        entry |= getattr(record, "fields", {})
        return json.dumps(entry)


def configure_logging(log_file: Path | None = None, console: bool = True) -> logging.Logger:
    logger = logging.getLogger(LOGGER)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    handlers = [logging.StreamHandler() if console else logging.NullHandler()]
    if log_file is not None:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    for handler in handlers:
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


def log_event(event: str, level: int = logging.INFO, **fields) -> None:
    logging.getLogger(LOGGER).log(level, event, extra={"fields": fields})
