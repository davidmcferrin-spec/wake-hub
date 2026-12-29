"""Pill temperature logging: OneWire probes, DHT22, rollups, and stale readings."""

import json

from wakehub.clients.shelly import ShellyClient
from wakehub.endpoints import add_plug, update_plug
from wakehub.metrics import collect_once, note_sensor, power_log, roll_sensors, sensor_source_kind
from wakehub.mcp_server import build_server


def _info():
    return {"model": "S3SN-0U53X", "app": "Pill", "gen": 3, "ver": "1.4.0", "fw_id": "build-1", "auth_en": False}


def _onewire_poster(temps, humidity=None, mode="onewire"):
    seen = []

    def poster(method, path, raw):
        seen.append(path)
        params = json.loads(raw.decode()) if raw else {}
        if path == "/rpc/Shelly.GetDeviceInfo":
            return 200, json.dumps(_info())
        if path == "/rpc/Shelly.GetConfig":
            config = {"pill:0": {}}
            for ident in temps:
                config[f"temperature:{ident}"] = {}
            if humidity is not None:
                config["temperature:0"] = {}
                config["humidity:0"] = {}
            return 200, json.dumps(config)
        if path == "/rpc/Pill.GetConfig":
            return 200, json.dumps({"mode": mode})
        if path == "/rpc/Pill.SetConfig":
            raise AssertionError("Pill mode must not be changed")
        if path == "/rpc/Temperature.GetStatus":
            ident = params["id"]
            value = temps.get(ident)
            if humidity is not None and ident == 0:
                value = temps.get(0, 4.5)
            return 200, json.dumps({"id": ident, "tC": value})
        if path == "/rpc/Humidity.GetStatus":
            return 200, json.dumps({"id": 0, "rh": humidity})
        return 404, "{}"

    poster.seen = seen
    return poster


def test_pill_reads_every_onewire_probe_and_dht22():
    client = ShellyClient("10.9.9.40", poster=_onewire_poster({100: -18.2, 101: -17.4, 102: 3.1}))
    status = client.status()
    temps = {sensor["id"]: sensor["temperature_c"] for sensor in status["sensors"] if sensor["component"] == "temperature"}
    assert temps == {100: -18.2, 101: -17.4, 102: 3.1}
    assert status["pill_mode"] == "onewire"

    dht = ShellyClient("10.9.9.41", poster=_onewire_poster({0: 4.5}, humidity=81, mode="dht22"))
    reading = dht.status()
    assert {sensor["component"] for sensor in reading["sensors"]} == {"temperature", "humidity"}
    assert reading["sensors"][0]["temperature_c"] == 4.5 or any(sensor.get("humidity") == 81 for sensor in reading["sensors"])


def test_sensor_buckets_roll_min_mean_max(hub):
    note_sensor(hub, "plug_sensor:temperature:100", 1, None, "temperature_c", -18, when="2020-01-01T00:01:00+00:00")
    note_sensor(hub, "plug_sensor:temperature:100", 1, None, "temperature_c", -16, when="2020-01-01T00:04:00+00:00")
    note_sensor(hub, "plug_sensor:temperature:100", 1, None, "temperature_c", -20, when="2020-01-01T01:00:00+00:00")
    assert roll_sensors(hub) == 2
    row = hub.query_one("SELECT min_v, mean_v, max_v, samples FROM sensor_rollups")
    assert row["min_v"] == -20
    assert row["max_v"] == -16
    assert row["samples"] == 3
    assert round(row["mean_v"], 3) == round(((-17) * 2 + -20) / 3, 3)


def test_power_log_stays_compatible_and_adds_sensors(client, hub, monkeypatch):
    import asyncio

    plug = add_plug(hub, {"name": "Freezer", "kind": "shelly", "host": "10.9.9.42"})
    from wakehub.metrics import note_power

    note_power(hub, "plug", plug["id"], None, 12.5, when="2026-11-20T00:01:00+00:00")
    note_sensor(hub, sensor_source_kind("temperature", 100), plug["id"], None, "temperature_c", -18.5, when="2026-11-20T00:01:00+00:00")
    body = client.get(f"/api/v1/plugs/{plug['id']}/power-log").json()
    assert body["points"][0]["mean_w"] == 12.5
    assert body["sensors"][0]["id"] == 100
    assert body["sensors"][0]["points"][0]["mean"] == -18.5
    server = build_server()
    tool = json.loads(asyncio.run(server.call_tool("plug_power_log", {"plug_id": plug["id"]})).content[0].text)
    assert tool["points"] == body["points"]
    assert tool["sensors"] == body["sensors"]


def test_status_names_stale_and_default_fahrenheit(client, hub, monkeypatch):
    import asyncio

    plug = add_plug(hub, {"name": "Fridge", "kind": "shelly", "host": "10.9.9.43"})
    update_plug(hub, plug["id"], {"sensor_names": {"temperature:100": "Garage freezer"}})
    poster = _onewire_poster({100: -18.0})

    class Fake:
        def status(self):
            return ShellyClient("10.9.9.43", poster=poster).status()

        def firmware(self):
            return {"firmware": "1.4.0", "firmware_id": "build-1"}

    fake = Fake()
    monkeypatch.setattr("wakehub.power.plug_client", lambda *_a, **_k: (hub.query_one("SELECT * FROM plugs WHERE id = ?", (plug["id"],)), fake))
    monkeypatch.setattr("wakehub.endpoints.plug_client", lambda *_a, **_k: (hub.query_one("SELECT * FROM plugs WHERE id = ?", (plug["id"],)), fake))
    first = client.get(f"/api/v1/plugs/{plug['id']}/status").json()
    sensor = first["sensors"][0]
    assert sensor["name"] == "Garage freezer"
    assert sensor["temperature_c"] == -18.0
    assert sensor["temperature_unit"] == "F"
    assert sensor["temperature"] == -0.4
    assert sensor["stale"] is False
    listed = client.get("/api/v1/plugs").json()
    card = next(item for item in listed if item["id"] == plug["id"])
    assert card["sensors"][0]["stale"] is False
    assert "/rpc/Pill.SetConfig" not in poster.seen

    class Quiet:
        def status(self):
            data = ShellyClient("10.9.9.43", poster=_onewire_poster({100: None})).status()
            return data

        def firmware(self):
            return {"firmware": "1.4.0", "firmware_id": "build-1"}

    monkeypatch.setattr("wakehub.power.plug_client", lambda *_a, **_k: (hub.query_one("SELECT * FROM plugs WHERE id = ?", (plug["id"],)), Quiet()))
    recent = client.get(f"/api/v1/plugs/{plug['id']}/status").json()["sensors"][0]
    assert recent["temperature_c"] == -18.0
    assert recent["stale"] is False
    hub.write(
        "UPDATE plugs SET live_sensors = ? WHERE id = ?",
        (json.dumps({"temperature:100": {"temperature_c": -18.0, "at": "2020-01-01T00:00:00+00:00", "component": "temperature", "id": 100}}), plug["id"]),
    )
    stale = client.get(f"/api/v1/plugs/{plug['id']}/status").json()["sensors"][0]
    assert stale["temperature_c"] == -18.0
    assert stale["stale"] is True
    listed = client.get("/api/v1/plugs").json()
    card = next(item for item in listed if item["id"] == plug["id"])
    assert card["sensors"][0]["stale"] is True
    server = build_server()
    tool = json.loads(asyncio.run(server.call_tool("plug_status", {"plug_id": plug["id"]})).content[0].text)
    assert tool["sensors"][0]["name"] == "Garage freezer"
    settings = client.get("/api/v1/settings").json()
    assert settings["temperature_unit"] == "F"
    client.patch("/api/v1/settings", json={"temperature_unit": "C"})
    assert client.get("/api/v1/settings").json()["temperature_unit"] == "C"


def test_collect_logs_pill_sensors(hub, monkeypatch):
    from wakehub.metrics import _collect_plugs, note_power

    plug = add_plug(hub, {"name": "Fridge", "kind": "shelly", "host": "10.9.9.44"})
    poster = _onewire_poster({100: -18.2, 101: 2.5})

    class Fake:
        def status(self):
            status = ShellyClient("10.9.9.44", poster=poster).status()
            status["channels"] = [{"component": "light", "id": 0, "power_w": 1.5}]
            status["power_w"] = 4.0
            return status

        def firmware(self):
            return {"firmware": "1.4.0", "firmware_id": "build-1"}

    monkeypatch.setattr("wakehub.endpoints.plug_client", lambda *_a, **_k: (hub.query_one("SELECT * FROM plugs WHERE id = ?", (plug["id"],)), Fake()))
    note_power(hub, "plug", plug["id"], None, 9.0, when="2026-11-20T00:01:00+00:00")
    _collect_plugs(hub)
    plug_rows = hub.query("SELECT power_w FROM power_buckets WHERE source_kind = 'plug' AND source_id = ?", (plug["id"],))
    assert any(row["power_w"] == 9.0 for row in plug_rows)
    channel = hub.query("SELECT power_w FROM power_buckets WHERE source_kind = 'plug_channel:light:0' AND source_id = ?", (plug["id"],))
    assert channel and channel[0]["power_w"] == 1.5
    rows = hub.query("SELECT source_kind, mean_v FROM sensor_buckets WHERE source_id = ? ORDER BY source_kind", (plug["id"],))
    assert [row["source_kind"] for row in rows] == ["plug_sensor:temperature:100", "plug_sensor:temperature:101"]
    log = power_log(hub, "plug", plug["id"])
    assert {item["id"] for item in log["sensors"]} == {100, 101}
    assert log["channels"][0]["component"] == "light"
    assert collect_once


def test_pill_card_shows_named_temperature(live_server, hub):
    from playwright.sync_api import sync_playwright

    from wakehub.inventory import ui_setup

    plug = add_plug(hub, {"name": "Freezer", "kind": "shelly", "host": "10.9.9.45"})
    ui_setup(hub, hub.token, "correct horse", client="browser")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(live_server + "/")
        page.fill("#ui-password", "correct horse")
        page.click("button[data-cap=ui_login]")
        page.wait_for_selector("text=Freezer")
        page.evaluate(
            """(plugId) => paintShelly(plugId, {
              label: "The Pill by Shelly",
              profile: "pill",
              pill_mode: "onewire",
              controllable: false,
              channels: [],
              sensors: [{component: "temperature", id: 100, name: "Garage freezer", temperature_c: -18, recorded_at: "2026-12-29T18:00:00+00:00", stale: false}]
            })""",
            plug["id"],
        )
        card = page.locator("article", has_text="Freezer")
        text = card.locator("[data-shelly-sensors]").inner_text()
        assert "Garage freezer" in text
        assert "°F" in text
        page.click("button[data-cap=plug_power_log]")
        page.wait_for_selector("#power-history[open]")
        browser.close()


def test_fahrenheit_set_points_round_trip(live_server, hub, client):
    from playwright.sync_api import sync_playwright

    from wakehub.inventory import ui_setup
    from wakehub.metrics import remember_live_sensors

    plug = add_plug(hub, {"name": "Fridge", "kind": "shelly", "host": "10.9.9.46"})
    remember_live_sensors(hub, plug["id"], [{"component": "temperature", "id": 0, "temperature_c": 3.5}])
    update_plug(hub, plug["id"], {"sensor_alerts": {"temperature:0": {"role": "refrigerator", "high_c": 4.0, "low_c": None, "delay_seconds": 900}}})
    ui_setup(hub, hub.token, "correct horse", client="browser")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(live_server + "/")
        page.fill("#ui-password", "correct horse")
        page.click("button[data-cap=ui_login]")
        page.wait_for_selector("text=Fridge")
        page.click("aside button[data-page=power]")
        card = page.locator("article.card", has_text="Fridge")
        card.locator(".more-toggle").click()
        card.get_by_role("button", name="Edit", exact=True).click()
        form = page.locator("form.hardware-edit")
        form.wait_for()
        high = form.locator("input[data-alert-field=high_c]")
        assert high.input_value() == "39.2"
        assert "high F" in form.inner_text()
        form.locator("[data-save]").click()
        page.wait_for_selector("#banner:not(.hidden)")
        assert page.inner_text("#banner") == "Saved", page.inner_text("#banner")
        browser.close()
    stored = next(item for item in client.get("/api/v1/plugs").json() if item["id"] == plug["id"])
    assert stored["sensor_alerts"]["temperature:0"]["high_c"] == 4.0
    assert stored["sensor_alerts"]["temperature:0"]["delay_seconds"] == 900


def test_history_count_includes_sensor_series(live_server, hub):
    from playwright.sync_api import sync_playwright

    from wakehub.inventory import ui_setup
    from wakehub.metrics import note_power, note_sensor, sensor_source_kind

    plug = add_plug(hub, {"name": "Freezer", "kind": "shelly", "host": "10.9.9.47"})
    note_power(hub, "plug", plug["id"], None, 12.5, when="2026-11-20T00:01:00+00:00")
    note_sensor(hub, sensor_source_kind("temperature", 100), plug["id"], None, "temperature_c", -18.5, when="2026-11-20T00:01:00+00:00")
    ui_setup(hub, hub.token, "correct horse", client="browser")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(live_server + "/")
        page.fill("#ui-password", "correct horse")
        page.click("button[data-cap=ui_login]")
        page.wait_for_selector("text=Freezer")
        page.click("button[data-cap=plug_power_log]")
        page.wait_for_selector("#power-history[open]")
        page.wait_for_function("document.getElementById('power-history-count').textContent.includes('five-minute')")
        text = page.inner_text("#power-history-count")
        assert "2 of 2 five-minute points" in text
        browser.close()
