"""Application logging with Python's ``logging`` module.

Use a module logger and pass extra data as ``context``::

    log = logging.getLogger(__name__)
    log.info("device connected", extra={"context": {"peer": "10.0.0.5:4100"}})

Sinks:
* a rotating plain-text log file, ``<log_dir>/workbench.log``: one
  ``date time [LEVEL] message`` line per record, ``key=value`` context after
  the message, tracebacks below the line
* the console, same format
* ``application_logs`` table (optional; it also keeps the logger name)
* a Qt signal for the Application Logs page (queued, so logging from worker
  threads is safe)

Example lines::

    2026-12-02 09:04:32 [INFO] database ready  path=data/workbench.db schema_version=3
    2026-12-02 09:04:33 [INFO] workflow server listening  address=0.0.0.0:5000 transport=tcp_server
    2026-12-02 09:04:35 [WARNING] protocol not loaded: bad.json
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import threading
from pathlib import Path
from typing import Any

#: name of the log file in the log directory; rotated copies are .log.1 … .log.5
LOG_FILE_NAME = "workbench.log"
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

from PySide6.QtCore import QObject, Signal

from .database import LogRepository


def record_to_dict(record: logging.LogRecord) -> dict[str, Any]:
    """Convert a log record into a JSON-serializable dictionary.

    Args:
        record: Record to convert. Its optional ``context`` extra is included,
            and exception details are added under ``context["exception"]``.

    Returns:
        A dict with ``timestamp``, ``level``, ``logger``, ``message`` and
        ``context`` keys.
    """
    entry: dict[str, Any] = {
        "timestamp": record.created,
        "level": record.levelname,
        "logger": record.name,
        "message": record.getMessage(),
        "context": getattr(record, "context", None) or {},
    }
    if record.exc_info:
        entry["context"] = dict(entry["context"])
        entry["context"]["exception"] = logging.Formatter().formatException(record.exc_info)
    return entry


def _context_value(value: Any) -> str:
    """Render one context value: plain text, quoted when it has spaces, JSON for containers."""
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, default=str)
    text = str(value)
    return f'"{text}"' if (" " in text or not text) else text


def format_context(context: dict[str, Any]) -> str:
    """Render context as ``key=value`` pairs, as in the log file.

    Args:
        context: Extra data of a record.

    Returns:
        The pairs separated by spaces.
    """
    return " ".join(f"{k}={_context_value(v)}" for k, v in context.items())


class TextFormatter(logging.Formatter):
    """Readable one-line records: ``YYYY-MM-DD HH:MM:SS [LEVEL] message  key=value …``."""

    def __init__(self) -> None:
        """Use :data:`LOG_FORMAT` and :data:`DATE_FORMAT`."""
        super().__init__(LOG_FORMAT, DATE_FORMAT)

    def format(self, record: logging.LogRecord) -> str:
        """Format a record; the traceback, if any, follows on the next lines.

        Args:
            record: Record to format.

        Returns:
            The formatted text.
        """
        context = getattr(record, "context", None)
        saved = record.msg, record.args
        if context:
            record.msg, record.args = f"{record.getMessage()}  {format_context(context)}", ()
        try:
            return super().format(record)
        finally:
            record.msg, record.args = saved


class LogEmitter(QObject):
    """Bridges log records into the Qt world."""

    record_logged = Signal(dict)


class QtLogHandler(logging.Handler):
    def __init__(self, emitter: LogEmitter) -> None:
        """Create a handler that forwards records to a Qt signal.

        Args:
            emitter: Object whose ``record_logged`` signal receives each record.
        """
        super().__init__()
        self.emitter = emitter

    def emit(self, record: logging.LogRecord) -> None:
        """Emit a record as a dict through the Qt signal.

        Errors raised after the emitter is destroyed at shutdown are ignored.

        Args:
            record: Record to forward.
        """
        try:
            self.emitter.record_logged.emit(record_to_dict(record))
        except RuntimeError:
            pass  # emitter already destroyed during shutdown


class DatabaseLogHandler(logging.Handler):
    """Writes records to ``application_logs``; never raises into the caller."""

    def __init__(self, repository: LogRepository, max_rows: int) -> None:
        """Create a handler that stores records in the database.

        Args:
            repository: Repository for the ``application_logs`` table.
            max_rows: Number of rows kept when old rows are pruned.
        """
        super().__init__()
        self._repository = repository
        self._max_rows = max_rows
        self._guard = threading.local()
        self._since_prune = 0

    def emit(self, record: logging.LogRecord) -> None:
        """Store a record in the database, pruning old rows every 1000 records.

        Records logged while a row is being written are skipped to avoid
        recursion. Failures go to ``handleError`` instead of raising.

        Args:
            record: Record to store.
        """
        if getattr(self._guard, "busy", False):
            return  # a log call made while writing a log row
        self._guard.busy = True
        try:
            entry = record_to_dict(record)
            self._repository.add(
                entry["timestamp"], entry["level"], entry["logger"],
                entry["message"], entry["context"],
            )
            self._since_prune += 1
            if self._since_prune >= 1000:
                self._since_prune = 0
                self._repository.prune(self._max_rows)
        except Exception:
            self.handleError(record)
        finally:
            self._guard.busy = False


def configure_logging(
    level: str,
    log_dir: Path | None = None,
    emitter: LogEmitter | None = None,
    repository: LogRepository | None = None,
    max_database_rows: int = 50000,
) -> list[logging.Handler]:
    """Install console, file, Qt and database handlers on the root logger.

    Args:
        level: Root log level name, e.g. ``"INFO"``.
        log_dir: Folder for the rotating ``workbench.log`` text file (5 MB,
            5 old copies), or None to skip file logging.
        emitter: Qt emitter for the logs page, or None.
        repository: Log repository for database logging, or None.
        max_database_rows: Row limit for the database log.

    Returns:
        The installed handlers, for later removal.
    """
    root = logging.getLogger()
    root.setLevel(level)
    handlers: list[logging.Handler] = []

    console = logging.StreamHandler()
    console.setFormatter(TextFormatter())
    handlers.append(console)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_dir / LOG_FILE_NAME, maxBytes=5_000_000, backupCount=5, encoding="utf-8"
        )
        file_handler.setFormatter(TextFormatter())
        handlers.append(file_handler)
    if emitter is not None:
        handlers.append(QtLogHandler(emitter))
    if repository is not None:
        handlers.append(DatabaseLogHandler(repository, max_database_rows))

    for handler in handlers:
        root.addHandler(handler)
    return handlers


def remove_handlers(handlers: list[logging.Handler]) -> None:
    """Detach handlers from the root logger and close them.

    Args:
        handlers: Handlers returned by :func:`configure_logging`.
    """
    root = logging.getLogger()
    for handler in handlers:
        root.removeHandler(handler)
        handler.close()
