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


def test_low_set_point_waits_for_hysteresis(hub):
    plug = _plug(hub, "Fridge")
    update_plug(hub, plug["id"], {"sensor_alerts": {"temperature:0": {"role": "other", "high_c": None, "low_c": -20, "delay_seconds": 0}}})
    row = _live(hub, plug["id"], "temperature:0", -21.0, _stamp())
    evaluate_plug(hub, row)
    active = list_alerts(hub, active=True)
    assert len(active) == 1
    assert active[0]["kind"] == "low"
    row = _live(hub, plug["id"], "temperature:0", -19.1, _stamp())
    evaluate_plug(hub, row)
    assert list_alerts(hub, active=True)[0]["kind"] == "low"
    row = _live(hub, plug["id"], "temperature:0", -19.0, _stamp())
    evaluate_plug(hub, row)
    assert list_alerts(hub, active=True) == []


def test_removing_a_threshold_clears_the_open_alert(hub):
    plug = _plug(hub)
    update_plug(hub, plug["id"], {"sensor_alerts": {"temperature:100": {"role": "freezer", "delay_seconds": 0}}})
    row = _live(hub, plug["id"], "temperature:100", -10.0, _stamp())
    evaluate_plug(hub, row)
    assert list_alerts(hub, active=True)[0]["kind"] == "high"
    update_plug(hub, plug["id"], {"sensor_alerts": {"temperature:100": {"role": "freezer", "high_c": None, "low_c": None}}})
    row = hub.query_one("SELECT id, name, sensor_names, sensor_alerts, live_sensors, alert_pending FROM plugs WHERE id = ?", (plug["id"],))
    evaluate_plug(hub, row)
    assert list_alerts(hub, active=True) == []


def test_bad_delay_seconds_is_a_400(client, hub):
    plug = _plug(hub)
    for delay in (True, "soon", 1.5):
        response = client.patch(
            f"/api/v1/plugs/{plug['id']}",
            json={"sensor_alerts": {"temperature:100": {"role": "freezer", "delay_seconds": delay}}},
        )
        assert response.status_code == 400, response.text


def test_pending_and_open_alerts_survive_restart(hub):
    from wakehub.hub import Hub

    plug = _plug(hub, "Fridge")
    update_plug(hub, plug["id"], {"sensor_alerts": {"temperature:0": {"role": "refrigerator", "delay_seconds": 900}}})
    row = _live(hub, plug["id"], "temperature:0", 8.0, _stamp())
    evaluate_plug(hub, row)
    pending = json.loads(hub.query_one("SELECT alert_pending FROM plugs WHERE id = ?", (plug["id"],))["alert_pending"])
    assert "temperature:0:high" in pending
    update_plug(hub, plug["id"], {"sensor_alerts": {"temperature:0": {"role": "refrigerator", "delay_seconds": 0}}})
    row = _live(hub, plug["id"], "temperature:0", 8.0, _stamp())
    evaluate_plug(hub, row)
    assert list_alerts(hub, active=True)
    again = Hub.open(hub.settings)
    try:
        stored = json.loads(again.query_one("SELECT alert_pending FROM plugs WHERE id = ?", (plug["id"],))["alert_pending"] or "{}")
        assert list_alerts(again, active=True)[0]["kind"] == "high"
        assert isinstance(stored, dict)
    finally:
        again.close()


def test_webhook_sends_once_and_survives_failure(client, hub, monkeypatch):
    import httpx

    calls = []

    def ok(url, json=None, timeout=None, follow_redirects=True):
        calls.append({"url": url, "event": json["event"], "follow_redirects": follow_redirects})

        class Response:
            status_code = 204

        return Response()

    monkeypatch.setattr("wakehub.alerts.httpx.post", ok)
    saved = client.patch("/api/v1/settings", json={"alert_webhook_url": "http://127.0.0.1:9/hook"})
    assert saved.status_code == 200, saved.text
    plug = _plug(hub)
    update_plug(hub, plug["id"], {"sensor_alerts": {"temperature:100": {"role": "freezer", "delay_seconds": 0}}})
    row = _live(hub, plug["id"], "temperature:100", -10.0, _stamp())
    evaluate_plug(hub, row)
    row = hub.query_one("SELECT id, name, sensor_names, sensor_alerts, live_sensors, alert_pending FROM plugs WHERE id = ?", (plug["id"],))
    evaluate_plug(hub, row)
    assert [item["event"] for item in calls] == ["start"]
    assert calls[0]["follow_redirects"] is False

    def boom(*_args, **_kwargs):
        raise httpx.TimeoutException("webhook timed out")

    monkeypatch.setattr("wakehub.alerts.httpx.post", boom)
    row = _live(hub, plug["id"], "temperature:100", -19.1, _stamp())
    changed = evaluate_plug(hub, row)
    assert changed and changed[0]["cleared_at"]
    assert list_alerts(hub, active=True) == []


def test_webhook_rejects_empty_host_and_metadata(client, monkeypatch):
    import socket

    for url in (
        "http://",
        "http:///no-host",
        "ftp://example.com/hook",
        "http://169.254.169.254/latest",
        "http://[fe80::1]/hook",
        "http://[fd00:ec2::254]/latest",
        "http://metadata.google.internal/",
        "http://metadata.goog/",
    ):
        response = client.patch("/api/v1/settings", json={"alert_webhook_url": url})
        assert response.status_code == 400, url

    def resolves_to_metadata(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port))]

    monkeypatch.setattr("wakehub.alerts.socket.getaddrinfo", resolves_to_metadata)
    response = client.patch("/api/v1/settings", json={"alert_webhook_url": "http://hooks.example/alert"})
    assert response.status_code == 400


def test_remove_plug_deletes_sensor_rows(client, hub):
    from wakehub.metrics import note_sensor, sensor_source_kind

    plug = _plug(hub)
    update_plug(hub, plug["id"], {"sensor_alerts": {"temperature:100": {"role": "freezer", "delay_seconds": 0}}})
    note_sensor(hub, sensor_source_kind("temperature", 100), plug["id"], None, "temperature_c", -18.0, when="2020-01-01T00:01:00+00:00")
    hub.write(
        """
        INSERT INTO sensor_rollups (source_kind, source_id, device_id, metric, window_start, window_hours, min_v, mean_v, max_v, samples)
        VALUES (?, ?, NULL, 'temperature_c', '2020-01-01T00:00:00+00:00', 3, -18, -18, -18, 1)
        """,
        (sensor_source_kind("temperature", 100), plug["id"]),
    )
    row = _live(hub, plug["id"], "temperature:100", -10.0, _stamp())
    evaluate_plug(hub, row)
    assert hub.query("SELECT id FROM sensor_alerts WHERE plug_id = ?", (plug["id"],))
    gone = client.delete(f"/api/v1/plugs/{plug['id']}")
    assert gone.status_code == 204
    assert hub.query("SELECT id FROM sensor_alerts WHERE plug_id = ?", (plug["id"],)) == []
    assert hub.query("SELECT id FROM sensor_buckets WHERE source_id = ?", (plug["id"],)) == []
    assert hub.query("SELECT id FROM sensor_rollups WHERE source_id = ?", (plug["id"],)) == []
