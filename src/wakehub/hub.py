"""Process state: database, cipher and the bearer token."""

from __future__ import annotations

import logging
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from wakehub.config import Settings
from wakehub.crypto import decrypt, encrypt, load_cipher
from wakehub.db import connect
from wakehub.disk import PAUSE_BYTES, RESUME_BYTES, free_bytes, is_full_error
from wakehub.errors import WakeHubError

log = logging.getLogger("wakehub")

_hub: Hub | None = None


class Hub:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.lock = threading.RLock()
        self._tx = threading.local()
        self._background_stop = threading.Event()
        self._workers: list[threading.Thread] = []
        self._closed = False
        self.logging_paused = False
        self._pause_noted = False
        self.memory_sessions: dict[str, str] = {}
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.config_dir.mkdir(parents=True, exist_ok=True)
        self.db = connect(settings.data_dir / "wakehub.sqlite3")
        if getattr(connect, "disk_full", False) or self.free_space() < PAUSE_BYTES:
            self.pause_logging()
        self.cipher = load_cipher(settings.config_dir, settings.secret_key)
        self.token = self._load_or_create_token()
        self._boot_housekeeping()
        self._attempts: dict[str, list[float]] = {}
        self._attempt_lock = threading.Lock()

    @classmethod
    def open(cls, settings: Settings) -> Hub:
        return cls(settings)

    def track_background(self, thread: threading.Thread) -> None:
        self._workers.append(thread)

    def stopping(self) -> bool:
        return self._background_stop.is_set() or self._closed

    def stop_background(self) -> None:
        self._background_stop.set()

    def join_background(self, timeout: float = 5.0) -> None:
        self.stop_background()
        for thread in list(self._workers):
            if thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout)

    def close(self) -> None:
        # Wait out workers before closing. sqlite can segfault if another thread is mid-query.
        self.join_background()
        with self.lock:
            if self._closed:
                return
            self._closed = True
            self.db.close()

    def _skip_locked(self) -> bool:
        if self._closed:
            return True
        # A worker that has been told to stop must not start another statement.
        return self._background_stop.is_set() and threading.current_thread() in self._workers

    def _load_or_create_token(self) -> str:
        row = self.db.execute("SELECT value FROM settings WHERE key = 'api_token'").fetchone()
        if row is not None:
            try:
                token = decrypt(self.cipher, row["value"])
                self._publish_token(token)
                return token
            except WakeHubError:
                # The key file was replaced. A token we cannot read is useless, so mint a new one.
                log.warning("stored API token could not be decrypted; generating a new token")
        token = secrets.token_urlsafe(32)
        self._write_setting("api_token", encrypt(self.cipher, token))
        self._publish_token(token)
        return token

    def _boot_housekeeping(self) -> None:
        from wakehub.controls import fold_linked_controls
        from wakehub.metrics import backfill_power_buckets

        for step in (backfill_power_buckets, self._ensure_cors_default, self._abandon_running_scans, fold_linked_controls):
            try:
                step(self) if step in {backfill_power_buckets, fold_linked_controls} else step()
            except (OSError, sqlite3.Error, WakeHubError) as exc:
                if is_full_error(exc):
                    self.pause_logging()
                    continue
                raise

    def _abandon_running_scans(self) -> None:
        # The scan thread dies with the process. A leftover running row would block every later scan.
        now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        self.write(
            "UPDATE scans SET status = 'error', message = ?, finished_at = ? WHERE status = 'running'",
            ("interrupted by restart", now),
        )

    def _ensure_cors_default(self) -> None:
        row = self.db.execute("SELECT value FROM settings WHERE key = 'cors_origins'").fetchone()
        if row is None:
            self._write_setting("cors_origins", ",".join(self.settings.cors_origins))

    def _write_setting(self, key: str, value: str) -> None:
        with self.lock:
            try:
                self.db.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, value),
                )
                self.db.commit()
            except (OSError, sqlite3.Error) as exc:
                self._note_disk_error(exc)
                raise WakeHubError("disk is full") from exc

    def setting(self, key: str, default: str | None = None) -> str | None:
        with self.lock:
            if self._skip_locked():
                return default
            row = self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        return row["value"]

    def cors_origins(self) -> list[str]:
        raw = self.setting("cors_origins")
        if raw is None:
            raw = ",".join(self.settings.cors_origins)
        return [part.strip() for part in raw.split(",") if part.strip()]

    def _publish_token(self, token: str) -> None:
        # The file is how an operator completes first-run setup. The log line is the same secret.
        path = self.settings.config_dir / "token"
        try:
            path.write_text(token + "\n", encoding="utf-8")
            os.chmod(path, 0o600)
            log.info("API token written to %s", path)
            log.info("Wake Hub API token: %s", token)
        except OSError as exc:
            self._note_disk_error(exc)
            log.info("Wake Hub API token: %s", token)

    def rotate_token(self) -> str:
        token = secrets.token_urlsafe(32)
        self._write_setting("api_token", encrypt(self.cipher, token))
        self.token = token
        self._publish_token(token)
        self.memory_sessions.clear()
        self.write_log("DELETE FROM ui_sessions")
        return token

    def note_attempt(self, key: str, *, ok: bool) -> None:
        now = time.monotonic()
        with self._attempt_lock:
            recent = [stamp for stamp in self._attempts.get(key, []) if now - stamp < 900]
            if not ok:
                recent.append(now)
            self._attempts[key] = [] if ok else recent

    def attempts_blocked(self, key: str) -> bool:
        now = time.monotonic()
        with self._attempt_lock:
            recent = [stamp for stamp in self._attempts.get(key, []) if now - stamp < 900]
            self._attempts[key] = recent
            return len(recent) >= 5

    def query(self, sql: str, params: tuple[Any, ...] = ()) -> list[Any]:
        with self.lock:
            if self._skip_locked():
                return []
            return list(self.db.execute(sql, params).fetchall())

    def query_one(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        with self.lock:
            if self._skip_locked():
                return None
            return self.db.execute(sql, params).fetchone()

    def free_space(self) -> int:
        return free_bytes(self.settings.data_dir)

    def refresh_disk_state(self) -> None:
        free = self.free_space()
        if self.logging_paused:
            if free >= RESUME_BYTES:
                self.resume_logging()
            return
        if free < PAUSE_BYTES:
            self.pause_logging()

    def space_ok(self) -> bool:
        self.refresh_disk_state()
        return not self.logging_paused

    def pause_logging(self) -> None:
        self.logging_paused = True
        if not self._pause_noted:
            self._pause_noted = True
            log.warning("disk is full; logging paused with %s bytes free", self.free_space())

    def resume_logging(self) -> None:
        if self.logging_paused:
            log.info("disk space recovered; logging resumed")
        self.logging_paused = False
        self._pause_noted = False

    def _note_disk_error(self, exc: BaseException) -> None:
        if is_full_error(exc):
            self.pause_logging()
            return
        raise exc

    def write_log(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        if not self.space_ok():
            return 0
        try:
            return self.write(sql, params)
        except (OSError, sqlite3.Error, WakeHubError) as exc:
            if is_full_error(exc) or (isinstance(exc, WakeHubError) and "disk is full" in str(exc)):
                self.pause_logging()
                return 0
            raise

    def write(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        with self.lock:
            if self._skip_locked():
                return 0
            try:
                cursor = self.db.execute(sql, params)
                if self._tx_depth() == 0:
                    self.db.commit()
                return int(cursor.lastrowid or 0)
            except (OSError, sqlite3.Error) as exc:
                if self._tx_depth() == 0:
                    try:
                        self.db.rollback()
                    except sqlite3.Error:
                        pass
                self._note_disk_error(exc)
                raise WakeHubError("disk is full") from exc

    def write_many(self, statements: list[tuple[str, tuple[Any, ...]]]) -> None:
        with self.lock:
            if self._skip_locked():
                return
            try:
                for sql, params in statements:
                    self.db.execute(sql, params)
                if self._tx_depth() == 0:
                    self.db.commit()
            except (OSError, sqlite3.Error) as exc:
                if self._tx_depth() == 0:
                    try:
                        self.db.rollback()
                    except sqlite3.Error:
                        pass
                self._note_disk_error(exc)
                raise WakeHubError("disk is full") from exc

    def _tx_depth(self) -> int:
        return int(getattr(self._tx, "depth", 0) or 0)

    def after_commit(self, callback) -> None:
        """Run callback after this thread's transaction commits. It must not assume hub.lock is held."""
        if self._tx_depth():
            self._tx.callbacks.append(callback)
        else:
            callback()

    @contextmanager
    def transaction(self):
        """Hold every write until the block finishes, and undo them all if it raises.

        Depth and after-commit work belong to the calling thread, so one save cannot
        run or drop another's follow-up. The lock covers the database work only.
        """
        local = self._tx
        local.depth = self._tx_depth() + 1
        if local.depth == 1:
            local.callbacks = []
        callbacks: list = []
        try:
            with self.lock:
                try:
                    yield
                    if local.depth == 1:
                        self.db.commit()
                        callbacks = list(local.callbacks)
                        local.callbacks = []
                except BaseException as exc:
                    if local.depth == 1:
                        try:
                            self.db.rollback()
                        except sqlite3.Error:
                            pass
                        local.callbacks = []
                    if is_full_error(exc):
                        self.pause_logging()
                    raise
        finally:
            local.depth -= 1
        for callback in callbacks:
            callback()


def set_hub(hub: Hub) -> None:
    global _hub
    _hub = hub


def get_hub() -> Hub:
    if _hub is None:
        raise RuntimeError("Wake Hub is not initialized")
    return _hub
