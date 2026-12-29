"""Shelly Gen2+ local RPC. Plug US Gen4 uses the same Switch methods."""

from __future__ import annotations

import json

import httpx

from wakehub.errors import UpstreamError, WakeHubError
from wakehub.inventory import host_for_url


def parse_switch_status(payload: dict) -> dict:
    data = payload.get("result", payload)
    if not isinstance(data, dict):
        raise UpstreamError("Shelly status was not an object")
    energy = data.get("aenergy") if isinstance(data.get("aenergy"), dict) else {}
    return {
        "on": bool(data.get("output")),
        "power_w": _num(data.get("apower")),
        "voltage_v": _num(data.get("voltage")),
        "current_a": _num(data.get("current")),
        "energy_wh": _num(energy.get("total")),
    }


def _text(value) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return ""


def parse_firmware(payload: dict) -> dict:
    # Gen2+ puts the version on GET /shelly and Shelly.GetDeviceInfo. Sys.GetStatus does not.
    data = payload.get("result", payload) if isinstance(payload, dict) else {}
    if not isinstance(data, dict):
        data = {}
    return {"firmware": _text(data.get("ver")), "firmware_id": _text(data.get("fw_id"))}


LIGHTING = ("light", "rgb", "rgbw", "cct")
SENSOR_KINDS = ("temperature", "humidity", "voltmeter", "input")

# Names come from the Gen2 device pages. GetDeviceInfo reports model and app, not the marketing name.
MODEL_NAMES = {
    "SNDC-0D4P10WW": "Shelly Plus RGBW PM",
    "SPDC-0D5PE16EU": "Shelly Pro RGBWW PM",
    "S3SN-0U53X": "The Pill by Shelly",
}
APP_NAMES = {
    "plusrgbwpm": "Shelly Plus RGBW PM",
    "prorgbwwpm": "Shelly Pro RGBWW PM",
    "pill": "The Pill by Shelly",
}


def parse_shelly_info(payload: dict) -> dict:
    data = payload.get("result", payload) if isinstance(payload, dict) else {}
    if not isinstance(data, dict):
        data = {}
    reported = parse_firmware(data)
    model = _text(data.get("model"))
    app = _text(data.get("app"))
    return {
        "model": model or app,
        "app": app,
        "generation": data.get("gen"),
        "mac": data.get("mac") or "",
        "auth_required": bool(data.get("auth_en")),
        "name": data.get("name") or "",
        "profile": _text(data.get("profile")),
        "label": shelly_label(model, app),
        "firmware": reported["firmware"],
        "firmware_id": reported["firmware_id"],
    }


def shelly_label(model: str, app: str) -> str:
    if model in MODEL_NAMES:
        return MODEL_NAMES[model]
    lowered = app.lower().replace("shelly", "")
    for key, label in APP_NAMES.items():
        if key in lowered or key in app.lower():
            return label
    return ""


def config_components(config: dict) -> list[tuple[str, int]]:
    found = []
    if not isinstance(config, dict):
        return found
    data = config.get("result", config)
    if not isinstance(data, dict):
        return found
    for key in data:
        if key == "pill" or key.startswith("pill:"):
            found.append(("pill", 0))
            continue
        if ":" not in key:
            continue
        kind, _, ident = key.partition(":")
        if kind in LIGHTING or kind == "switch" or kind in SENSOR_KINDS:
            try:
                found.append((kind, int(ident)))
            except ValueError:
                continue
    return found


def infer_profile(profile: str, components: list[tuple[str, int]]) -> str:
    if profile:
        return profile
    kinds = {kind for kind, _id in components}
    lights = sum(1 for kind, _id in components if kind == "light")
    ccts = sum(1 for kind, _id in components if kind == "cct")
    if "rgbw" in kinds:
        return "rgbw"
    if "rgb" in kinds and ccts:
        return "rgbcct"
    if ccts > 1:
        return "cctx2"
    if "rgb" in kinds and lights:
        return "rgbx2light"
    if "rgb" in kinds:
        return "rgb"
    if lights:
        return "light"
    if "pill" in kinds:
        return "pill"
    return ""


def parse_channel(component: str, payload: dict) -> dict:
    data = payload.get("result", payload) if isinstance(payload, dict) else {}
    if not isinstance(data, dict):
        raise UpstreamError("Shelly status was not an object")
    energy = data.get("aenergy") if isinstance(data.get("aenergy"), dict) else {}
    channel = {
        "component": component,
        "id": data.get("id"),
        "on": bool(data.get("output")),
        "brightness": _num(data.get("brightness")),
        "power_w": _num(data.get("apower")),
        "voltage_v": _num(data.get("voltage")),
        "current_a": _num(data.get("current")),
        "energy_wh": _num(energy.get("total")),
    }
    if isinstance(data.get("rgb"), list):
        channel["rgb"] = [int(value) for value in data["rgb"][:3]]
    if data.get("white") is not None:
        channel["white"] = _num(data.get("white"))
    if data.get("ct") is not None:
        channel["ct"] = _num(data.get("ct"))
    return channel


def _num(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


class ShellyClient:
    def __init__(
        self,
        host: str,
        username: str = "",
        password: str = "",
        *,
        port: int = 80,
        use_tls: bool = False,
        insecure_tls: bool = False,
        switch_id: int = 0,
        timeout: float = 8,
        poster=None,
        http: httpx.Client | None = None,
    ):
        scheme = "https" if use_tls else "http"
        self.base = f"{scheme}://{host_for_url(host)}:{port}"
        self.switch_id = switch_id
        self._timeout = timeout
        self._poster = poster
        self._owns = http is None and poster is None
        auth = httpx.DigestAuth(username, password) if username else None
        self._http = http or httpx.Client(auth=auth, timeout=timeout, verify=not insecure_tls)

    def info(self) -> dict:
        return parse_shelly_info(self._json("GET", "/shelly", None))

    def firmware(self) -> dict:
        info = self.info()
        reported = {"firmware": info.get("firmware") or "", "firmware_id": info.get("firmware_id") or ""}
        if reported["firmware"] or reported["firmware_id"]:
            return reported
        try:
            extra = parse_firmware(self._rpc("Shelly.GetDeviceInfo", {}))
        except UpstreamError:
            return reported
        return extra

    def identify(self) -> dict:
        info = parse_shelly_info(self._rpc("Shelly.GetDeviceInfo", {}))
        try:
            config = self._rpc("Shelly.GetConfig", {})
        except UpstreamError:
            config = {}
        components = config_components(config)
        profile = infer_profile(info.get("profile") or "", components)
        pill_mode = ""
        if any(kind == "pill" for kind, _id in components) or "pill" in (info.get("app") or "").lower() or info.get("label") == "The Pill by Shelly":
            profile = profile or "pill"
            try:
                pill = self._rpc("Pill.GetConfig", {})
                pill_mode = _text((pill.get("result", pill) if isinstance(pill, dict) else {}).get("mode"))
            except UpstreamError:
                pill_mode = ""
        return {
            **info,
            "profile": profile,
            "pill_mode": pill_mode,
            "components": [{"component": kind, "id": ident} for kind, ident in components],
            "lighting": any(kind in LIGHTING for kind, _id in components),
            "pill": profile == "pill" or any(kind == "pill" for kind, _id in components),
        }

    def status(self) -> dict:
        try:
            identity = self.identify()
        except UpstreamError as exc:
            if "HTTP" not in str(exc) and "not JSON" not in str(exc) and "digest" not in str(exc):
                raise
            identity = None
        if identity and identity.get("lighting"):
            return self._lighting_status(identity)
        if identity and identity.get("pill"):
            return self._pill_status(identity)
        status = parse_switch_status(self._rpc("Switch.GetStatus", {"id": self.switch_id}))
        if identity:
            status.update(_identity_fields(identity))
        return status

    def set_on(self, on: bool) -> dict:
        identity = self._lighting_or_pill()
        if identity:
            return self.apply("on" if on else "off")
        self._rpc("Switch.Set", {"id": self.switch_id, "on": on})
        return {"on": on}

    def toggle(self) -> dict:
        identity = self._lighting_or_pill()
        if identity:
            return self.apply("toggle")
        self._rpc("Switch.Toggle", {"id": self.switch_id})
        return self.status()

    def apply(
        self,
        action: str,
        *,
        channel: int | None = None,
        component: str | None = None,
        brightness: float | None = None,
        rgb: list | None = None,
        white: float | None = None,
        ct: float | None = None,
    ) -> dict:
        identity = self.identify()
        if component and component not in LIGHTING and component != "switch":
            raise WakeHubError("component must be light, rgb, rgbw, cct, or switch")
        targets = _targets(identity, channel, component, brightness=brightness, rgb=rgb, white=white, ct=ct, action=action)
        if not targets:
            if brightness is not None or rgb is not None or white is not None or ct is not None:
                raise WakeHubError("No channel accepts those settings")
            raise UpstreamError("This Shelly has no controllable output")
        for kind, ident in targets:
            if action == "toggle":
                method = {"light": "Light.Toggle", "rgb": "RGB.Toggle", "rgbw": "RGBW.Toggle", "cct": "CCT.Toggle", "switch": "Switch.Toggle"}[kind]
                self._rpc(method, {"id": ident})
                continue
            params: dict = {"id": ident}
            if action in {"on", "off"}:
                params["on"] = action == "on"
            if brightness is not None and kind in LIGHTING:
                params["brightness"] = brightness
            if rgb is not None and kind in {"rgb", "rgbw"}:
                params["rgb"] = [int(value) for value in rgb]
            if white is not None and kind == "rgbw":
                params["white"] = white
            if ct is not None and kind == "cct":
                params["ct"] = ct
            if len(params) == 1:
                raise UpstreamError("Nothing to change on this Shelly channel")
            method = {"light": "Light.Set", "rgb": "RGB.Set", "rgbw": "RGBW.Set", "cct": "CCT.Set", "switch": "Switch.Set"}[kind]
            if kind == "switch":
                if action not in {"on", "off"}:
                    raise UpstreamError("A switch channel only accepts on or off")
                params = {"id": ident, "on": action == "on"}
            self._rpc(method, params)
        status = self.status()
        status["action"] = action
        return status

    def _lighting_or_pill(self) -> dict | None:
        try:
            identity = self.identify()
        except UpstreamError:
            return None
        if identity.get("lighting") or identity.get("pill"):
            return identity
        return None

    def _lighting_status(self, identity: dict) -> dict:
        channels = []
        for item in identity.get("components") or []:
            kind = item["component"]
            if kind not in LIGHTING:
                continue
            method = {"light": "Light.GetStatus", "rgb": "RGB.GetStatus", "rgbw": "RGBW.GetStatus", "cct": "CCT.GetStatus"}[kind]
            channel = parse_channel(kind, self._rpc(method, {"id": item["id"]}))
            channel["id"] = item["id"]
            if kind == "cct":
                channel["ct_range"] = self._ct_range(item["id"])
            channels.append(channel)
        return _combine(identity, channels, sensors=[])

    def _pill_status(self, identity: dict) -> dict:
        channels = []
        sensors = []
        for item in identity.get("components") or []:
            kind = item["component"]
            if kind == "switch":
                channel = parse_channel("switch", self._rpc("Switch.GetStatus", {"id": item["id"]}))
                channel["id"] = item["id"]
                channels.append(channel)
            elif kind in SENSOR_KINDS:
                sensors.append(_sensor(kind, item["id"], self._rpc(f"{kind.capitalize()}.GetStatus", {"id": item["id"]})))
        status = _combine(identity, channels, sensors)
        status["controllable"] = bool(channels)
        if not channels:
            status["on"] = False
        return status

    def _ct_range(self, ident: int) -> list | None:
        try:
            config = self._rpc("CCT.GetConfig", {"id": ident})
        except UpstreamError:
            return None
        data = config.get("result", config) if isinstance(config, dict) else {}
        span = data.get("ct_range") if isinstance(data, dict) else None
        if isinstance(span, list) and len(span) == 2:
            return [_num(span[0]), _num(span[1])]
        return None

    def _rpc(self, method: str, params: dict) -> dict:
        return self._json("POST", f"/rpc/{method}", params)

    def _json(self, method: str, path: str, body: dict | None) -> dict:
        raw = None if body is None else json.dumps(body).encode("utf-8")
        if self._poster is not None:
            status, text = self._poster(method, path, raw)
        else:
            try:
                response = self._http.request(method, self.base + path, content=raw, headers={"Content-Type": "application/json"} if raw else None)
            except httpx.HTTPError as exc:
                raise UpstreamError(f"Shelly request failed: {exc}") from exc
            status = response.status_code
            text = response.text
        if status == 401:
            raise UpstreamError("Shelly rejected the digest credentials")
        if status >= 400:
            raise UpstreamError(f"Shelly HTTP {status}")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise UpstreamError("Shelly response was not JSON") from exc


def _identity_fields(identity: dict) -> dict:
    return {
        "model": identity.get("model") or "",
        "generation": identity.get("generation"),
        "profile": identity.get("profile") or "",
        "label": identity.get("label") or "",
        "pill_mode": identity.get("pill_mode") or "",
    }


def _channel_accepts(kind: str, *, brightness, rgb, white, ct, action: str | None) -> bool:
    wants_level = brightness is not None or rgb is not None or white is not None or ct is not None
    if not wants_level:
        return True
    if kind == "switch":
        return False
    if rgb is not None and kind not in {"rgb", "rgbw"}:
        return False
    if white is not None and kind != "rgbw":
        return False
    if ct is not None and kind != "cct":
        return False
    if brightness is not None and kind not in LIGHTING:
        return False
    if action == "set" and not wants_level:
        return kind in LIGHTING or kind == "switch"
    return True


def _targets(
    identity: dict,
    channel: int | None,
    component: str | None,
    *,
    brightness=None,
    rgb=None,
    white=None,
    ct=None,
    action: str | None = None,
) -> list[tuple[str, int]]:
    rows = []
    for item in identity.get("components") or []:
        kind = item["component"]
        if kind not in LIGHTING and kind != "switch":
            continue
        if identity.get("lighting") and kind == "switch":
            continue
        if component and kind != component:
            continue
        if channel is not None and int(item["id"]) != int(channel):
            continue
        if not _channel_accepts(kind, brightness=brightness, rgb=rgb, white=white, ct=ct, action=action):
            continue
        rows.append((kind, int(item["id"])))
    return rows


def _combine(identity: dict, channels: list[dict], sensors: list[dict]) -> dict:
    watts = [channel["power_w"] for channel in channels if channel.get("power_w") is not None]
    voltage = next((channel.get("voltage_v") for channel in channels if channel.get("voltage_v") is not None), None)
    current = [channel["current_a"] for channel in channels if channel.get("current_a") is not None]
    energy = [channel["energy_wh"] for channel in channels if channel.get("energy_wh") is not None]
    return {
        "on": any(channel.get("on") for channel in channels),
        "power_w": round(sum(watts), 3) if watts else None,
        "voltage_v": voltage,
        "current_a": round(sum(current), 3) if current else None,
        "energy_wh": round(sum(energy), 3) if energy else None,
        "channels": channels,
        "sensors": sensors,
        "controllable": bool(channels),
        **_identity_fields(identity),
    }


def _sensor(kind: str, ident: int, payload: dict) -> dict:
    data = payload.get("result", payload) if isinstance(payload, dict) else {}
    if not isinstance(data, dict):
        data = {}
    row = {"component": kind, "id": ident}
    if kind == "temperature":
        row["temperature_c"] = _num(data.get("tC"))
    elif kind == "humidity":
        row["humidity"] = _num(data.get("rh"))
    elif kind == "voltmeter":
        row["voltage_v"] = _num(data.get("voltage"))
    elif kind == "input":
        if "state" in data:
            row["state"] = bool(data.get("state"))
        if data.get("percent") is not None:
            row["percent"] = _num(data.get("percent"))
    return row
