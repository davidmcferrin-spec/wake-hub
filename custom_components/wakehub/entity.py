"""Shared device identity for Wake Hub entities."""

from __future__ import annotations

import unicodedata

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import WakeHubCoordinator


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


class WakeHubEntity(CoordinatorEntity[WakeHubCoordinator]):
    """An entity tied to one Wake Hub record."""

    def __init__(
        self,
        coordinator: WakeHubCoordinator,
        kind: str,
        record_id: str,
        name: str,
        role: str,
        *,
        device_name: str | None = None,
    ) -> None:
        super().__init__(coordinator)
        self._kind = kind
        self._record_id = str(record_id)
        self._attr_unique_id = f"wakehub_{kind}_{self._record_id}_{role}"
        self._attr_name = name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{kind}:{self._record_id}")},
            name=device_name or name,
            manufacturer="Wake Hub",
        )

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success
