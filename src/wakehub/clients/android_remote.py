"""Google TV remote protocol v2 through androidtvremote2."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Any

from wakehub.clients.android_tv import CONNECT_TIMEOUT_S, PAIR_PORT, REMOTE_PORT
from wakehub.errors import UpstreamError

_LOOP: asyncio.AbstractEventLoop | None = None
_THREAD: threading.Thread | None = None
_LOOP_LOCK = threading.Lock()


def _loop() -> asyncio.AbstractEventLoop:
    global _LOOP, _THREAD
    with _LOOP_LOCK:
        if _LOOP is not None:
            return _LOOP
        loop = asyncio.new_event_loop()

        def run() -> None:
            asyncio.set_event_loop(loop)
            loop.run_forever()

        thread = threading.Thread(target=run, name="androidtv-remote", daemon=True)
        thread.start()
        _LOOP = loop
        _THREAD = thread
        return loop


def _run(coro, timeout: float = CONNECT_TIMEOUT_S + 2):
    future = asyncio.run_coroutine_threadsafe(coro, _loop())
    try:
        return future.result(timeout=timeout)
    except Exception as exc:
        future.cancel()
        raise UpstreamError(str(exc)) from exc


class RemoteProtocolTransport:
    def __init__(self, host: str, certfile: str, keyfile: str, *, paired: bool = False):
        self.host = host
        self.certfile = certfile
        self.keyfile = keyfile
        self._paired = paired
        self._remote = None

    @property
    def paired(self) -> bool:
        return self._paired

    def connect(self) -> None:
        remote = self._client()
        _run(remote.async_connect())
        self._paired = True

    def start_pairing(self) -> None:
        remote = self._client()
        _run(remote.async_start_pairing(), timeout=CONNECT_TIMEOUT_S + 4)

    def finish_pairing(self, code: str) -> None:
        remote = self._client()
        _run(remote.async_finish_pairing(code), timeout=CONNECT_TIMEOUT_S + 4)
        self._paired = True

    def send_key(self, key: str, direction: str) -> None:
        remote = self._ready()
        remote.send_key_command(key, direction)

    def send_text(self, text: str) -> None:
        remote = self._ready()
        remote.send_text(text)

    def launch(self, target: str) -> None:
        remote = self._ready()
        remote.send_launch_app_command(target)

    def status(self) -> dict[str, Any]:
        remote = self._ready()
        info = remote.device_info
        return {
            "on": bool(remote.is_on),
            "app": str(remote.current_app or ""),
            "model": str(getattr(info, "model", "") or ""),
            "manufacturer": str(getattr(info, "manufacturer", "") or ""),
        }

    def close(self) -> None:
        remote = self._remote
        self._remote = None
        if remote is None:
            return
        try:
            remote.disconnect()
        except Exception:
            return

    def _ready(self):
        if self._remote is None:
            self.connect()
        return self._remote

    def _client(self):
        if self._remote is not None:
            return self._remote
        try:
            from androidtvremote2 import AndroidTVRemote
        except ImportError as exc:
            raise UpstreamError("remote failed: androidtvremote2 is not installed") from exc
        if not Path(self.certfile).is_file() or not Path(self.keyfile).is_file():
            raise UpstreamError("remote failed: the client certificate is missing")
        self._remote = AndroidTVRemote(
            "Wake Hub",
            self.certfile,
            self.keyfile,
            self.host,
            api_port=REMOTE_PORT,
            pair_port=PAIR_PORT,
        )
        return self._remote
