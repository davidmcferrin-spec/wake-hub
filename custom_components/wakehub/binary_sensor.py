"""Reachability and UPS battery state."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import WakeHubEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    data = coordinator.data
    entities: list[BinarySensorEntity] = []
    for device in data["devices"]:
        if device.get("enabled") is False:
            continue
        entities.append(ReachSensor(coordinator, "device", device["id"], device["name"], "status", "reachable"))
    for jet in data["jetkvms"]:
        entities.append(ReachSensor(coordinator, "jetkvm", jet["id"], jet["name"], "jetkvm_state", "reachable"))
    for ups in data["ups"]:
        entities.append(BatterySensor(coordinator, ups))
    async_add_entities(entities)


class ReachSensor(WakeHubEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator, kind: str, record_id, name: str, state_key: str, flag: str) -> None:
        super().__init__(coordinator, kind, record_id, f"{name} reachability", "reachable", device_name=name)
        self._state_key = state_key
        self._flag = flag

    @property
    def is_on(self) -> bool | None:
        key = int(self._record_id) if self._kind != "tag" else self._record_id
        state = self.coordinator.data[self._state_key].get(key)
        if not state or self._flag not in state:
            return None
        return bool(state[self._flag])


class BatterySensor(WakeHubEntity, BinarySensorEntity):
    """On battery is a power source, not a charge percentage."""

    def __init__(self, coordinator, record: dict) -> None:
        super().__init__(coordinator, "ups", record["id"], f"{record['name']} on battery", "on_battery", device_name=record["name"])

    @property
    def is_on(self) -> bool | None:
        state = self.coordinator.data["ups_state"].get(int(self._record_id))
        if not state or "on_battery" not in state:
            return None
        return bool(state["on_battery"])
