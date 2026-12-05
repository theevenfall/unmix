"""Logging for the server: to the console and to a rotating file.

The file lives in the work dir (logs/stem-remover.log, 1 MB x 4), so a
problem can be looked into after the console is gone. STEM_REMOVER_LOG_LEVEL
(DEBUG, INFO, WARNING...; default INFO) sets how much is written.
"""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from . import paths

LEVEL_ENV = "STEM_REMOVER_LOG_LEVEL"
FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def log_file():
    return paths.work_dir() / "logs" / "stem-remover.log"


def setup():
    """Send every logger's records to the console and the log file.

    Returns:
        Path: The log file.
    """
    wanted = os.environ.get(LEVEL_ENV, "INFO").strip().upper()
    level = logging.getLevelNamesMapping().get(wanted, logging.INFO)
    formatter = logging.Formatter(FORMAT)
    console = (
        logging.StreamHandler() if sys.stderr is not None else None
    )  # pythonw: none
    if console:
        console.setFormatter(formatter)
    path = log_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    to_file = RotatingFileHandler(
        path, maxBytes=1 << 20, backupCount=3, encoding="utf-8"
    )
    to_file.setFormatter(formatter)
    root = logging.getLogger()
    root.setLevel(level)
    if console:
        root.addHandler(console)
    root.addHandler(to_file)
    # Werkzeug logs every request, and Socket.IO polls several times a second.
    logging.getLogger("werkzeug").setLevel(max(level, logging.WARNING))
    return path
