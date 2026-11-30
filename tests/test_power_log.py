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
        page.wait_for_selector("#power-history[open]")
        page.wait_for_selector("#power-history-rows >> text=12.5")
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


def test_live_watts_are_on_the_plug_list_status_and_mcp(client, hub, monkeypatch):
    import asyncio

    from wakehub.mcp_server import build_server

    plug = add_plug(hub, {"name": "Lamp", "kind": "kasa", "host": "10.9.9.7"})

    class FakePlug:
        def status(self):
            return {"on": True, "power_w": 18.4}

    monkeypatch.setattr("wakehub.power.plug_client", lambda _hub, _plug_id: (hub.query_one("SELECT * FROM plugs WHERE id = ?", (plug["id"],)), FakePlug()))
    status = client.get(f"/api/v1/plugs/{plug['id']}/status").json()
    assert status["power_w"] == 18.4
    assert status["power_w_at"].endswith("+00:00")
    listed = client.get("/api/v1/plugs").json()[0]
    assert listed["power_w"] == 18.4
    assert listed["power_w_at"] == status["power_w_at"]
    server = build_server()
    tool_status = json.loads(asyncio.run(server.call_tool("plug_status", {"plug_id": plug["id"]})).content[0].text)
    listed_tool = asyncio.run(server.call_tool("list_plugs", {}))
    rows = []
    for block in listed_tool.content:
        if not getattr(block, "text", None):
            continue
        parsed = json.loads(block.text)
        rows.extend(parsed if isinstance(parsed, list) else [parsed])
    assert tool_status["power_w"] == 18.4
    assert tool_status["power_w_at"].endswith("+00:00")
    assert rows[0]["power_w"] == 18.4
    assert rows[0]["power_w_at"] == tool_status["power_w_at"]


def test_power_log_says_when_the_page_is_incomplete(client, hub):
    import asyncio

    from wakehub.mcp_server import build_server

    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.3"})
    for index, day in enumerate(("20", "21", "22")):
        note_power(hub, "plug", plug["id"], None, index + 1, when=f"2026-11-{day}T00:01:00+00:00")
    params = {"since": "2026-11-20T00:00:00+00:00", "until": "2026-11-23T00:00:00+00:00", "limit": 2}
    body = client.get(f"/api/v1/plugs/{plug['id']}/power-log", params=params).json()
    assert body["points_total"] == 3
    assert len(body["points"]) == 2
    assert body["has_more"] is True
    server = build_server()
    tool = json.loads(asyncio.run(server.call_tool("plug_power_log", {"plug_id": plug["id"], **params})).content[0].text)
    assert tool["points_total"] == body["points_total"]
    assert tool["has_more"] is True
    assert tool["points"] == body["points"]


def test_newest_page_starts_at_the_recent_end(client, hub):
    import asyncio
    from datetime import datetime, timedelta, timezone

    from wakehub.mcp_server import build_server

    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.11"})
    newest = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
    fine = 2016
    hub.write_many(
        [
            (
                """
                INSERT INTO power_buckets (source_kind, source_id, device_id, bucket_start, power_w, high_w, samples)
                VALUES ('plug', ?, NULL, ?, ?, ?, 1)
                """,
                (plug["id"], (newest - timedelta(minutes=5 * (fine - 1 - index))).isoformat(), 0.5 if index == 0 else 880.5 if index == fine - 1 else float(index), float(index)),
            )
            for index in range(fine)
        ]
    )
    hub.write_many(
        [
            (
                """
                INSERT INTO power_buckets (source_kind, source_id, device_id, bucket_start, power_w, high_w, samples)
                VALUES ('plug', ?, NULL, ?, ?, ?, 1)
                """,
                (plug["id"], (newest - timedelta(days=8, minutes=5 * index)).isoformat(), 3000 + index, 3000 + index),
            )
            for index in range(40)
        ]
    )
    hub.write_many(
        [
            (
                """
                INSERT INTO power_rollups (source_kind, source_id, device_id, window_start, window_hours, mean_w, high_w, samples)
                VALUES ('plug', ?, NULL, ?, 3, ?, ?, 4)
                """,
                (plug["id"], (newest - timedelta(days=20)).isoformat(), 66, 66),
            ),
            (
                """
                INSERT INTO power_rollups (source_kind, source_id, device_id, window_start, window_hours, mean_w, high_w, samples)
                VALUES ('plug', ?, NULL, ?, 3, ?, ?, 4)
                """,
                (plug["id"], (newest - timedelta(hours=1)).isoformat(), 77, 77),
            ),
        ]
    )
    server = build_server()
    until = newest + timedelta(minutes=5)

    def page(since, offset):
        params = {"since": since.isoformat(), "until": until.isoformat(), "limit": 2000, "offset": offset, "newest": True}
        body = client.get(f"/api/v1/plugs/{plug['id']}/power-log", params=params).json()
        tool = json.loads(asyncio.run(server.call_tool("plug_power_log", {"plug_id": plug["id"], **params})).content[0].text)
        assert tool["points"] == body["points"]
        assert tool["rollups"] == body["rollups"]
        assert tool["has_more"] is body["has_more"]
        assert tool["points_total"] == body["points_total"]
        assert tool["rollups_total"] == body["rollups_total"]
        return body

    week = page(newest - timedelta(days=7), 0)
    assert week["points_total"] == fine
    assert week["points"][-1]["mean_w"] == 880.5
    assert week["points"][0]["at"] < week["points"][-1]["at"]
    assert all(point["mean_w"] != 0.5 for point in week["points"])
    assert [row["high_w"] for row in week["rollups"]] == [77]
    assert week["has_more"] is True
    older = page(newest - timedelta(days=7), 2000)
    assert any(point["mean_w"] == 0.5 for point in older["points"])
    assert older["points"][-1]["at"] < week["points"][0]["at"]
    assert older["rollups"] == []
    assert older["has_more"] is False
    wide = page(newest - timedelta(days=90), 0)
    assert wide["points_total"] == fine + 40
    assert wide["points"][-1]["mean_w"] == 880.5
    assert [row["high_w"] for row in wide["rollups"]] == [66, 77]
    assert wide["has_more"] is True
    rest = page(newest - timedelta(days=90), 2000)
    assert any(point["mean_w"] == 0.5 for point in rest["points"])
    assert any(point["mean_w"] >= 3000 for point in rest["points"])
    assert rest["points"][-1]["at"] < wide["points"][0]["at"]
    assert rest["has_more"] is False
    oldest_first = client.get(
        f"/api/v1/plugs/{plug['id']}/power-log",
        params={"since": (newest - timedelta(days=7)).isoformat(), "until": until.isoformat(), "limit": 2000},
    ).json()
    assert oldest_first["points"][0]["mean_w"] == 0.5
    assert all(point["mean_w"] != 880.5 for point in oldest_first["points"])


def test_history_table_escapes_readings():
    from pathlib import Path

    source = Path("src/wakehub/web/static/power.js").read_text()
    assert "escapeHtml(point.mean_w)" in source
    assert "escapeHtml(point.high_w)" in source


def test_devices_card_shows_live_watts_and_history(live_server, hub):
    from pathlib import Path

    from playwright.sync_api import sync_playwright

    from wakehub.inventory import ui_setup
    from wakehub.metrics import remember_live_watts

    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.8"})
    add_plug(hub, {"name": "Spare", "kind": "kasa", "host": "10.9.9.12"})
    remember_live_watts(hub, plug["id"], 18.4)
    note_power(hub, "plug", plug["id"], None, 12.5, when="2026-11-20T00:01:00+00:00")
    note_power(hub, "plug", plug["id"], None, 40, when="2020-01-01T00:10:00+00:00")
    roll_power(hub)
    from wakehub.inventory import add_device

    computer = add_device(hub, {"name": "Office PC", "mac": "02:00:00:00:00:71", "host": "10.9.9.1"})
    linked = add_plug(hub, {"name": "Hall lamp", "kind": "shelly", "host": "10.9.9.2", "device_id": computer["id"]})
    remember_live_watts(hub, linked["id"], 7.5)
    record(hub, "plug", linked["id"], computer["id"], [("power_w", 7.5, "W")])
    ui_setup(hub, hub.token, "correct horse", client="browser")
    shots = Path("/opt/cursor/artifacts")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(live_server + "/")
        page.fill("#ui-password", "correct horse")
        page.click("button[data-cap=ui_login]")
        page.wait_for_selector("text=18.4 W")
        card = page.locator("article", has_text="Lamp")
        assert card.locator(".live-watts").inner_text() == "18.4 W"
        assert "as of" in card.locator(".live-watts-at").inner_text()
        assert card.locator(".live-watts-at").inner_text().endswith("UTC")
        spare = page.locator("article", has_text="Spare")
        assert spare.locator(".live-watts").is_hidden()
        computer = page.locator("article", has_text="Office PC")
        assert computer.locator(".live-watts").inner_text() == "7.5 W"
        assert computer.get_by_role("button", name="History").count() == 1
        if shots.is_dir():
            card.screenshot(path=str(shots / "live-watts.png"))
        page.route("**/api/v1/plugs/*/status", lambda route: route.fulfill(status=500, content_type="application/json", body="{}"))
        page.evaluate("() => pollStatus(true)")
        page.wait_for_selector("text=last read failed")
        assert card.locator(".live-watts").inner_text() == "18.4 W"
        assert spare.locator(".live-watts").is_hidden()
        page.unroute("**/api/v1/plugs/*/status")
        page.route(
            "**/api/v1/plugs/*/status",
            lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body='{"on": true, "power_w": 21.5, "power_w_at": "2026-11-30T15:04:00+00:00"}',
            ),
        )
        card.get_by_role("button", name="Status").click()
        page.wait_for_selector("text=21.5 W")
        assert "15:04:00 UTC" in card.locator(".live-watts-at").inner_text()
        page.unroute("**/api/v1/plugs/*/status")
        computer.get_by_role("button", name="History").click()
        page.wait_for_selector("#power-history[open]")
        page.wait_for_selector("#power-history-title >> text=Hall lamp power")
        page.locator("#power-history-form button").click()
        page.wait_for_selector("#power-history[open]", state="hidden")
        card.get_by_role("button", name="History").click()
        page.wait_for_selector("#power-history[open]")
        page.evaluate("() => pollStatus(true)")
        assert page.locator("#power-history").evaluate("el => el.open")
        page.wait_for_selector("text=12.5")
        page.wait_for_selector("text=5 min")
        page.select_option("#power-range", "older")
        page.wait_for_selector("#power-history-rows >> text=3 h")
        page.wait_for_selector("#power-history-rows >> text=40")
        if shots.is_dir():
            page.locator("#power-history").screenshot(path=str(shots / "power-history.png"))
        browser.close()


def test_history_modal_opens_on_the_newest_rows(live_server, hub):
    from datetime import datetime, timedelta, timezone

    from playwright.sync_api import sync_playwright

    from wakehub.inventory import ui_setup

    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.13"})
    newest = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=2)
    fine = 2016
    hub.write_many(
        [
            (
                """
                INSERT INTO power_buckets (source_kind, source_id, device_id, bucket_start, power_w, high_w, samples)
                VALUES ('plug', ?, NULL, ?, ?, ?, 1)
                """,
                (plug["id"], (newest - timedelta(minutes=5 * (fine - 1 - index))).isoformat(), 0.5 if index == 0 else 880.5 if index == fine - 1 else float(index), float(index)),
            )
            for index in range(fine)
        ]
    )
    ui_setup(hub, hub.token, "correct horse", client="browser")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 700})
        page.goto(live_server + "/")
        page.fill("#ui-password", "correct horse")
        page.click("button[data-cap=ui_login]")
        page.wait_for_selector("text=Lamp")
        assert page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1")
        page.locator("#device-grid").get_by_role("button", name="History").click()
        page.wait_for_selector("#power-history[open]")
        page.wait_for_selector("#power-history-rows >> text=880.5")
        assert "0.5" not in page.locator("#power-history-rows").inner_text().split()
        assert page.evaluate(
            """() => {
              const box = document.getElementById("power-history").getBoundingClientRect();
              return document.documentElement.scrollWidth <= window.innerWidth + 1 && box.left >= -1 && box.right <= window.innerWidth + 1;
            }"""
        )
        page.locator("#power-history-more").click()
        page.wait_for_selector("#power-history-rows >> text=0.5")
        page.mouse.click(4, 4)
        page.wait_for_selector("#power-history[open]", state="hidden")
        browser.close()


def test_missing_firmware_is_explicit(hub):
    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.5"})
    assert plug["firmware_status"] == "unread"
    remember_firmware(hub, plug["id"], {"firmware": "", "firmware_id": ""})
    row = hub.query_one("SELECT firmware_status FROM plugs WHERE id = ?", (plug["id"],))
    assert row["firmware_status"] == "missing"
