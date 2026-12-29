"""UPS load percentage."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import WakeHubEntity, track_entities


def _loads(coordinator) -> list[SensorEntity]:
    entities: list[SensorEntity] = [LoadSensor(coordinator, ups) for ups in coordinator.data["ups"]]
    for plug in coordinator.data.get("plugs") or []:
        state = coordinator.data.get("plug_state", {}).get(plug["id"]) or {}
        for sensor in state.get("sensors") or plug.get("sensors") or []:
            if sensor.get("component") == "temperature":
                entities.append(TempSensor(coordinator, plug, sensor))
    return entities


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    track_entities(entry, coordinator, async_add_entities, _loads)


class LoadSensor(WakeHubEntity, SensorEntity):
    _attr_native_unit_of_measurement = "%"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, record: dict) -> None:
        super().__init__(coordinator, "ups", record["id"], "load", device_name=record["name"])

    @property
    def native_value(self):
        state = self.coordinator.data["ups_state"].get(int(self._record_id))
        if not state:
            return None
        return state.get("load_pct")


class TempSensor(WakeHubEntity, SensorEntity):
    _attr_native_unit_of_measurement = "°C"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_device_class = SensorDeviceClass.TEMPERATURE

    def __init__(self, coordinator, plug: dict, sensor: dict) -> None:
        key = f"{sensor.get('component')}:{sensor.get('id')}"
        super().__init__(coordinator, "plug", f"{plug['id']}-{key}", "temperature", device_name=plug["name"])
        self._plug_id = int(plug["id"])
        self._sensor_id = sensor.get("id")
        self._attr_name = sensor.get("name") or f"Temperature {sensor.get('id')}"

    @property
    def native_value(self):
        state = self.coordinator.data.get("plug_state", {}).get(self._plug_id) or {}
        for sensor in state.get("sensors") or []:
            if sensor.get("component") == "temperature" and sensor.get("id") == self._sensor_id:
                if sensor.get("stale"):
                    return None
                return sensor.get("temperature_c")
        return None
