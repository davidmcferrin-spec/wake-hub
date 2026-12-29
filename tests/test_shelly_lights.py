"""Shelly light, color, and Pill fixtures. Names and addresses are generic."""

import json

from wakehub.clients.shelly import ShellyClient, infer_profile, parse_shelly_info
from wakehub.endpoints import add_plug
from wakehub.mcp_server import build_server


def _poster(pages):
    def poster(method, path, raw):
        key = path
        if key not in pages:
            return 404, "{}"
        payload = pages[key]
        if callable(payload):
            payload = payload(json.loads(raw.decode()) if raw else {})
        return 200, json.dumps(payload)

    return poster


def _info(model, app, gen, profile=""):
    body = {"model": model, "app": app, "gen": gen, "ver": "1.4.0", "fw_id": "build-1", "auth_en": False}
    if profile:
        body["profile"] = profile
    return body


def test_plus_rgbw_profiles_read_and_set():
    cases = {
        "light": {
            "config": {"light:0": {}, "light:1": {}, "light:2": {}, "light:3": {}},
            "status": {
                "/rpc/Light.GetStatus": lambda params: {"id": params["id"], "output": params["id"] == 0, "brightness": 40, "apower": 1.5},
            },
        },
        "rgb": {
            "config": {"rgb:0": {}},
            "status": {"/rpc/RGB.GetStatus": {"id": 0, "output": True, "brightness": 50, "rgb": [10, 20, 30], "apower": 2.0}},
        },
        "rgbw": {
            "config": {"rgbw:0": {}},
            "status": {"/rpc/RGBW.GetStatus": {"id": 0, "output": True, "brightness": 60, "rgb": [1, 2, 3], "white": 80, "apower": 3.25}},
        },
    }
    for profile, case in cases.items():
        seen = []

        def poster(method, path, raw, profile=profile, case=case, seen=seen):
            if path in {"/rpc/Shelly.GetDeviceInfo", "/shelly"}:
                return 200, json.dumps(_info("SNDC-0D4P10WW", "PlusRGBWPM", 2, profile))
            if path == "/rpc/Shelly.GetConfig":
                return 200, json.dumps(case["config"])
            if path in case["status"]:
                payload = case["status"][path]
                params = json.loads(raw.decode()) if raw else {}
                return 200, json.dumps(payload(params) if callable(payload) else payload)
            if path.endswith(".Set"):
                seen.append((path, json.loads(raw.decode())))
                return 200, "null"
            return 404, "{}"

        client = ShellyClient("10.9.9.20", poster=poster)
        identity = client.identify()
        assert identity["label"] == "Shelly Plus RGBW PM"
        assert identity["profile"] == profile
        assert identity["generation"] == 2
        status = client.status()
        assert status["power_w"] == (6.0 if profile == "light" else status["channels"][0]["power_w"])
        assert status["channels"]
        if profile == "light":
            assert len(status["channels"]) == 4
            client.apply("on", channel=2, component="light", brightness=25)
            assert seen[-1] == ("/rpc/Light.Set", {"id": 2, "on": True, "brightness": 25})
        elif profile == "rgb":
            client.apply("set", component="rgb", rgb=[9, 8, 7], brightness=15)
            assert seen[-1][1]["rgb"] == [9, 8, 7]
        else:
            client.apply("set", component="rgbw", white=12, rgb=[4, 5, 6])
            assert seen[-1][1]["white"] == 12


def test_pro_rgbww_profiles():
    cases = {
        "light": {"light:0": {}, "light:1": {}, "light:2": {}, "light:3": {}, "light:4": {}},
        "rgbcct": {"rgb:0": {}, "cct:0": {}},
        "cctx2": {"cct:0": {}, "cct:1": {}},
        "rgbx2light": {"rgb:0": {}, "light:0": {}, "light:1": {}},
    }
    for profile, config in cases.items():
        def poster(method, path, raw, profile=profile, config=config):
            if path == "/rpc/Shelly.GetDeviceInfo":
                return 200, json.dumps(_info("SPDC-0D5PE16EU", "ProRGBWWPM", 2, profile))
            if path == "/rpc/Shelly.GetConfig":
                return 200, json.dumps(config)
            params = json.loads(raw.decode()) if raw else {}
            if path == "/rpc/Light.GetStatus":
                return 200, json.dumps({"id": params["id"], "output": False, "brightness": 10, "apower": 0.4})
            if path == "/rpc/RGB.GetStatus":
                return 200, json.dumps({"id": 0, "output": True, "brightness": 20, "rgb": [255, 0, 0], "apower": 1.1})
            if path == "/rpc/CCT.GetStatus":
                return 200, json.dumps({"id": params["id"], "output": True, "brightness": 30, "ct": 4000, "apower": 0.8})
            if path == "/rpc/CCT.GetConfig":
                return 200, json.dumps({"id": params["id"], "ct_range": [2700, 6500]})
            if path.endswith(".Set"):
                return 200, "null"
            return 404, "{}"

        client = ShellyClient("10.9.9.21", poster=poster)
        status = client.status()
        assert status["label"] == "Shelly Pro RGBWW PM"
        assert status["profile"] == profile
        assert status["channels"]
        if profile == "rgbcct":
            cct = next(channel for channel in status["channels"] if channel["component"] == "cct")
            assert cct["ct"] == 4000
            assert cct["ct_range"] == [2700.0, 6500.0]
        if profile == "light":
            assert len(status["channels"]) == 5


def test_pill_sensor_mode_has_no_switch():
    def poster(method, path, raw):
        if path == "/rpc/Shelly.GetDeviceInfo":
            return 200, json.dumps(_info("S3SN-0U53X", "Pill", 3))
        if path == "/rpc/Shelly.GetConfig":
            return 200, json.dumps({"pill:0": {}, "temperature:0": {}, "humidity:0": {}})
        if path == "/rpc/Pill.GetConfig":
            return 200, json.dumps({"mode": "dht22"})
        if path == "/rpc/Temperature.GetStatus":
            return 200, json.dumps({"id": 0, "tC": 21.5})
        if path == "/rpc/Humidity.GetStatus":
            return 200, json.dumps({"id": 0, "rh": 44})
        return 404, "{}"

    client = ShellyClient("10.9.9.22", poster=poster)
    status = client.status()
    assert status["label"] == "The Pill by Shelly"
    assert status["generation"] == 3
    assert status["pill_mode"] == "dht22"
    assert status["controllable"] is False
    assert status["power_w"] is None
    assert {sensor["component"] for sensor in status["sensors"]} == {"temperature", "humidity"}
    try:
        client.apply("on")
    except Exception as exc:
        assert "no controllable output" in str(exc)
    else:
        raise AssertionError("sensor-only Pill accepted a switch command")


def test_pill_ssr_mode_switches_a_channel():
    seen = []

    def poster(method, path, raw):
        if path == "/rpc/Shelly.GetDeviceInfo":
            return 200, json.dumps(_info("S3SN-0U53X", "Pill", 3))
        if path == "/rpc/Shelly.GetConfig":
            return 200, json.dumps({"pill:0": {}, "switch:0": {}, "switch:1": {}})
        if path == "/rpc/Pill.GetConfig":
            return 200, json.dumps({"mode": "ssr"})
        if path == "/rpc/Switch.GetStatus":
            params = json.loads(raw.decode())
            return 200, json.dumps({"id": params["id"], "output": False})
        if path == "/rpc/Switch.Set":
            seen.append(json.loads(raw.decode()))
            return 200, "null"
        return 404, "{}"

    client = ShellyClient("10.9.9.23", poster=poster)
    status = client.status()
    assert status["controllable"] is True
    assert len(status["channels"]) == 2
    client.apply("on", channel=1, component="switch")
    assert seen[-1] == {"id": 1, "on": True}


def test_profile_inference_matches_component_sets():
    assert infer_profile("", [("rgbw", 0)]) == "rgbw"
    assert infer_profile("", [("rgb", 0), ("cct", 0)]) == "rgbcct"
    assert infer_profile("light", [("light", 0)]) == "light"
    assert parse_shelly_info({"model": "S4PL-00116US", "gen": 4, "app": "PlugSG4"})["label"] == ""


def test_api_and_mcp_share_channel_control(client, hub, monkeypatch):
    import asyncio

    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.24"})

    class Fake:
        def identify(self):
            return {"model": "SNDC-0D4P10WW", "profile": "rgbw", "generation": 2, "label": "Shelly Plus RGBW PM", "lighting": True, "pill": False}

        def status(self):
            return {
                "on": True,
                "power_w": 3.25,
                "channels": [{"component": "rgbw", "id": 0, "on": True, "brightness": 60, "rgb": [1, 2, 3], "white": 80, "power_w": 3.25}],
                "sensors": [],
                "controllable": True,
                "model": "SNDC-0D4P10WW",
                "profile": "rgbw",
                "generation": 2,
                "label": "Shelly Plus RGBW PM",
            }

        def apply(self, action, **kwargs):
            self.seen = (action, kwargs)
            return {"on": True, "action": action, "power_w": 3.25}

        def firmware(self):
            return {"firmware": "1.4.0", "firmware_id": "build-1"}

        def set_on(self, on):
            return {"on": on}

    fake = Fake()
    monkeypatch.setattr("wakehub.power.plug_client", lambda _hub, _plug_id: (hub.query_one("SELECT * FROM plugs WHERE id = ?", (plug["id"],)), fake))
    monkeypatch.setattr("wakehub.endpoints.plug_client", lambda _hub, _plug_id: (hub.query_one("SELECT * FROM plugs WHERE id = ?", (plug["id"],)), fake))
    status = client.get(f"/api/v1/plugs/{plug['id']}/status").json()
    assert status["channels"][0]["white"] == 80
    assert status["power_w"] == 3.25
    body = {"action": "set", "component": "rgbw", "channel": 0, "brightness": 15, "rgb": [9, 8, 7], "white": 12}
    assert client.post(f"/api/v1/plugs/{plug['id']}/power", json=body).status_code == 200
    assert fake.seen[0] == "set"
    server = build_server()
    tool = json.loads(asyncio.run(server.call_tool("plug_status", {"plug_id": plug["id"]})).content[0].text)
    assert tool["channels"][0]["rgb"] == [1, 2, 3]
    asyncio.run(server.call_tool("plug_power", {"plug_id": plug["id"], **body}))
    assert fake.seen[1]["white"] == 12


def test_devices_card_paints_channel_controls(live_server, hub):
    from playwright.sync_api import sync_playwright

    from wakehub.inventory import ui_setup

    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.25"})
    ui_setup(hub, hub.token, "correct horse", client="browser")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 740})
        page.goto(live_server + "/")
        page.fill("#ui-password", "correct horse")
        page.click("button[data-cap=ui_login]")
        page.wait_for_selector("text=Lamp")
        page.evaluate(
            """(plugId) => paintShelly(plugId, {
              label: "Shelly Plus RGBW PM",
              profile: "rgbw",
              controllable: true,
              channels: [{component: "rgbw", id: 0, on: true, brightness: 40, rgb: [10, 20, 30], white: 80, power_w: 3.2}],
              sensors: []
            })""",
            plug["id"],
        )
        card = page.locator("article", has_text="Lamp")
        assert card.get_by_role("button", name="On").count() >= 2
        assert card.locator("input[data-field=rgb]").count() == 1
        assert card.locator("input[data-field=white]").count() == 1
        assert "3.2 W" in card.locator("[data-channel-watts]").inner_text()
        assert page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1")
        browser.close()


def test_plug_power_rejects_bad_fields(client, hub):
    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.26"})
    cases = [
        ({"action": "set", "brightness": True}, "brightness"),
        ({"action": "set", "brightness": 140}, "brightness"),
        ({"action": "set", "rgb": [1, 2]}, "rgb"),
        ({"action": "set", "rgb": [1, True, 3]}, "rgb"),
        ({"action": "set", "white": 300}, "white"),
        ({"action": "set", "ct": 12}, "ct"),
        ({"action": "on", "channel": -1}, "channel"),
        ({"action": "on", "component": "relay"}, "component"),
    ]
    for body, word in cases:
        response = client.post(f"/api/v1/plugs/{plug['id']}/power", json=body)
        assert response.status_code == 400, body
        assert word in response.json()["error"]["message"]


def test_channel_toggle_and_filtered_set():
    seen = []
    lights = {0: True, 1: False}

    def poster(method, path, raw):
        params = json.loads(raw.decode()) if raw else {}
        if path == "/rpc/Shelly.GetDeviceInfo":
            return 200, json.dumps(_info("SNDC-0D4P10WW", "PlusRGBWPM", 2, "light"))
        if path == "/rpc/Shelly.GetConfig":
            return 200, json.dumps({"light:0": {}, "light:1": {}})
        if path == "/rpc/Light.GetStatus":
            return 200, json.dumps({"id": params["id"], "output": lights[params["id"]], "brightness": 40, "apower": 1.0})
        if path == "/rpc/Light.Toggle":
            seen.append(("toggle", params["id"]))
            lights[params["id"]] = not lights[params["id"]]
            return 200, "null"
        return 404, "{}"

    client = ShellyClient("10.9.9.27", poster=poster)
    status = client.status()
    assert status["on"] is True
    assert status["channels"][1]["on"] is False
    client.apply("toggle", channel=1, component="light")
    assert seen == [("toggle", 1)]
    assert lights[1] is True

    seen.clear()

    def rgb_poster(method, path, raw):
        params = json.loads(raw.decode()) if raw else {}
        if path == "/rpc/Shelly.GetDeviceInfo":
            return 200, json.dumps(_info("SPDC-0D5PE16EU", "ProRGBWWPM", 2, "rgbcct"))
        if path == "/rpc/Shelly.GetConfig":
            return 200, json.dumps({"rgb:0": {}, "cct:0": {}})
        if path == "/rpc/RGB.GetStatus":
            return 200, json.dumps({"id": 0, "output": True, "brightness": 20, "rgb": [1, 2, 3], "apower": 1.1})
        if path == "/rpc/CCT.GetStatus":
            return 200, json.dumps({"id": 0, "output": True, "brightness": 30, "ct": 4000, "apower": 0.8})
        if path == "/rpc/CCT.GetConfig":
            return 200, json.dumps({"id": 0, "ct_range": [2700, 6500]})
        if path.endswith(".Set"):
            seen.append((path, params))
            return 200, "null"
        return 404, "{}"

    rgb = ShellyClient("10.9.9.28", poster=rgb_poster)
    rgb.apply("set", ct=4200)
    assert seen == [("/rpc/CCT.Set", {"id": 0, "ct": 4200})]
    seen.clear()
    rgb.apply("set", rgb=[9, 8, 7])
    assert seen == [("/rpc/RGB.Set", {"id": 0, "rgb": [9, 8, 7]})]


def test_channel_toggle_confirm_uses_that_channel(hub, monkeypatch):
    from wakehub.errors import ConfirmationRequired
    from wakehub.power import plug_power

    plug = add_plug(hub, {"name": "Strip", "kind": "shelly", "host": "10.9.9.29"})

    class Fake:
        def status(self):
            return {
                "on": True,
                "channels": [
                    {"component": "light", "id": 0, "on": True},
                    {"component": "light", "id": 1, "on": False},
                ],
            }

        def apply(self, action, **kwargs):
            self.seen = (action, kwargs)
            return {"on": True, "action": action}

        def firmware(self):
            return {"firmware": "1.0", "firmware_id": "x"}

    fake = Fake()
    monkeypatch.setattr("wakehub.power.plug_client", lambda _hub, _plug_id: (hub.query_one("SELECT * FROM plugs WHERE id = ?", (plug["id"],)), fake))
    plug_power(hub, plug["id"], "toggle", confirm=False, source="test", channel=1, component="light")
    assert fake.seen[0] == "toggle"
    try:
        plug_power(hub, plug["id"], "toggle", confirm=False, source="test", channel=0, component="light")
    except ConfirmationRequired:
        pass
    else:
        raise AssertionError("turning off light 0 skipped confirm")


def test_plug_status_does_not_identify_again(hub, monkeypatch):
    from wakehub.power import plug_status

    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.30"})
    calls = {"identify": 0}

    class Fake:
        def status(self):
            return {"on": False, "power_w": 0, "model": "SNDC-0D4P10WW", "profile": "rgbw", "generation": 2, "label": "Shelly Plus RGBW PM", "channels": [], "sensors": []}

        def identify(self):
            calls["identify"] += 1
            return {}

        def firmware(self):
            return {"firmware": "1.4.0", "firmware_id": "build-1"}

    fake = Fake()
    monkeypatch.setattr("wakehub.power.plug_client", lambda *_args, **_kwargs: (hub.query_one("SELECT * FROM plugs WHERE id = ?", (plug["id"],)), fake))
    monkeypatch.setattr("wakehub.endpoints.plug_client", lambda *_args, **_kwargs: (hub.query_one("SELECT * FROM plugs WHERE id = ?", (plug["id"],)), fake))
    status = plug_status(hub, plug["id"])
    assert calls["identify"] == 0
    assert status["label"] == "Shelly Plus RGBW PM"
    stored = hub.query_one("SELECT shelly_label, shelly_profile FROM plugs WHERE id = ?", (plug["id"],))
    assert stored["shelly_label"] == "Shelly Plus RGBW PM"
    assert stored["shelly_profile"] == "rgbw"
