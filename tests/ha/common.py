"""Shared mocks for the Home Assistant integration tests."""

BASE = "http://hub.example:8765"
TOKEN = "super-secret-token"


LISTS = (
    "/api/v1/devices",
    "/api/v1/status",
    "/api/v1/pdus",
    "/api/v1/amt",
    "/api/v1/jetkvm",
    "/api/v1/plugs",
    "/api/v1/ups",
    "/api/v1/rokus",
    "/api/v1/samsung",
    "/api/v1/tags",
    "/api/v1/salvos",
    "/api/v1/alerts",
)


def mock_lists(aioclient_mock, base=BASE, overrides=None):
    payloads = {path: [] for path in LISTS}
    payloads.update(overrides or {})
    for path, body in payloads.items():
        aioclient_mock.get(f"{base}{path}", json=body)


def config_entry(**kwargs):
    try:
        from pytest_homeassistant_custom_component.common import MockConfigEntry
    except ImportError:
        from pytest_homeassistant.common import MockConfigEntry

    return MockConfigEntry(**kwargs)


def uid(entry, kind, record_id, role):
    return f"wakehub_{entry.entry_id}_{kind}_{record_id}_{role}"


async def setup_entry(
    hass,
    aioclient_mock,
    *,
    kinds,
    extra=None,
    lists=None,
    base=BASE,
    token=TOKEN,
    entry_id=None,
    unique_id=None,
):
    from custom_components.wakehub.const import DOMAIN

    mock_lists(aioclient_mock, base=base, overrides=lists)
    if extra:
        extra(aioclient_mock)
    entry = config_entry(
        domain=DOMAIN,
        data={"url": base, "token": token},
        options={"scan_interval": 30, "kinds": kinds},
        unique_id=base if unique_id is None else unique_id,
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
