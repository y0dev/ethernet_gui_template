"""Application log file: plain text, one line per record."""

from __future__ import annotations

import logging

from app.core.logging_setup import LOG_FILE_NAME, TextFormatter, configure_logging, remove_handlers


def test_log_file_is_plain_text(tmp_path):
    """Records go to workbench.log as readable lines with key=value context and tracebacks."""
    handlers = configure_logging("INFO", tmp_path)
    log = logging.getLogger("app.test")
    try:
        log.info("device connected", extra={"context": {"peer": "10.0.0.5:4100", "name": "Board A"}})
        log.debug("not written at INFO")
        try:
            raise ValueError("bad frame")
        except ValueError:
            log.exception("decode failed")
    finally:
        remove_handlers(handlers)
    assert not list(tmp_path.glob("*.jsonl"))
    text = (tmp_path / LOG_FILE_NAME).read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines[0] == '[INFO] device connected  peer=10.0.0.5:4100 name="Board A"'
    assert "not written" not in text
    assert lines[1] == "[ERROR] decode failed"
    assert "Traceback" in text and "ValueError: bad frame" in text


def test_formatter_leaves_the_record_unchanged():
    """Adding the context does not change the record other handlers see."""
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "value %d", (5,), None)
    record.context = {"a": [1, 2]}
    assert TextFormatter().format(record) == "[INFO] value 5  a=[1, 2]"
    assert record.getMessage() == "value 5"
