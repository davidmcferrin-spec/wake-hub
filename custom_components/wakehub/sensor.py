"""UPS load percentage."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import WakeHubEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(LoadSensor(coordinator, ups) for ups in coordinator.data["ups"])


class LoadSensor(WakeHubEntity, SensorEntity):
    _attr_native_unit_of_measurement = "%"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, record: dict) -> None:
        super().__init__(coordinator, "ups", record["id"], f"{record['name']} load", "load", device_name=record["name"])

    @property
    def native_value(self):
        state = self.coordinator.data["ups_state"].get(int(self._record_id))
        if not state:
            return None
        return state.get("load_pct")
