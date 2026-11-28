import asyncio
import json
import re

import yaml

from wakehub.homeassistant import build_package
from wakehub.mcp_server import build_server


class _SecretLoader(yaml.SafeLoader):
    pass


def _secret(loader, node):
    return {"secret": loader.construct_scalar(node)}


_SecretLoader.add_constructor("!secret", _secret)


def _parse(text):
    return yaml.load(text, Loader=_SecretLoader)


def _ids(document):
    found = []

    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {"unique_id", "default_entity_id"} and isinstance(item, str):
                    found.append(item)
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    for name in (document.get("rest_command") or {}):
        found.append(name)
    for name in (document.get("script") or {}):
        found.append(name)
    walk(document)
    return found


def _inventory(client, hub):
    from wakehub.endpoints import sync_pdu_outlets

    device = client.post(
        "/api/v1/devices",
        json={"name": "Office PC", "mac": "02:00:00:00:00:41", "host": "10.9.8.1", "tags": ["Office"]},
    ).json()
    pdu = client.post(
        "/api/v1/pdus",
        json={"name": "Rack PDU", "host": "10.9.8.2", "password": "secret-pdu", "tags": ["Office"]},
    ).json()
    sync_pdu_outlets(hub, pdu["id"], 1, {1: "Printer"})
    client.post(
        "/api/v1/amt",
        json={"name": "Office vPro", "host": "10.9.8.3", "password": "secret-amt", "tags": ["Office"]},
    )
    client.post("/api/v1/jetkvm", json={"name": "Bench JetKVM", "host": "10.9.8.4", "tags": ["Bench"]})
    client.post("/api/v1/plugs", json={"name": "Desk lamp", "kind": "shelly", "host": "10.9.8.5", "tags": ["Lights"]})
    client.post("/api/v1/ups", json={"name": "Closet UPS", "host": "10.9.8.6", "tags": ["Office"]})
    client.post("/api/v1/rokus", json={"name": "Living Roku", "host": "10.9.8.7", "tags": ["Living"]})
    client.post("/api/v1/samsung", json={"name": "Living TV", "host": "10.9.8.8", "mac": "02:00:00:00:00:48", "tags": ["Living"]})
    client.post(
        "/api/v1/salvos",
        json={
            "name": "All Lights Off",
            "steps": [{"target_kind": "tag", "tags": ["Lights"], "action": "off"}],
        },
    )
    return device


def test_package_parses_and_hides_the_token(client, hub):
    _inventory(client, hub)
    text = build_package(hub, base_url="http://hub.example:8765", scan_interval=45)
    document = _parse(text)
    assert hub.token not in text
    assert "Bearer " + hub.token not in text
    assert "!secret wakehub_token" in text
    assert "wakehub_token: \"Bearer <token>\"" in text
    assert set(document) >= {"rest_command", "rest", "template", "script"}
    command = next(iter(document["rest_command"].values()))
    assert command["headers"]["Authorization"] == {"secret": "wakehub_token"}
    assert command["url"].startswith("http://hub.example:8765/api/v1/")
    assert document["rest"][0]["scan_interval"] == 45
    assert any(item.get("switch") for item in document["template"])
    assert any(item.get("button") for item in document["template"])
    ids = _ids(document)
    assert len(ids) == len(set(ids))
    joined = json.dumps(document)
    assert "KEY_VOLUP" in text and "KEY_VOLDOWN" in text and "KEY_MUTE" in text
    assert "/api/v1/tags/action" in text
    assert "/run" in text
    assert "Office PC" in joined
    assert "Printer" in text


def test_kind_and_tag_filters(client, hub):
    _inventory(client, hub)
    lights = build_package(hub, base_url="http://hub.example:8765", tags="Lights")
    assert "Desk lamp" in lights
    assert "Office PC" not in lights
    assert "Living TV" not in lights
    roku_only = build_package(hub, base_url="http://hub.example:8765", kinds="roku")
    assert "/api/v1/rokus/" in roku_only
    assert "/api/v1/samsung/" not in roku_only
    assert "/api/v1/plugs/" not in roku_only
    hidden = build_package(hub, base_url="http://hub.example:8765", exclude_kinds="samsung,roku", exclude_tags="Lights")
    assert "Living TV" not in hidden
    assert "Living Roku" not in hidden
    assert "Desk lamp" not in hidden
    assert "Office PC" in hidden


def test_duplicate_names_get_distinct_ids(client, hub):
    client.post("/api/v1/plugs", json={"name": "Lamp", "kind": "shelly", "host": "10.9.8.21"})
    client.post("/api/v1/plugs", json={"name": "Lamp", "kind": "kasa", "host": "10.9.8.22"})
    document = _parse(build_package(hub, base_url="http://hub.example:8765", kinds="plug"))
    ids = _ids(document)
    assert len(ids) == len(set(ids))
    assert sum(1 for name in document["rest_command"] if name.endswith("_on")) == 2


def test_api_and_mcp_return_the_same_text(client, hub):
    _inventory(client, hub)
    query = {"base_url": "http://hub.example:8765", "kinds": "device,plug,salvo", "scan_interval": 15}
    response = client.get("/api/v1/homeassistant.yaml", params=query)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/yaml")
    server = build_server()
    result = asyncio.run(server.call_tool("homeassistant_yaml", query))
    assert result.content[0].text == response.text
    document = _parse(response.text)
    assert "rest_command" in document
    assert all(item["method"] == "post" for item in document["rest_command"].values())
    assert all("resource" in item and "scan_interval" in item for item in document["rest"])


def test_non_ascii_names_slug_to_ascii_entity_ids(client, hub):
    client.post("/api/v1/plugs", json={"name": "café 客厅", "kind": "shelly", "host": "10.9.8.30"})
    client.post("/api/v1/plugs", json={"name": "客厅", "kind": "kasa", "host": "10.9.8.31"})
    text = build_package(hub, base_url="http://hub.example:8765", kinds="plug")
    document = _parse(text)
    assert "café" in text
    for entity in _ids(document):
        object_id = entity.split(".", 1)[-1]
        assert re.fullmatch(r"[a-z0-9_]+", object_id), entity
    assert "wakehub_plug_1_cafe" in text
    assert "wakehub_plug_2_state" in text
    assert "wakehub_plug_2__" not in text


def test_jinja_in_names_and_tags_is_quoted(client, hub):
    client.post("/api/v1/plugs", json={"name": "Lamp {%set%}", "kind": "shelly", "host": "10.9.8.32", "tags": ["{{7*7}}"]})
    text = build_package(hub, base_url="http://hub.example:8765", kinds="plug,tag")
    document = _parse(text)
    names = []

    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {"name", "alias"} and isinstance(item, str):
                    names.append(item)
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(document)
    assert any(item == '{{ "Lamp {%set%}" }}' for item in names)
    payloads = [item["payload"] for item in document["rest_command"].values() if str(item.get("payload", "")).startswith("{{ ")]
    assert payloads
    inner = json.loads(payloads[0][3:-3].strip())
    assert "{{7*7}}" in inner
    assert "{%set%}" not in inner


def test_newline_in_a_name_still_parses(client, hub):
    client.post("/api/v1/plugs", json={"name": "Desk\nlamp\r\tx", "kind": "shelly", "host": "10.9.8.33"})
    text = build_package(hub, base_url="http://hub.example:8765", kinds="plug")
    document = _parse(text)
    assert any(item.get("name") == "Desk\nlamp\r\tx" for entry in document["rest"] for item in entry["binary_sensor"])


def test_tag_kind_uses_saved_tags(client, hub):
    client.post(
        "/api/v1/devices",
        json={"name": "Office PC", "mac": "02:00:00:00:00:71", "host": "10.9.8.34", "tags": ["Office"]},
    )
    text = build_package(hub, base_url="http://hub.example:8765", kinds="tag")
    document = _parse(text)
    assert "/api/v1/devices/" not in text
    assert "/api/v1/tags/action" in text
    assert any(item["alias"] == "#Office wake" for item in document["script"].values())


def test_wol_only_device_is_wake_not_power_on(client, hub):
    device = client.post(
        "/api/v1/devices",
        json={"name": "Office PC", "mac": "02:00:00:00:00:72", "host": "10.9.8.35"},
    ).json()
    text = build_package(hub, base_url="http://hub.example:8765", kinds="device")
    assert f"/api/v1/devices/{device['id']}/wake" in text
    assert f"/api/v1/devices/{device['id']}/power" not in text


def test_ups_status_is_one_resource_without_battery_class(client, hub):
    client.post("/api/v1/ups", json={"name": "Closet UPS", "host": "10.9.8.36"})
    document = _parse(build_package(hub, base_url="http://hub.example:8765", kinds="ups"))
    ups = [item for item in document["rest"] if "/ups/" in item["resource"]]
    assert len(ups) == 1
    assert ups[0]["binary_sensor"][0]["name"] == "Closet UPS on battery"
    assert "device_class" not in ups[0]["binary_sensor"][0]
    assert ups[0]["sensor"][0]["value_template"] == "{{ value_json.load_pct }}"


def test_saved_public_url_is_the_mcp_default(hub):
    from wakehub.homeassistant import default_base_url

    assert default_base_url(hub) == "http://127.0.0.1:8765"
    hub._write_setting("public_url", "http://lan.example:8765/")
    assert default_base_url(hub) == "http://lan.example:8765"


def test_bad_kind_and_interval_are_rejected(hub):
    from wakehub.errors import WakeHubError

    try:
        build_package(hub, base_url="http://hub.example", kinds="fridge")
    except WakeHubError as exc:
        assert "kinds" in exc.message
    else:
        raise AssertionError("expected a kind error")
    try:
        build_package(hub, base_url="not a url")
    except WakeHubError as exc:
        assert "base_url" in exc.message
    else:
        raise AssertionError("expected a url error")
    try:
        build_package(hub, base_url="http://hub.example", scan_interval=0)
    except WakeHubError as exc:
        assert "scan_interval" in exc.message
    else:
        raise AssertionError("expected an interval error")
