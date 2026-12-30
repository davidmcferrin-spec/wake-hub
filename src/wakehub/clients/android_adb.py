"""ADB over TCP using adb-shell. The RSA key is supplied by the caller."""

from __future__ import annotations

from wakehub.clients.android_tv import ADB_PORT, CONNECT_TIMEOUT_S, SHELL_TIMEOUT_S
from wakehub.errors import UpstreamError


class AdbShellTransport:
    def __init__(self, host: str, private_key: str, public_key: str, *, port: int = ADB_PORT):
        self.host = host
        self.port = int(port)
        self._private = private_key
        self._public = public_key
        self._device = None
        self._authorized = False

    @property
    def authorized(self) -> bool:
        return self._authorized

    def connect(self) -> None:
        if self._device is not None and self._authorized:
            return
        try:
            from adb_shell.adb_device import AdbDeviceTcp
            from adb_shell.auth.sign_pythonrsa import PythonRSASigner
        except ImportError as exc:
            raise UpstreamError("ADB failed: adb-shell is not installed") from exc
        signer = PythonRSASigner(self._public, self._private)
        device = AdbDeviceTcp(self.host, self.port, default_transport_timeout_s=CONNECT_TIMEOUT_S)
        try:
            device.connect(rsa_keys=[signer], transport_timeout_s=CONNECT_TIMEOUT_S, auth_timeout_s=CONNECT_TIMEOUT_S)
        except Exception as exc:
            self._authorized = False
            raise UpstreamError(str(exc)) from exc
        self._device = device
        self._authorized = bool(getattr(device, "available", True))

    def shell(self, command: str) -> str:
        if self._device is None:
            self.connect()
        try:
            output = self._device.shell(command, timeout_s=SHELL_TIMEOUT_S)
        except TypeError:
            output = self._device.shell(command)
        except Exception as exc:
            self.close()
            raise UpstreamError(str(exc)) from exc
        return str(output or "")

    def close(self) -> None:
        device = self._device
        self._device = None
        self._authorized = False
        if device is None:
            return
        try:
            device.close()
        except Exception:
            return
