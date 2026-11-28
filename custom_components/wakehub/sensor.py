"""UPS load percentage."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import WakeHubEntity, track_entities


def _loads(coordinator) -> list[SensorEntity]:
    return [LoadSensor(coordinator, ups) for ups in coordinator.data["ups"]]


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
