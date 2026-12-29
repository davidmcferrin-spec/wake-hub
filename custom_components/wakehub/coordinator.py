"""One poll of the Wake Hub inventory and the status calls that belong with it."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import WakeHubAuthError, WakeHubClient, WakeHubConnectionError, WakeHubError
from .const import CONF_KINDS, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN, KINDS

_LOGGER = logging.getLogger(__name__)


class WakeHubCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll list endpoints, then the status calls those lists need."""

    def __init__(self, hass: HomeAssistant, client: WakeHubClient, entry) -> None:
        interval = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
        )
        self.client = client
        self.entry = entry

    def kinds(self) -> set[str]:
        selected = self.entry.options.get(CONF_KINDS)
        if not selected:
            return set(KINDS)
        return set(selected)

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await _load(self.client, self.kinds())
        except WakeHubAuthError:
            raise ConfigEntryAuthFailed("Wake Hub rejected the access token") from None
        except WakeHubConnectionError:
            raise UpdateFailed("Wake Hub did not answer") from None
        except WakeHubError as exc:
            raise UpdateFailed(str(exc)) from None


async def _load(client: WakeHubClient, kinds: set[str]) -> dict[str, Any]:
    data: dict[str, Any] = {
        "devices": [],
        "status": {},
        "pdus": [],
        "outlets": {},
        "amts": [],
        "amt_state": {},
        "jetkvms": [],
        "jetkvm_state": {},
        "plugs": [],
        "plug_state": {},
        "ups": [],
        "ups_state": {},
        "rokus": [],
        "roku_state": {},
        "samsung": [],
        "samsung_state": {},
        "tags": [],
        "salvos": [],
        "alerts": [],
    }
    if "device" in kinds:
        data["devices"] = await client.get("/api/v1/devices") or []
        # One status call covers every computer.
        for item in await client.get("/api/v1/status") or []:
            data["status"][item["device_id"]] = item
    if "pdu" in kinds:
        data["pdus"] = await client.get("/api/v1/pdus") or []

        async def outlets(pdu: dict[str, Any]) -> None:
            try:
                live = await client.get(f"/api/v1/pdus/{pdu['id']}/outlets")
            except WakeHubAuthError:
                raise
            except (WakeHubError, WakeHubConnectionError):
                # One PDU that does not answer leaves the other entities in place.
                _LOGGER.debug("PDU %s outlets were not read", pdu["id"])
                return
            for outlet in (live or {}).get("outlets") or []:
                data["outlets"][(pdu["id"], outlet["number"])] = outlet

        await asyncio.gather(*(outlets(pdu) for pdu in data["pdus"]))
    if "amt" in kinds:
        data["amts"] = await client.get("/api/v1/amt") or []
        data["amt_state"] = await _each(client, data["amts"], "/api/v1/amt/{id}/power")
    if "jetkvm" in kinds:
        data["jetkvms"] = await client.get("/api/v1/jetkvm") or []
        data["jetkvm_state"] = await _each(client, data["jetkvms"], "/api/v1/jetkvm/{id}/status")
    if "plug" in kinds:
        data["plugs"] = await client.get("/api/v1/plugs") or []
        data["plug_state"] = await _each(client, data["plugs"], "/api/v1/plugs/{id}/status")
        data["alerts"] = await client.get("/api/v1/alerts") or []
    if "ups" in kinds:
        data["ups"] = await client.get("/api/v1/ups") or []
        data["ups_state"] = await _each(client, data["ups"], "/api/v1/ups/{id}/status")
    if "roku" in kinds:
        data["rokus"] = await client.get("/api/v1/rokus") or []
        data["roku_state"] = await _each(client, data["rokus"], "/api/v1/rokus/{id}/status")
    if "samsung" in kinds:
        data["samsung"] = await client.get("/api/v1/samsung") or []
        data["samsung_state"] = await _each(client, data["samsung"], "/api/v1/samsung/{id}/status")
    if "tag" in kinds:
        data["tags"] = await client.get("/api/v1/tags") or []
    if "salvo" in kinds:
        data["salvos"] = await client.get("/api/v1/salvos") or []
    return data


async def _each(client: WakeHubClient, records: list[dict[str, Any]], path: str) -> dict[int, Any]:
    async def one(record: dict[str, Any]) -> tuple[int, Any]:
        record_id = record["id"]
        try:
            return record_id, await client.get(path.format(id=record_id))
        except WakeHubAuthError:
            raise
        except (WakeHubError, WakeHubConnectionError):
            # One offline record stays unknown. The rest of the poll still applies.
            _LOGGER.debug("Wake Hub status %s was not read", path.format(id=record_id))
            return record_id, None

    pairs = await asyncio.gather(*(one(record) for record in records))
    return {record_id: state for record_id, state in pairs}
