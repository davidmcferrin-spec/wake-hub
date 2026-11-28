"""Config and options flow for Wake Hub."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import WakeHubAuthError, WakeHubClient, WakeHubConnectionError, WakeHubError
from .const import CONF_KINDS, CONF_SCAN_INTERVAL, CONF_TOKEN, CONF_URL, DEFAULT_SCAN_INTERVAL, DOMAIN, KINDS

_KIND_OPTIONS = {kind: kind for kind in KINDS}


def _http_url(value: str) -> str:
    text = str(value).strip().rstrip("/")
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise vol.Invalid("invalid url")
    return text


def _login_schema() -> vol.Schema:
    return vol.Schema({vol.Required(CONF_URL): str, vol.Required(CONF_TOKEN): str})


async def _check(hass, url: str, token: str) -> str | None:
    client = WakeHubClient(async_get_clientsession(hass), url, token)
    try:
        await client.get("/api/v1/devices")
    except WakeHubAuthError:
        return "invalid_auth"
    except WakeHubConnectionError:
        return "cannot_connect"
    except WakeHubError:
        return "unknown"
    return None


class WakeHubConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the Wake Hub URL and access token."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_TOKEN].strip()
            try:
                url = _http_url(user_input[CONF_URL])
            except vol.Invalid:
                errors["base"] = "invalid_url"
            else:
                error = await _check(self.hass, url, token)
                if error is None:
                    await self.async_set_unique_id(url)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title=url, data={CONF_URL: url, CONF_TOKEN: token})
                errors["base"] = error
        return self.async_show_form(step_id="user", data_schema=_login_schema(), errors=errors)

    async def async_step_reauth(self, entry_data: dict[str, Any]):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            token = user_input[CONF_TOKEN].strip()
            error = await _check(self.hass, entry.data[CONF_URL], token)
            if error is None:
                return self.async_update_reload_and_abort(entry, data_updates={CONF_TOKEN: token})
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_TOKEN): str}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return WakeHubOptionsFlow()


class WakeHubOptionsFlow(OptionsFlow):
    """Poll interval and which kinds to load."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options
        kinds = list(current.get(CONF_KINDS) or KINDS)
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=current.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): vol.All(vol.Coerce(int), vol.Range(min=5, max=86400)),
                vol.Required(CONF_KINDS, default=kinds): cv.multi_select(_KIND_OPTIONS),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
