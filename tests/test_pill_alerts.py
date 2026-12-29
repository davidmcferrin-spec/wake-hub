"""Pill temperature alerts: delay, hysteresis, stale readings, and surfaces."""

import json
from datetime import datetime, timedelta, timezone

from wakehub.alerts import evaluate_plug, list_alerts
from wakehub.endpoints import add_plug, update_plug
from wakehub.mcp_server import build_server


def _stamp(delta_seconds=0):
    return (datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)).replace(microsecond=0).isoformat()


def _plug(hub, name="Freezer"):
    return add_plug(hub, {"name": name, "kind": "shelly", "host": "10.9.9.50"})


def _live(hub, plug_id, key, value, at):
    hub.write(
        "UPDATE plugs SET live_sensors = ? WHERE id = ?",
        (json.dumps({key: {"temperature_c": value, "at": at, "component": "temperature", "id": int(key.split(":")[1])}}), plug_id),
    )
    return hub.query_one("SELECT id, name, sensor_names, sensor_alerts, live_sensors, alert_pending FROM plugs WHERE id = ?", (plug_id,))


def test_freezer_default_waits_then_clears_with_hysteresis(hub):
    plug = _plug(hub)
    update_plug(hub, plug["id"], {"sensor_names": {"temperature:100": "Garage freezer"}, "sensor_alerts": {"temperature:100": {"role": "freezer", "delay_seconds": 0}}})
    row = _live(hub, plug["id"], "temperature:100", -10.0, _stamp())
    evaluate_plug(hub, row)
    active = list_alerts(hub, active=True)
    assert len(active) == 1
    assert active[0]["kind"] == "high"
    assert "Garage freezer" in active[0]["message"]
    row = _live(hub, plug["id"], "temperature:100", -19.1, _stamp())
    evaluate_plug(hub, row)
    assert list_alerts(hub, active=True) == []
    history = list_alerts(hub, active=False)
    assert history[0]["cleared_at"]


def test_door_opening_does_not_alert_before_the_delay(hub):
    plug = _plug(hub, "Fridge")
    update_plug(hub, plug["id"], {"sensor_alerts": {"temperature:0": {"role": "refrigerator", "delay_seconds": 900}}})
    row = _live(hub, plug["id"], "temperature:0", 8.0, _stamp())
    evaluate_plug(hub, row)
    assert list_alerts(hub, active=True) == []
    pending = json.loads(hub.query_one("SELECT alert_pending FROM plugs WHERE id = ?", (plug["id"],))["alert_pending"])
    assert "temperature:0:high" in pending
    row = _live(hub, plug["id"], "temperature:0", 3.0, _stamp())
    evaluate_plug(hub, row)
    pending = json.loads(hub.query_one("SELECT alert_pending FROM plugs WHERE id = ?", (plug["id"],))["alert_pending"])
    assert "temperature:0:high" not in pending
    assert list_alerts(hub, active=True) == []


def test_stale_reading_is_its_own_alert(hub):
    plug = _plug(hub)
    update_plug(hub, plug["id"], {"sensor_alerts": {"temperature:100": {"role": "freezer"}}})
    row = _live(hub, plug["id"], "temperature:100", -18.0, _stamp(-2000))
    evaluate_plug(hub, row)
    active = list_alerts(hub, active=True)
    assert len(active) == 1
    assert active[0]["kind"] == "stale"
    row = _live(hub, plug["id"], "temperature:100", -18.0, _stamp())
    evaluate_plug(hub, row)
    assert list_alerts(hub, active=True) == []


def test_alerts_are_on_rest_and_mcp(client, hub):
    import asyncio

    plug = _plug(hub)
    update_plug(hub, plug["id"], {"sensor_alerts": {"temperature:100": {"role": "freezer", "high_c": -15, "delay_seconds": 0}}})
    row = _live(hub, plug["id"], "temperature:100", -10.0, _stamp())
    evaluate_plug(hub, row)
    body = client.get("/api/v1/alerts").json()
    history = client.get("/api/v1/alerts/history").json()
    assert body[0]["kind"] == "high"
    assert history[0]["id"] == body[0]["id"]
    server = build_server()
    parsed = json.loads(asyncio.run(server.call_tool("list_alerts", {})).content[0].text)
    tool = parsed if isinstance(parsed, list) else [parsed]
    assert tool[0]["sensor_key"] == "temperature:100"
    settings = client.patch("/api/v1/settings", json={"alert_delay_seconds": 600, "alert_stale_seconds": 1200, "alert_webhook_url": ""}).json()
    assert settings["alert_delay_seconds"] == 600
    patched = client.patch(f"/api/v1/plugs/{plug['id']}", json={"sensor_alerts": {"temperature:100": {"role": "freezer", "high_c": -16, "low_c": -30}}}).json()
    assert patched["sensor_alerts"]["temperature:100"]["high_c"] == -16
