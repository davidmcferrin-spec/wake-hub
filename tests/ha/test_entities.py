"""Coordinator updates and entity actions."""

import json

from homeassistant.helpers import entity_registry as er

from custom_components.wakehub.const import DOMAIN
from custom_components.wakehub.diagnostics import async_get_config_entry_diagnostics

from .common import BASE, TOKEN, mock_lists


async def _setup(hass, aioclient_mock, *, kinds, extra=None, lists=None):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    mock_lists(aioclient_mock, overrides=lists)
    if extra:
        extra(aioclient_mock)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"url": BASE, "token": TOKEN},
        options={"scan_interval": 30, "kinds": kinds},
        unique_id=BASE,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _entity_id(hass, platform, unique_id):
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)


async def test_coordinator_reads_plug_state(hass, aioclient_mock, enable_custom_integrations):
    def extra(mock):
        mock.get(f"{BASE}/api/v1/plugs/4/status", json={"on": True, "plug_id": 4})

    entry = await _setup(
        hass,
        aioclient_mock,
        kinds=["plug"],
        extra=extra,
        lists={"/api/v1/plugs": [{"id": 4, "name": "Desk lamp", "host": "10.9.0.4", "tags": []}]},
    )
    state = hass.states.get(_entity_id(hass, "switch", "wakehub_plug_4_power"))
    assert state is not None
    assert state.state == "on"
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.data["plug_state"][4]["on"] is True


async def test_switch_turn_on_and_off_call_the_plug(hass, aioclient_mock, enable_custom_integrations):
    def extra(mock):
        mock.get(f"{BASE}/api/v1/plugs/4/status", json={"on": False})
        mock.post(f"{BASE}/api/v1/plugs/4/power", json={"ok": True})

    await _setup(
        hass,
        aioclient_mock,
        kinds=["plug"],
        extra=extra,
        lists={"/api/v1/plugs": [{"id": 4, "name": "Desk lamp", "host": "10.9.0.4"}]},
    )
    entity_id = _entity_id(hass, "switch", "wakehub_plug_4_power")
    await hass.services.async_call("switch", "turn_on", {"entity_id": entity_id}, blocking=True)
    await hass.services.async_call("switch", "turn_off", {"entity_id": entity_id}, blocking=True)
    posts = [call for call in aioclient_mock.mock_calls if call[0] == "post"]
    bodies = [json.loads(call[2]) if isinstance(call[2], str) else call[2] for call in posts]
    assert {"action": "on", "confirm": False} in bodies
    assert {"action": "off", "confirm": True} in bodies
    assert all(str(call[1]).endswith("/api/v1/plugs/4/power") for call in posts)


async def test_wake_button_posts_to_the_wake_endpoint(hass, aioclient_mock, enable_custom_integrations):
    def extra(mock):
        mock.post(f"{BASE}/api/v1/devices/1/wake", json={"ok": True})

    await _setup(
        hass,
        aioclient_mock,
        kinds=["device"],
        extra=extra,
        lists={
            "/api/v1/devices": [
                {"id": 1, "name": "Office PC", "mac": "02:00:00:00:00:41", "enabled": True, "methods": [{"kind": "wol"}]}
            ],
            "/api/v1/status": [{"device_id": 1, "reachable": False}],
        },
    )
    entity_id = _entity_id(hass, "button", "wakehub_device_1_wake")
    assert entity_id
    assert _entity_id(hass, "switch", "wakehub_device_1_power") is None
    await hass.services.async_call("button", "press", {"entity_id": entity_id}, blocking=True)
    posts = [call for call in aioclient_mock.mock_calls if call[0] == "post"]
    assert len(posts) == 1
    assert str(posts[0][1]).endswith("/api/v1/devices/1/wake")


async def test_token_stays_out_of_logs_and_diagnostics(hass, aioclient_mock, enable_custom_integrations, caplog):
    caplog.set_level("DEBUG")
    entry = await _setup(hass, aioclient_mock, kinds=["plug"])
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    rendered = json.dumps(diagnostics)
    assert TOKEN not in rendered
    assert TOKEN not in caplog.text
    assert diagnostics["entry"]["data"]["token"] != TOKEN
