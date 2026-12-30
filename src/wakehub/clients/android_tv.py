"""Android TV and Google TV control. ADB is primary; the remote protocol is the fallback.

Every shell line is built from validated parts. There is no command passthrough.
"""

from __future__ import annotations

import re
import shlex
import socket
import struct
import threading
import time
from typing import Any, Protocol

from wakehub.errors import ConfirmationRequired, UpstreamError, WakeHubError

TRANSPORTS = frozenset({"auto", "adb", "remote"})
TEXT_MAX = 200
TEXT_BUDGET_S = 18
KEY_SEQUENCE_MAX = 16
ADB_PORT = 5555
REMOTE_PORT = 6466
PAIR_PORT = 6467
CONNECT_TIMEOUT_S = 4
SHELL_TIMEOUT_S = 4

# Named keys the remote and ADB paths both accept. Values are Android keycodes.
KEYS = {
    "Home": "KEYCODE_HOME",
    "Back": "KEYCODE_BACK",
    "Up": "KEYCODE_DPAD_UP",
    "Down": "KEYCODE_DPAD_DOWN",
    "Left": "KEYCODE_DPAD_LEFT",
    "Right": "KEYCODE_DPAD_RIGHT",
    "Select": "KEYCODE_DPAD_CENTER",
    "Enter": "KEYCODE_ENTER",
    "Menu": "KEYCODE_MENU",
    "Search": "KEYCODE_SEARCH",
    "Play": "KEYCODE_MEDIA_PLAY",
    "Pause": "KEYCODE_MEDIA_PAUSE",
    "PlayPause": "KEYCODE_MEDIA_PLAY_PAUSE",
    "Stop": "KEYCODE_MEDIA_STOP",
    "Next": "KEYCODE_MEDIA_NEXT",
    "Previous": "KEYCODE_MEDIA_PREVIOUS",
    "Rewind": "KEYCODE_MEDIA_REWIND",
    "FastForward": "KEYCODE_MEDIA_FAST_FORWARD",
    "VolumeUp": "KEYCODE_VOLUME_UP",
    "VolumeDown": "KEYCODE_VOLUME_DOWN",
    "VolumeMute": "KEYCODE_VOLUME_MUTE",
    "Mute": "KEYCODE_MUTE",
    "Wake": "KEYCODE_WAKEUP",
    "Sleep": "KEYCODE_SLEEP",
    "ChannelUp": "KEYCODE_CHANNEL_UP",
    "ChannelDown": "KEYCODE_CHANNEL_DOWN",
    "Info": "KEYCODE_INFO",
    "Guide": "KEYCODE_GUIDE",
    "Settings": "KEYCODE_SETTINGS",
    "Tv": "KEYCODE_TV",
    "Input": "KEYCODE_TV_INPUT",
    "Delete": "KEYCODE_DEL",
}
for _digit in range(10):
    KEYS[str(_digit)] = f"KEYCODE_{_digit}"

POWER_OFF_KEYS = frozenset({"Sleep"})
_PACKAGE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")
_LINK = re.compile(r"^[a-z][a-z0-9+.-]*://[^\s]{1,240}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_WAKE = re.compile(r"mWakefulness=(\w+)")
_FOCUS = re.compile(r"mCurrentFocus=Window\{[^ ]+ [^ ]+ ([^}/]+)")
_RESUMED = re.compile(r"mResumedActivity:.*? ([A-Za-z0-9._]+)/")
_LOCKS: dict[int, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


class AdbTransport(Protocol):
    def connect(self) -> None: ...
    def shell(self, command: str) -> str: ...
    def close(self) -> None: ...
    @property
    def authorized(self) -> bool: ...


class RemoteTransport(Protocol):
    def connect(self) -> None: ...
    def start_pairing(self) -> None: ...
    def finish_pairing(self, code: str) -> None: ...
    def send_key(self, key: str, direction: str) -> None: ...
    def send_text(self, text: str) -> None: ...
    def launch(self, target: str) -> None: ...
    def status(self) -> dict[str, Any]: ...
    def close(self) -> None: ...
    @property
    def paired(self) -> bool: ...


def device_lock(tv_id: int) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(tv_id)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[tv_id] = lock
        return lock


def require_transport(value: object) -> str:
    text = str(value or "auto").strip().lower()
    if text not in TRANSPORTS:
        raise WakeHubError("Android TV transport must be auto, adb, or remote")
    return text


def require_key(value: object) -> str:
    text = str(value or "").strip()
    if text in KEYS:
        return text
    upper = text.upper()
    for name, code in KEYS.items():
        if upper == code or upper == name.upper():
            return name
    raise WakeHubError("Android TV key is not in the allowlist")


def require_package(value: object) -> str:
    text = str(value or "").strip()
    if not _PACKAGE.fullmatch(text):
        raise WakeHubError("Android TV package name is not valid")
    return text


def require_link(value: object) -> str:
    text = str(value or "").strip()
    if _PACKAGE.fullmatch(text):
        return text
    if not _LINK.fullmatch(text):
        raise WakeHubError("Android TV launch target must be a package name or a deep link")
    return text


def require_text(value: object) -> str:
    text = str(value or "")
    if not text:
        raise WakeHubError("Android TV text cannot be empty")
    if len(text) > TEXT_MAX:
        raise WakeHubError(f"Android TV text is limited to {TEXT_MAX} characters")
    if _CONTROL.search(text):
        raise WakeHubError("Android TV text cannot include control characters")
    return text


def require_pair_code(value: object) -> str:
    text = str(value or "").strip().upper()
    if not re.fullmatch(r"[0-9A-F]{6}", text):
        raise WakeHubError("Android TV pairing code must be 6 hex characters")
    return text


def key_command(key: str, event: str = "press") -> str:
    code = KEYS[require_key(key)]
    if event == "press":
        return f"input keyevent {code}"
    if event == "down":
        return f"input keyevent --down {code}"
    if event == "up":
        return f"input keyevent --up {code}"
    raise WakeHubError("Android TV key event must be press, down, or up")


def text_commands(text: str) -> list[str]:
    cleaned = require_text(text)
    # input text turns every %s into a space and has no escape, so split a literal %s.
    parts = re.split(r"(?<=%)(?=s)", cleaned)
    return ["input text " + shlex.quote(part.replace(" ", "%s")) for part in parts]


def text_command(text: str) -> str:
    commands = text_commands(text)
    if len(commands) != 1:
        raise WakeHubError("Android TV text with a literal %s needs more than one command")
    return commands[0]


def launch_command(package: str) -> str:
    checked = require_package(package)
    return f"monkey -p {checked} -c android.intent.category.LEANBACK_LAUNCHER 1"


def parse_wakefulness(body: str) -> dict[str, Any]:
    match = _WAKE.search(body or "")
    wake = match.group(1) if match else ""
    if wake == "Awake":
        state, on = "On", True
    elif wake in {"Asleep", "Dozing"}:
        state, on = "Standby", False
    elif wake:
        state, on = wake, False
    else:
        state, on = "Unknown", False
    return {"wakefulness": wake, "power_state": state, "on": on}


def parse_foreground(body: str) -> str:
    match = _FOCUS.search(body or "") or _RESUMED.search(body or "")
    return match.group(1) if match else ""


def parse_packages(body: str) -> list[dict[str, str]]:
    found = []
    seen: set[str] = set()
    for line in (body or "").splitlines():
        text = line.strip()
        package = ""
        if text.startswith("package:"):
            package = text.split(":", 1)[1].strip()
        elif "packageName=" in text:
            package = text.split("packageName=", 1)[1].split()[0].strip()
        if package and _PACKAGE.fullmatch(package) and package not in seen:
            seen.add(package)
            found.append({"id": package, "name": package})
    return found


def probe_adb(host: str, port: int = ADB_PORT, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def discover_remote(timeout: float = 0.4) -> list[str]:
    """Ask the LAN for _androidtvremote2._tcp. Silence means none answered."""
    query = _mdns_query("_androidtvremote2._tcp.local")
    found: list[str] = []
    seen: set[str] = set()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        sock.settimeout(0.2)
        sock.sendto(query, ("224.0.0.251", 5353))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                packet, addr = sock.recvfrom(2048)
            except (TimeoutError, OSError):
                continue
            if b"_androidtvremote2" not in packet.lower() and b"androidtvremote" not in packet.lower():
                continue
            if addr[0] not in seen:
                seen.add(addr[0])
                found.append(addr[0])
    except OSError:
        return found
    finally:
        sock.close()
    return found


def _mdns_query(name: str) -> bytes:
    header = struct.pack("!HHHHHH", 0, 0, 1, 0, 0, 0)
    labels = b"".join(bytes([len(part)]) + part.encode("ascii") for part in name.split(".")) + b"\x00"
    return header + labels + struct.pack("!HH", 12, 1)


class AndroidTvSession:
    """One TV. The caller holds the per-device lock around network work."""

    def __init__(
        self,
        host: str,
        *,
        transport: str = "auto",
        adb: AdbTransport | None = None,
        remote: RemoteTransport | None = None,
    ):
        self.host = host
        self.transport = require_transport(transport)
        self.adb = adb
        self.remote = remote
        self.used = ""

    def close(self) -> None:
        if self.adb is not None:
            self.adb.close()
        if self.remote is not None:
            self.remote.close()

    def status(self) -> dict[str, Any]:
        errors = []
        if self._want_adb():
            try:
                return self._adb_status()
            except Exception as exc:
                errors.append(f"ADB failed: {exc}")
                if self.transport == "adb":
                    raise UpstreamError(errors[-1]) from exc
        if self._want_remote():
            try:
                return self._remote_status()
            except Exception as exc:
                errors.append(f"remote failed: {exc}")
                raise UpstreamError("; ".join(errors) or f"remote failed: {exc}") from exc
        raise UpstreamError("; ".join(errors) or "Android TV is not reachable over ADB or the remote protocol")

    def power(self, action: str, *, confirm: bool) -> dict[str, Any]:
        if action not in {"on", "off"}:
            raise WakeHubError("Android TV power must be on or off")
        if action == "off" and confirm is not True:
            raise ConfirmationRequired("off can turn the Android TV off; set confirm to true")
        self.send_key("Wake" if action == "on" else "Sleep", confirm=True)
        info = self.status()
        return {"action": action, "ok": True, **info}

    def send_key(self, key: str, *, event: str = "press", confirm: bool = False) -> str:
        name = require_key(key)
        if name in POWER_OFF_KEYS and confirm is not True:
            raise ConfirmationRequired("Sleep can turn the Android TV off; set confirm to true")
        errors = []
        if self._want_adb():
            try:
                self._adb_shell(key_command(name, event))
                self.used = "adb"
                return name
            except Exception as exc:
                errors.append(f"ADB failed: {exc}")
                if self.transport == "adb":
                    raise UpstreamError(errors[-1]) from exc
        if self._want_remote():
            if event not in {"press", "down", "up"}:
                raise WakeHubError("Android TV key event must be press, down, or up")
            direction = {"press": "SHORT", "down": "START_LONG", "up": "END_LONG"}[event]
            try:
                assert self.remote is not None
                self.remote.connect()
                self.remote.send_key(KEYS[name], direction)
                self.used = "remote"
                return name
            except Exception as exc:
                errors.append(f"remote failed: {exc}")
                raise UpstreamError("; ".join(errors)) from exc
        raise UpstreamError("; ".join(errors) or "Android TV key failed")

    def send_keys(self, keys: list[str], *, event: str = "press", delay_ms: int = 80, confirm: bool = False) -> list[str]:
        if not keys:
            raise WakeHubError("Android TV key sequence cannot be empty")
        if len(keys) > KEY_SEQUENCE_MAX:
            raise WakeHubError(f"Android TV key sequence is limited to {KEY_SEQUENCE_MAX} keys")
        delay = _delay_ms(delay_ms)
        sent = []
        for index, key in enumerate(keys):
            sent.append(self.send_key(key, event=event, confirm=confirm))
            if index + 1 < len(keys) and delay:
                time.sleep(delay / 1000)
        return sent

    def send_text(self, text: str) -> str:
        cleaned = require_text(text)
        deadline = time.monotonic() + TEXT_BUDGET_S
        errors = []
        if self._want_adb():
            try:
                for command in text_commands(cleaned):
                    if time.monotonic() >= deadline:
                        raise WakeHubError("Android TV text entry ran out of time")
                    self._adb_shell(command)
                self.used = "adb"
                return cleaned
            except Exception as exc:
                errors.append(f"ADB failed: {exc}")
                if self.transport == "adb":
                    raise UpstreamError(errors[-1]) from exc
        if time.monotonic() >= deadline:
            errors.append("Android TV text entry ran out of time")
            raise UpstreamError("; ".join(errors))
        if self._want_remote():
            try:
                assert self.remote is not None
                self.remote.connect()
                self.remote.send_text(cleaned)
                self.used = "remote"
                return cleaned
            except Exception as exc:
                errors.append(f"remote failed: {exc}")
                raise UpstreamError("; ".join(errors)) from exc
        raise UpstreamError("; ".join(errors) or "Android TV text failed")

    def launch(self, target: str) -> str:
        checked = require_link(target)
        errors = []
        if self._want_adb() and _PACKAGE.fullmatch(checked):
            try:
                self._adb_shell(launch_command(checked))
                self.used = "adb"
                return checked
            except Exception as exc:
                errors.append(f"ADB failed: {exc}")
                if self.transport == "adb":
                    raise UpstreamError(errors[-1]) from exc
        if self._want_remote():
            try:
                assert self.remote is not None
                self.remote.connect()
                self.remote.launch(checked)
                self.used = "remote"
                return checked
            except Exception as exc:
                errors.append(f"remote failed: {exc}")
                raise UpstreamError("; ".join(errors)) from exc
        raise UpstreamError("; ".join(errors) or "Android TV launch failed")

    def apps(self) -> list[dict[str, str]]:
        if not self._want_adb():
            raise UpstreamError("Listing apps needs ADB. Pair ADB, or launch by package name.")
        try:
            body = self._adb_shell(
                "cmd package query-intent-activities -a android.intent.action.MAIN -c android.intent.category.LEANBACK_LAUNCHER"
            )
            apps = parse_packages(body)
            if not apps:
                apps = parse_packages(self._adb_shell("pm list packages -3"))
            self.used = "adb"
            return apps
        except Exception as exc:
            raise UpstreamError(f"ADB failed: {exc}") from exc

    def device_info(self) -> dict[str, Any]:
        errors = []
        if self._want_adb():
            try:
                model = self._adb_shell("getprop ro.product.model").strip()
                version = self._adb_shell("getprop ro.build.version.release").strip()
                manufacturer = self._adb_shell("getprop ro.product.manufacturer").strip()
                self.used = "adb"
                return {"model": model, "android_version": version, "manufacturer": manufacturer, "transport": "adb"}
            except Exception as exc:
                errors.append(f"ADB failed: {exc}")
                if self.transport == "adb":
                    raise UpstreamError(errors[-1]) from exc
        if self._want_remote():
            try:
                info = self._remote_status()
                return {
                    "model": info.get("model") or "",
                    "android_version": "",
                    "manufacturer": info.get("manufacturer") or "",
                    "transport": "remote",
                }
            except Exception as exc:
                errors.append(f"remote failed: {exc}")
                raise UpstreamError("; ".join(errors)) from exc
        raise UpstreamError("; ".join(errors) or "Android TV device info failed")

    def pair_adb(self) -> dict[str, Any]:
        if self.adb is None:
            raise UpstreamError("ADB failed: no ADB transport is configured")
        try:
            self.adb.connect()
        except Exception as exc:
            raise UpstreamError(
                "ADB failed: "
                + str(exc)
                + ". On the TV open Settings, Device Preferences, Developer options, Network debugging, then accept Allow."
            ) from exc
        if not self.adb.authorized:
            raise UpstreamError(
                "ADB failed: the TV has not allowed this computer. Accept Allow on the TV, then pair again."
            )
        self.used = "adb"
        return {"paired": True, "transport": "adb"}

    def start_remote_pair(self) -> dict[str, Any]:
        if self.remote is None:
            raise UpstreamError("remote failed: no remote transport is configured")
        try:
            self.remote.start_pairing()
        except Exception as exc:
            raise UpstreamError(f"remote failed: {exc}") from exc
        return {"pairing": True, "transport": "remote", "message": "Enter the code shown on the TV."}

    def finish_remote_pair(self, code: str) -> dict[str, Any]:
        checked = require_pair_code(code)
        if self.remote is None:
            raise UpstreamError("remote failed: no remote transport is configured")
        try:
            self.remote.finish_pairing(checked)
        except Exception as exc:
            raise UpstreamError(f"remote failed: {exc}") from exc
        return {"paired": True, "transport": "remote"}

    def _want_adb(self) -> bool:
        return self.transport in {"auto", "adb"} and self.adb is not None

    def _want_remote(self) -> bool:
        return self.transport in {"auto", "remote"} and self.remote is not None

    def _adb_shell(self, command: str) -> str:
        assert self.adb is not None
        self.adb.connect()
        if not self.adb.authorized:
            raise UpstreamError("ADB is not authorized")
        return self.adb.shell(command)

    def _adb_status(self) -> dict[str, Any]:
        power = parse_wakefulness(self._adb_shell("dumpsys power"))
        app = parse_foreground(self._adb_shell("dumpsys window"))
        self.used = "adb"
        return {**power, "app": app, "transport": "adb", "reachable": True}

    def _remote_status(self) -> dict[str, Any]:
        assert self.remote is not None
        self.remote.connect()
        info = self.remote.status()
        self.used = "remote"
        on = bool(info.get("on"))
        return {
            "wakefulness": "Awake" if on else "Asleep",
            "power_state": "On" if on else "Standby",
            "on": on,
            "app": str(info.get("app") or ""),
            "model": str(info.get("model") or ""),
            "manufacturer": str(info.get("manufacturer") or ""),
            "transport": "remote",
            "reachable": True,
        }


def _delay_ms(value: object, default: int = 80) -> int:
    if value in (None, ""):
        return default
    if isinstance(value, bool):
        raise WakeHubError("Android TV key delay must be a number of milliseconds")
    try:
        delay = int(value)
    except (TypeError, ValueError) as exc:
        raise WakeHubError("Android TV key delay must be a number of milliseconds") from exc
    if delay < 0 or delay > 400:
        raise WakeHubError("Android TV key delay must be between 0 and 400 milliseconds")
    return delay
