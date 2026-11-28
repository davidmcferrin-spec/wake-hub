"""One-shot buttons: wake, reboot, salvo, tag, and Samsung keys."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SALVO_TIMEOUT
from .coordinator import WakeHubCoordinator
from .entity import WakeHubEntity, async_command, slug, track_entities


def _buttons(coordinator: WakeHubCoordinator) -> list[ButtonEntity]:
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
                    "wake",
                    f"/api/v1/devices/{device['id']}/wake",
                    {},
                    device_name=device["name"],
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
                    action,
                    f"/api/v1/amt/{amt['id']}/power",
                    {"action": action, "confirm": True},
                    device_name=amt["name"],
                )
            )
    for jet in data["jetkvms"]:
        for action, role, confirm in (("power-short", "power_short", False), ("power-long", "power_long", True), ("reset", "reset", True)):
            entities.append(
                ApiButton(
                    coordinator,
                    "jetkvm",
                    jet["id"],
                    role,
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
                    "reboot",
                    f"/api/v1/pdus/{pdu['id']}/outlets/{outlet['number']}",
                    {"action": "reboot", "confirm": True},
                    device_name=label,
                )
            )
    for ups in data["ups"]:
        for action, confirm in (
            ("turn_on", False),
            ("turn_off", True),
            ("reboot", True),
            ("shutdown", True),
        ):
            entities.append(
                ApiButton(
                    coordinator,
                    "ups",
                    ups["id"],
                    action,
                    f"/api/v1/ups/{ups['id']}/action",
                    {"action": action, "confirm": confirm},
                    device_name=ups["name"],
                )
            )
    for tv in data["samsung"]:
        for key, role in (("KEY_VOLUP", "volume_up"), ("KEY_VOLDOWN", "volume_down"), ("KEY_MUTE", "mute")):
            entities.append(
                ApiButton(
                    coordinator,
                    "samsung",
                    tv["id"],
                    role,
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
                    action,
                    "/api/v1/tags/action",
                    {"tags": [tag], "action": action, "confirm": True},
                    device_name=f"#{tag}",
                )
            )
    for salvo in data["salvos"]:
        slug_path = quote(str(salvo["slug"]), safe="")
        entities.append(
            ApiButton(
                coordinator,
                "salvo",
                salvo["id"],
                "run",
                f"/api/v1/salvos/{slug_path}/run",
                {"confirm": True, "dry_run": False},
                device_name=salvo["name"],
                timeout=SALVO_TIMEOUT,
            )
        )
    return entities


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator: WakeHubCoordinator = hass.data[DOMAIN][entry.entry_id]
    track_entities(entry, coordinator, async_add_entities, _buttons)


class ApiButton(WakeHubEntity, ButtonEntity):
    """Post one Wake Hub action."""

    def __init__(
        self,
        coordinator,
        kind: str,
        record_id,
        role: str,
        path: str,
        body: dict[str, Any],
        *,
        device_name: str,
        timeout: float = 30,
    ) -> None:
        super().__init__(coordinator, kind, record_id, role, device_name=device_name)
        self._path = path
        self._body = body
        self._timeout = timeout

    async def async_press(self) -> None:
        await async_command(self.coordinator, self._path, self._body, timeout=self._timeout)
