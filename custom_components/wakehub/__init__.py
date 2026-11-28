"""The Wake Hub integration."""

from __future__ import annotations

from urllib.parse import quote

import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import WakeHubClient
from .const import CONF_TOKEN, CONF_URL, DOMAIN, PLATFORMS, SALVO_TIMEOUT
from .coordinator import WakeHubCoordinator
from .entity import async_command, parse_identifier

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SERVICE_SEND_SAMSUNG_KEY = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
        vol.Required("key"): cv.string,
    }
)
SERVICE_RUN_SALVO = vol.Schema({vol.Required("slug"): cv.string})


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    async def send_samsung_key(call) -> None:
        coordinator, samsung_id = _samsung_from_device(hass, call.data["device_id"])
        await async_command(coordinator, f"/api/v1/samsung/{samsung_id}/key", {"key": call.data["key"]})

    async def run_salvo(call) -> None:
        coordinator = _one_coordinator(hass)
        slug = quote(call.data["slug"], safe="")
        await async_command(
            coordinator,
            f"/api/v1/salvos/{slug}/run",
            {"confirm": True, "dry_run": False},
            timeout=SALVO_TIMEOUT,
        )

    hass.services.async_register(DOMAIN, "send_samsung_key", send_samsung_key, schema=SERVICE_SEND_SAMSUNG_KEY)
    hass.services.async_register(DOMAIN, "run_salvo", run_salvo, schema=SERVICE_RUN_SALVO)
    return True


async def async_setup_entry(hass: HomeAssistant, entry) -> bool:
    client = WakeHubClient(async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_TOKEN])
    coordinator = WakeHubCoordinator(hass, client, entry)
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry) -> bool:
    unload = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload


async def _reload(hass: HomeAssistant, entry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _coordinators(hass: HomeAssistant) -> list[WakeHubCoordinator]:
    return list(hass.data.get(DOMAIN, {}).values())


def _one_coordinator(hass: HomeAssistant) -> WakeHubCoordinator:
    found = _coordinators(hass)
    if len(found) != 1:
        raise ServiceValidationError("Configure one Wake Hub before running a salvo this way")
    return found[0]


def _samsung_from_device(hass: HomeAssistant, device_id: str) -> tuple[WakeHubCoordinator, str]:
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        raise ServiceValidationError("That device is not a Wake Hub Samsung TV")
    for domain, ident in device.identifiers:
        parsed = parse_identifier(ident) if domain == DOMAIN else None
        if parsed is not None and parsed[1] == "samsung":
            break
    else:
        raise ServiceValidationError("That device is not a Wake Hub Samsung TV")
    _entry_id, _kind, samsung_id = parsed
    for coordinator in _coordinators(hass):
        if coordinator.entry.entry_id != _entry_id:
            continue
        if any(str(item["id"]) == samsung_id for item in coordinator.data.get("samsung", [])):
            return coordinator, samsung_id
    raise HomeAssistantError("Wake Hub does not list that Samsung TV")
