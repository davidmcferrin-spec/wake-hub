"""Service schema and salvo path quoting."""

import pytest
import voluptuous as vol
from homeassistant.exceptions import ServiceValidationError

from custom_components.wakehub.const import DOMAIN

from .common import BASE, setup_entry

_SCHEMA_ERROR = (ServiceValidationError, vol.MultipleInvalid)


async def test_run_salvo_requires_a_slug(hass, aioclient_mock, enable_custom_integrations):
    await setup_entry(hass, aioclient_mock, kinds=["salvo"])
    with pytest.raises(_SCHEMA_ERROR):
        await hass.services.async_call(DOMAIN, "run_salvo", {}, blocking=True)


async def test_send_samsung_key_requires_a_key(hass, aioclient_mock, enable_custom_integrations):
    await setup_entry(hass, aioclient_mock, kinds=["samsung"])
    with pytest.raises(_SCHEMA_ERROR):
        await hass.services.async_call(DOMAIN, "send_samsung_key", {"device_id": "missing"}, blocking=True)


async def test_salvo_slug_is_quoted_in_the_path(hass, aioclient_mock, enable_custom_integrations):
    await setup_entry(hass, aioclient_mock, kinds=["salvo"])
    aioclient_mock.post(f"{BASE}/api/v1/salvos/..%2Fsettings/run", json={"ok": True})
    await hass.services.async_call(DOMAIN, "run_salvo", {"slug": "../settings"}, blocking=True)
    posts = [call for call in aioclient_mock.mock_calls if call[0] == "post"]
    assert len(posts) == 1
    url = str(posts[0][1])
    assert "..%2Fsettings" in url
    assert "/api/v1/settings/run" not in url
