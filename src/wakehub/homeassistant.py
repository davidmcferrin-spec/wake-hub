"""Home Assistant package YAML built from the current Wake Hub inventory.

The file uses Home Assistant's rest_command, rest, template, and script
integrations. The access token is never written here; the header is
!secret wakehub_token.
"""

from __future__ import annotations

import json
import unicodedata
from typing import Any

from wakehub.errors import WakeHubError
from wakehub.hub import Hub
from wakehub.power import _ACTION_KINDS
from wakehub.tags import tag_key

KINDS = ("device", "pdu", "amt", "jetkvm", "plug", "ups", "roku", "samsung", "tag", "salvo")
_SECRET = "wakehub_token"
_SAMSUNG_KEYS = (
    ("KEY_VOLUP", "volume up"),
    ("KEY_VOLDOWN", "volume down"),
    ("KEY_MUTE", "mute"),
)


class _Secret:
    def __init__(self, name: str) -> None:
        self.name = name


def _slug(value: object) -> str:
    # Entity ids are ASCII. Accents fold, and other scripts drop out.
    folded = unicodedata.normalize("NFKD", str(value or ""))
    ascii_text = folded.encode("ascii", "ignore").decode("ascii").lower()
    chars: list[str] = []
    previous = False
    for char in ascii_text:
        if char.isascii() and char.isalnum():
            chars.append(char)
            previous = False
        elif not previous:
            chars.append("_")
            previous = True
    return "".join(chars).strip("_")[:40]


def _has_jinja(text: str) -> bool:
    return "{{" in text or "{%" in text or "{#" in text


def display_name(text: object) -> str:
    """User text that Home Assistant will render as a template."""
    value = str(text)
    if not _has_jinja(value):
        return value
    return "{{ " + json.dumps(value, ensure_ascii=False) + " }}"


def payload_text(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    if not _has_jinja(encoded):
        return encoded
    return "{{ " + json.dumps(encoded, ensure_ascii=False) + " }}"


def default_base_url(hub: Hub) -> str:
    """Saved public_url or base_url, otherwise this machine."""
    for key in ("public_url", "base_url"):
        stored = (hub.setting(key) or "").strip().rstrip("/")
        if stored.startswith(("http://", "https://")) and not any(char.isspace() for char in stored):
            return stored
    return "http://127.0.0.1:8765"


def _split(value: str) -> list[str]:
    return [part.strip() for part in str(value or "").replace(";", ",").split(",") if part.strip()]


def _kind_set(value: str, label: str) -> frozenset[str]:
    chosen: list[str] = []
    for part in _split(value):
        key = part.lower()
        if key not in KINDS:
            raise WakeHubError(f"{label} must be one of {', '.join(KINDS)}")
        if key not in chosen:
            chosen.append(key)
    return frozenset(chosen)


def _tag_set(value: str) -> frozenset[str]:
    return frozenset(tag_key(part) for part in _split(value) if tag_key(part))


def _check_base_url(value: str) -> str:
    text = str(value or "").strip().rstrip("/")
    if not text.startswith(("http://", "https://")) or any(char.isspace() for char in text):
        raise WakeHubError("base_url must be an http or https URL")
    return text


def _check_interval(value: int) -> int:
    try:
        seconds = int(value)
    except (TypeError, ValueError) as exc:
        raise WakeHubError("scan_interval must be a whole number of seconds") from exc
    if seconds < 1 or seconds > 86400:
        raise WakeHubError("scan_interval must be between 1 and 86400 seconds")
    return seconds


def build_package(
    hub: Hub,
    *,
    base_url: str,
    kinds: str = "",
    exclude_kinds: str = "",
    tags: str = "",
    exclude_tags: str = "",
    scan_interval: int = 30,
) -> str:
    """Return one Home Assistant package. kinds and tags are comma-separated filters."""
    include = _kind_set(kinds, "kinds")
    exclude = _kind_set(exclude_kinds, "exclude_kinds")
    selected = frozenset(KINDS) if not include else include
    selected = frozenset(kind for kind in selected if kind not in exclude)
    package = _Package(
        base_url=_check_base_url(base_url),
        kinds=selected,
        tags=_tag_set(tags),
        exclude_tags=_tag_set(exclude_tags),
        scan_interval=_check_interval(scan_interval),
    )
    package.add_inventory(hub)
    return package.render()


class _Package:
    def __init__(
        self,
        *,
        base_url: str,
        kinds: frozenset[str],
        tags: frozenset[str],
        exclude_tags: frozenset[str],
        scan_interval: int,
    ) -> None:
        self.base = base_url
        self.kinds = kinds
        self.tags = tags
        self.exclude_tags = exclude_tags
        self.scan_interval = scan_interval
        self.commands: dict[str, dict[str, Any]] = {}
        self.rest: list[dict[str, Any]] = []
        self.switches: list[dict[str, Any]] = []
        self.buttons: list[dict[str, Any]] = []
        self.scripts: dict[str, dict[str, Any]] = {}
        self._used: set[str] = set()
        self._sensor_objects: set[str] = set()

    def want(self, kind: str) -> bool:
        return kind in self.kinds

    def allow(self, tags: list[str] | None) -> bool:
        keys = {tag_key(tag) for tag in tags or [] if tag_key(tag)}
        if self.tags and keys.isdisjoint(self.tags):
            return False
        if self.exclude_tags and not keys.isdisjoint(self.exclude_tags):
            return False
        return True

    def claim(self, key: str) -> str:
        candidate = key
        number = 2
        while candidate in self._used:
            candidate = f"{key}_{number}"
            number += 1
        self._used.add(candidate)
        return candidate

    def base_id(self, kind: str, record_id: object, name: object) -> str:
        slug = _slug(name)
        tail = f"_{slug}" if slug else ""
        return self.claim(f"wakehub_{kind}_{record_id}{tail}")

    def sensor_object(self, friendly: str, fallback: str) -> str:
        base = _slug(friendly) or fallback
        candidate = base
        number = 2
        while candidate in self._sensor_objects:
            candidate = f"{base}_{number}"
            number += 1
        self._sensor_objects.add(candidate)
        return candidate

    def command(self, key: str, path: str, payload: dict[str, Any] | None, *, timeout: int = 20) -> str:
        name = self.claim(key)
        body: dict[str, Any] = {
            "url": f"{self.base}{path}",
            "method": "post",
            "headers": {"Authorization": _Secret(_SECRET)},
            "content_type": "application/json",
            "timeout": timeout,
        }
        if payload is not None:
            body["payload"] = payload_text(payload)
        self.commands[name] = body
        return name

    def rest_resource(self, url: str, *, binary: list[dict[str, Any]] | None = None, sensors: list[dict[str, Any]] | None = None) -> None:
        # One URL is polled once, even when it feeds a binary sensor and a sensor.
        for entry in self.rest:
            if entry["resource"] != url:
                continue
            if binary:
                entry.setdefault("binary_sensor", []).extend(binary)
            if sensors:
                entry.setdefault("sensor", []).extend(sensors)
            return
        entry: dict[str, Any] = {
            "resource": url,
            "scan_interval": self.scan_interval,
            "headers": {"Authorization": _Secret(_SECRET)},
        }
        if binary:
            entry["binary_sensor"] = binary
        if sensors:
            entry["sensor"] = sensors
        self.rest.append(entry)

    def switch(self, name: str, entity: str, sensor_id: str, on_command: str, off_command: str) -> None:
        switch_id = self.claim(f"{entity}_switch")
        self.switches.append({
            "name": display_name(name),
            "unique_id": switch_id,
            "default_entity_id": f"switch.{entity}",
            "state": "{{ is_state('binary_sensor." + sensor_id + "', 'on') }}",
            "turn_on": [{"action": f"rest_command.{on_command}"}],
            "turn_off": [{"action": f"rest_command.{off_command}"}],
        })

    def button(self, name: str, entity: str, command: str) -> None:
        button_id = self.claim(f"{entity}_button")
        self.buttons.append({
            "name": display_name(name),
            "unique_id": button_id,
            "default_entity_id": f"button.{entity}",
            "press": [{"action": f"rest_command.{command}"}],
        })

    def script(self, key: str, name: str, command: str) -> None:
        script_id = self.claim(key)
        self.scripts[script_id] = {
            "alias": display_name(name),
            "mode": "single",
            "sequence": [{"action": f"rest_command.{command}"}],
        }

    def add_inventory(self, hub: Hub) -> None:
        from wakehub.endpoints import (
            list_amt,
            list_jetkvm,
            list_outlet_records,
            list_pdus,
            list_plugs,
            list_rokus,
            list_samsung,
            list_ups,
        )
        from wakehub.inventory import list_devices
        from wakehub.salvos import list_salvos

        if self.want("device"):
            for device in list_devices(hub):
                if not device.get("enabled"):
                    continue
                if not self.allow(device.get("tags")):
                    continue
                self._device(device)
        if self.want("pdu"):
            outlets = list_outlet_records(hub)
            by_pdu: dict[int, list[dict[str, Any]]] = {}
            parents = {item["id"]: item for item in list_pdus(hub)}
            for outlet in outlets:
                parent = parents.get(outlet["pdu_id"])
                if parent is None:
                    continue
                tags = outlet.get("tags") or parent.get("tags") or []
                if not self.allow(tags):
                    continue
                by_pdu.setdefault(outlet["pdu_id"], []).append(outlet)
            for pdu_id, rows in by_pdu.items():
                self._outlets(parents[pdu_id], rows)
        for kind, loader, method in (
            ("amt", list_amt, self._amt),
            ("jetkvm", list_jetkvm, self._jetkvm),
            ("plug", list_plugs, self._plug),
            ("ups", list_ups, self._ups),
            ("roku", list_rokus, self._roku),
            ("samsung", list_samsung, self._samsung),
        ):
            if not self.want(kind):
                continue
            for record in loader(hub):
                if not self.allow(record.get("tags")):
                    continue
                method(record)
        if self.want("tag"):
            self._tags(hub)
        if self.want("salvo"):
            for salvo in list_salvos(hub):
                if not self._allow_salvo(salvo):
                    continue
                self._salvo(salvo)

    def _allow_salvo(self, salvo: dict[str, Any]) -> bool:
        step_tags: list[str] = []
        for step in salvo.get("steps") or []:
            step_tags.extend(step.get("tags") or [])
        if not self.tags and not self.exclude_tags:
            return True
        return self.allow(step_tags)

    def _device(self, device: dict[str, Any]) -> None:
        methods = {str(item.get("kind") or "") for item in device.get("methods") or []}
        entity = self.base_id("device", device["id"], device["name"])
        _sensor_id, object_id, sensor = self._sensor_row(entity, device["name"], "{{ value_json.reachable }}", "connectivity")
        self.rest_resource(f"{self.base}/api/v1/devices/{device['id']}/status", binary=[sensor])
        # Wake-on-LAN alone is the wake button. A second power-on command would do the same thing.
        on_methods = (methods & _ACTION_KINDS["on"]) - {"wol"}
        off_methods = methods & _ACTION_KINDS["off"]
        on_command = ""
        off_command = ""
        if on_methods:
            on_command = self.command(
                f"{entity}_on",
                f"/api/v1/devices/{device['id']}/power",
                {"action": "on", "method": "auto", "confirm": False},
            )
        if off_methods:
            off_command = self.command(
                f"{entity}_off",
                f"/api/v1/devices/{device['id']}/power",
                {"action": "off", "method": "auto", "confirm": True},
            )
        if on_command and off_command:
            self.switch(device["name"], entity, object_id, on_command, off_command)
        elif on_command:
            self.button(f"{device['name']} on", f"{entity}_on", on_command)
        elif off_command:
            self.button(f"{device['name']} off", f"{entity}_off", off_command)
        if device.get("mac") and not on_command:
            wake = self.command(f"{entity}_wake", f"/api/v1/devices/{device['id']}/wake", {}, timeout=60)
            self.button(f"{device['name']} wake", f"{entity}_wake", wake)

    def _sensor_row(self, entity: str, friendly: str, template: str, device_class: str) -> tuple[str, str, dict[str, Any]]:
        sensor_id = self.claim(f"{entity}_state")
        plain = str(friendly)
        if _has_jinja(plain):
            object_id = sensor_id
            name = sensor_id
        else:
            object_id = self.sensor_object(plain, sensor_id)
            name = plain
        row: dict[str, Any] = {
            "name": name,
            "unique_id": sensor_id,
            "value_template": template,
        }
        if device_class:
            row["device_class"] = device_class
        return sensor_id, object_id, row

    def _outlets(self, pdu: dict[str, Any], outlets: list[dict[str, Any]]) -> None:
        sensors = []
        pending = []
        for outlet in outlets:
            label = outlet.get("name") or f"{pdu['name']} outlet {outlet['number']}"
            entity = self.base_id("outlet", outlet["id"], label)
            _sensor_id, object_id, sensor = self._sensor_row(
                entity,
                label,
                "{{ (value_json.outlets | selectattr('number', 'equalto', " + str(int(outlet["number"])) + ") | first).on }}",
                "power",
            )
            sensors.append(sensor)
            on_command = self.command(
                f"{entity}_on",
                f"/api/v1/pdus/{pdu['id']}/outlets/{outlet['number']}",
                {"action": "on", "confirm": False},
            )
            off_command = self.command(
                f"{entity}_off",
                f"/api/v1/pdus/{pdu['id']}/outlets/{outlet['number']}",
                {"action": "off", "confirm": True},
            )
            pending.append((label, entity, object_id, on_command, off_command))
            reboot = self.command(
                f"{entity}_reboot",
                f"/api/v1/pdus/{pdu['id']}/outlets/{outlet['number']}",
                {"action": "reboot", "confirm": True},
            )
            self.button(f"{label} reboot", f"{entity}_reboot", reboot)
        self.rest_resource(f"{self.base}/api/v1/pdus/{pdu['id']}/outlets", binary=sensors)
        for label, entity, sensor_id, on_command, off_command in pending:
            self.switch(label, entity, sensor_id, on_command, off_command)

    def _amt(self, record: dict[str, Any]) -> None:
        entity = self.base_id("amt", record["id"], record["name"])
        _sensor_id, object_id, sensor = self._sensor_row(entity, record["name"], "{{ value_json.power_state == 2 }}", "power")
        self.rest_resource(f"{self.base}/api/v1/amt/{record['id']}/power", binary=[sensor])
        on_command = self.command(f"{entity}_on", f"/api/v1/amt/{record['id']}/power", {"action": "on", "confirm": False})
        off_command = self.command(f"{entity}_off", f"/api/v1/amt/{record['id']}/power", {"action": "off", "confirm": True})
        self.switch(record["name"], entity, object_id, on_command, off_command)
        for action in ("reboot", "shutdown"):
            command = self.command(
                f"{entity}_{action}",
                f"/api/v1/amt/{record['id']}/power",
                {"action": action, "confirm": True},
            )
            self.button(f"{record['name']} {action}", f"{entity}_{action}", command)

    def _jetkvm(self, record: dict[str, Any]) -> None:
        entity = self.base_id("jetkvm", record["id"], record["name"])
        _sensor_id, _object_id, sensor = self._sensor_row(entity, record["name"], "{{ value_json.reachable }}", "connectivity")
        self.rest_resource(f"{self.base}/api/v1/jetkvm/{record['id']}/status", binary=[sensor])
        # power-short is the on press. power-long and reset can turn the machine off.
        pairs = (
            ("power-short", "on", False),
            ("power-long", "off", True),
            ("reset", "reset", True),
        )
        for action, label, confirm in pairs:
            command = self.command(
                f"{entity}_{_slug(action)}",
                f"/api/v1/jetkvm/{record['id']}/power",
                {"action": action, "confirm": confirm, "extension": "auto"},
            )
            self.button(f"{record['name']} {label}", f"{entity}_{_slug(action)}", command)

    def _plug(self, record: dict[str, Any]) -> None:
        entity = self.base_id("plug", record["id"], record["name"])
        _sensor_id, object_id, sensor = self._sensor_row(entity, record["name"], "{{ value_json.on }}", "power")
        self.rest_resource(f"{self.base}/api/v1/plugs/{record['id']}/status", binary=[sensor])
        on_command = self.command(f"{entity}_on", f"/api/v1/plugs/{record['id']}/power", {"action": "on", "confirm": False})
        off_command = self.command(f"{entity}_off", f"/api/v1/plugs/{record['id']}/power", {"action": "off", "confirm": True})
        self.switch(record["name"], entity, object_id, on_command, off_command)

    def _ups(self, record: dict[str, Any]) -> None:
        entity = self.base_id("ups", record["id"], record["name"])
        _battery_id, _battery_object, battery = self._sensor_row(entity + "_battery", f"{record['name']} on battery", "{{ value_json.on_battery }}", "")
        _load_id, _load_object, load = self._sensor_row(entity + "_load", f"{record['name']} load", "{{ value_json.load_pct }}", "")
        load["unit_of_measurement"] = "%"
        self.rest_resource(
            f"{self.base}/api/v1/ups/{record['id']}/status",
            binary=[battery],
            sensors=[load],
        )
        for action, label, confirm in (
            ("turn_on", "on", False),
            ("turn_off", "off", True),
            ("reboot", "reboot", True),
            ("shutdown", "shutdown", True),
        ):
            command = self.command(
                f"{entity}_{action}",
                f"/api/v1/ups/{record['id']}/action",
                {"action": action, "confirm": confirm},
            )
            self.button(f"{record['name']} {label}", f"{entity}_{action}", command)

    def _roku(self, record: dict[str, Any]) -> None:
        entity = self.base_id("roku", record["id"], record["name"])
        _sensor_id, object_id, sensor = self._sensor_row(entity, record["name"], "{{ value_json.on }}", "power")
        self.rest_resource(f"{self.base}/api/v1/rokus/{record['id']}/status", binary=[sensor])
        on_command = self.command(f"{entity}_on", f"/api/v1/rokus/{record['id']}/power", {"action": "on", "confirm": False})
        off_command = self.command(f"{entity}_off", f"/api/v1/rokus/{record['id']}/power", {"action": "off", "confirm": True})
        self.switch(record["name"], entity, object_id, on_command, off_command)

    def _samsung(self, record: dict[str, Any]) -> None:
        entity = self.base_id("samsung", record["id"], record["name"])
        _sensor_id, object_id, sensor = self._sensor_row(entity, record["name"], "{{ value_json.on }}", "power")
        self.rest_resource(f"{self.base}/api/v1/samsung/{record['id']}/status", binary=[sensor])
        on_command = self.command(f"{entity}_on", f"/api/v1/samsung/{record['id']}/power", {"action": "on", "confirm": False})
        off_command = self.command(f"{entity}_off", f"/api/v1/samsung/{record['id']}/power", {"action": "off", "confirm": True})
        self.switch(record["name"], entity, object_id, on_command, off_command)
        for key, label in _SAMSUNG_KEYS:
            command = self.command(
                f"{entity}_{_slug(label)}",
                f"/api/v1/samsung/{record['id']}/key",
                {"key": key},
            )
            self.button(f"{record['name']} {label}", f"{entity}_{_slug(label)}", command)

    def _tags(self, hub: Hub) -> None:
        from wakehub.tags import list_tags

        for tag in list_tags(hub):
            if not self.allow([tag]):
                continue
            for action in ("wake", "on", "off"):
                entity = self.base_id("tag", _slug(tag) or "tag", action)
                command = self.command(
                    f"{entity}_run",
                    "/api/v1/tags/action",
                    {"tags": [tag.lstrip("#")], "action": action, "confirm": True},
                )
                self.script(f"{entity}_script", f"#{tag.lstrip('#')} {action}", command)

    def _salvo(self, salvo: dict[str, Any]) -> None:
        entity = self.base_id("salvo", salvo["id"], salvo.get("slug") or salvo["name"])
        command = self.command(
            f"{entity}_run",
            f"/api/v1/salvos/{salvo['slug']}/run",
            {"confirm": True, "dry_run": False},
            timeout=120,
        )
        self.script(f"{entity}_script", salvo["name"], command)

    def render(self) -> str:
        document: dict[str, Any] = {}
        if self.commands:
            document["rest_command"] = self.commands
        if self.rest:
            document["rest"] = self.rest
        template: dict[str, Any] = {}
        if self.switches:
            template["switch"] = self.switches
        if self.buttons:
            template["button"] = self.buttons
        if template:
            document["template"] = [template]
        if self.scripts:
            document["script"] = self.scripts
        body = "\n".join(_lines(document, 0)) if document else ""
        return _HEADER + body + ("\n" if body else "")


_HEADER = """# Wake Hub package for Home Assistant.
# Token stays in secrets.yaml, not in this file:
#   wakehub_token: "Bearer <token>"
#
# One paste. In configuration.yaml:
#   homeassistant:
#     packages:
#       wakehub: !include wakehub.yaml
#
# To split the same keys into configuration.yaml instead, paste each top-level
# key (rest_command, rest, template, script) into that file under its own key.
# Restart Home Assistant, or reload YAML configuration, after either change.
"""


def _inline(value: Any) -> bool:
    return isinstance(value, (str, int, bool, _Secret)) or value in ({}, [])


def _scalar(value: Any) -> str:
    if isinstance(value, _Secret):
        return f"!secret {value.name}"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        escaped = (
            value.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\r", "\\r")
            .replace("\t", "\\t")
        )
        return f'"{escaped}"'
    if value == {}:
        return "{}"
    if value == []:
        return "[]"
    raise WakeHubError("the Home Assistant package has a value that is not YAML")


def _lines(value: Any, indent: int) -> list[str]:
    pad = "  " * indent
    if _inline(value):
        return [f"{pad}{_scalar(value)}"]
    if isinstance(value, dict):
        lines: list[str] = []
        for key, item in value.items():
            if _inline(item):
                lines.append(f"{pad}{key}: {_scalar(item)}")
            else:
                lines.append(f"{pad}{key}:")
                lines.extend(_lines(item, indent + 1))
        return lines
    if isinstance(value, list):
        lines = []
        for item in value:
            child = _lines(item, indent + 1)
            if _inline(item):
                lines.append(f"{pad}- {_scalar(item)}")
                continue
            first = child[0][len(pad) + 2:]
            lines.append(f"{pad}- {first}")
            lines.extend(child[1:])
        return lines
    raise WakeHubError("the Home Assistant package has a value that is not YAML")
