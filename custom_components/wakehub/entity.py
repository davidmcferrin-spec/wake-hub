"""Shared device identity for Wake Hub entities."""

from __future__ import annotations

import unicodedata

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import WakeHubAuthError, WakeHubConnectionError, WakeHubError
from .const import DOMAIN
from .coordinator import WakeHubCoordinator

_ROLE_NAMES = {
    "power": "Power",
    "wake": "Wake",
    "reboot": "Reboot",
    "shutdown": "Shutdown",
    "power_short": "On",
    "power_long": "Off",
    "reset": "Reset",
    "turn_on": "On",
    "turn_off": "Off",
    "volume_up": "Volume up",
    "volume_down": "Volume down",
    "mute": "Mute",
    "reachable": "Reachability",
    "on_battery": "On battery",
    "load": "Load",
    "alert": "Alert",
    "temperature": "Temperature",
    "run": "Run",
    "on": "On",
    "off": "Off",
}


def slug(value: object) -> str:
    """ASCII slug for a unique id. Empty when the name has no ASCII letters."""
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


def identifier(entry_id: str, kind: str, record_id: str) -> str:
    return f"{entry_id}:{kind}:{record_id}"


def parse_identifier(value: str) -> tuple[str, str, str] | None:
    entry_id, separator, rest = value.partition(":")
    kind, separator, record_id = rest.partition(":")
    if not separator or not entry_id or not kind or not record_id:
        return None
    return entry_id, kind, record_id


async def async_command(coordinator: WakeHubCoordinator, path: str, body: dict | None, *, timeout: float = 30) -> None:
    try:
        await coordinator.client.post(path, body, timeout=timeout)
    except WakeHubAuthError:
        coordinator.entry.async_start_reauth(coordinator.hass)
        raise HomeAssistantError("Wake Hub rejected the access token") from None
    except WakeHubConnectionError:
        raise HomeAssistantError("Wake Hub did not answer") from None
    except WakeHubError as exc:
        raise HomeAssistantError(str(exc)) from None
    await coordinator.async_request_refresh()


def track_entities(entry, coordinator: WakeHubCoordinator, async_add_entities, build) -> None:
    """Add entities for records that appear on a later poll."""
    known: set[str] = set()

    def _sync() -> None:
        fresh = []
        for entity in build(coordinator):
            if entity.unique_id in known:
                continue
            known.add(entity.unique_id)
            fresh.append(entity)
        if fresh:
            async_add_entities(fresh)

    entry.async_on_unload(coordinator.async_add_listener(_sync))
    _sync()


class WakeHubEntity(CoordinatorEntity[WakeHubCoordinator]):
    """An entity tied to one Wake Hub record."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: WakeHubCoordinator,
        kind: str,
        record_id: str,
        role: str,
        *,
        device_name: str,
    ) -> None:
        super().__init__(coordinator)
        self._kind = kind
        self._record_id = str(record_id)
        entry_id = coordinator.entry.entry_id
        self._attr_unique_id = f"wakehub_{entry_id}_{kind}_{self._record_id}_{role}"
        self._attr_name = _ROLE_NAMES.get(role, role)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, identifier(entry_id, kind, self._record_id))},
            name=device_name,
            manufacturer="Wake Hub",
        )

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success
