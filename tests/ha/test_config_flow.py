"""Config flow for the Wake Hub integration."""

from aiohttp import ClientError

from custom_components.wakehub.const import DOMAIN

from .common import BASE, TOKEN, mock_lists


async def test_config_flow_connects(hass, aioclient_mock, enable_custom_integrations):
    mock_lists(aioclient_mock)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] == "form"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"url": BASE, "token": TOKEN},
    )
    assert result["type"] == "create_entry"
    assert result["data"]["url"] == BASE
    assert result["data"]["token"] == TOKEN
    method, url, _data, headers = aioclient_mock.mock_calls[0]
    assert method == "get"
    assert str(url).endswith("/api/v1/devices")
    assert headers["Authorization"] == f"Bearer {TOKEN}"


async def test_config_flow_rejects_a_bad_token(hass, aioclient_mock, enable_custom_integrations):
    aioclient_mock.get(f"{BASE}/api/v1/devices", status=401)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"url": BASE, "token": TOKEN},
    )
    assert result["type"] == "form"
    assert result["errors"]["base"] == "invalid_auth"


async def test_config_flow_rejects_a_url_that_is_not_http(hass, aioclient_mock, enable_custom_integrations):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"url": "ftp://hub.example/wake", "token": TOKEN},
    )
    assert result["type"] == "form"
    assert result["errors"]["base"] == "invalid_url"
    assert aioclient_mock.mock_calls == []


async def test_config_flow_reports_when_wake_hub_is_down(hass, aioclient_mock, enable_custom_integrations):
    aioclient_mock.get(f"{BASE}/api/v1/devices", exc=ClientError)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"url": BASE, "token": TOKEN},
    )
    assert result["type"] == "form"
    assert result["errors"]["base"] == "cannot_connect"
