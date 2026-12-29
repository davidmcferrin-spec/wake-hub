"""Disk-full detection. Control keeps running; logging pauses until space returns."""

from __future__ import annotations

import errno
import logging
import shutil
import sqlite3
from pathlib import Path

log = logging.getLogger("wakehub.disk")

RESERVE_BYTES = 1_000_000


def free_bytes(path: Path) -> int:
    try:
        return int(shutil.disk_usage(path).free)
    except OSError:
        return 0


def is_full_error(exc: BaseException) -> bool:
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return True
    if isinstance(exc, sqlite3.Error):
        text = str(exc).lower()
        return "database or disk is full" in text or "disk is full" in text
    return False


class SafeLogHandler(logging.Handler):
    """Drop log records when the disk cannot take them."""

    def __init__(self, inner: logging.Handler):
        super().__init__(inner.level)
        self.inner = inner

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.inner.emit(record)
        except OSError as exc:
            if not is_full_error(exc):
                raise
