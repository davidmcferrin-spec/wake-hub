"""Google TV remote protocol v2 through androidtvremote2."""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from typing import Any

from wakehub.clients.android_tv import CONNECT_TIMEOUT_S, PAIR_PORT, REMOTE_PORT
from wakehub.errors import UpstreamError, WakeHubError

PAIR_TTL_S = 90
_LOOP: asyncio.AbstractEventLoop | None = None
_THREAD: threading.Thread | None = None
_LOOP_LOCK = threading.Lock()
_PAIRING: dict[int, dict[str, Any]] = {}
_PAIRING_LOCK = threading.Lock()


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


def hold_pairing(tv_id: int, transport: "RemoteProtocolTransport") -> None:
    drop_pairing(tv_id)
    timer = threading.Timer(PAIR_TTL_S, drop_pairing, args=(tv_id,))
    timer.daemon = True
    with _PAIRING_LOCK:
        _PAIRING[tv_id] = {"transport": transport, "timer": timer, "expires": time.monotonic() + PAIR_TTL_S}
    timer.start()


def take_pairing(tv_id: int) -> "RemoteProtocolTransport":
    with _PAIRING_LOCK:
        item = _PAIRING.pop(tv_id, None)
    if item is None:
        raise WakeHubError("remote failed: start pairing first")
    item["timer"].cancel()
    if time.monotonic() > item["expires"]:
        item["transport"].close()
        raise WakeHubError("remote failed: pairing timed out")
    return item["transport"]


def drop_pairing(tv_id: int) -> None:
    with _PAIRING_LOCK:
        item = _PAIRING.pop(tv_id, None)
    if item is None:
        return
    item["timer"].cancel()
    try:
        item["transport"].close()
    except Exception:
        return


class RemoteProtocolTransport:
    def __init__(self, host: str, certfile: str, keyfile: str, *, paired: bool = False, api_port: int = REMOTE_PORT):
        self.host = host
        self.certfile = certfile
        self.keyfile = keyfile
        self.api_port = int(api_port)
        self._paired = paired
        self._remote = None

    @property
    def paired(self) -> bool:
        return self._paired

    def connect(self) -> None:
        remote = self._client()
        _run(self._connect(remote))
        self._paired = True

    def start_pairing(self) -> None:
        remote = self._client()
        _run(self._start_pairing(remote), timeout=CONNECT_TIMEOUT_S + 4)

    def finish_pairing(self, code: str) -> None:
        remote = self._client()
        _run(self._finish_pairing(remote, code), timeout=CONNECT_TIMEOUT_S + 4)
        self._paired = True

    def send_key(self, key: str, direction: str) -> None:
        remote = self._ready()
        _run(self._send(remote, "key", key, direction))

    def send_text(self, text: str) -> None:
        remote = self._ready()
        _run(self._send(remote, "text", text))

    def launch(self, target: str) -> None:
        remote = self._ready()
        _run(self._send(remote, "launch", target))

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
        loop = _loop()

        def _disconnect() -> None:
            try:
                remote.disconnect()
            except Exception:
                return

        loop.call_soon_threadsafe(_disconnect)

    def _ready(self):
        remote = self._client()
        if _run(self._alive(remote)):
            return remote
        try:
            _run(self._connect(remote))
        except Exception as exc:
            self.close()
            raise UpstreamError(f"remote failed: {exc}") from exc
        if not _run(self._alive(remote)):
            self.close()
            raise UpstreamError("remote failed: connection closed")
        self._paired = True
        return remote

    def _client(self):
        if self._remote is not None:
            return self._remote
        try:
            from androidtvremote2 import AndroidTVRemote
        except ImportError as exc:
            raise UpstreamError("remote failed: androidtvremote2 is not installed") from exc
        if not Path(self.certfile).is_file() or not Path(self.keyfile).is_file():
            raise UpstreamError("remote failed: the client certificate is missing")
        # The library asks for a running loop unless one is passed in.
        self._remote = AndroidTVRemote(
            "Wake Hub",
            self.certfile,
            self.keyfile,
            self.host,
            api_port=self.api_port,
            pair_port=PAIR_PORT,
            loop=_loop(),
        )
        return self._remote

    async def _alive(self, remote) -> bool:
        protocol = getattr(remote, "_remote_message_protocol", None)
        transport = getattr(protocol, "transport", None) if protocol is not None else None
        return transport is not None and not transport.is_closing()

    async def _connect(self, remote) -> None:
        try:
            await remote.async_connect()
        except asyncio.CancelledError:
            remote.disconnect()
            raise
        except Exception:
            remote.disconnect()
            raise

    async def _start_pairing(self, remote) -> None:
        try:
            await remote.async_start_pairing()
        except asyncio.CancelledError:
            remote.disconnect()
            raise
        except Exception:
            remote.disconnect()
            raise

    async def _finish_pairing(self, remote, code: str) -> None:
        try:
            await remote.async_finish_pairing(code)
        except asyncio.CancelledError:
            remote.disconnect()
            raise
        except Exception:
            remote.disconnect()
            raise

    async def _send(self, remote, kind: str, *args: str) -> None:
        if kind == "key":
            remote.send_key_command(args[0], args[1])
        elif kind == "text":
            remote.send_text(args[0])
        else:
            remote.send_launch_app_command(args[0])
        await self._flush(remote)
        if not await self._alive(remote):
            raise UpstreamError("remote failed: connection closed")

    async def _flush(self, remote) -> None:
        protocol = getattr(remote, "_remote_message_protocol", None)
        transport = getattr(protocol, "transport", None) if protocol is not None else None
        if transport is None:
            return
        deadline = time.monotonic() + CONNECT_TIMEOUT_S
        while transport.get_write_buffer_size() > 0:
            if time.monotonic() >= deadline:
                raise UpstreamError("remote failed: write timed out")
            await asyncio.sleep(0.01)
