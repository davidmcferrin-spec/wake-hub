"""One-shot buttons: wake, reboot, salvo, tag, and Samsung keys."""

from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import WakeHubCoordinator
from .entity import WakeHubEntity, slug


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator: WakeHubCoordinator = hass.data[DOMAIN][entry.entry_id]
    data = coordinator.data
    entities: list[ButtonEntity] = []
    for device in data["devices"]:
        if device.get("enabled") is False:
            continue
        methods = {str(item.get("kind") or "") for item in device.get("methods") or []}
        if device.get("mac") and not (methods - {"wol"}):
            entities.append(
                ApiButton(
                    coordinator,
                    "device",
                    device["id"],
                    f"{device['name']} wake",
                    "wake",
                    f"/api/v1/devices/{device['id']}/wake",
                    {},
                )
            )
        for action, capable in (
            ("reboot", {"amt", "plug", "pdu", "ups", "jetkvm"}),
            ("shutdown", {"amt", "ups", "jetkvm"}),
        ):
            if not (methods & capable):
                continue
            entities.append(
                ApiButton(
                    coordinator,
                    "device",
                    device["id"],
                    f"{device['name']} {action}",
                    action,
                    f"/api/v1/devices/{device['id']}/power",
                    {"action": action, "method": "auto", "confirm": True},
                    device_name=device["name"],
                )
            )
    for amt in data["amts"]:
        for action in ("reboot", "shutdown"):
            entities.append(
                ApiButton(
                    coordinator,
                    "amt",
                    amt["id"],
                    f"{amt['name']} {action}",
                    action,
                    f"/api/v1/amt/{amt['id']}/power",
                    {"action": action, "confirm": True},
                    device_name=amt["name"],
                )
            )
    for jet in data["jetkvms"]:
        for action, label, confirm in (("power-short", "on", False), ("power-long", "off", True), ("reset", "reset", True)):
            entities.append(
                ApiButton(
                    coordinator,
                    "jetkvm",
                    jet["id"],
                    f"{jet['name']} {label}",
                    slug(action) or action,
                    f"/api/v1/jetkvm/{jet['id']}/power",
                    {"action": action, "confirm": confirm, "extension": "auto"},
                    device_name=jet["name"],
                )
            )
    for pdu in data["pdus"]:
        for outlet in pdu.get("outlets") or []:
            label = outlet.get("name") or f"{pdu['name']} outlet {outlet['number']}"
            entities.append(
                ApiButton(
                    coordinator,
                    "outlet",
                    outlet["id"],
                    f"{label} reboot",
                    "reboot",
                    f"/api/v1/pdus/{pdu['id']}/outlets/{outlet['number']}",
                    {"action": "reboot", "confirm": True},
                    device_name=label,
                )
            )
    for ups in data["ups"]:
        for action, label, confirm in (
            ("turn_on", "on", False),
            ("turn_off", "off", True),
            ("reboot", "reboot", True),
            ("shutdown", "shutdown", True),
        ):
            entities.append(
                ApiButton(
                    coordinator,
                    "ups",
                    ups["id"],
                    f"{ups['name']} {label}",
                    action,
                    f"/api/v1/ups/{ups['id']}/action",
                    {"action": action, "confirm": confirm},
                    device_name=ups["name"],
                )
            )
    for tv in data["samsung"]:
        for key, label in (("KEY_VOLUP", "volume_up"), ("KEY_VOLDOWN", "volume_down"), ("KEY_MUTE", "mute")):
            entities.append(
                ApiButton(
                    coordinator,
                    "samsung",
                    tv["id"],
                    f"{tv['name']} {label.replace('_', ' ')}",
                    label,
                    f"/api/v1/samsung/{tv['id']}/key",
                    {"key": key},
                    device_name=tv["name"],
                )
            )
    seen: set[str] = set()
    for tag in data["tags"]:
        tag_id = slug(tag) or "tag"
        if tag_id in seen:
            tag_id = f"{tag_id}_{len(seen)}"
        seen.add(tag_id)
        for action in ("wake", "on", "off"):
            entities.append(
                ApiButton(
                    coordinator,
                    "tag",
                    tag_id,
                    f"#{tag} {action}",
                    action,
                    "/api/v1/tags/action",
                    {"tags": [tag], "action": action, "confirm": True},
                    device_name=f"#{tag}",
                )
            )
    for salvo in data["salvos"]:
        entities.append(
            ApiButton(
                coordinator,
                "salvo",
                salvo["id"],
                salvo["name"],
                "run",
                f"/api/v1/salvos/{salvo['slug']}/run",
                {"confirm": True, "dry_run": False},
            )
        )
    async_add_entities(entities)


class ApiButton(WakeHubEntity, ButtonEntity):
    """Post one Wake Hub action."""

    def __init__(
        self,
        coordinator,
        kind: str,
        record_id,
        name: str,
        role: str,
        path: str,
        body: dict[str, Any],
        *,
        device_name: str | None = None,
    ) -> None:
        super().__init__(coordinator, kind, record_id, name, role, device_name=device_name)
        self._path = path
        self._body = body

    async def async_press(self) -> None:
        await self.coordinator.client.post(self._path, self._body)
        await self.coordinator.async_request_refresh()
