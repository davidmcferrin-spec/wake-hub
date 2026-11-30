"""Shelly power log: 5-minute buckets, 3-hour rollups, and firmware text."""

import json

from wakehub.clients.shelly import ShellyClient, parse_firmware, parse_shelly_info
from wakehub.endpoints import add_plug
from wakehub.metrics import (
    _purge,
    backfill_power_buckets,
    note_power,
    power_log,
    query_metrics,
    record,
    remember_firmware,
    roll_power,
)


def test_five_minute_bucket_keeps_mean_and_high(hub):
    note_power(hub, "plug", 1, None, 10, when="2026-06-01T00:01:00+00:00")
    note_power(hub, "plug", 1, None, 30, when="2026-06-01T00:04:30+00:00")
    note_power(hub, "plug", 1, None, 5, when="2026-06-01T00:06:00+00:00")
    rows = hub.query("SELECT bucket_start, power_w, high_w, samples FROM power_buckets ORDER BY bucket_start")
    assert len(rows) == 2
    assert rows[0]["bucket_start"].startswith("2026-06-01T00:00:00")
    assert rows[0]["power_w"] == 20
    assert rows[0]["high_w"] == 30
    assert rows[0]["samples"] == 2
    assert rows[1]["bucket_start"].startswith("2026-06-01T00:05:00")
    assert rows[1]["power_w"] == 5
    assert rows[1]["high_w"] == 5


def test_old_buckets_roll_into_three_hour_mean_and_high(hub):
    note_power(hub, "plug", 4, None, 10, when="2020-01-01T00:01:00+00:00")
    note_power(hub, "plug", 4, None, 30, when="2020-01-01T00:04:00+00:00")
    note_power(hub, "plug", 4, None, 10, when="2020-01-01T01:00:00+00:00")
    assert roll_power(hub) == 2
    assert hub.query("SELECT id FROM power_buckets") == []
    row = hub.query_one("SELECT mean_w, high_w, samples, window_start FROM power_rollups")
    assert row["window_start"].startswith("2020-01-01T00:00:00")
    assert row["high_w"] == 30
    assert row["samples"] == 3
    assert round(row["mean_w"], 3) == round((20 * 2 + 10) / 3, 3)


def test_purge_deletes_raw_samples_and_keeps_rollups(hub):
    hub.write(
        """
        INSERT INTO power_rollups (source_kind, source_id, device_id, window_start, mean_w, high_w, samples)
        VALUES ('plug', 4, NULL, '2019-01-01T00:00:00+00:00', 8, 22, 4)
        """
    )
    hub.write(
        """
        INSERT INTO metric_samples (recorded_at, source_kind, source_id, device_id, metric, value, unit)
        VALUES ('2019-01-01T00:00:00+00:00', 'plug', 4, NULL, 'voltage_v', 120, 'V')
        """
    )
    note_power(hub, "plug", 4, None, 9, when="2026-06-01T12:00:00+00:00")
    _purge(hub)
    assert hub.query_one("SELECT mean_w, high_w FROM power_rollups")["high_w"] == 22
    assert hub.query("SELECT id FROM metric_samples WHERE metric = 'voltage_v'") == []
    assert hub.query_one("SELECT power_w FROM power_buckets")["power_w"] == 9


def test_existing_power_samples_are_copied_and_kept(hub):
    hub.write("DELETE FROM settings WHERE key = 'power_buckets_backfill'")
    hub.write(
        """
        INSERT INTO metric_samples (recorded_at, source_kind, source_id, device_id, metric, value, unit)
        VALUES ('2026-06-01T03:02:00+00:00', 'plug', 8, NULL, 'power_w', 14, 'W'),
               ('2026-06-01T03:02:00+00:00', 'plug', 8, NULL, 'energy_wh', 90, 'Wh')
        """
    )
    backfill_power_buckets(hub)
    bucket = hub.query_one("SELECT power_w, high_w FROM power_buckets WHERE source_id = 8")
    assert bucket["power_w"] == 14
    assert bucket["high_w"] == 14
    assert query_metrics(hub, source_kind="plug", source_id=8, metric="power_w")
    assert query_metrics(hub, source_kind="plug", source_id=8, metric="energy_wh")[0]["value"] == 90
    assert hub.query("SELECT id FROM power_buckets WHERE power_w = 90") == []


def test_energy_is_not_folded_into_the_power_mean(hub):
    record(hub, "plug", 3, None, [("power_w", 12, "W"), ("energy_wh", 400, "Wh"), ("voltage_v", 121, "V")])
    rows = hub.query("SELECT power_w, high_w, samples FROM power_buckets WHERE source_id = 3")
    assert len(rows) == 1
    assert rows[0]["power_w"] == 12
    assert rows[0]["samples"] == 1
    stored = {row["metric"] for row in query_metrics(hub, source_kind="plug", source_id=3)}
    assert stored == {"power_w", "energy_wh", "voltage_v"}


def test_firmware_comes_from_ver_or_device_info():
    page = parse_shelly_info({"model": "S4PL-00116US", "gen": 4, "ver": "1.4.2", "fw_id": "20241001/1.4.2", "mac": "aabb", "auth_en": False})
    assert page["firmware"] == "1.4.2"
    assert page["firmware_id"] == "20241001/1.4.2"
    assert parse_firmware({}) == {"firmware": "", "firmware_id": ""}

    def poster(method, path, _raw):
        if path == "/shelly":
            return 200, json.dumps({"model": "S4PL-00116US", "gen": 4})
        if path == "/rpc/Shelly.GetDeviceInfo":
            return 200, json.dumps({"result": {"ver": "1.4.4", "fw_id": "20250101/1.4.4"}})
        return 404, "{}"

    reported = ShellyClient("10.9.9.9", poster=poster).firmware()
    assert reported == {"firmware": "1.4.4", "firmware_id": "20250101/1.4.4"}


def test_api_and_mcp_return_the_card_log(client, hub):
    import asyncio

    from wakehub.mcp_server import build_server

    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.4"})
    remember_firmware(hub, plug["id"], {"firmware": "1.2.3", "firmware_id": "build-1"})
    note_power(hub, "plug", plug["id"], None, 12.5, when="2026-11-20T00:01:00+00:00")
    note_power(hub, "plug", plug["id"], None, 40, when="2020-01-01T00:10:00+00:00")
    roll_power(hub)
    body = client.get(f"/api/v1/plugs/{plug['id']}/power-log").json()
    server = build_server()
    result = asyncio.run(server.call_tool("plug_power_log", {"plug_id": plug["id"]}))
    tool = json.loads(result.content[0].text)
    assert body["points"] == tool["points"]
    assert body["rollups"] == tool["rollups"]
    assert body["points"][0]["mean_w"] == 12.5
    assert body["points"][0]["high_w"] == 12.5
    assert body["rollups"][0]["mean_w"] == 40
    assert body["rollups"][0]["high_w"] == 40
    listed = client.get("/api/v1/plugs").json()[0]
    assert listed["firmware"] == "1.2.3"
    assert listed["firmware_status"] == "reported"
    assert listed["power_log"]["points"] == body["points"]


def test_devices_card_shows_firmware_and_the_log(live_server, hub):
    from playwright.sync_api import sync_playwright

    from wakehub.inventory import ui_setup

    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.8"})
    remember_firmware(hub, plug["id"], {"firmware": "1.2.3", "firmware_id": "build-1"})
    note_power(hub, "plug", plug["id"], None, 12.5, when="2026-11-20T00:01:00+00:00")
    note_power(hub, "plug", plug["id"], None, 40, when="2020-01-01T00:10:00+00:00")
    roll_power(hub)
    ui_setup(hub, hub.token, "correct horse", client="browser")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(live_server + "/")
        page.fill("#ui-password", "correct horse")
        page.click("button[data-cap=ui_login]")
        page.wait_for_selector("text=Firmware 1.2.3")
        page.wait_for_selector("text=5 min")
        page.wait_for_selector("text=3 h mean 40 W · high 40 W")
        page.click("button[data-cap=plug_power_log]")
        page.wait_for_selector("text=Power log 12.5 W")
        browser.close()


def test_backfill_keeps_existing_buckets_and_does_not_duplicate(hub):
    hub._write_setting("power_fine_minutes", "15")
    hub.write("DELETE FROM settings WHERE key = 'power_buckets_backfill'")
    hub.write(
        """
        INSERT INTO power_buckets (source_kind, source_id, device_id, bucket_start, power_w, high_w, samples)
        VALUES ('plug', 2, NULL, '2026-11-20T00:00:00+00:00', 99, 99, 4)
        """
    )
    hub.write(
        """
        INSERT INTO metric_samples (recorded_at, source_kind, source_id, device_id, metric, value, unit)
        VALUES ('2026-11-20T00:07:00+00:00', 'plug', 2, NULL, 'power_w', 4, 'W'),
               ('2026-11-20T00:20:00+00:00', 'plug', 2, NULL, 'power_w', 8, 'W')
        """
    )
    backfill_power_buckets(hub)
    rows = hub.query("SELECT bucket_start, power_w FROM power_buckets WHERE source_id = 2 ORDER BY bucket_start")
    assert [(row["bucket_start"], row["power_w"]) for row in rows] == [
        ("2026-11-20T00:00:00+00:00", 99),
        ("2026-11-20T00:15:00+00:00", 8),
    ]
    hub.write("DELETE FROM settings WHERE key = 'power_buckets_backfill'")
    backfill_power_buckets(hub)
    again = hub.query("SELECT bucket_start, power_w FROM power_buckets WHERE source_id = 2 ORDER BY bucket_start")
    assert [(row["bucket_start"], row["power_w"]) for row in again] == [(row["bucket_start"], row["power_w"]) for row in rows]


def test_changing_rollup_hours_keeps_older_windows(hub):
    hub.write(
        """
        INSERT INTO power_rollups (source_kind, source_id, device_id, window_start, window_hours, mean_w, high_w, samples)
        VALUES ('plug', 6, NULL, '2020-01-01T03:00:00+00:00', 3, 7, 9, 2)
        """
    )
    hub._write_setting("power_rollup_hours", "6")
    note_power(hub, "plug", 6, None, 11, when="2020-01-01T03:10:00+00:00")
    roll_power(hub)
    old = hub.query_one("SELECT mean_w, high_w FROM power_rollups WHERE source_id = 6 AND window_hours = 3")
    assert old["mean_w"] == 7
    assert old["high_w"] == 9
    new = hub.query_one("SELECT window_start, mean_w FROM power_rollups WHERE source_id = 6 AND window_hours = 6")
    assert new["window_start"].startswith("2020-01-01T00:00:00")
    assert new["mean_w"] == 11


def test_power_log_can_read_past_the_newest_page(client, hub):
    import asyncio
    from datetime import datetime, timedelta, timezone

    from wakehub.mcp_server import build_server

    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.6"})
    base = datetime(2026, 11, 1, tzinfo=timezone.utc)
    hub.write_many(
        [
            (
                """
                INSERT INTO power_buckets (source_kind, source_id, device_id, bucket_start, power_w, high_w, samples)
                VALUES ('plug', ?, NULL, ?, ?, ?, 1)
                """,
                (plug["id"], (base + timedelta(minutes=5 * index)).isoformat(), float(index), float(index)),
            )
            for index in range(2001)
        ]
    )
    hub.write(
        """
        INSERT INTO power_rollups (source_kind, source_id, device_id, window_start, window_hours, mean_w, high_w, samples)
        VALUES ('plug', ?, NULL, '2018-06-01T00:00:00+00:00', 3, 4, 50, 8)
        """,
        (plug["id"],),
    )
    listed = next(item for item in client.get("/api/v1/plugs").json() if item["id"] == plug["id"])
    assert len(listed["power_log"]["points"]) <= 36
    newest = client.get(f"/api/v1/plugs/{plug['id']}/power-log", params={"limit": 2000}).json()
    assert 0 not in {point["mean_w"] for point in newest["points"]}
    window = {
        "since": base.isoformat(),
        "until": (base + timedelta(minutes=10)).isoformat(),
        "limit": 10,
    }
    body = client.get(f"/api/v1/plugs/{plug['id']}/power-log", params=window).json()
    assert body["timezone"] == "UTC"
    assert body["points"][0]["mean_w"] == 0
    old = client.get(
        f"/api/v1/plugs/{plug['id']}/power-log",
        params={"since": "2018-06-01T00:00:00+00:00", "until": "2018-06-02T00:00:00+00:00"},
    ).json()
    assert old["rollups"][0]["high_w"] == 50
    assert old["rollups"][0]["hours"] == 3
    server = build_server()
    result = asyncio.run(server.call_tool("plug_power_log", {"plug_id": plug["id"], **window}))
    assert json.loads(result.content[0].text)["points"] == body["points"]
    rolled = asyncio.run(
        server.call_tool(
            "plug_power_log",
            {"plug_id": plug["id"], "since": "2018-06-01T00:00:00+00:00", "until": "2018-06-02T00:00:00+00:00"},
        )
    )
    assert json.loads(rolled.content[0].text)["rollups"] == old["rollups"]


def test_missing_firmware_is_explicit(hub):
    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.5"})
    assert plug["firmware_status"] == "unread"
    remember_firmware(hub, plug["id"], {"firmware": "", "firmware_id": ""})
    row = hub.query_one("SELECT firmware_status FROM plugs WHERE id = ?", (plug["id"],))
    assert row["firmware_status"] == "missing"
