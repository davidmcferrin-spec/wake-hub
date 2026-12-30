"""Power actions shared by the UI, REST API and MCP."""

from __future__ import annotations

import json
import time
from typing import Any

from wakehub.clients.jetkvm import DESTRUCTIVE_ATX
from wakehub.clients.ups import DESTRUCTIVE as UPS_DESTRUCTIVE
from wakehub.clients.roku import KEYS as ROKU_KEYS
from wakehub.clients.roku import require_app_id, require_key
from wakehub.endpoints import (
    amt_client,
    jetkvm_client,
    list_plugs,
    list_rokus,
    list_samsung,
    samsung_client,
    store_samsung_token,
    outlet_labels,
    pdu_client,
    plug_client,
    remember_status_pages,
    roku_client,
    ups_client,
)
from wakehub.errors import ConfirmationRequired, WakeHubError, require_confirm
from wakehub.tags import canonical_tags, has_tags
from wakehub.hub import Hub
from wakehub.inventory import _get_row, _require_enabled, record_action, wake_device

PLUG_ACTIONS = {"on", "off", "toggle", "cycle", "set"}
PLUG_COMPONENTS = ("light", "rgb", "rgbw", "cct", "switch")
SANE_CT_RANGE = (1000, 20000)
PDU_ACTIONS = {"on", "off", "reboot", "cycle"}
DEVICE_ACTIONS = {"on", "off", "cycle", "reboot", "shutdown"}


def _whole_int(name: str, value: Any, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WakeHubError(f"{name} must be an integer from {low} to {high}")
    if isinstance(value, float) and not value.is_integer():
        raise WakeHubError(f"{name} must be an integer from {low} to {high}")
    number = int(value)
    if number < low or number > high:
        raise WakeHubError(f"{name} must be an integer from {low} to {high}")
    return number


def validate_plug_power_fields(
    *,
    channel: Any = None,
    component: Any = None,
    brightness: Any = None,
    rgb: Any = None,
    white: Any = None,
    ct: Any = None,
    ct_range: list | tuple | None = None,
) -> dict[str, Any]:
    checked: dict[str, Any] = {}
    if channel is not None:
        if isinstance(channel, bool) or not isinstance(channel, (int, float)) or (isinstance(channel, float) and not channel.is_integer()) or int(channel) < 0:
            raise WakeHubError("channel must be an integer 0 or greater")
        checked["channel"] = int(channel)
    if component is not None:
        if not isinstance(component, str) or component not in PLUG_COMPONENTS:
            raise WakeHubError("component must be light, rgb, rgbw, cct, or switch")
        checked["component"] = component
    if brightness is not None:
        checked["brightness"] = _whole_int("brightness", brightness, 0, 100)
    if rgb is not None:
        if not isinstance(rgb, (list, tuple)) or len(rgb) != 3:
            raise WakeHubError("rgb must be three integers from 0 to 255")
        checked["rgb"] = [_whole_int("rgb", item, 0, 255) for item in rgb]
    if white is not None:
        checked["white"] = _whole_int("white", white, 0, 255)
    if ct is not None:
        low, high = SANE_CT_RANGE
        if isinstance(ct_range, (list, tuple)) and len(ct_range) == 2 and ct_range[0] is not None and ct_range[1] is not None:
            low, high = int(ct_range[0]), int(ct_range[1])
        checked["ct"] = _whole_int("ct", ct, low, high)
    return checked


def _toggle_turns_off(status: dict[str, Any], channel: int | None, component: str | None) -> bool:
    channels = status.get("channels")
    if isinstance(channels, list) and channels:
        matched = []
        for item in channels:
            if component and item.get("component") != component:
                continue
            if channel is not None and int(item.get("id")) != int(channel):
                continue
            matched.append(item)
        if matched:
            return any(item.get("on") for item in matched)
    return bool(status.get("on"))


def _device_ct_range(status: dict[str, Any], channel: int | None) -> list | None:
    ranges = []
    for item in status.get("channels") or []:
        if item.get("component") != "cct":
            continue
        if channel is not None and int(item.get("id")) != int(channel):
            continue
        span = item.get("ct_range")
        if isinstance(span, (list, tuple)) and len(span) == 2 and span[0] is not None and span[1] is not None:
            ranges.append((int(span[0]), int(span[1])))
    if not ranges:
        return None
    return [min(item[0] for item in ranges), max(item[1] for item in ranges)]


def dispatch_device(
    hub: Hub,
    device_id: int,
    *,
    action: str,
    method: str = "auto",
    confirm: bool = False,
    source: str,
) -> dict[str, Any]:
    if action not in DEVICE_ACTIONS:
        raise WakeHubError("action must be on, off, cycle, reboot, or shutdown")
    require_confirm(action, confirm)
    row = _get_row(hub, device_id)
    _require_enabled(hub, row, source, action)
    chosen = _select_method(json.loads(row["methods"]), method, action, device_name=row["name"])
    if chosen["kind"] == "wol":
        if action != "on":
            raise WakeHubError("Wake-on-LAN only supports action on")
        from wakehub.inventory import send_wake_packet

        result = send_wake_packet(hub, device_id, source=source)
        result["method"] = "wol"
        return result
    if chosen["kind"] == "pdu":
        mapped = {"on": "on", "off": "off", "cycle": "reboot", "reboot": "reboot"}.get(action)
        if mapped is None:
            raise WakeHubError(f"a PDU outlet cannot {action}")
        return set_pdu_outlet(hub, chosen["pdu_id"], chosen["outlet"], mapped, confirm=confirm, source=source)
    if chosen["kind"] == "plug":
        mapped = action if action in PLUG_ACTIONS else None
        if action == "cycle":
            mapped = "cycle"
        if action == "reboot":
            mapped = "cycle"
        if mapped is None:
            raise WakeHubError(f"a plug cannot {action}")
        return plug_power(hub, chosen["plug_id"], mapped, confirm=confirm, source=source)
    if chosen["kind"] == "amt":
        try:
            result = amt_power(hub, chosen["amt_id"], action, confirm=confirm, source=source)
        except Exception as exc:
            if method not in {None, "", "auto"} or action != "on" or not _amt_unreachable(exc):
                raise
            fallback = _fallback_from_amt(hub, row, source)
            if fallback is None:
                raise
            return fallback
        if isinstance(result, dict):
            result["name"] = row["name"]
        return result
    if chosen["kind"] == "jetkvm":
        endpoint, client = jetkvm_client(hub, chosen["jetkvm_id"])
        client.close()
        if endpoint["extension"] == "dc-power" and action == "on":
            return jetkvm_power(hub, chosen["jetkvm_id"], "dc-on", confirm=confirm, source=source)
        if action == "on":
            state = jetkvm_status(hub, chosen["jetkvm_id"])
            atx = state.get("atx") or {}
            if "power_led" not in atx:
                raise WakeHubError("JetKVM power LED could not be read; refusing a press that might shut the machine down")
            if atx.get("power_led"):
                return {
                    "jetkvm_id": chosen["jetkvm_id"],
                    "action": "on",
                    "noop": True,
                    "reason": "power LED is already on",
                }
        jet_action = {"on": "power-short", "off": "power-long", "shutdown": "power-short", "reboot": "reset", "cycle": "reset"}.get(action)
        if jet_action is None:
            raise WakeHubError(f"JetKVM cannot {action}")
        return jetkvm_power(hub, chosen["jetkvm_id"], jet_action, confirm=confirm, source=source)
    if chosen["kind"] == "roku":
        mapped = {"on": "on", "off": "off"}.get(action)
        if mapped is None:
            raise WakeHubError(f"a Roku cannot {action}")
        return roku_power(hub, chosen["roku_id"], mapped, confirm=confirm, source=source)
    if chosen["kind"] == "samsung":
        mapped = {"on": "on", "off": "off"}.get(action)
        if mapped is None:
            raise WakeHubError(f"a Samsung TV cannot {action}")
        return samsung_power(hub, chosen["samsung_id"], mapped, confirm=confirm, source=source)
    if chosen["kind"] == "android_tv":
        mapped = {"on": "on", "off": "off"}.get(action)
        if mapped is None:
            raise WakeHubError(f"an Android TV cannot {action}")
        return android_tv_power(hub, chosen["android_tv_id"], mapped, confirm=confirm, source=source)
    if chosen["kind"] == "ups":
        mapped = {"off": "turn_off", "shutdown": "shutdown", "reboot": "reboot", "cycle": "reboot", "on": "turn_on"}.get(action)
        if mapped is None:
            raise WakeHubError(f"a UPS cannot {action}")
        return ups_action(hub, chosen["ups_id"], mapped, confirm=confirm, source=source)
    raise WakeHubError(f"unknown power method {chosen['kind']}")


def _amt_unreachable(exc: Exception) -> bool:
    from wakehub.errors import AmtUnreachable

    return isinstance(exc, AmtUnreachable)


def _fallback_from_amt(hub: Hub, row, source: str) -> dict[str, Any] | None:
    methods = json.loads(row["methods"] or "[]")
    passed = False
    for item in methods:
        kind = item.get("kind")
        if kind == "amt":
            passed = True
            continue
        if not passed or kind not in _ACTION_KINDS["on"]:
            continue
        if kind == "wol":
            from wakehub.inventory import send_wake_packet

            result = send_wake_packet(hub, int(row["id"]), source=source)
            result["method"] = "wol"
            result["reason"] = "AMT unreachable, sent WOL"
            return result
        result = dispatch_device(hub, int(row["id"]), action="on", method=str(kind), confirm=False, source=source)
        if isinstance(result, dict):
            result["reason"] = f"AMT unreachable, sent {kind}"
        return result
    return None


# Order in the device's methods list is the priority. A kind is skipped when it cannot do the action.
_ACTION_KINDS = {
    "on": {"wol", "plug", "pdu", "amt", "ups", "jetkvm", "roku", "samsung", "android_tv"},
    "off": {"plug", "pdu", "amt", "ups", "jetkvm", "roku", "samsung", "android_tv"},
    "reboot": {"amt", "plug", "pdu", "ups", "jetkvm"},
    "cycle": {"plug", "pdu", "amt", "ups", "jetkvm"},
    "shutdown": {"amt", "ups", "jetkvm"},
}

# Cutting mains power is not the automatic Off or Reset when the machine can shut down itself.
_POWER_CUT = {"plug", "pdu", "ups"}


_METHOD_LABEL = {
    "wol": "Wake-on-LAN",
    "amt": "AMT",
    "pdu": "PDU outlet",
    "plug": "plug",
    "jetkvm": "JetKVM",
    "ups": "UPS",
    "roku": "Roku",
    "samsung": "Samsung TV",
    "android_tv": "Android TV",
}

_ACTION_PHRASE = {
    "on": "wake",
    "off": "turn off",
    "reboot": "reset",
    "cycle": "power cycle",
    "shutdown": "shut down",
}


def client_command(kind: str, action: str) -> dict[str, Any]:
    """The command this method's client sends. Notes are classified from this, not from the action name."""
    if kind == "amt":
        from wakehub.clients.amt import POWER_COMMANDS

        if action not in POWER_COMMANDS:
            raise WakeHubError(f"AMT cannot {action}")
        return {"code": POWER_COMMANDS[action]}
    if kind == "ups":
        from wakehub.clients.ups import command_set

        mapped = {"off": "turn_off", "shutdown": "shutdown", "reboot": "reboot", "cycle": "reboot", "on": "turn_on"}[action]
        sets = command_set(mapped)
        return {"oids": [oid for oid, _value, _asn in sets], "values": [value for _oid, value, _asn in sets]}
    if kind == "jetkvm":
        from wakehub.clients.jetkvm import ATX_ACTIONS

        wire = {"on": "power-short", "off": "power-long", "shutdown": "power-short", "reboot": "reset", "cycle": "reset"}[action]
        if wire not in ATX_ACTIONS:
            raise WakeHubError(f"JetKVM cannot {action}")
        return {"atx": wire}
    if kind == "pdu":
        mapped = {"on": "on", "off": "off", "cycle": "reboot", "reboot": "reboot"}[action]
        if mapped == "reboot":
            return {"command": "$A4"}
        return {"command": "$A3", "on": mapped == "on"}
    if kind == "plug":
        if action == "on":
            return {"set_on": True, "cycle": False}
        if action == "off":
            return {"set_on": False, "cycle": False}
        if action in {"cycle", "reboot"}:
            return {"set_on": False, "cycle": True}
        raise WakeHubError(f"a plug cannot {action}")
    if kind == "roku":
        from wakehub.clients.roku import KEYS

        if action not in KEYS:
            raise WakeHubError(f"a Roku cannot {action}")
        return {"key": KEYS[action]}
    if kind == "samsung":
        if action == "on":
            return {"wol": True, "key": "KEY_POWER"}
        if action == "off":
            return {"key": "KEY_POWER"}
        raise WakeHubError(f"a Samsung TV cannot {action}")
    if kind == "android_tv":
        if action == "on":
            return {"key": "KEYCODE_WAKEUP"}
        if action == "off":
            return {"key": "KEYCODE_SLEEP"}
        raise WakeHubError(f"an Android TV cannot {action}")
    if kind == "wol":
        if action != "on":
            raise WakeHubError("Wake-on-LAN only supports action on")
        return {"packet": "magic"}
    raise WakeHubError(f"unknown power method {kind}")


def effect_note(kind: str, action: str) -> str:
    """Short phrase for the command client_command reports."""
    command = client_command(kind, action)
    if kind == "amt":
        # 2 on, 5 power cycle, 8 hard off, 10 reset, 12 graceful shutdown.
        return {2: "power on", 5: "power cycle", 8: "hard power off", 10: "reset", 12: "soft graceful off"}[command["code"]]
    if kind == "ups":
        from wakehub.clients.ups import OIDS

        oids = command["oids"]
        if OIDS["ups_off"] in oids:
            return "cuts power"
        if OIDS["reboot"] in oids:
            return "reboots the UPS"
        if OIDS["turn_on"] in oids:
            return "turns the UPS on"
        raise WakeHubError("unclassified UPS command")
    if kind == "jetkvm":
        return {"power-long": "holds the power button", "power-short": "presses the power button", "reset": "reset"}[command["atx"]]
    if kind == "pdu":
        if command["command"] == "$A4":
            return "power cycle"
        return "turns the outlet on" if command.get("on") else "cuts power"
    if kind == "plug":
        if command["cycle"]:
            return "power cycle"
        return "turns the plug on" if command["set_on"] else "cuts power"
    if kind == "roku":
        return f"{command['key']} key"
    if kind == "samsung":
        if command.get("wol"):
            return "KEY_POWER when the TV is reachable and not on; Wake-on-LAN only when it is unreachable and a MAC is stored"
        return "KEY_POWER"
    if kind == "android_tv":
        return f"{command['key']} key"
    return "magic packet"


def effect_table() -> dict[str, dict[str, str]]:
    table: dict[str, dict[str, str]] = {}
    for action, kinds in _ACTION_KINDS.items():
        for kind in kinds:
            table.setdefault(kind, {})[action] = effect_note(kind, action)
    return table


def _select_method(methods: list[dict[str, Any]], requested: str, action: str, *, device_name: str = "this device") -> dict[str, Any]:
    capable = [item for item in methods if item.get("kind") in _ACTION_KINDS.get(action, set())]
    if requested in {None, "", "auto"}:
        if not capable:
            raise WakeHubError("device has no power method for that action")
        if action in {"off", "reboot"}:
            gentle = [item for item in capable if item.get("kind") not in _POWER_CUT]
            if gentle:
                return gentle[0]
        return capable[0]
    found = next((item for item in methods if item.get("kind") == requested), None)
    if found is None:
        raise WakeHubError(f"device has no {requested} power method")
    if found.get("kind") not in _ACTION_KINDS.get(action, set()):
        label = _METHOD_LABEL.get(requested, requested)
        phrase = _ACTION_PHRASE.get(action, action)
        raise WakeHubError(f"{label} can't {phrase} {device_name}")
    return found


def power_on_linked(hub: Hub, row, source: str) -> None:
    for method in json.loads(row["methods"]):
        if method["kind"] == "plug":
            plug_power(hub, method["plug_id"], "on", confirm=False, source=source)
        elif method["kind"] == "pdu":
            set_pdu_outlet(hub, method["pdu_id"], method["outlet"], "on", confirm=False, source=source)


def set_pdu_outlet(hub: Hub, pdu_id: int, outlet: int, action: str, *, confirm: bool, source: str) -> dict[str, Any]:
    if action == "cycle":
        action = "reboot"
    if action not in PDU_ACTIONS:
        raise WakeHubError("PDU action must be on, off, or cycle")
    if action in {"off", "reboot"}:
        require_confirm("off" if action == "off" else "reboot", confirm)
    row, client = pdu_client(hub, pdu_id)
    try:
        if action == "on":
            client.set_outlet(outlet, True)
        elif action == "off":
            client.set_outlet(outlet, False)
        else:
            client.reboot_outlet(outlet)
        detail = "ok"
        ok = True
        try:
            # The web UI's rly= link toggles. This command already set the outlet; status.xml confirms it.
            checked = client.status()
            match = next((item for item in checked.outlets if item.number == outlet), None)
            if match is not None:
                detail = "on" if match.on else "off"
        except Exception:
            checked = None
    except Exception as exc:
        detail = str(exc)
        ok = False
        record_action(hub, source=source, action=f"pdu_{action}", ok=False, detail=detail, target_kind="pdu", target_id=pdu_id, target_name=row["name"])
        client.close()
        raise
    pages = list(getattr(client, "status_pages", []) or [])
    if pages:
        remember_status_pages(pdu_id, pages)
    client.close()
    record_action(hub, source=source, action=f"pdu_{action}", ok=ok, detail=detail, target_kind="pdu", target_id=pdu_id, target_name=f"{row['name']} outlet {outlet}")
    result = {"pdu_id": pdu_id, "outlet": outlet, "action": action, "ok": ok}
    if detail in {"on", "off"}:
        result["on"] = detail == "on"
    return result


def list_pdu_outlets(hub: Hub, pdu_id: int) -> dict[str, Any]:
    # One status.xml read per poll. $A5 is only used when that page is missing.
    row, client = pdu_client(hub, pdu_id, timeout=2)
    from wakehub.endpoints import list_outlet_records

    stored = {item["number"]: item for item in list_outlet_records(hub, pdu_id)}
    try:
        if stored:
            client._relay_limit = max(stored)
        status = client.status(outlet_labels(row))
    finally:
        remember_status_pages(pdu_id, list(getattr(client, "status_pages", [])))
        client.close()
    return {
        "pdu_id": pdu_id,
        "bank_amps": list(status.bank_amps),
        "bank_ranges": list(status.bank_ranges),
        "temperature_c": status.temperature_c,
        "temperature_text": status.temperature_text,
        "per_outlet_current": False,
        "outlets": [
            {
                "id": stored.get(item.number, {}).get("id"),
                "number": item.number,
                "name": item.name,
                "on": item.on,
                "tags": stored.get(item.number, {}).get("tags") or [],
            }
            for item in status.outlets
        ],
    }


def roku_status(hub: Hub, roku_id: int) -> dict[str, Any]:
    _row, client = roku_client(hub, roku_id)
    try:
        info = client.device_info()
    finally:
        client.close()
    return {"roku_id": roku_id, **info}


def roku_power(hub: Hub, roku_id: int, action: str, *, confirm: bool, source: str) -> dict[str, Any]:
    if action not in ROKU_KEYS:
        raise WakeHubError("Roku action must be on, off, or toggle")
    # PowerOff and Power can both turn the TV off.
    if action in {"off", "toggle"} and confirm is not True:
        raise ConfirmationRequired(f"{action} can turn the Roku off; set confirm to true")
    row, client = roku_client(hub, roku_id)
    try:
        client.keypress(ROKU_KEYS[action])
        info = client.device_info()
    except Exception as exc:
        record_action(hub, source=source, action=f"roku_{action}", ok=False, detail=str(exc), target_kind="roku", target_id=roku_id, target_name=row["name"])
        client.close()
        raise
    client.close()
    record_action(hub, source=source, action=f"roku_{action}", ok=True, detail=str(info.get("power_mode") or ""), target_kind="roku", target_id=roku_id, target_name=row["name"])
    return {"roku_id": roku_id, "action": action, "ok": True, **info}


def roku_device_info(hub: Hub, roku_id: int) -> dict[str, Any]:
    return roku_status(hub, roku_id)


def roku_key(
    hub: Hub,
    roku_id: int,
    *,
    key: str | None = None,
    keys: list[str] | None = None,
    event: str = "press",
    delay_ms: int = 80,
    confirm: bool = False,
    source: str,
) -> dict[str, Any]:
    sequence = _roku_sequence(key, keys)
    # PowerOff and Power can both turn the TV off.
    if any(item in {"PowerOff", "Power"} for item in sequence) and confirm is not True:
        raise ConfirmationRequired("PowerOff or Power can turn the Roku off; set confirm to true")
    row, client = roku_client(hub, roku_id)
    try:
        sent = client.send_keys(sequence, event=event, delay_ms=delay_ms)
    except Exception as exc:
        record_action(hub, source=source, action="roku_key", ok=False, detail=str(exc), target_kind="roku", target_id=roku_id, target_name=row["name"])
        client.close()
        raise
    client.close()
    record_action(hub, source=source, action="roku_key", ok=True, detail=",".join(sent), target_kind="roku", target_id=roku_id, target_name=row["name"])
    return {"roku_id": roku_id, "ok": True, "keys": sent, "event": event or "press"}


def roku_text(hub: Hub, roku_id: int, text: str, *, delay_ms: int = 40, source: str) -> dict[str, Any]:
    row, client = roku_client(hub, roku_id)
    try:
        sent = client.send_text(text, delay_ms=delay_ms)
    except Exception as exc:
        record_action(hub, source=source, action="roku_text", ok=False, detail=str(exc), target_kind="roku", target_id=roku_id, target_name=row["name"])
        client.close()
        raise
    client.close()
    record_action(hub, source=source, action="roku_text", ok=True, detail=str(len(sent)), target_kind="roku", target_id=roku_id, target_name=row["name"])
    return {"roku_id": roku_id, "ok": True, "length": len(sent)}


def roku_launch(
    hub: Hub,
    roku_id: int,
    app_id: str,
    *,
    content_id: str | None = None,
    media_type: str | None = None,
    source: str,
) -> dict[str, Any]:
    checked = require_app_id(app_id)
    row, client = roku_client(hub, roku_id)
    try:
        client.launch(checked, content_id=content_id, media_type=media_type)
    except Exception as exc:
        record_action(hub, source=source, action="roku_launch", ok=False, detail=str(exc), target_kind="roku", target_id=roku_id, target_name=row["name"])
        client.close()
        raise
    client.close()
    record_action(hub, source=source, action="roku_launch", ok=True, detail=checked, target_kind="roku", target_id=roku_id, target_name=row["name"])
    return {"roku_id": roku_id, "ok": True, "app_id": checked}


def roku_install(hub: Hub, roku_id: int, app_id: str, *, source: str) -> dict[str, Any]:
    checked = require_app_id(app_id)
    row, client = roku_client(hub, roku_id)
    try:
        client.install(checked)
    except Exception as exc:
        record_action(hub, source=source, action="roku_install", ok=False, detail=str(exc), target_kind="roku", target_id=roku_id, target_name=row["name"])
        client.close()
        raise
    client.close()
    record_action(hub, source=source, action="roku_install", ok=True, detail=checked, target_kind="roku", target_id=roku_id, target_name=row["name"])
    return {"roku_id": roku_id, "ok": True, "app_id": checked}


def roku_input(hub: Hub, roku_id: int, params: dict[str, Any], *, source: str) -> dict[str, Any]:
    row, client = roku_client(hub, roku_id)
    try:
        client.send_input(params)
    except Exception as exc:
        record_action(hub, source=source, action="roku_input", ok=False, detail=str(exc), target_kind="roku", target_id=roku_id, target_name=row["name"])
        client.close()
        raise
    client.close()
    record_action(hub, source=source, action="roku_input", ok=True, detail="input", target_kind="roku", target_id=roku_id, target_name=row["name"])
    return {"roku_id": roku_id, "ok": True}


def roku_search(
    hub: Hub,
    roku_id: int,
    keyword: str,
    *,
    search_type: str | None = None,
    title: str | None = None,
    season: str | None = None,
    source: str,
) -> dict[str, Any]:
    row, client = roku_client(hub, roku_id)
    try:
        client.search(keyword, kind=search_type, title=title, season=season)
    except Exception as exc:
        record_action(hub, source=source, action="roku_search", ok=False, detail=str(exc), target_kind="roku", target_id=roku_id, target_name=row["name"])
        client.close()
        raise
    client.close()
    record_action(hub, source=source, action="roku_search", ok=True, detail=str(keyword), target_kind="roku", target_id=roku_id, target_name=row["name"])
    return {"roku_id": roku_id, "ok": True, "keyword": keyword}


def roku_apps(hub: Hub, roku_id: int) -> dict[str, Any]:
    return _roku_read(hub, roku_id, lambda client: {"apps": client.apps()})


def roku_active_app(hub: Hub, roku_id: int) -> dict[str, Any]:
    return _roku_read(hub, roku_id, lambda client: client.active_app())


def roku_icon(hub: Hub, roku_id: int, app_id: str) -> dict[str, Any]:
    return _roku_read(hub, roku_id, lambda client: client.icon(app_id))


def roku_media(hub: Hub, roku_id: int) -> dict[str, Any]:
    return _roku_read(hub, roku_id, lambda client: client.media_player())


def roku_tune(hub: Hub, roku_id: int, channel: str, *, source: str) -> dict[str, Any]:
    row, client = roku_client(hub, roku_id)
    try:
        tuned = client.tune(channel)
    except Exception as exc:
        record_action(hub, source=source, action="roku_tune", ok=False, detail=str(exc), target_kind="roku", target_id=roku_id, target_name=row["name"])
        client.close()
        raise
    client.close()
    record_action(hub, source=source, action="roku_tune", ok=True, detail=tuned, target_kind="roku", target_id=roku_id, target_name=row["name"])
    return {"roku_id": roku_id, "ok": True, "channel": tuned}


def roku_channels(hub: Hub, roku_id: int) -> dict[str, Any]:
    return _roku_read(hub, roku_id, lambda client: client.tv_channels())


def _roku_read(hub: Hub, roku_id: int, reader) -> dict[str, Any]:
    _row, client = roku_client(hub, roku_id)
    try:
        payload = reader(client)
    finally:
        client.close()
    return {"roku_id": roku_id, **payload}


def _roku_sequence(key: str | None, keys: list[str] | None) -> list[str]:
    sequence: list[str] = []
    if keys:
        if not isinstance(keys, list):
            raise WakeHubError("Roku keys must be a list")
        sequence.extend(str(item) for item in keys)
    if key not in (None, ""):
        sequence.append(str(key))
    if not sequence:
        raise WakeHubError("Roku key needs key or keys")
    return [require_key(item) for item in sequence]


def _samsung_broadcast(hub: Hub, row) -> str:
    if row["device_id"]:
        device = hub.query_one("SELECT broadcast FROM devices WHERE id = ?", (row["device_id"],))
        if device and device["broadcast"]:
            return device["broadcast"]
    return "255.255.255.255"


def _samsung_state(client) -> dict[str, Any]:
    try:
        return client.device_info()
    except Exception:
        return {"reachable": False, "power_state": "Off", "on": False, "name": "", "model": "", "mac": ""}


def samsung_status(hub: Hub, samsung_id: int) -> dict[str, Any]:
    row, client = samsung_client(hub, samsung_id)
    try:
        info = _samsung_state(client)
    finally:
        client.close()
    return {"samsung_id": samsung_id, "name": row["name"], **info}


def samsung_pair(hub: Hub, samsung_id: int, *, source: str) -> dict[str, Any]:
    row, client = samsung_client(hub, samsung_id)
    try:
        token = client.pair()
    except Exception as exc:
        record_action(hub, source=source, action="samsung_pair", ok=False, detail=str(exc), target_kind="samsung", target_id=samsung_id, target_name=row["name"])
        client.close()
        raise
    client.close()
    store_samsung_token(hub, samsung_id, token)
    record_action(hub, source=source, action="samsung_pair", ok=True, detail="paired", target_kind="samsung", target_id=samsung_id, target_name=row["name"])
    return {"samsung_id": samsung_id, "paired": True, "token_set": True}


def samsung_power(hub: Hub, samsung_id: int, action: str, *, confirm: bool, source: str) -> dict[str, Any]:
    if action not in {"on", "off"}:
        raise WakeHubError("Samsung action must be on or off")
    if action == "off" and confirm is not True:
        raise ConfirmationRequired("off can turn the Samsung TV off; set confirm to true")
    row, client = samsung_client(hub, samsung_id)
    sent_wol = False
    sent_key = False
    info: dict[str, Any] = {"power_state": ""}
    try:
        info = _samsung_state(client)
        if action == "on" and info.get("reachable") and info.get("power_state") != "On":
            store_samsung_token(hub, samsung_id, client.send_key("KEY_POWER"))
            sent_key = True
            info = _samsung_state(client)
        elif action == "on" and not info.get("reachable"):
            if not row["mac"]:
                raise WakeHubError("a Samsung TV needs a MAC address for Wake-on-LAN")
            from wakehub.wol import build_magic_packet, send_magic_packet

            send_magic_packet(build_magic_packet(row["mac"]), _samsung_broadcast(hub, row), 9)
            sent_wol = True
        elif action == "off" and info.get("reachable") and info.get("power_state") == "On":
            store_samsung_token(hub, samsung_id, client.send_key("KEY_POWER"))
            sent_key = True
            info = _samsung_state(client)
    except Exception as exc:
        record_action(hub, source=source, action=f"samsung_{action}", ok=False, detail=str(exc), target_kind="samsung", target_id=samsung_id, target_name=row["name"])
        client.close()
        raise
    client.close()
    record_action(hub, source=source, action=f"samsung_{action}", ok=True, detail=str(info.get("power_state") or ""), target_kind="samsung", target_id=samsung_id, target_name=row["name"])
    return {"samsung_id": samsung_id, "action": action, "ok": True, "wol": sent_wol, "key": sent_key, **info}


def _field(row: Any, name: str) -> Any:
    try:
        return row[name]
    except (KeyError, IndexError, TypeError):
        return None


def _android_cache(hub: Hub) -> dict[int, tuple[Any, Any]]:
    cache = getattr(hub, "_android_sessions", None)
    if cache is None:
        cache = {}
        hub._android_sessions = cache
    return cache


def _android_session(hub: Hub, tv_id: int):
    from wakehub.endpoints import _row, android_tv_session

    cache = _android_cache(hub)
    row = _row(hub, "android_tv", tv_id)
    cached = cache.get(tv_id)
    if cached is not None:
        old_row, old_session = cached
        same = all(_field(old_row, name) == _field(row, name) for name in ("host", "adb_port", "transport"))
        if same:
            cache[tv_id] = (row, old_session)
            return row, old_session
        old_session.close()
    row, session = android_tv_session(hub, tv_id)
    cache[tv_id] = (row, session)
    return row, session


def _drop_android_session(hub: Hub, tv_id: int) -> None:
    cached = _android_cache(hub).pop(tv_id, None)
    if cached is not None:
        cached[1].close()


def drop_android_session(hub: Hub, tv_id: int) -> None:
    from wakehub.clients.android_remote import drop_pairing
    from wakehub.clients.android_tv import device_lock

    with device_lock(tv_id):
        _drop_android_session(hub, tv_id)
        drop_pairing(tv_id)


def _android_call(hub: Hub, tv_id: int, work):
    from wakehub.clients.android_tv import device_lock

    with device_lock(tv_id):
        row, session = _android_session(hub, tv_id)
        try:
            return row, work(session)
        except Exception:
            _drop_android_session(hub, tv_id)
            raise


def android_tv_status(hub: Hub, tv_id: int) -> dict[str, Any]:
    row, info = _android_call(hub, tv_id, lambda session: session.status())
    return {"android_tv_id": tv_id, "name": row["name"], **info}


def android_tv_device_info(hub: Hub, tv_id: int) -> dict[str, Any]:
    row, info = _android_call(hub, tv_id, lambda session: session.device_info())
    return {"android_tv_id": tv_id, "name": row["name"], **info}


def android_tv_apps(hub: Hub, tv_id: int) -> dict[str, Any]:
    row, apps = _android_call(hub, tv_id, lambda session: session.apps())
    return {"android_tv_id": tv_id, "name": row["name"], "apps": apps}


def android_tv_power(hub: Hub, tv_id: int, action: str, *, confirm: bool, source: str) -> dict[str, Any]:
    from wakehub.clients.android_tv import device_lock
    from wakehub.endpoints import android_tv_session

    if action == "off" and confirm is not True:
        raise ConfirmationRequired("off can turn the Android TV off; set confirm to true")
    with device_lock(tv_id):
        row, session = _android_session(hub, tv_id)
        try:
            info = session.power(action, confirm=confirm)
        except Exception as exc:
            record_action(hub, source=source, action=f"android_tv_{action}", ok=False, detail=str(exc), target_kind="android_tv", target_id=tv_id, target_name=row["name"])
            _drop_android_session(hub, tv_id)
            raise
    record_action(hub, source=source, action=f"android_tv_{action}", ok=True, detail=str(info.get("power_state") or ""), target_kind="android_tv", target_id=tv_id, target_name=row["name"])
    return {"android_tv_id": tv_id, **info}


def android_tv_key(
    hub: Hub,
    tv_id: int,
    *,
    key: str | None = None,
    keys: list[str] | None = None,
    event: str = "press",
    delay_ms: int = 80,
    confirm: bool = False,
    source: str,
) -> dict[str, Any]:
    from wakehub.clients.android_tv import POWER_OFF_KEYS, device_lock, require_key
    from wakehub.endpoints import android_tv_session

    sequence = []
    if keys:
        sequence.extend(str(item) for item in keys)
    if key not in (None, ""):
        sequence.append(str(key))
    if not sequence:
        raise WakeHubError("Android TV key needs key or keys")
    names = [require_key(item) for item in sequence]
    if any(item in POWER_OFF_KEYS for item in names) and confirm is not True:
        raise ConfirmationRequired("Sleep can turn the Android TV off; set confirm to true")
    with device_lock(tv_id):
        row, session = _android_session(hub, tv_id)
        try:
            sent = session.send_keys(names, event=event, delay_ms=delay_ms, confirm=confirm)
        except Exception as exc:
            record_action(hub, source=source, action="android_tv_key", ok=False, detail=str(exc), target_kind="android_tv", target_id=tv_id, target_name=row["name"])
            _drop_android_session(hub, tv_id)
            raise
    record_action(hub, source=source, action="android_tv_key", ok=True, detail=",".join(sent), target_kind="android_tv", target_id=tv_id, target_name=row["name"])
    return {"android_tv_id": tv_id, "ok": True, "keys": sent, "event": event or "press"}


def android_tv_text(hub: Hub, tv_id: int, text: str, *, source: str) -> dict[str, Any]:
    from wakehub.clients.android_tv import device_lock
    from wakehub.endpoints import android_tv_session

    with device_lock(tv_id):
        row, session = _android_session(hub, tv_id)
        try:
            sent = session.send_text(text)
        except Exception as exc:
            record_action(hub, source=source, action="android_tv_text", ok=False, detail=str(exc), target_kind="android_tv", target_id=tv_id, target_name=row["name"])
            _drop_android_session(hub, tv_id)
            raise
    record_action(hub, source=source, action="android_tv_text", ok=True, detail=str(len(sent)), target_kind="android_tv", target_id=tv_id, target_name=row["name"])
    return {"android_tv_id": tv_id, "ok": True, "length": len(sent)}


def android_tv_launch(hub: Hub, tv_id: int, target: str, *, source: str) -> dict[str, Any]:
    from wakehub.clients.android_tv import device_lock
    from wakehub.endpoints import android_tv_session

    with device_lock(tv_id):
        row, session = _android_session(hub, tv_id)
        try:
            launched = session.launch(target)
        except Exception as exc:
            record_action(hub, source=source, action="android_tv_launch", ok=False, detail=str(exc), target_kind="android_tv", target_id=tv_id, target_name=row["name"])
            _drop_android_session(hub, tv_id)
            raise
    record_action(hub, source=source, action="android_tv_launch", ok=True, detail=launched, target_kind="android_tv", target_id=tv_id, target_name=row["name"])
    return {"android_tv_id": tv_id, "ok": True, "app": launched}


def android_tv_pair(hub: Hub, tv_id: int, *, source: str) -> dict[str, Any]:
    from wakehub.clients.android_tv import device_lock
    from wakehub.endpoints import android_tv_session

    with device_lock(tv_id):
        row, session = _android_session(hub, tv_id)
        try:
            result = session.pair_adb()
        except Exception as exc:
            record_action(hub, source=source, action="android_tv_pair", ok=False, detail=str(exc), target_kind="android_tv", target_id=tv_id, target_name=row["name"])
            _drop_android_session(hub, tv_id)
            raise
    record_action(hub, source=source, action="android_tv_pair", ok=True, detail="adb", target_kind="android_tv", target_id=tv_id, target_name=row["name"])
    return {"android_tv_id": tv_id, **result}


def android_tv_remote_pair(hub: Hub, tv_id: int, code: str | None, *, source: str) -> dict[str, Any]:
    from wakehub.clients.android_remote import drop_pairing, hold_pairing, take_pairing
    from wakehub.clients.android_tv import device_lock
    from wakehub.endpoints import android_tv_session, mark_android_remote_paired

    with device_lock(tv_id):
        row = None
        try:
            if code:
                remote = take_pairing(tv_id)
                try:
                    remote.finish_pairing(code)
                    result = {"paired": True, "transport": "remote"}
                except Exception:
                    remote.close()
                    raise
                remote.close()
                row = hub.query_one("SELECT name FROM android_tvs WHERE id = ?", (tv_id,))
            else:
                drop_pairing(tv_id)
                row, session = android_tv_session(hub, tv_id)
                try:
                    session.start_remote_pair()
                    if session.remote is None:
                        raise WakeHubError("remote failed: no remote transport is configured")
                    hold_pairing(tv_id, session.remote)
                    session.remote = None
                finally:
                    session.close()
                result = {"pairing": True, "transport": "remote", "message": "Enter the code shown on the TV."}
        except Exception as exc:
            drop_pairing(tv_id)
            name = row["name"] if row is not None else str(tv_id)
            record_action(hub, source=source, action="android_tv_remote_pair", ok=False, detail=str(exc), target_kind="android_tv", target_id=tv_id, target_name=name)
            raise
    if result.get("paired"):
        mark_android_remote_paired(hub, tv_id)
    name = row["name"] if row is not None else str(tv_id)
    record_action(hub, source=source, action="android_tv_remote_pair", ok=True, detail="remote", target_kind="android_tv", target_id=tv_id, target_name=name)
    return {"android_tv_id": tv_id, **result}


def samsung_key(hub: Hub, samsung_id: int, key: str, *, source: str) -> dict[str, Any]:
    from wakehub.clients.samsung import validate_key

    name = validate_key(key)
    row, client = samsung_client(hub, samsung_id)
    try:
        token = client.send_key(name)
    except Exception as exc:
        record_action(hub, source=source, action="samsung_key", ok=False, detail=str(exc), target_kind="samsung", target_id=samsung_id, target_name=row["name"])
        client.close()
        raise
    client.close()
    store_samsung_token(hub, samsung_id, token)
    record_action(hub, source=source, action="samsung_key", ok=True, detail=name, target_kind="samsung", target_id=samsung_id, target_name=row["name"])
    return {"samsung_id": samsung_id, "key": name, "ok": True}


def tag_action(hub: Hub, tags: list[str], action: str, *, confirm: bool, source: str) -> dict[str, Any]:
    wanted = canonical_tags(hub, tags)
    if not wanted:
        raise WakeHubError("name at least one tag")
    if action not in {"wake", "on", "off"}:
        raise WakeHubError("tag action must be wake, on, or off")
    if confirm is not True:
        raise ConfirmationRequired("bulk tag actions need confirm set to true")
    from wakehub.inventory import list_devices

    results: list[dict[str, Any]] = []
    for device in list_devices(hub):
        if not has_tags(device["tags"], wanted):
            continue
        try:
            if action == "wake":
                wake_device(hub, device["id"], source=source)
            else:
                dispatch_device(hub, device["id"], action=action, confirm=True, source=source)
            results.append({"kind": "device", "id": device["id"], "name": device["name"], "ok": True, "detail": action})
        except Exception as exc:
            results.append({"kind": "device", "id": device["id"], "name": device["name"], "ok": False, "detail": str(exc)})
    if action in {"on", "off"}:
        for plug in list_plugs(hub):
            if not has_tags(plug["tags"], wanted):
                continue
            try:
                plug_power(hub, plug["id"], action, confirm=True, source=source)
                results.append({"kind": "plug", "id": plug["id"], "name": plug["name"], "ok": True, "detail": action})
            except Exception as exc:
                results.append({"kind": "plug", "id": plug["id"], "name": plug["name"], "ok": False, "detail": str(exc)})
        for roku in list_rokus(hub):
            if not has_tags(roku["tags"], wanted):
                continue
            try:
                roku_power(hub, roku["id"], action, confirm=True, source=source)
                results.append({"kind": "roku", "id": roku["id"], "name": roku["name"], "ok": True, "detail": action})
            except Exception as exc:
                results.append({"kind": "roku", "id": roku["id"], "name": roku["name"], "ok": False, "detail": str(exc)})
        for tv in list_samsung(hub):
            if not has_tags(tv["tags"], wanted):
                continue
            try:
                samsung_power(hub, tv["id"], action, confirm=True, source=source)
                results.append({"kind": "samsung", "id": tv["id"], "name": tv["name"], "ok": True, "detail": action})
            except Exception as exc:
                results.append({"kind": "samsung", "id": tv["id"], "name": tv["name"], "ok": False, "detail": str(exc)})
        from wakehub.endpoints import list_android_tvs

        for tv in list_android_tvs(hub):
            if not has_tags(tv["tags"], wanted):
                continue
            try:
                android_tv_power(hub, tv["id"], action, confirm=True, source=source)
                results.append({"kind": "android_tv", "id": tv["id"], "name": tv["name"], "ok": True, "detail": action})
            except Exception as exc:
                results.append({"kind": "android_tv", "id": tv["id"], "name": tv["name"], "ok": False, "detail": str(exc)})
        from wakehub.endpoints import list_outlet_records

        for outlet in list_outlet_records(hub):
            if not has_tags(outlet["tags"], wanted):
                continue
            try:
                set_pdu_outlet(hub, outlet["pdu_id"], outlet["number"], action, confirm=True, source=source)
                results.append({"kind": "outlet", "id": outlet["id"], "name": outlet["name"], "ok": True, "detail": action})
            except Exception as exc:
                results.append({"kind": "outlet", "id": outlet["id"], "name": outlet["name"], "ok": False, "detail": str(exc)})
    return {"action": action, "tags": wanted, "matched": len(results), "results": results}


def plug_power(
    hub: Hub,
    plug_id: int,
    action: str,
    *,
    confirm: bool,
    source: str,
    cycle_seconds: float = 5,
    channel: int | None = None,
    component: str | None = None,
    brightness: float | None = None,
    rgb: list | None = None,
    white: float | None = None,
    ct: float | None = None,
) -> dict[str, Any]:
    if action not in PLUG_ACTIONS:
        raise WakeHubError("plug action must be on, off, toggle, cycle, or set")
    checked = validate_plug_power_fields(channel=channel, component=component, brightness=brightness, rgb=rgb, white=white, ct=ct)
    channel = checked.get("channel", channel)
    component = checked.get("component", component)
    brightness = checked.get("brightness", brightness)
    rgb = checked.get("rgb", rgb)
    white = checked.get("white", white)
    ct = checked.get("ct", ct)
    if action in {"off", "cycle"}:
        require_confirm("off" if action == "off" else "cycle", confirm)
    row, client = plug_client(hub, plug_id)
    try:
        profile = row["shelly_profile"] or ""
    except (KeyError, IndexError):
        profile = ""
    lighting = row["kind"] == "shelly" and hasattr(client, "apply") and (channel is not None or component or brightness is not None or rgb is not None or white is not None or ct is not None or action == "set")
    try:
        current = None
        if action == "toggle" or ct is not None:
            current = client.status()
        if ct is not None:
            validate_plug_power_fields(ct=ct, ct_range=_device_ct_range(current or {}, channel))
        if action == "toggle":
            if _toggle_turns_off(current or {}, channel, component):
                require_confirm("off", confirm)
        if lighting or (row["kind"] == "shelly" and (profile or "") not in {"", "switch"}):
            if action == "cycle":
                client.apply("off", channel=channel, component=component)
                time.sleep(cycle_seconds)
                result = client.apply("on", channel=channel, component=component)
                result["cycled"] = True
            else:
                result = client.apply(
                    action,
                    channel=channel,
                    component=component,
                    brightness=brightness,
                    rgb=rgb,
                    white=white,
                    ct=ct,
                )
        elif action == "on":
            result = client.set_on(True)
        elif action == "off":
            result = client.set_on(False)
        elif action == "toggle":
            if row["kind"] == "shelly":
                result = client.toggle()
            else:
                current = client.status()
                result = client.set_on(not bool(current.get("on")))
        elif action == "set":
            raise WakeHubError("set needs a Shelly light, color, or color-temperature channel")
        else:
            client.set_on(False)
            time.sleep(cycle_seconds)
            result = client.set_on(True)
            result["cycled"] = True
    except Exception as exc:
        record_action(hub, source=source, action=f"plug_{action}", ok=False, detail=str(exc), target_kind="plug", target_id=plug_id, target_name=row["name"])
        raise
    record_action(hub, source=source, action=f"plug_{action}", ok=True, detail=action, target_kind="plug", target_id=plug_id, target_name=row["name"])
    result["plug_id"] = plug_id
    result["action"] = action
    return result


def plug_status(hub: Hub, plug_id: int) -> dict[str, Any]:
    row, client = plug_client(hub, plug_id)
    status = client.status()
    status["plug_id"] = plug_id
    status["kind"] = row["kind"]
    status["name"] = row["name"]
    status["power_w"] = status.get("power_w")
    if status["power_w"] is not None:
        from wakehub.metrics import remember_live_watts

        remember_live_watts(hub, plug_id, status["power_w"])
    stored = hub.query_one("SELECT live_watts_at FROM plugs WHERE id = ?", (plug_id,))
    status["power_w_at"] = stored["live_watts_at"] if stored and status["power_w"] is not None else None
    if row["kind"] == "shelly":
        from wakehub.endpoints import remember_shelly_fields
        from wakehub.metrics import _plug_firmware, remember_firmware

        remember_shelly_fields(hub, plug_id, status)
        try:
            remember_firmware(hub, plug_id, client.firmware())
        except Exception:
            remember_firmware(hub, plug_id, None)
        status.update(_plug_firmware(hub, plug_id))
        stored = hub.query_one("SELECT shelly_model, shelly_profile, shelly_gen, shelly_label FROM plugs WHERE id = ?", (plug_id,))
        if stored:
            status.setdefault("model", stored["shelly_model"] or "")
            status.setdefault("profile", stored["shelly_profile"] or "")
            status.setdefault("generation", stored["shelly_gen"])
            status.setdefault("label", stored["shelly_label"] or "")
        from wakehub.metrics import enrich_plug_sensors, remember_live_sensors

        remember_live_sensors(hub, plug_id, status.get("sensors") or [])
        enrich_plug_sensors(hub, plug_id, status)
        from wakehub.alerts import evaluate_plug, list_alerts

        stored_plug = hub.query_one("SELECT id, name, sensor_names, sensor_alerts, live_sensors, alert_pending FROM plugs WHERE id = ?", (plug_id,))
        if stored_plug:
            evaluate_plug(hub, stored_plug)
        status["alerts"] = [alert for alert in list_alerts(hub, active=True) if alert["plug_id"] == plug_id]
        from wakehub.endpoints import _plug_json

        status["sensor_alerts"] = _plug_json(stored_plug, "sensor_alerts") if stored_plug else {}
    return status


def amt_power(hub: Hub, amt_id: int, action: str, *, confirm: bool, source: str) -> dict[str, Any]:
    if action == "off_hard":
        raise WakeHubError("use off")
    if action in {"off", "cycle", "reboot", "shutdown"}:
        require_confirm(action, confirm)
    row, client = amt_client(hub, amt_id)
    try:
        result = client.request_power(action)
    except Exception as exc:
        record_action(hub, source=source, action=f"amt_{action}", ok=False, detail=str(exc), target_kind="amt", target_id=amt_id, target_name=row["name"])
        raise
    result["amt_id"] = amt_id
    result["name"] = row["name"]
    record_action(hub, source=source, action=f"amt_{action}", ok=True, detail=result.get("reason") or action, target_kind="amt", target_id=amt_id, target_name=row["name"])
    return result


def amt_state(hub: Hub, amt_id: int) -> dict[str, Any]:
    row, client = amt_client(hub, amt_id)
    state = client.power_state()
    state["amt_id"] = amt_id
    state["name"] = row["name"]
    return state


def jetkvm_power(hub: Hub, jetkvm_id: int, action: str, *, confirm: bool, source: str, extension: str = "auto") -> dict[str, Any]:
    if action in DESTRUCTIVE_ATX or action == "dc-off":
        require_confirm("off" if action in {"power-long", "dc-off"} else "reboot", confirm)
    row, client = jetkvm_client(hub, jetkvm_id)
    try:
        if action == "dc-on":
            result = client.dc_set(True)
        elif action == "dc-off":
            result = client.dc_set(False)
        elif extension == "dc-power" and action in {"power-short", "power-long"}:
            result = client.dc_set(action == "power-short")
        else:
            result = client.atx_action(action)
    except Exception as exc:
        record_action(hub, source=source, action=f"jetkvm_{action}", ok=False, detail=str(exc), target_kind="jetkvm", target_id=jetkvm_id, target_name=row["name"])
        client.close()
        raise
    client.close()
    record_action(hub, source=source, action=f"jetkvm_{action}", ok=True, detail=action, target_kind="jetkvm", target_id=jetkvm_id, target_name=row["name"])
    result["jetkvm_id"] = jetkvm_id
    result["console_url"] = client.console_url()
    return result


def jetkvm_status(hub: Hub, jetkvm_id: int) -> dict[str, Any]:
    row, client = jetkvm_client(hub, jetkvm_id)
    try:
        try:
            status = client.status()
        except Exception:
            status = client.reachable()
        status["name"] = row["name"]
        status["jetkvm_id"] = jetkvm_id
        status["console_url"] = client.console_url()
        return status
    finally:
        client.close()


def ups_action(hub: Hub, ups_id: int, action: str, *, confirm: bool, source: str, delay_seconds: int | None = None, outlet: int | None = None) -> dict[str, Any]:
    if action in UPS_DESTRUCTIVE:
        require_confirm("off" if action in {"shutdown", "turn_off", "sleep", "outlet_off"} else "reboot" if action in {"reboot", "outlet_cycle"} else "cycle", confirm)
        if action == "battery_test":
            require_confirm("cycle", confirm)
    row, client = ups_client(hub, ups_id)
    try:
        result = client.act(action, delay_seconds=delay_seconds, outlet=outlet)
    except Exception as exc:
        record_action(hub, source=source, action=f"ups_{action}", ok=False, detail=str(exc), target_kind="ups", target_id=ups_id, target_name=row["name"])
        raise
    record_action(hub, source=source, action=f"ups_{action}", ok=True, detail=action, target_kind="ups", target_id=ups_id, target_name=row["name"])
    result["ups_id"] = ups_id
    result["warning"] = "This can drop power to everything on the UPS." if action in UPS_DESTRUCTIVE else ""
    return result


def ups_status(hub: Hub, ups_id: int) -> dict[str, Any]:
    row, client = ups_client(hub, ups_id)
    status = client.status()
    status["ups_id"] = ups_id
    status["name"] = row["name"]
    return status
