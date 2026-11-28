"""Diagnostics with the access token removed."""

from __future__ import annotations

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_TOKEN

from .const import CONF_TOKEN as WAKEHUB_TOKEN
from .const import DOMAIN

TO_REDACT = {CONF_TOKEN, WAKEHUB_TOKEN, "access_token", "authorization"}


def _scrub(value, token: str):
    if isinstance(value, dict):
        return {key: _scrub(item, token) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item, token) for item in value]
    if isinstance(value, str) and token and token in value:
        return value.replace(token, "**REDACTED**")
    return value


async def async_get_config_entry_diagnostics(hass, entry):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    token = entry.data.get(WAKEHUB_TOKEN, "")
    summary = {
        "kinds": sorted(coordinator.kinds()),
        "counts": {key: len(value) for key, value in coordinator.data.items() if isinstance(value, (list, dict))},
    }
    payload = {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "data": summary,
    }
    return _scrub(payload, token)
