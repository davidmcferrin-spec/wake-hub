"""Samsung Tizen remote control. WebSocket on the TV, plus HTTP device info.

The set shows Allow the first time a remote connects, and then sends a token.
Power on from standby is a Wake-on-LAN packet. The TV has to have Power On
with Mobile, or network standby, or that packet does nothing.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import socket
import ssl
import time
from typing import Any
from urllib.parse import quote

import httpx

from wakehub.errors import UpstreamError, WakeHubError
from wakehub.inventory import host_for_url

log = logging.getLogger("wakehub.samsung")

APP_NAME = "Wake Hub"
_KEY = re.compile(r"^KEY_[A-Z0-9_]{1,32}$")
_INFO = "/api/v2/"
_CHANNEL = "/api/v2/channels/samsung.remote.control"


def parse_device_info(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise UpstreamError("Samsung device info was not JSON")
    device = body.get("device") if isinstance(body.get("device"), dict) else {}
    label = " ".join(
        str(part)
        for part in (body.get("type"), body.get("name"), device.get("type"), device.get("name"), device.get("OS"))
        if part
    ).lower()
    if "samsung" not in label and "tizen" not in label and "PowerState" not in device:
        raise UpstreamError("Samsung device info was not recognized")
    power = str(device.get("PowerState") or "").strip().lower()
    if power == "on":
        state, on = "On", True
    elif power == "standby":
        state, on = "Standby", False
    elif power:
        state, on = "Off", False
    else:
        # Older sets answer the page without PowerState while they are on.
        state, on = "On", True
    return {
        "name": str(device.get("name") or body.get("name") or ""),
        "model": str(device.get("modelName") or device.get("model") or ""),
        "power_state": state,
        "on": on,
        "reachable": True,
        "mac": str(device.get("wifiMac") or ""),
    }


def samsung_ssdp(body: str) -> bool:
    text = body.lower()
    return "samsung.com:device:remotecontrolreceiver" in text


def discover_tvs(timeout: float = 0.8) -> list[str]:
    """Ask the LAN for Samsung remote receivers. Silence means none answered."""
    message = (
        "M-SEARCH * HTTP/1.1\r\n"
        "HOST: 239.255.255.250:1900\r\n"
        'MAN: "ssdp:discover"\r\n'
        "MX: 1\r\n"
        "ST: urn:samsung.com:device:RemoteControlReceiver:1\r\n"
        "\r\n"
    )
    found: list[str] = []
    seen: set[str] = set()
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        sock.settimeout(0.2)
        sock.sendto(message.encode("ascii"), ("239.255.255.250", 1900))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                packet, addr = sock.recvfrom(4096)
            except (TimeoutError, OSError):
                continue
            if samsung_ssdp(packet.decode("utf-8", "replace")) and addr[0] not in seen:
                seen.add(addr[0])
                found.append(addr[0])
        sock.close()
    except Exception:
        # A closed multicast socket must not fail the scan that asked.
        return found
    return found


def validate_key(key: str) -> str:
    text = str(key or "").strip()
    if not _KEY.fullmatch(text):
        raise WakeHubError("key must look like KEY_VOLUP")
    return text


def _click(key: str) -> dict[str, Any]:
    return {
        "method": "ms.remote.control",
        "params": {
            "Cmd": "Click",
            "DataOfCmd": key,
            "Option": "false",
            "TypeOfRemote": "SendRemoteKey",
        },
    }


def _load_message(raw: Any) -> dict[str, Any]:
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")
    try:
        message = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise UpstreamError("the Samsung TV sent a remote reply that was not JSON") from exc
    if not isinstance(message, dict):
        raise UpstreamError("the Samsung TV sent a remote reply that was not JSON")
    return message


def _token_from(message: dict[str, Any]) -> str:
    data = message.get("data")
    if isinstance(data, dict):
        return str(data.get("token") or "")
    return ""


def _refused(message: dict[str, Any]) -> bool:
    event = str(message.get("event") or "")
    return event in {"ms.channel.unauthorized", "ms.channel.timeOut"}


def _redact(text: str, token: str) -> str:
    if not token:
        return text
    quoted = quote(token, safe="")
    return text.replace(token, "[token]").replace(quoted, "[token]")


class SamsungClient:
    def __init__(
        self,
        host: str,
        *,
        token: str = "",
        timeout: float = 4,
        http: httpx.Client | None = None,
        connect=None,
    ):
        self.host = host
        self.token = token or ""
        self.timeout = timeout
        self._owns = http is None
        self._http = http or httpx.Client(timeout=timeout)
        self._connect = connect or _open_socket

    def close(self) -> None:
        if self._owns:
            self._http.close()

    def device_info(self) -> dict[str, Any]:
        url = f"http://{host_for_url(self.host)}:8001{_INFO}"
        try:
            response = self._http.get(url)
        except httpx.HTTPError as exc:
            raise UpstreamError("the Samsung TV did not answer device info") from exc
        if response.status_code >= 400:
            raise UpstreamError("the Samsung TV did not answer device info")
        try:
            body = response.json()
        except json.JSONDecodeError as exc:
            raise UpstreamError("Samsung device info was not JSON") from exc
        return parse_device_info(body)

    def pair(self) -> str:
        token = self._exchange(None, timeout=20)
        if not token:
            raise UpstreamError("the TV did not return a token; press Allow on the TV and pair again")
        self.token = token
        return token

    def send_key(self, key: str) -> str:
        """Send one remote key. Returns a replacement token when the TV issued one."""
        name = validate_key(key)
        token = self._exchange(name, timeout=self.timeout)
        if token:
            self.token = token
        return token

    def _exchange(self, key: str | None, *, timeout: float) -> str:
        targets = self._targets()
        deadline = time.monotonic() + timeout
        share = timeout / len(targets)
        for url, secure in targets:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            # A dead 8002 must leave time to try 8001 inside the same budget.
            attempt = min(share, remaining)
            try:
                with self._connect(url, secure, attempt) as socket:
                    message = _load_message(socket.recv(timeout=attempt))
                    if _refused(message):
                        raise UpstreamError("the TV refused the remote; pair again and press Allow on the TV")
                    token = _token_from(message)
                    if key:
                        socket.send(json.dumps(_click(key)))
                    return token
            except UpstreamError:
                raise
            except Exception as exc:
                detail = _redact(str(exc), self.token)
                log.warning("samsung remote connection failed: %s", detail)
        raise UpstreamError("the Samsung TV did not accept the remote connection")

    def _targets(self) -> list[tuple[str, bool]]:
        host = host_for_url(self.host)
        name = quote(base64.b64encode(APP_NAME.encode()).decode())
        token = f"&token={quote(self.token)}" if self.token else ""
        query = f"name={name}{token}"
        # 8002 is the current TLS remote. 8001 is the older plain socket.
        return [
            (f"wss://{host}:8002{_CHANNEL}?{query}", True),
            (f"ws://{host}:8001{_CHANNEL}?{query}", False),
        ]


def _open_socket(url: str, secure: bool, timeout: float):
    from websockets.sync.client import connect

    ssl_context = None
    if secure:
        # The TV presents its own certificate, not one from a public authority.
        ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ssl_context.check_hostname = False
        ssl_context.verify_mode = ssl.CERT_NONE
    return connect(url, ssl=ssl_context, open_timeout=timeout, close_timeout=2)
