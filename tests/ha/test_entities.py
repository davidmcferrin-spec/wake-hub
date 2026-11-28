"""Coordinator updates and entity actions."""

import json

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.wakehub.const import DOMAIN
from custom_components.wakehub.diagnostics import async_get_config_entry_diagnostics

from .common import BASE, TOKEN, setup_entry, uid

OTHER = "http://other.example:8765"
PLUG = [{"id": 4, "name": "Desk lamp", "host": "10.9.0.4", "tags": []}]


def _entity_id(hass, platform, unique_id):
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)


def _device(hass, ident, entry_id):
    registry = dr.async_get(hass)
    finder = getattr(registry, "async_get_device_by_identifier", None)
    if finder is not None:
        return finder((DOMAIN, ident), entry_id)
    return registry.async_get_device(identifiers={(DOMAIN, ident)})


async def test_coordinator_reads_plug_state(hass, aioclient_mock, enable_custom_integrations):
    def extra(mock):
        mock.get(f"{BASE}/api/v1/plugs/4/status", json={"on": True, "plug_id": 4})

    entry = await setup_entry(hass, aioclient_mock, kinds=["plug"], extra=extra, lists={"/api/v1/plugs": PLUG})
    state = hass.states.get(_entity_id(hass, "switch", uid(entry, "plug", 4, "power")))
    assert state is not None
    assert state.state == "on"
    assert state.name == "Desk lamp Power"
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.data["plug_state"][4]["on"] is True


async def test_switch_turn_on_and_off_call_the_plug(hass, aioclient_mock, enable_custom_integrations):
    def extra(mock):
        mock.get(f"{BASE}/api/v1/plugs/4/status", json={"on": False})
        mock.post(f"{BASE}/api/v1/plugs/4/power", json={"ok": True})

    entry = await setup_entry(hass, aioclient_mock, kinds=["plug"], extra=extra, lists={"/api/v1/plugs": PLUG})
    entity_id = _entity_id(hass, "switch", uid(entry, "plug", 4, "power"))
    await hass.services.async_call("switch", "turn_on", {"entity_id": entity_id}, blocking=True)
    await hass.services.async_call("switch", "turn_off", {"entity_id": entity_id}, blocking=True)
    posts = [call for call in aioclient_mock.mock_calls if call[0] == "post"]
    bodies = [json.loads(call[2]) if isinstance(call[2], str) else call[2] for call in posts]
    assert {"action": "on", "confirm": False} in bodies
    assert {"action": "off", "confirm": True} in bodies
    assert all(str(call[1]).endswith("/api/v1/plugs/4/power") for call in posts)


async def test_switch_failure_is_a_home_assistant_error(hass, aioclient_mock, enable_custom_integrations):
    def extra(mock):
        mock.get(f"{BASE}/api/v1/plugs/4/status", json={"on": False})
        mock.post(f"{BASE}/api/v1/plugs/4/power", status=500)

    entry = await setup_entry(hass, aioclient_mock, kinds=["plug"], extra=extra, lists={"/api/v1/plugs": PLUG})
    entity_id = _entity_id(hass, "switch", uid(entry, "plug", 4, "power"))
    with pytest.raises(HomeAssistantError, match="500"):
        await hass.services.async_call("switch", "turn_on", {"entity_id": entity_id}, blocking=True)


async def test_rejected_token_starts_reauth(hass, aioclient_mock, enable_custom_integrations):
    def extra(mock):
        mock.get(f"{BASE}/api/v1/plugs/4/status", json={"on": False})
        mock.post(f"{BASE}/api/v1/plugs/4/power", status=401)

    entry = await setup_entry(hass, aioclient_mock, kinds=["plug"], extra=extra, lists={"/api/v1/plugs": PLUG})
    entity_id = _entity_id(hass, "switch", uid(entry, "plug", 4, "power"))
    with pytest.raises(HomeAssistantError, match="access token"):
        await hass.services.async_call("switch", "turn_on", {"entity_id": entity_id}, blocking=True)
    progress = hass.config_entries.flow.async_progress()
    assert any(item["context"]["source"] == "reauth" and item["context"]["entry_id"] == entry.entry_id for item in progress)


async def test_wake_button_posts_to_the_wake_endpoint(hass, aioclient_mock, enable_custom_integrations):
    def extra(mock):
        mock.post(f"{BASE}/api/v1/devices/1/wake", json={"ok": True})

    entry = await setup_entry(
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
    entity_id = _entity_id(hass, "button", uid(entry, "device", 1, "wake"))
    assert entity_id
    assert _entity_id(hass, "switch", uid(entry, "device", 1, "power")) is None
    device = _device(hass, f"{entry.entry_id}:device:1", entry.entry_id)
    assert device.name == "Office PC"
    assert hass.states.get(entity_id).name == "Office PC Wake"
    await hass.services.async_call("button", "press", {"entity_id": entity_id}, blocking=True)
    posts = [call for call in aioclient_mock.mock_calls if call[0] == "post"]
    assert len(posts) == 1
    assert str(posts[0][1]).endswith("/api/v1/devices/1/wake")


async def test_destructive_buttons_stay_enabled(hass, aioclient_mock, enable_custom_integrations):
    entry = await setup_entry(
        hass,
        aioclient_mock,
        kinds=["device"],
        lists={
            "/api/v1/devices": [
                {"id": 3, "name": "Lab", "mac": "02:00:00:00:00:43", "enabled": True, "methods": [{"kind": "amt"}]}
            ],
            "/api/v1/status": [{"device_id": 3, "reachable": True}],
        },
    )
    entity_id = _entity_id(hass, "button", uid(entry, "device", 3, "shutdown"))
    assert entity_id
    assert er.async_get(hass).async_get(entity_id).disabled_by is None


async def test_one_failed_status_leaves_the_other_entity(hass, aioclient_mock, enable_custom_integrations):
    def extra(mock):
        mock.get(f"{BASE}/api/v1/plugs/4/status", status=500)
        mock.get(f"{BASE}/api/v1/plugs/5/status", json={"on": True})

    plugs = [
        {"id": 4, "name": "Desk lamp", "host": "10.9.0.4"},
        {"id": 5, "name": "Monitor", "host": "10.9.0.5"},
    ]
    entry = await setup_entry(hass, aioclient_mock, kinds=["plug"], extra=extra, lists={"/api/v1/plugs": plugs})
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.last_update_success
    assert hass.states.get(_entity_id(hass, "switch", uid(entry, "plug", 5, "power"))).state == "on"
    assert hass.states.get(_entity_id(hass, "switch", uid(entry, "plug", 4, "power"))).state == "unknown"


async def test_http_500_is_update_failed(hass, aioclient_mock, enable_custom_integrations):
    def extra(mock):
        mock.get(f"{BASE}/api/v1/plugs/4/status", json={"on": False})

    entry = await setup_entry(hass, aioclient_mock, kinds=["plug"], extra=extra, lists={"/api/v1/plugs": PLUG})
    coordinator = hass.data[DOMAIN][entry.entry_id]
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/api/v1/plugs", status=500)
    await coordinator.async_refresh()
    assert coordinator.last_update_success is False
    assert isinstance(coordinator.last_exception, UpdateFailed)
    assert "500" in str(coordinator.last_exception)
    assert coordinator.last_exception.__cause__ is None


async def test_unreachable_jetkvm_reads_off(hass, aioclient_mock, enable_custom_integrations):
    def extra(mock):
        mock.get(f"{BASE}/api/v1/jetkvm/2/status", status=500)

    entry = await setup_entry(
        hass,
        aioclient_mock,
        kinds=["jetkvm"],
        extra=extra,
        lists={"/api/v1/jetkvm": [{"id": 2, "name": "Rack", "host": "10.9.0.2"}]},
    )
    state = hass.states.get(_entity_id(hass, "binary_sensor", uid(entry, "jetkvm", 2, "reachable")))
    assert state.state == "off"


async def test_new_records_become_entities_without_a_reload(hass, aioclient_mock, enable_custom_integrations):
    def extra(mock):
        mock.get(f"{BASE}/api/v1/plugs/4/status", json={"on": False})

    entry = await setup_entry(hass, aioclient_mock, kinds=["plug"], extra=extra, lists={"/api/v1/plugs": PLUG})
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.async_set_updated_data(
        {
            **coordinator.data,
            "plugs": [*coordinator.data["plugs"], {"id": 9, "name": "New lamp"}],
            "plug_state": {**coordinator.data["plug_state"], 9: {"on": True}},
        }
    )
    await hass.async_block_till_done()
    state = hass.states.get(_entity_id(hass, "switch", uid(entry, "plug", 9, "power")))
    assert state is not None
    assert state.state == "on"


async def test_two_hubs_do_not_share_entity_ids(hass, aioclient_mock, enable_custom_integrations):
    def extra(mock):
        mock.get(f"{BASE}/api/v1/plugs/4/status", json={"on": True})
        mock.get(f"{OTHER}/api/v1/plugs/4/status", json={"on": False})

    first = await setup_entry(
        hass,
        aioclient_mock,
        kinds=["plug"],
        extra=extra,
        lists={"/api/v1/plugs": PLUG},
        entry_id="hub-a",
    )
    second = await setup_entry(
        hass,
        aioclient_mock,
        kinds=["plug"],
        lists={"/api/v1/plugs": PLUG},
        base=OTHER,
        entry_id="hub-b",
    )
    first_id = _entity_id(hass, "switch", uid(first, "plug", 4, "power"))
    second_id = _entity_id(hass, "switch", uid(second, "plug", 4, "power"))
    assert first_id and second_id and first_id != second_id
    device_a = _device(hass, "hub-a:plug:4", first.entry_id)
    device_b = _device(hass, "hub-b:plug:4", second.entry_id)
    assert device_a.id != device_b.id


async def test_token_and_url_stay_out_of_logs_and_diagnostics(hass, aioclient_mock, enable_custom_integrations, caplog):
    caplog.set_level("DEBUG")
    entry = await setup_entry(hass, aioclient_mock, kinds=["plug"])
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    rendered = json.dumps(diagnostics)
    assert TOKEN not in rendered
    assert BASE not in rendered
    assert TOKEN not in caplog.text
    assert diagnostics["entry"]["data"]["token"] == "**REDACTED**"
    assert diagnostics["entry"]["data"]["url"] == "**REDACTED**"
