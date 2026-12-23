"""Shared rotating file logging for NOLUMI's backend and worker threads."""

import logging
import os
from logging.handlers import RotatingFileHandler


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(PROJECT_ROOT, "logs")
LOG_FILE = os.path.join(LOG_DIR, "nolumi.log")


def get_logger(name: str = "nolumi") -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    if not any(getattr(handler, "_nolumi_file_handler", False) for handler in logger.handlers):
        os.makedirs(LOG_DIR, exist_ok=True)
        handler = RotatingFileHandler(
            LOG_FILE,
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        handler._nolumi_file_handler = True
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s"
            )
        )
        logger.addHandler(handler)

    return logger


LOGGER = get_logger()
