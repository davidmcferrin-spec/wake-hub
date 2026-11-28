"""Switches for records that have a real on and off command."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import WakeHubCoordinator
from .entity import WakeHubEntity, async_command, track_entities


def _power_methods(device: dict) -> set[str]:
    return {str(item.get("kind") or "") for item in device.get("methods") or []}


def _has_on_off(device: dict) -> bool:
    methods = _power_methods(device)
    return bool(methods - {"wol"}) and bool(methods & {"plug", "pdu", "amt", "ups", "jetkvm", "roku", "samsung"})


def _switches(coordinator: WakeHubCoordinator) -> list[SwitchEntity]:
    data = coordinator.data
    entities: list[SwitchEntity] = []
    for device in data["devices"]:
        if device.get("enabled") is False or not _has_on_off(device):
            continue
        entities.append(DeviceSwitch(coordinator, device))
    for pdu in data["pdus"]:
        for outlet in pdu.get("outlets") or []:
            entities.append(OutletSwitch(coordinator, pdu, outlet))
    for plug in data["plugs"]:
        entities.append(PowerSwitch(coordinator, "plug", plug, "plug_state", "/api/v1/plugs/{id}/power", "on"))
    for roku in data["rokus"]:
        entities.append(PowerSwitch(coordinator, "roku", roku, "roku_state", "/api/v1/rokus/{id}/power", "on"))
    for tv in data["samsung"]:
        entities.append(PowerSwitch(coordinator, "samsung", tv, "samsung_state", "/api/v1/samsung/{id}/power", "on"))
    for amt in data["amts"]:
        entities.append(AmtSwitch(coordinator, amt))
    return entities


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator: WakeHubCoordinator = hass.data[DOMAIN][entry.entry_id]
    track_entities(entry, coordinator, async_add_entities, _switches)


class _CommandSwitch(WakeHubEntity, SwitchEntity):
    def __init__(self, coordinator, kind: str, record_id, device_name: str) -> None:
        super().__init__(coordinator, kind, record_id, "power", device_name=device_name)
        self._path = ""

    async def _set(self, action: str) -> None:
        # The person pressed the entity, so the confirm the API asks for is already given.
        confirm = action != "on"
        await async_command(self.coordinator, self._path, {"action": action, "confirm": confirm})

    async def async_turn_on(self, **kwargs) -> None:
        await self._set("on")

    async def async_turn_off(self, **kwargs) -> None:
        await self._set("off")


class DeviceSwitch(_CommandSwitch):
    def __init__(self, coordinator, device: dict) -> None:
        super().__init__(coordinator, "device", device["id"], device["name"])
        self._path = f"/api/v1/devices/{device['id']}/power"

    async def _set(self, action: str) -> None:
        confirm = action != "on"
        await async_command(
            self.coordinator,
            self._path,
            {"action": action, "method": "auto", "confirm": confirm},
        )

    @property
    def is_on(self) -> bool | None:
        status = self.coordinator.data["status"].get(int(self._record_id))
        if not status:
            return None
        return bool(status.get("reachable"))


class OutletSwitch(_CommandSwitch):
    def __init__(self, coordinator, pdu: dict, outlet: dict) -> None:
        label = outlet.get("name") or f"{pdu['name']} outlet {outlet['number']}"
        super().__init__(coordinator, "outlet", outlet["id"], label)
        self._pdu_id = pdu["id"]
        self._number = outlet["number"]
        self._path = f"/api/v1/pdus/{pdu['id']}/outlets/{outlet['number']}"

    @property
    def is_on(self) -> bool | None:
        live = self.coordinator.data["outlets"].get((self._pdu_id, self._number))
        if not live or live.get("on") is None:
            return None
        return bool(live["on"])


class PowerSwitch(_CommandSwitch):
    def __init__(self, coordinator, kind: str, record: dict, state_key: str, path: str, flag: str) -> None:
        super().__init__(coordinator, kind, record["id"], record["name"])
        self._state_key = state_key
        self._flag = flag
        self._path = path.format(id=record["id"])

    @property
    def is_on(self) -> bool | None:
        state = self.coordinator.data[self._state_key].get(int(self._record_id))
        if not state or self._flag not in state:
            return None
        return bool(state[self._flag])


class AmtSwitch(_CommandSwitch):
    def __init__(self, coordinator, record: dict) -> None:
        super().__init__(coordinator, "amt", record["id"], record["name"])
        self._path = f"/api/v1/amt/{record['id']}/power"

    @property
    def is_on(self) -> bool | None:
        state = self.coordinator.data["amt_state"].get(int(self._record_id))
        if not state or "power_state" not in state:
            return None
        return state["power_state"] == 2
