"""Roku local External Control Protocol. HTTP on port 8060, no account."""

from __future__ import annotations

import base64
import re
import socket
import time
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from wakehub.errors import UpstreamError, WakeHubError
from wakehub.inventory import host_for_url

KEYS = {"on": "PowerOn", "off": "PowerOff", "toggle": "Power"}
REMOTE_KEYS = frozenset(
    {
        "Home",
        "Rev",
        "Fwd",
        "Play",
        "Select",
        "Left",
        "Right",
        "Down",
        "Up",
        "Back",
        "InstantReplay",
        "Info",
        "Backspace",
        "Search",
        "Enter",
        "FindRemote",
        "VolumeDown",
        "VolumeMute",
        "VolumeUp",
        "PowerOff",
        "PowerOn",
        "Power",
        "ChannelUp",
        "ChannelDown",
        "InputTuner",
        "InputHDMI1",
        "InputHDMI2",
        "InputHDMI3",
        "InputHDMI4",
        "InputAV1",
    }
)
KEY_EVENTS = {"press": "keypress", "down": "keydown", "up": "keyup"}
MEDIA_TYPES = frozenset({"movie", "series", "season", "episode", "shortFormVideo", "tvSpecial"})
SEARCH_TYPES = frozenset({"movie", "tv-show", "person", "channel", "game"})
ICON_MAX_BYTES = 262144
KEY_SEQUENCE_MAX = 16
TEXT_MAX = 200
TEXT_DELAY_MAX_MS = 100
TEXT_BUDGET_S = 18
KEY_TIMEOUT_S = 1.5
INPUT_PARAM_MAX = 16
ICON_TYPES = frozenset({"image/jpeg", "image/jpg", "image/png", "image/gif", "image/webp"})
_LOCATION = re.compile(r"https?://([^/:\s]+):(\d+)")
_APP_ID = re.compile(r"^(?:dev|[0-9]{1,16})$")
_CONTENT_ID = re.compile(r"^[A-Za-z0-9._:~-]{1,255}$")
_PARAM_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9._-]{0,63}$")
_CHANNEL = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")
_TUNE_CHANNEL = re.compile(r"^[0-9]{1,4}(\.[0-9]{1,2})?$")
TUNER_APP = "tvinput.dtv"
CANNOT_TUNE = "This device cannot tune channels"
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_MOBILE = "Roku refused the command. Enable Control by mobile apps on the TV."
_LIMITED = "Roku is in Limited mode. Set Control by mobile apps to Enabled."


def parse_device_info(body: str) -> dict[str, Any]:
    root = _xml(body, "device-info")

    def text(tag: str) -> str:
        node = root.find(tag)
        if node is None or not node.text:
            return ""
        return node.text.strip()

    def flag(tag: str) -> bool:
        return text(tag).lower() == "true"

    power = text("power-mode")
    state = {"PowerOn": "On", "DisplayOff": "Standby", "Ready": "Standby", "Headless": "Off", "Suspend": "Off"}.get(power, "Off")
    name = text("user-device-name") or text("friendly-device-name") or text("default-device-name")
    model = text("model-name") or text("friendly-model-name")
    vendor = text("vendor-name")
    if root.tag != "device-info" and not power and "roku" not in vendor.lower():
        raise UpstreamError("Roku device-info was not recognized")
    ecp_mode = text("ecp-setting-mode")
    return {
        "name": name,
        "model": model,
        "model_name": model,
        "model_number": text("model-number"),
        "model_region": text("model-region"),
        "power_mode": power,
        "power_state": state,
        "on": power == "PowerOn",
        "vendor": vendor,
        "serial": text("serial-number"),
        "device_id": text("device-id"),
        "software_version": text("software-version"),
        "software_build": text("software-build"),
        "network_type": text("network-type"),
        "wifi_mac": text("wifi-mac"),
        "ethernet_mac": text("ethernet-mac"),
        "supports_ethernet": flag("supports-ethernet"),
        "ui_resolution": text("ui-resolution"),
        "language": text("language"),
        "country": text("country"),
        "locale": text("locale"),
        "time_zone": text("time-zone"),
        "is_tv": flag("is-tv") or flag("supports-tv"),
        "supports_tv": flag("is-tv") or flag("supports-tv"),
        "supports_find_remote": flag("supports-find-remote"),
        "supports-tv-power-control": flag("supports-tv-power-control"),
        "supports_tv_power_control": flag("supports-tv-power-control"),
        "supports_audio_volume_control": flag("supports-audio-volume-control"),
        "supports_suspend": flag("supports-suspend"),
        "developer_enabled": flag("developer-enabled"),
        "search_enabled": flag("search-enabled"),
        "ecp_setting_mode": ecp_mode,
        "limited_mode": ecp_mode.lower() == "limited",
    }


def parse_apps(body: str) -> list[dict[str, str]]:
    root = _xml(body, "apps")
    found = []
    for node in root.findall("app"):
        app_id = (node.get("id") or "").strip()
        if not app_id:
            continue
        found.append(
            {
                "id": app_id,
                "name": (node.text or "").strip(),
                "type": (node.get("type") or "").strip(),
                "version": (node.get("version") or "").strip(),
            }
        )
    return found


def parse_active_app(body: str) -> dict[str, Any]:
    root = _xml(body, "active-app")
    app = root.find("app")
    saver = root.find("screensaver")
    current = None
    if app is not None:
        current = {
            "id": (app.get("id") or "").strip(),
            "name": (app.text or "").strip(),
            "type": (app.get("type") or "").strip(),
            "version": (app.get("version") or "").strip(),
        }
    screensaver = None
    if saver is not None:
        screensaver = {
            "id": (saver.get("id") or "").strip(),
            "name": (saver.text or "").strip(),
            "type": (saver.get("type") or "").strip(),
            "version": (saver.get("version") or "").strip(),
        }
    return {"app": current, "screensaver": screensaver}


def parse_media_player(body: str) -> dict[str, Any]:
    root = _xml(body, "player")
    plugin = root.find("plugin")
    fmt = root.find("format")
    buffering = root.find("buffering")
    stream = root.find("new_stream")
    segment = root.find("stream_segment")
    return {
        "error": (root.get("error") or "").strip(),
        "state": (root.get("state") or "").strip(),
        "plugin": {
            "id": (plugin.get("id") or "").strip() if plugin is not None else "",
            "name": (plugin.get("name") or "").strip() if plugin is not None else "",
            "bandwidth": (plugin.get("bandwidth") or "").strip() if plugin is not None else "",
        },
        "format": {
            "audio": (fmt.get("audio") or "").strip() if fmt is not None else "",
            "video": (fmt.get("video") or "").strip() if fmt is not None else "",
            "captions": (fmt.get("captions") or "").strip() if fmt is not None else "",
            "container": (fmt.get("container") or "").strip() if fmt is not None else "",
            "drm": (fmt.get("drm") or "").strip() if fmt is not None else "",
            "video_res": (fmt.get("video_res") or "").strip() if fmt is not None else "",
        },
        "buffering": {
            "current": (buffering.get("current") or "").strip() if buffering is not None else "",
            "max": (buffering.get("max") or "").strip() if buffering is not None else "",
            "target": (buffering.get("target") or "").strip() if buffering is not None else "",
        },
        "position": _child_text(root, "position"),
        "duration": _child_text(root, "duration"),
        "runtime": _child_text(root, "runtime"),
        "is_live": _child_text(root, "is_live"),
        "stream_speed": (stream.get("speed") or "").strip() if stream is not None else "",
        "segment": {
            "bitrate": (segment.get("bitrate") or "").strip() if segment is not None else "",
            "media_sequence": (segment.get("media_sequence") or "").strip() if segment is not None else "",
            "segment_type": (segment.get("segment_type") or "").strip() if segment is not None else "",
            "time": (segment.get("time") or "").strip() if segment is not None else "",
        },
    }


def parse_tv_channels(body: str) -> list[dict[str, str]]:
    root = _xml(body, "tv-channels")
    return [_channel(node) for node in root.findall("channel")]


def parse_tv_active_channel(body: str) -> dict[str, str] | None:
    root = _xml(body, "tv-channel")
    node = root.find("channel")
    if node is None:
        return None
    parsed = _channel(node)
    for tag in (
        "active-input",
        "signal-state",
        "signal-mode",
        "signal-quality",
        "signal-strength",
        "program-title",
        "program-description",
        "program-ratings",
        "program-audio-language",
        "program-audio-format",
        "program-has-cc",
    ):
        parsed[tag.replace("-", "_")] = _child_text(node, tag)
    return parsed


def parse_ssdp(body: str, sender: str | None = None) -> dict[str, str | int] | None:
    if "roku:ecp" not in body.lower():
        return None
    location = ""
    for line in body.splitlines():
        if line.lower().startswith("location:"):
            location = line.split(":", 1)[1].strip()
            break
    match = _LOCATION.match(location) if location else None
    # The packet's source address is the player. LOCATION can name a different host.
    if sender:
        port = int(match.group(2)) if match else 8060
        return {"ip": sender, "port": port, "location": location}
    if not match:
        return None
    return {"ip": match.group(1), "port": int(match.group(2)), "location": location}


def discover_ecp(timeout: float = 0.8) -> list[dict[str, str | int]]:
    """Ask the LAN for roku:ecp. Silence means none answered."""
    message = (
        "M-SEARCH * HTTP/1.1\r\n"
        "HOST: 239.255.255.250:1900\r\n"
        'MAN: "ssdp:discover"\r\n'
        "MX: 1\r\n"
        "ST: roku:ecp\r\n"
        "\r\n"
    )
    found: list[dict[str, str | int]] = []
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
            parsed = parse_ssdp(packet.decode("utf-8", "replace"), addr[0])
            if parsed and str(parsed["ip"]) not in seen:
                seen.add(str(parsed["ip"]))
                found.append(parsed)
        sock.close()
    except OSError:
        return found
    return found


def require_tune_channel(value: object) -> str:
    text = str(value or "").strip()
    if not _TUNE_CHANNEL.fullmatch(text):
        raise WakeHubError("Roku channel must be 1 to 4 digits, with an optional minor of 1 or 2 digits")
    return text


def tune_query(channel: str) -> str:
    checked = require_tune_channel(channel)
    # Archived ECP docs name ch. Later sets also read chan and lcn, so all three are sent.
    return urlencode({"ch": checked, "chan": checked, "lcn": checked})


def require_app_id(value: object) -> str:
    text = str(value or "").strip()
    if not _APP_ID.fullmatch(text):
        raise WakeHubError("Roku app id must be digits or dev")
    return text


def require_key(value: object) -> str:
    raw = str(value or "")
    text = raw.strip()
    if text in REMOTE_KEYS:
        return text
    # A typed space is Lit_ plus a space, which strip() would erase.
    lit = raw if raw.startswith("Lit_") else text
    if lit.startswith("Lit_") and len(lit) > 4:
        char = lit[4:]
        if len(char) == 1 and not _CONTROL.search(char):
            return "Lit_" + char
        raise WakeHubError("Roku Lit_ keys take one character")
    raise WakeHubError("Roku key is not in the documented remote set")


def require_text(value: object) -> str:
    text = str(value or "")
    if not text:
        raise WakeHubError("Roku text cannot be empty")
    if len(text) > TEXT_MAX:
        raise WakeHubError(f"Roku text is limited to {TEXT_MAX} characters")
    if _CONTROL.search(text):
        raise WakeHubError("Roku text cannot include control characters")
    return text


def require_content_id(value: object) -> str:
    text = str(value or "").strip()
    if not _CONTENT_ID.fullmatch(text):
        raise WakeHubError("Roku content id must be 1 to 255 letters, digits, or ._:-~")
    return text


def require_media_type(value: object) -> str:
    text = str(value or "").strip()
    if text not in MEDIA_TYPES:
        raise WakeHubError("Roku media type must be movie, series, season, episode, shortFormVideo, or tvSpecial")
    return text


def require_input_params(value: object) -> dict[str, str]:
    if not isinstance(value, dict) or not value:
        raise WakeHubError("Roku input needs at least one named parameter")
    if len(value) > INPUT_PARAM_MAX:
        raise WakeHubError(f"Roku input is limited to {INPUT_PARAM_MAX} parameters")
    cleaned: dict[str, str] = {}
    for raw_key, raw_value in value.items():
        name = str(raw_key or "").strip()
        if not _PARAM_NAME.fullmatch(name):
            raise WakeHubError("Roku input names must start with a letter and stay short")
        text = str(raw_value if raw_value is not None else "")
        if len(text) > 255 or _CONTROL.search(text):
            raise WakeHubError("Roku input values must be short plain text")
        cleaned[name] = text
    return cleaned


def require_search(keyword: object, kind: object = None, title: object = None, season: object = None) -> dict[str, str]:
    word = str(keyword or "").strip()
    if not word or len(word) > 80 or _CONTROL.search(word):
        raise WakeHubError("Roku search needs a short keyword")
    params = {"keyword": word}
    if kind not in (None, ""):
        text = str(kind).strip()
        if text not in SEARCH_TYPES:
            raise WakeHubError("Roku search type must be movie, tv-show, person, channel, or game")
        params["type"] = text
    if title not in (None, ""):
        text = str(title).strip()
        if len(text) > 80 or _CONTROL.search(text):
            raise WakeHubError("Roku search title is too long")
        params["title"] = text
    if season not in (None, ""):
        text = str(season).strip()
        if not text.isdigit() or int(text) < 1 or int(text) > 99:
            raise WakeHubError("Roku search season must be 1 to 99")
        params["season"] = text
    return params


def key_path(key: str) -> str:
    checked = require_key(key)
    if checked.startswith("Lit_"):
        return "Lit_" + quote(checked[4:], safe="")
    return checked


class RokuClient:
    def __init__(self, host: str, *, port: int = 8060, timeout: float = 4, http: httpx.Client | None = None):
        self._base = f"http://{host_for_url(host)}:{int(port)}"
        self._owns = http is None
        self._http = http or httpx.Client(timeout=timeout)
        self._limited = False

    def close(self) -> None:
        if self._owns:
            self._http.close()

    def device_info(self) -> dict[str, Any]:
        info = parse_device_info(self._request("GET", "/query/device-info").text)
        self._limited = bool(info.get("limited_mode"))
        return info

    def keypress(self, key: str) -> None:
        self.send_key(key, event="press")

    def send_key(self, key: str, *, event: str = "press") -> None:
        action = KEY_EVENTS.get(str(event or "press"))
        if action is None:
            raise WakeHubError("Roku key event must be press, down, or up")
        self._request("POST", f"/{action}/{key_path(key)}", timeout=KEY_TIMEOUT_S)

    def send_keys(self, keys: list[str], *, event: str = "press", delay_ms: int = 80) -> list[str]:
        if not keys:
            raise WakeHubError("Roku key sequence cannot be empty")
        if len(keys) > KEY_SEQUENCE_MAX:
            raise WakeHubError(f"Roku key sequence is limited to {KEY_SEQUENCE_MAX} keys")
        delay = _delay_ms(delay_ms)
        sent = []
        for index, key in enumerate(keys):
            self.send_key(key, event=event)
            sent.append(require_key(key))
            if index + 1 < len(keys) and delay:
                time.sleep(delay / 1000)
        return sent

    def send_text(self, text: str, *, delay_ms: int = 40) -> str:
        cleaned = require_text(text)
        delay = _delay_ms(delay_ms, default=40, maximum=TEXT_DELAY_MAX_MS)
        deadline = time.monotonic() + TEXT_BUDGET_S
        for index, char in enumerate(cleaned):
            if time.monotonic() >= deadline:
                raise WakeHubError("Roku text entry ran out of time")
            self.send_key("Lit_" + char, event="press")
            if index + 1 < len(cleaned) and delay:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise WakeHubError("Roku text entry ran out of time")
                time.sleep(min(delay / 1000, remaining))
        return cleaned

    def tuner_available(self) -> bool:
        info = self.device_info()
        if info.get("is_tv"):
            return True
        try:
            apps = self.apps()
        except UpstreamError:
            return False
        return any(item.get("id") == TUNER_APP for item in apps)

    def tune(self, channel: str) -> str:
        checked = require_tune_channel(channel)
        if not self.tuner_available():
            raise WakeHubError(CANNOT_TUNE)
        self._request("POST", f"/launch/{TUNER_APP}?{tune_query(checked)}")
        return checked

    def launch(self, app_id: str, *, content_id: str | None = None, media_type: str | None = None) -> None:
        path = f"/launch/{require_app_id(app_id)}"
        query: dict[str, str] = {}
        if content_id not in (None, ""):
            query["contentId"] = require_content_id(content_id)
        if media_type not in (None, ""):
            query["MediaType"] = require_media_type(media_type)
        if query:
            path = path + "?" + urlencode(query)
        self._request("POST", path)

    def install(self, app_id: str) -> None:
        self._request("POST", f"/install/{require_app_id(app_id)}")

    def send_input(self, params: dict[str, str]) -> None:
        cleaned = require_input_params(params)
        self._request("POST", "/input?" + urlencode(cleaned))

    def search(self, keyword: str, *, kind: str | None = None, title: str | None = None, season: str | None = None) -> None:
        params = require_search(keyword, kind, title, season)
        try:
            self._request("POST", "/search/browse?" + urlencode(params))
        except UpstreamError as exc:
            if "HTTP 404" in str(exc):
                raise UpstreamError("This Roku does not offer search/browse. Roku OS 12 and later removed that command.") from exc
            raise

    def apps(self) -> list[dict[str, str]]:
        return parse_apps(self._request("GET", "/query/apps").text)

    def active_app(self) -> dict[str, Any]:
        return parse_active_app(self._request("GET", "/query/active-app").text)

    def icon(self, app_id: str) -> dict[str, Any]:
        checked = require_app_id(app_id)
        try:
            with self._http.stream("GET", self._base + f"/query/icon/{checked}") as response:
                if response.status_code in {401, 403}:
                    raise UpstreamError(_LIMITED if self._control_limited() else _MOBILE)
                if response.status_code >= 400:
                    raise UpstreamError(f"Roku HTTP {response.status_code}")
                kind = (response.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
                if kind not in ICON_TYPES:
                    raise UpstreamError("Roku icon was not an image")
                length = response.headers.get("content-length")
                if length and length.isdigit() and int(length) > ICON_MAX_BYTES:
                    raise UpstreamError("Roku icon was larger than the size cap")
                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > ICON_MAX_BYTES:
                        raise UpstreamError("Roku icon was larger than the size cap")
                    chunks.append(chunk)
        except httpx.HTTPError as exc:
            raise UpstreamError(f"Roku request failed: {exc}") from exc
        body = b"".join(chunks)
        return {
            "app_id": checked,
            "content_type": "image/jpeg" if kind == "image/jpg" else kind,
            "size": len(body),
            "data_base64": base64.b64encode(body).decode("ascii"),
        }

    def media_player(self) -> dict[str, Any]:
        return parse_media_player(self._request("GET", "/query/media-player").text)

    def tv_channels(self) -> dict[str, Any]:
        try:
            channels = parse_tv_channels(self._request("GET", "/query/tv-channels").text)
        except UpstreamError as exc:
            if "HTTP 404" in str(exc):
                raise UpstreamError("This Roku is not a TV, so it has no tuner channels.") from exc
            raise
        active = None
        try:
            active = parse_tv_active_channel(self._request("GET", "/query/tv-active-channel").text)
        except UpstreamError as exc:
            if "HTTP 404" not in str(exc):
                raise
        return {"channels": channels, "active": active}

    def _request(self, method: str, path: str, *, timeout: float | None = None) -> httpx.Response:
        try:
            # timeout=None disables httpx's client default, so only pass a timeout when one is set.
            if timeout is None:
                response = self._http.request(method, self._base + path)
            else:
                response = self._http.request(method, self._base + path, timeout=timeout)
        except httpx.HTTPError as exc:
            raise UpstreamError(f"Roku request failed: {exc}") from exc
        if response.status_code in {401, 403}:
            raise UpstreamError(_LIMITED if self._control_limited() else _MOBILE)
        if response.status_code >= 400:
            raise UpstreamError(f"Roku HTTP {response.status_code}")
        return response

    def _control_limited(self) -> bool:
        if self._limited:
            return True
        try:
            response = self._http.request("GET", self._base + "/query/device-info")
        except httpx.HTTPError:
            return False
        if response.status_code >= 400:
            return False
        try:
            info = parse_device_info(response.text)
        except UpstreamError:
            return False
        self._limited = bool(info.get("limited_mode"))
        return self._limited


def _xml(body: str, expected: str) -> ET.Element:
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise UpstreamError(f"Roku {expected} was not XML") from exc
    if root.tag != expected:
        raise UpstreamError(f"Roku {expected} was not recognized")
    return root


def _child_text(node: ET.Element, tag: str) -> str:
    child = node.find(tag)
    if child is None or child.text is None:
        return ""
    return child.text.strip()


def _channel(node: ET.Element) -> dict[str, str]:
    number = _child_text(node, "number")
    if number and not _CHANNEL.fullmatch(number):
        number = ""
    return {
        "number": number,
        "name": _child_text(node, "name"),
        "type": _child_text(node, "type"),
        "user_hidden": _child_text(node, "user-hidden"),
    }


def _delay_ms(value: object, default: int = 80, maximum: int = 400) -> int:
    if value in (None, ""):
        return default
    if isinstance(value, bool):
        raise WakeHubError("Roku key delay must be a number of milliseconds")
    try:
        delay = int(value)
    except (TypeError, ValueError) as exc:
        raise WakeHubError("Roku key delay must be a number of milliseconds") from exc
    if delay < 0 or delay > maximum:
        raise WakeHubError(f"Roku key delay must be between 0 and {maximum} milliseconds")
    return delay
