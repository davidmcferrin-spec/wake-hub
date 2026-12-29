"""Disk-full detection. Control keeps running; logging pauses until space returns."""

from __future__ import annotations

import errno
import logging
import shutil
import sqlite3
import sys
from copy import deepcopy
from pathlib import Path

from wakehub.errors import WakeHubError

log = logging.getLogger("wakehub.disk")

PAUSE_BYTES = 5_000_000
RESUME_BYTES = 10_000_000
RESERVE_BYTES = PAUSE_BYTES


def free_bytes(path: Path) -> int:
    try:
        return int(shutil.disk_usage(path).free)
    except OSError:
        return 0


def is_full_error(exc: BaseException | None) -> bool:
    seen: set[int] = set()
    current = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, OSError) and current.errno == errno.ENOSPC:
            return True
        if isinstance(current, sqlite3.Error):
            text = str(current).lower()
            if "database or disk is full" in text or "disk is full" in text:
                return True
        if isinstance(current, WakeHubError) and "disk is full" in str(current).lower():
            return True
        current = current.__cause__ or current.__context__
    return False


class SafeLogHandler(logging.Handler):
    """Drop log records when the disk cannot take them."""

    def __init__(self, inner: logging.Handler):
        super().__init__(inner.level)
        self.inner = inner
        if inner.formatter is not None:
            self.setFormatter(inner.formatter)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.inner.emit(record)
        except Exception:
            self.handleError(record)

    def handleError(self, record: logging.LogRecord) -> None:
        if is_full_error(sys.exc_info()[1]):
            return
        if not logging.raiseExceptions:
            return
        super().handleError(record)


class SafeStreamHandler(logging.StreamHandler):
    """Stream handler that ignores a full disk."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            super().emit(record)
        except Exception:
            self.handleError(record)

    def handleError(self, record: logging.LogRecord) -> None:
        if is_full_error(sys.exc_info()[1]):
            return
        if not logging.raiseExceptions:
            return
        super().handleError(record)


def safe_uvicorn_log_config() -> dict:
    from uvicorn.config import LOGGING_CONFIG

    config = deepcopy(LOGGING_CONFIG)
    for handler in config.get("handlers", {}).values():
        handler["class"] = "wakehub.disk.SafeStreamHandler"
    return config
