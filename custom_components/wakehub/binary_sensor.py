"""Reachability and UPS battery state."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import WakeHubEntity, track_entities


def _sensors(coordinator) -> list[BinarySensorEntity]:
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
    for plug in data["plugs"]:
        state = data["plug_state"].get(plug["id"]) or {}
        for sensor in state.get("sensors") or plug.get("sensors") or []:
            if sensor.get("component") != "temperature":
                continue
            entities.append(AlertSensor(coordinator, plug, sensor))
    return entities


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    track_entities(entry, coordinator, async_add_entities, _sensors)


class ReachSensor(WakeHubEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator, kind: str, record_id, device_name: str, state_key: str, flag: str) -> None:
        super().__init__(coordinator, kind, record_id, "reachable", device_name=device_name)
        self._state_key = state_key
        self._flag = flag

    @property
    def is_on(self) -> bool | None:
        key = int(self._record_id) if self._kind != "tag" else self._record_id
        state = self.coordinator.data[self._state_key].get(key)
        # A JetKVM that does not answer is off. A missing computer probe stays unknown.
        if self._kind == "jetkvm":
            if not isinstance(state, dict):
                return False
            return bool(state.get(self._flag))
        if not state or self._flag not in state:
            return None
        return bool(state[self._flag])


class BatterySensor(WakeHubEntity, BinarySensorEntity):
    """On battery is a power source, not a charge percentage."""

    def __init__(self, coordinator, record: dict) -> None:
        super().__init__(coordinator, "ups", record["id"], "on_battery", device_name=record["name"])

    @property
    def is_on(self) -> bool | None:
        state = self.coordinator.data["ups_state"].get(int(self._record_id))
        if not state or "on_battery" not in state:
            return None
        return bool(state["on_battery"])


class AlertSensor(WakeHubEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator, plug: dict, sensor: dict) -> None:
        key = f"{sensor.get('component')}:{sensor.get('id')}"
        super().__init__(coordinator, "plug", f"{plug['id']}-{key}", "alert", device_name=plug["name"])
        self._plug_id = int(plug["id"])
        self._sensor_key = key
        self._attr_name = f"{sensor.get('name') or key} alert"

    @property
    def is_on(self) -> bool | None:
        alerts = self.coordinator.data.get("alerts") or []
        return any(alert.get("plug_id") == self._plug_id and alert.get("sensor_key") == self._sensor_key for alert in alerts)
