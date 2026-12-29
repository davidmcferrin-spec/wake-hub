"""Electrical samples. The poller is best-effort and never raises into the API."""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from wakehub.errors import WakeHubError
from wakehub.hub import Hub
from wakehub.inventory import utcnow

log = logging.getLogger("wakehub.metrics")


def record(hub: Hub, source_kind: str, source_id: int, device_id: int | None, samples: list[tuple[str, float, str]]) -> None:
    now = utcnow()
    kept = [(metric, value, unit) for metric, value, unit in samples if value is not None]
    if not hub.space_ok():
        return
    try:
        hub.write_many(
            [
                (
                    """
                    INSERT INTO metric_samples (recorded_at, source_kind, source_id, device_id, metric, value, unit)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (now, source_kind, source_id, device_id, metric, float(value), unit),
                )
                for metric, value, unit in kept
            ]
        )
    except Exception as exc:
        from wakehub.disk import is_full_error

        if is_full_error(exc) or (isinstance(exc, WakeHubError) and "disk is full" in str(exc)):
            hub.pause_logging()
            return
        raise
    for metric, value, _unit in kept:
        if metric == "power_w":
            note_power(hub, source_kind, source_id, device_id, float(value), when=now)


def query_metrics(
    hub: Hub,
    *,
    source_kind: str | None = None,
    source_id: int | None = None,
    device_id: int | None = None,
    metric: str | None = None,
    limit: int = 400,
) -> list[dict[str, Any]]:
    clauses = []
    params: list[Any] = []
    if source_kind:
        clauses.append("source_kind = ?")
        params.append(source_kind)
    if source_id is not None:
        clauses.append("source_id = ?")
        params.append(source_id)
    if device_id is not None:
        clauses.append("device_id = ?")
        params.append(device_id)
    if metric:
        clauses.append("metric = ?")
        params.append(metric)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(limit, 2000)))
    rows = hub.query(
        f"SELECT * FROM metric_samples {where} ORDER BY id DESC LIMIT ?",
        tuple(params),
    )
    return [
        {
            "recorded_at": row["recorded_at"],
            "source_kind": row["source_kind"],
            "source_id": row["source_id"],
            "device_id": row["device_id"],
            "metric": row["metric"],
            "value": row["value"],
            "unit": row["unit"],
        }
        for row in rows
    ]


def device_metrics(hub: Hub, device_id: int, limit: int = 400) -> list[dict[str, Any]]:
    from wakehub.inventory import get_device

    device = get_device(hub, device_id)
    rows = query_metrics(hub, device_id=device_id, limit=limit)
    for method in device["methods"]:
        if method["kind"] == "pdu":
            rows.extend(query_metrics(hub, source_kind="pdu", source_id=method["pdu_id"], limit=limit))
        elif method["kind"] == "plug":
            rows.extend(query_metrics(hub, source_kind="plug", source_id=method["plug_id"], limit=limit))
        elif method["kind"] == "ups":
            rows.extend(query_metrics(hub, source_kind="ups", source_id=method["ups_id"], limit=limit))
        elif method["kind"] == "jetkvm":
            rows.extend(query_metrics(hub, source_kind="jetkvm", source_id=method["jetkvm_id"], limit=limit))
    rows.sort(key=lambda item: item["recorded_at"], reverse=True)
    return rows[:limit]


def power_snapshot(hub: Hub, device: dict[str, Any]) -> dict[str, Any]:
    """One metered source per device. A plug beats DC, which beats a PDU bank, which beats the UPS load."""
    empty = {
        "metered": False,
        "source": None,
        "watts": None,
        "current_a": None,
        "energy_wh": None,
        "recorded_at": None,
        "history": [],
        "message": "No metered source is linked to this device.",
    }
    for kind in ("plug", "jetkvm", "pdu", "ups"):
        method = next((item for item in device.get("methods") or [] if item.get("kind") == kind), None)
        if method is None:
            continue
        reading = _source_reading(hub, kind, method)
        if reading is not None:
            return reading
    return empty


def _source_reading(hub: Hub, kind: str, method: dict[str, Any]) -> dict[str, Any] | None:
    if kind == "plug":
        name = _endpoint_name(hub, "plugs", method["plug_id"])
        return _pack(hub, "plug", method["plug_id"], "Smart plug", name, f"Smart plug {name}")
    if kind == "jetkvm":
        row = hub.query_one("SELECT name, extension FROM jetkvm_endpoints WHERE id = ?", (method["jetkvm_id"],))
        if row is None or row["extension"] != "dc-power":
            return None
        return _pack(hub, "jetkvm", method["jetkvm_id"], "JetKVM DC", row["name"], f"JetKVM {row['name']} DC")
    if kind == "pdu":
        name = _endpoint_name(hub, "pdus", method["pdu_id"])
        outlet = method.get("outlet")
        label = f"PDU {name} bank current" if outlet is None else f"PDU {name} outlet {outlet} (bank current)"
        return _pack(hub, "pdu", method["pdu_id"], "PDU bank", name, label)
    if kind == "ups":
        name = _endpoint_name(hub, "ups_cards", method["ups_id"])
        return _pack(hub, "ups", method["ups_id"], "UPS load", name, f"UPS {name} load")
    return None


def _endpoint_name(hub: Hub, table: str, item_id: int) -> str:
    row = hub.query_one(f"SELECT name FROM {table} WHERE id = ?", (item_id,))
    return row["name"] if row else str(item_id)


def _pack(hub: Hub, kind: str, source_id: int, source_kind_label: str, name: str, label: str) -> dict[str, Any]:
    raw = _history(hub, kind, source_id)
    latest = raw[-1] if raw else {}
    history = raw
    rollups: list[dict[str, Any]] = []
    if kind == "plug":
        fine, rollups = plug_series(hub, source_id)
        if fine:
            history = fine
    reported = bool(raw or history)
    packed = {
        "metered": True,
        "source": {"kind": kind, "id": source_id, "name": name, "label": label, "kind_label": source_kind_label},
        "watts": latest.get("watts"),
        "current_a": latest.get("current_a"),
        "energy_wh": latest.get("energy_wh"),
        "recorded_at": latest.get("recorded_at"),
        "history": history,
        "rollups": rollups,
        "log_minutes": _fine_minutes(hub),
        "log_hours": _rollup_hours(hub),
        "message": "" if reported else f"{label} has not reported yet.",
    }
    if kind == "plug":
        packed.update(_plug_firmware(hub, source_id))
        packed["sensors"] = live_plug_sensors(hub, source_id)
        packed["temperature_unit"] = _temperature_unit(hub)
    return packed


def _history(hub: Hub, kind: str, source_id: int, limit: int = 24) -> list[dict[str, Any]]:
    rows = query_metrics(hub, source_kind=kind, source_id=source_id, limit=800)
    buckets: dict[str, dict[str, float]] = {}
    order: list[str] = []
    for row in rows:
        stamp = row["recorded_at"]
        if stamp not in buckets:
            if len(order) >= limit:
                continue
            order.append(stamp)
            buckets[stamp] = {}
        buckets[stamp][row["metric"]] = row["value"]
    points = []
    for stamp in reversed(order):
        bucket = buckets[stamp]
        points.append(
            {
                "recorded_at": stamp,
                "watts": _round(bucket.get("power_w")),
                "current_a": _round(_current(kind, bucket)),
                "energy_wh": _round(_energy(bucket)),
            }
        )
    return points


def _current(kind: str, bucket: dict[str, float]) -> float | None:
    if bucket.get("current_a") is not None:
        return bucket["current_a"]
    if kind != "pdu":
        return None
    banks = [value for key, value in bucket.items() if key.startswith("bank") and key.endswith("_amps")]
    if not banks:
        return None
    return sum(banks)


def _energy(bucket: dict[str, float]) -> float | None:
    if bucket.get("energy_wh") is not None:
        return bucket["energy_wh"]
    if bucket.get("energy_kwh") is not None:
        return bucket["energy_kwh"] * 1000
    return None


def _round(value: float | None) -> float | None:
    if value is None:
        return None
    return round(float(value), 3)


def collect_once(hub: Hub) -> int:
    if hub.stopping():
        return 0
    if not hub.space_ok():
        return 0
    written = 0
    written += _collect_pdus(hub)
    if hub.stopping():
        return written
    written += _collect_plugs(hub)
    if hub.stopping():
        return written
    written += _collect_ups(hub)
    if hub.stopping():
        return written
    written += _collect_jetkvm(hub)
    if hub.stopping():
        return written
    try:
        roll_power(hub)
        roll_sensors(hub)
        from wakehub.alerts import evaluate_hub

        evaluate_hub(hub)
        _purge(hub)
    except Exception as exc:
        from wakehub.disk import is_full_error
        from wakehub.errors import WakeHubError

        if is_full_error(exc) or (isinstance(exc, WakeHubError) and "disk is full" in str(exc)):
            hub.pause_logging()
            return written
        raise
    return written


def _collect_pdus(hub: Hub) -> int:
    from wakehub.endpoints import list_pdus, pdu_client

    count = 0
    for pdu in list_pdus(hub):
        try:
            _row, client = pdu_client(hub, pdu["id"])
            try:
                status = client.status()
            finally:
                client.close()
        except Exception as exc:
            log.info("pdu %s metrics skipped: %s", pdu["id"], exc)
            continue
        samples = [(f"bank{index}_amps", amps, "A") for index, amps in enumerate(status.bank_amps, start=1)]
        if status.temperature_c is not None:
            samples.append(("temperature_c", status.temperature_c, "C"))
        record(hub, "pdu", pdu["id"], None, samples)
        count += len(samples)
    return count


def _collect_plugs(hub: Hub) -> int:
    from wakehub.endpoints import list_plugs, plug_client

    count = 0
    for plug in list_plugs(hub):
        try:
            _row, client = plug_client(hub, plug["id"])
            status = client.status()
        except Exception as exc:
            log.info("plug %s metrics skipped: %s", plug["id"], exc)
            continue
        samples = []
        for metric, unit in (("power_w", "W"), ("voltage_v", "V"), ("current_a", "A"), ("energy_wh", "Wh"), ("energy_kwh", "kWh")):
            if status.get(metric) is not None:
                samples.append((metric, status[metric], unit))
        record(hub, "plug", plug["id"], plug.get("device_id"), samples)
        count += len(samples)
        count += _record_channel_watts(hub, plug, status)
        count += record_plug_sensors(hub, plug, status)
        if status.get("power_w") is not None:
            remember_live_watts(hub, plug["id"], status["power_w"])
        if plug.get("kind") == "shelly":
            _refresh_shelly_firmware(hub, plug["id"], client)
    return count


def channel_source_kind(component: str, channel_id: int) -> str:
    return f"plug_channel:{component}:{int(channel_id)}"


def parse_channel_source(source_kind: str) -> tuple[str, int] | None:
    if not isinstance(source_kind, str) or not source_kind.startswith("plug_channel:"):
        return None
    _prefix, _, rest = source_kind.partition(":")
    component, _, ident = rest.partition(":")
    if not component or ident == "":
        return None
    try:
        return component, int(ident)
    except ValueError:
        return None


def _record_channel_watts(hub: Hub, plug: dict, status: dict) -> int:
    written = 0
    for channel in status.get("channels") or []:
        watts = channel.get("power_w")
        component = channel.get("component")
        ident = channel.get("id")
        if watts is None or not component or ident is None:
            continue
        note_power(hub, channel_source_kind(str(component), int(ident)), plug["id"], plug.get("device_id"), float(watts))
        written += 1
    return written


def _collect_ups(hub: Hub) -> int:
    from wakehub.endpoints import list_ups, ups_client

    count = 0
    for card in list_ups(hub):
        try:
            _row, client = ups_client(hub, card["id"])
            status = client.status()
        except Exception as exc:
            log.info("ups %s metrics skipped: %s", card["id"], exc)
            continue
        samples = []
        for metric, unit in (
            ("load_pct", "%"),
            ("capacity_pct", "%"),
            ("runtime_s", "s"),
            ("input_voltage_v", "V"),
            ("output_voltage_v", "V"),
            ("current_a", "A"),
            ("power_w", "W"),
        ):
            if status.get(metric) is not None:
                samples.append((metric, status[metric], unit))
        record(hub, "ups", card["id"], card.get("device_id"), samples)
        count += len(samples)
    return count


def _collect_jetkvm(hub: Hub) -> int:
    from wakehub.power import jetkvm_status

    # A poll opens a WebRTC session. JetKVM keeps one session, so this stays off unless the
    # device is a DC extension and the operator turned polling on for that endpoint.
    count = 0
    for item in hub.query(
        "SELECT id, device_id FROM jetkvm_endpoints WHERE poll_metrics = 1 AND extension = 'dc-power'"
    ):
        try:
            status = jetkvm_status(hub, item["id"])
        except Exception as exc:
            log.info("jetkvm %s metrics skipped: %s", item["id"], exc)
            continue
        dc = status.get("dc") or {}
        samples = []
        for metric, unit in (("voltage_v", "V"), ("current_a", "A"), ("power_w", "W")):
            if dc.get(metric) is not None:
                samples.append((metric, dc[metric], unit))
        if samples:
            record(hub, "jetkvm", item["id"], item["device_id"], samples)
            count += len(samples)
    return count


def _purge(hub: Hub) -> None:
    from wakehub.inventory import public_settings

    days = public_settings(hub)["metrics_retention_days"]
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0).isoformat()
    # 3-hour rollups are kept on purpose. This statement only names metric_samples.
    hub.write_log("DELETE FROM metric_samples WHERE recorded_at < ?", (cutoff,))


def _fine_minutes(hub: Hub) -> int:
    return max(1, int(hub.setting("power_fine_minutes", "5") or 5))


def _fine_days(hub: Hub) -> int:
    return max(1, int(hub.setting("power_fine_days", "90") or 90))


def _rollup_hours(hub: Hub) -> int:
    return max(1, int(hub.setting("power_rollup_hours", "3") or 3))


def _parse_stamp(stamp: str) -> datetime:
    when = datetime.fromisoformat(stamp)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc)


def align_minutes(stamp: str, minutes: int) -> str:
    when = _parse_stamp(stamp).replace(second=0, microsecond=0)
    minute = (when.minute // minutes) * minutes
    return when.replace(minute=minute).isoformat()


def align_hours(stamp: str, hours: int) -> str:
    when = _parse_stamp(stamp).replace(minute=0, second=0, microsecond=0)
    hour = (when.hour // hours) * hours
    return when.replace(hour=hour).isoformat()


def note_power(
    hub: Hub,
    source_kind: str,
    source_id: int,
    device_id: int | None,
    watts: float,
    *,
    when: str | None = None,
    minutes: int | None = None,
) -> None:
    stamp = when or utcnow()
    start = align_minutes(stamp, minutes if minutes is not None else _fine_minutes(hub))
    hub.write_log(
        """
        INSERT INTO power_buckets (source_kind, source_id, device_id, bucket_start, power_w, high_w, samples)
        VALUES (?, ?, ?, ?, ?, ?, 1)
        ON CONFLICT(source_kind, source_id, bucket_start) DO UPDATE SET
            power_w = (power_buckets.power_w * power_buckets.samples + excluded.power_w) / (power_buckets.samples + 1),
            high_w = MAX(power_buckets.high_w, excluded.high_w),
            samples = power_buckets.samples + 1,
            device_id = COALESCE(excluded.device_id, power_buckets.device_id)
        """,
        (source_kind, source_id, device_id, start, float(watts), float(watts)),
    )


def roll_power(hub: Hub, *, now: datetime | None = None) -> int:
    moment = now or datetime.now(timezone.utc)
    cutoff = (moment - timedelta(days=_fine_days(hub))).replace(microsecond=0).isoformat()
    hours = _rollup_hours(hub)
    rows = hub.query(
        "SELECT * FROM power_buckets WHERE bucket_start < ? ORDER BY bucket_start",
        (cutoff,),
    )
    if not rows:
        return 0
    groups: dict[tuple, dict[str, Any]] = {}
    ids: list[int] = []
    for row in rows:
        ids.append(row["id"])
        start = align_hours(row["bucket_start"], hours)
        key = (row["source_kind"], row["source_id"], start)
        slot = groups.get(key)
        if slot is None:
            groups[key] = {
                "device_id": row["device_id"],
                "total": row["power_w"] * row["samples"],
                "count": row["samples"],
                "high": row["high_w"],
            }
            continue
        slot["total"] += row["power_w"] * row["samples"]
        slot["count"] += row["samples"]
        slot["high"] = max(slot["high"], row["high_w"])
        if row["device_id"] is not None:
            slot["device_id"] = row["device_id"]
    with hub.transaction():
        for (kind, source_id, start), slot in groups.items():
            existing = hub.query_one(
                """
                SELECT id, mean_w, high_w, samples FROM power_rollups
                WHERE source_kind = ? AND source_id = ? AND window_start = ? AND window_hours = ?
                """,
                (kind, source_id, start, hours),
            )
            if existing:
                count = existing["samples"] + slot["count"]
                mean = (existing["mean_w"] * existing["samples"] + slot["total"]) / count
                high = max(existing["high_w"], slot["high"])
                hub.write(
                    "UPDATE power_rollups SET mean_w = ?, high_w = ?, samples = ?, device_id = ? WHERE id = ?",
                    (mean, high, count, slot["device_id"], existing["id"]),
                )
            else:
                hub.write(
                    """
                    INSERT INTO power_rollups (source_kind, source_id, device_id, window_start, window_hours, mean_w, high_w, samples)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (kind, source_id, slot["device_id"], start, hours, slot["total"] / slot["count"], slot["high"], slot["count"]),
                )
        marks = ",".join("?" for _ in ids)
        hub.write(f"DELETE FROM power_buckets WHERE id IN ({marks})", tuple(ids))
    return len(ids)


def plug_series(hub: Hub, plug_id: int, *, fine_limit: int = 36, rollup_limit: int = 16) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    fine_rows = hub.query(
        """
        SELECT bucket_start, power_w, high_w FROM power_buckets
        WHERE source_kind = 'plug' AND source_id = ?
        ORDER BY bucket_start DESC LIMIT ?
        """,
        (plug_id, fine_limit),
    )
    roll_rows = hub.query(
        """
        SELECT window_start, window_hours, mean_w, high_w FROM power_rollups
        WHERE source_kind = 'plug' AND source_id = ?
        ORDER BY window_start DESC LIMIT ?
        """,
        (plug_id, rollup_limit),
    )
    fine = [
        {
            "recorded_at": row["bucket_start"],
            "watts": _round(row["power_w"]),
            "high_w": _round(row["high_w"]),
            "span": "fine",
            "current_a": None,
            "energy_wh": None,
        }
        for row in reversed(fine_rows)
    ]
    rollups = [
        {
            "at": row["window_start"],
            "mean_w": _round(row["mean_w"]),
            "high_w": _round(row["high_w"]),
            "hours": row["window_hours"],
        }
        for row in reversed(roll_rows)
    ]
    return fine, rollups


def _utc_bound(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    try:
        return _parse_stamp(value).isoformat()
    except ValueError:
        raise WakeHubError("since and until must be UTC times") from None


def _series_page(hub: Hub, sql_head: str, params: list[Any], *, newest_first: bool, limit: int, offset: int) -> list[Any]:
    order = "DESC" if newest_first else "ASC"
    rows = hub.query(f"{sql_head} ORDER BY at {order} LIMIT ? OFFSET ?", tuple([*params, limit, offset]))
    if newest_first:
        return list(reversed(rows))
    return rows


def power_log(
    hub: Hub,
    source_kind: str,
    source_id: int,
    *,
    since: str | None = None,
    until: str | None = None,
    limit: int = 2000,
    offset: int = 0,
    newest: bool = False,
) -> dict[str, Any]:
    # A 90-day 5-minute log is far past one page. newest reads from the recent end so the first page is not the start of the window.
    limit = max(1, min(int(limit), 30000))
    offset = max(0, int(offset))
    start = _utc_bound(since)
    end = _utc_bound(until)
    newest_first = bool(newest) or (start is None and end is None)
    fine_where = ["source_kind = ?", "source_id = ?"]
    roll_where = ["source_kind = ?", "source_id = ?"]
    fine_params: list[Any] = [source_kind, source_id]
    roll_params: list[Any] = [source_kind, source_id]
    if start:
        fine_where.append("bucket_start >= ?")
        roll_where.append("window_start >= ?")
        fine_params.append(start)
        roll_params.append(start)
    if end:
        fine_where.append("bucket_start < ?")
        roll_where.append("window_start < ?")
        fine_params.append(end)
        roll_params.append(end)
    fine_rows = _series_page(
        hub,
        "SELECT bucket_start AS at, power_w, high_w FROM power_buckets WHERE " + " AND ".join(fine_where),
        fine_params,
        newest_first=newest_first,
        limit=limit,
        offset=offset,
    )
    roll_rows = _series_page(
        hub,
        "SELECT window_start AS at, window_hours, mean_w, high_w FROM power_rollups WHERE " + " AND ".join(roll_where),
        roll_params,
        newest_first=newest_first,
        limit=limit,
        offset=offset,
    )
    points = [
        {"at": row["at"], "mean_w": _round(row["power_w"]), "high_w": _round(row["high_w"])}
        for row in fine_rows
    ]
    rollups = [
        {"at": row["at"], "mean_w": _round(row["mean_w"]), "high_w": _round(row["high_w"]), "hours": row["window_hours"]}
        for row in roll_rows
    ]
    points_total = _series_count(hub, "power_buckets", fine_where, fine_params)
    rollups_total = _series_count(hub, "power_rollups", roll_where, roll_params)
    payload = {
        "source_kind": source_kind,
        "source_id": source_id,
        "timezone": "UTC",
        "since": start,
        "until": end,
        "minutes": _fine_minutes(hub),
        "days": _fine_days(hub),
        "hours": _rollup_hours(hub),
        "points": points,
        "rollups": rollups,
        "points_total": points_total,
        "rollups_total": rollups_total,
        "has_more": offset + len(points) < points_total or offset + len(rollups) < rollups_total,
    }
    if source_kind == "plug":
        payload["channels"] = _plug_channel_logs(
            hub,
            source_id,
            since=since,
            until=until,
            limit=limit,
            offset=offset,
            newest=newest,
        )
        payload["sensors"] = _plug_sensor_logs(
            hub,
            source_id,
            since=since,
            until=until,
            limit=limit,
            offset=offset,
            newest=newest,
        )
        payload["temperature_unit"] = _temperature_unit(hub)
    return payload


def _plug_channel_logs(
    hub: Hub,
    plug_id: int,
    *,
    since: str | None,
    until: str | None,
    limit: int,
    offset: int,
    newest: bool,
) -> list[dict[str, Any]]:
    kinds = [
        row["source_kind"]
        for row in hub.query(
            """
            SELECT source_kind FROM power_buckets WHERE source_id = ? AND source_kind LIKE 'plug_channel:%'
            UNION
            SELECT source_kind FROM power_rollups WHERE source_id = ? AND source_kind LIKE 'plug_channel:%'
            ORDER BY source_kind
            """,
            (plug_id, plug_id),
        )
    ]
    series = []
    for kind in kinds:
        parsed = parse_channel_source(kind)
        if parsed is None:
            continue
        component, ident = parsed
        log = power_log(hub, kind, plug_id, since=since, until=until, limit=limit, offset=offset, newest=newest)
        series.append(
            {
                "component": component,
                "id": ident,
                "points": log["points"],
                "rollups": log["rollups"],
                "points_total": log["points_total"],
                "rollups_total": log["rollups_total"],
                "has_more": log["has_more"],
            }
        )
    return series


def _series_count(hub: Hub, table: str, where: list[str], params: list[Any]) -> int:
    row = hub.query_one(
        f"SELECT COUNT(*) AS total FROM {table} WHERE " + " AND ".join(where),
        tuple(params),
    )
    return int(row["total"] if row else 0)


def card_power_log(hub: Hub, plug_id: int) -> dict[str, Any]:
    fine, rollups = plug_series(hub, plug_id)
    return {
        "timezone": "UTC",
        "minutes": _fine_minutes(hub),
        "hours": _rollup_hours(hub),
        "points": [{"at": point["recorded_at"], "mean_w": point["watts"], "high_w": point["high_w"]} for point in fine],
        "rollups": rollups,
    }


def _plug_firmware(hub: Hub, plug_id: int) -> dict[str, Any]:
    row = hub.query_one("SELECT kind, firmware, firmware_id, firmware_status FROM plugs WHERE id = ?", (plug_id,))
    if row is None or row["kind"] != "shelly":
        return {}
    return {
        "firmware": row["firmware"] or "",
        "firmware_id": row["firmware_id"] or "",
        "firmware_status": row["firmware_status"] or "unread",
    }


def remember_live_watts(hub: Hub, plug_id: int, watts: float) -> None:
    hub.write_log(
        "UPDATE plugs SET live_watts = ?, live_watts_at = ? WHERE id = ?",
        (float(watts), utcnow(), plug_id),
    )


def remember_firmware(hub: Hub, plug_id: int, reported: dict[str, str] | None) -> None:
    now = utcnow()
    if reported is None:
        row = hub.query_one("SELECT firmware_status, firmware_at FROM plugs WHERE id = ?", (plug_id,))
        if row is None or row["firmware_at"]:
            return
        hub.write_log(
            "UPDATE plugs SET firmware_status = 'error', firmware_at = ? WHERE id = ?",
            (now, plug_id),
        )
        return
    version = reported.get("firmware") or ""
    build = reported.get("firmware_id") or ""
    status = "reported" if version or build else "missing"
    hub.write_log(
        "UPDATE plugs SET firmware = ?, firmware_id = ?, firmware_status = ?, firmware_at = ? WHERE id = ?",
        (version, build, status, now, plug_id),
    )


def _refresh_shelly_firmware(hub: Hub, plug_id: int, client) -> None:
    try:
        reported = client.firmware()
    except Exception as exc:
        log.info("plug %s firmware skipped: %s", plug_id, type(exc).__name__)
        remember_firmware(hub, plug_id, None)
        return
    remember_firmware(hub, plug_id, reported)


def backfill_power_buckets(hub: Hub) -> None:
    if hub.setting("power_buckets_backfill") == "1":
        return
    minutes = _fine_minutes(hub)
    rows = hub.query(
        """
        SELECT recorded_at, source_kind, source_id, device_id, value
        FROM metric_samples WHERE metric = 'power_w'
        ORDER BY recorded_at, id
        """
    )
    grouped: dict[tuple, dict[str, Any]] = {}
    for row in rows:
        start = align_minutes(row["recorded_at"], minutes)
        key = (row["source_kind"], row["source_id"], start)
        slot = grouped.get(key)
        if slot is None:
            grouped[key] = {"device_id": row["device_id"], "total": row["value"], "count": 1, "high": row["value"]}
            continue
        slot["total"] += row["value"]
        slot["count"] += 1
        slot["high"] = max(slot["high"], row["value"])
        if row["device_id"] is not None:
            slot["device_id"] = row["device_id"]
    statements = [
        (
            """
            INSERT OR IGNORE INTO power_buckets (source_kind, source_id, device_id, bucket_start, power_w, high_w, samples)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (kind, source_id, slot["device_id"], start, slot["total"] / slot["count"], slot["high"], slot["count"]),
        )
        for (kind, source_id, start), slot in grouped.items()
    ]
    with hub.transaction():
        # A bucket that is already stored stays. Raw samples cannot rebuild the 31-90 day log.
        if statements:
            hub.write_many(statements)
        hub.write(
            "INSERT INTO settings (key, value) VALUES ('power_buckets_backfill', '1') "
            "ON CONFLICT(key) DO UPDATE SET value = '1'"
        )


def sensor_source_kind(component: str, sensor_id: int) -> str:
    return f"plug_sensor:{component}:{int(sensor_id)}"


def parse_sensor_source(source_kind: str) -> tuple[str, int] | None:
    if not isinstance(source_kind, str) or not source_kind.startswith("plug_sensor:"):
        return None
    _prefix, _, rest = source_kind.partition(":")
    component, _, ident = rest.partition(":")
    if not component or ident == "":
        return None
    try:
        return component, int(ident)
    except ValueError:
        return None


def sensor_key(component: str, sensor_id: int) -> str:
    return f"{component}:{int(sensor_id)}"


def _temperature_unit(hub: Hub) -> str:
    from wakehub.inventory import public_settings

    return public_settings(hub)["temperature_unit"]


def _json_object(raw) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def note_sensor(
    hub: Hub,
    source_kind: str,
    source_id: int,
    device_id: int | None,
    metric: str,
    value: float,
    *,
    when: str | None = None,
    minutes: int | None = None,
) -> None:
    stamp = when or utcnow()
    start = align_minutes(stamp, minutes if minutes is not None else _fine_minutes(hub))
    hub.write_log(
        """
        INSERT INTO sensor_buckets (source_kind, source_id, device_id, metric, bucket_start, min_v, mean_v, max_v, samples)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
        ON CONFLICT(source_kind, source_id, metric, bucket_start) DO UPDATE SET
            min_v = MIN(sensor_buckets.min_v, excluded.min_v),
            mean_v = (sensor_buckets.mean_v * sensor_buckets.samples + excluded.mean_v) / (sensor_buckets.samples + 1),
            max_v = MAX(sensor_buckets.max_v, excluded.max_v),
            samples = sensor_buckets.samples + 1,
            device_id = COALESCE(excluded.device_id, sensor_buckets.device_id)
        """,
        (source_kind, source_id, device_id, metric, start, float(value), float(value), float(value)),
    )


def roll_sensors(hub: Hub, *, now: datetime | None = None) -> int:
    moment = now or datetime.now(timezone.utc)
    cutoff = (moment - timedelta(days=_fine_days(hub))).replace(microsecond=0).isoformat()
    hours = _rollup_hours(hub)
    rows = hub.query(
        "SELECT * FROM sensor_buckets WHERE bucket_start < ? ORDER BY bucket_start",
        (cutoff,),
    )
    if not rows:
        return 0
    groups: dict[tuple, dict[str, Any]] = {}
    ids: list[int] = []
    for row in rows:
        ids.append(row["id"])
        start = align_hours(row["bucket_start"], hours)
        key = (row["source_kind"], row["source_id"], row["metric"], start)
        slot = groups.get(key)
        if slot is None:
            groups[key] = {
                "device_id": row["device_id"],
                "total": row["mean_v"] * row["samples"],
                "count": row["samples"],
                "low": row["min_v"],
                "high": row["max_v"],
            }
            continue
        slot["total"] += row["mean_v"] * row["samples"]
        slot["count"] += row["samples"]
        slot["low"] = min(slot["low"], row["min_v"])
        slot["high"] = max(slot["high"], row["max_v"])
        if row["device_id"] is not None:
            slot["device_id"] = row["device_id"]
    with hub.transaction():
        for (kind, source_id, metric, start), slot in groups.items():
            existing = hub.query_one(
                """
                SELECT id, min_v, mean_v, max_v, samples FROM sensor_rollups
                WHERE source_kind = ? AND source_id = ? AND metric = ? AND window_start = ? AND window_hours = ?
                """,
                (kind, source_id, metric, start, hours),
            )
            if existing:
                count = existing["samples"] + slot["count"]
                mean = (existing["mean_v"] * existing["samples"] + slot["total"]) / count
                hub.write_log(
                    "UPDATE sensor_rollups SET min_v = ?, mean_v = ?, max_v = ?, samples = ?, device_id = ? WHERE id = ?",
                    (min(existing["min_v"], slot["low"]), mean, max(existing["max_v"], slot["high"]), count, slot["device_id"], existing["id"]),
                )
            else:
                hub.write_log(
                    """
                    INSERT INTO sensor_rollups (source_kind, source_id, device_id, metric, window_start, window_hours, min_v, mean_v, max_v, samples)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (kind, source_id, slot["device_id"], metric, start, hours, slot["low"], slot["total"] / slot["count"], slot["high"], slot["count"]),
                )
        marks = ",".join("?" for _ in ids)
        hub.write_log(f"DELETE FROM sensor_buckets WHERE id IN ({marks})", tuple(ids))
    return len(ids)


def record_plug_sensors(hub: Hub, plug: dict, status: dict) -> int:
    if not hub.space_ok():
        return 0
    written = 0
    now = utcnow()
    live = _json_object(plug.get("live_sensors"))
    stored = hub.query_one("SELECT live_sensors, device_id FROM plugs WHERE id = ?", (plug["id"],))
    if stored:
        live = _json_object(stored["live_sensors"])
        device_id = stored["device_id"]
    else:
        device_id = plug.get("device_id")
    samples = []
    for sensor in status.get("sensors") or []:
        component = sensor.get("component")
        ident = sensor.get("id")
        if component not in {"temperature", "humidity"} or ident is None:
            continue
        key = sensor_key(str(component), int(ident))
        metric = "temperature_c" if component == "temperature" else "humidity"
        unit = "C" if component == "temperature" else "%"
        value = sensor.get(metric)
        if value is None:
            continue
        kind = sensor_source_kind(str(component), int(ident))
        samples.append((kind, metric, float(value), unit))
        note_sensor(hub, kind, plug["id"], device_id, metric, float(value), when=now)
        live[key] = {metric: float(value), "at": now, "component": component, "id": int(ident)}
        written += 1
    if samples:
        try:
            hub.write_many(
                [
                    (
                        """
                        INSERT INTO metric_samples (recorded_at, source_kind, source_id, device_id, metric, value, unit)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (now, kind, plug["id"], device_id, metric, value, unit),
                    )
                    for kind, metric, value, unit in samples
                ]
            )
        except Exception as exc:
            from wakehub.disk import is_full_error

            if is_full_error(exc) or (isinstance(exc, WakeHubError) and "disk is full" in str(exc)):
                hub.pause_logging()
                return 0
            raise
    hub.write_log("UPDATE plugs SET live_sensors = ? WHERE id = ?", (json.dumps(live), plug["id"]))
    return written


def remember_live_sensors(hub: Hub, plug_id: int, sensors: list[dict]) -> None:
    row = hub.query_one("SELECT live_sensors FROM plugs WHERE id = ?", (plug_id,))
    live = _json_object(row["live_sensors"] if row else {})
    now = utcnow()
    for sensor in sensors or []:
        component = sensor.get("component")
        ident = sensor.get("id")
        if component not in {"temperature", "humidity"} or ident is None:
            continue
        metric = "temperature_c" if component == "temperature" else "humidity"
        value = sensor.get(metric)
        if value is None:
            continue
        live[sensor_key(str(component), int(ident))] = {
            metric: float(value),
            "at": now,
            "component": component,
            "id": int(ident),
        }
    hub.write_log("UPDATE plugs SET live_sensors = ? WHERE id = ?", (json.dumps(live), plug_id))


def live_plug_sensors(hub: Hub, plug_id: int) -> list[dict[str, Any]]:
    row = hub.query_one("SELECT sensor_names, live_sensors FROM plugs WHERE id = ?", (plug_id,))
    if row is None:
        return []
    names = _json_object(row["sensor_names"])
    live = _json_object(row["live_sensors"])
    unit = _temperature_unit(hub)
    sensors = []
    for key, reading in live.items():
        if not isinstance(reading, dict):
            continue
        component = reading.get("component") or str(key).split(":")[0]
        ident = reading.get("id")
        if ident is None and ":" in str(key):
            try:
                ident = int(str(key).split(":", 1)[1])
            except ValueError:
                continue
        sensors.append(_present_sensor(hub, component, ident, reading, names.get(key) or "", unit))
    sensors.sort(key=lambda item: (str(item.get("component")), int(item.get("id") or 0)))
    return sensors


def enrich_plug_sensors(hub: Hub, plug_id: int, status: dict[str, Any]) -> dict[str, Any]:
    row = hub.query_one("SELECT sensor_names, live_sensors FROM plugs WHERE id = ?", (plug_id,))
    names = _json_object(row["sensor_names"] if row else {})
    live = _json_object(row["live_sensors"] if row else {})
    unit = _temperature_unit(hub)
    stale_after = _stale_after(hub)
    now = datetime.now(timezone.utc)
    enriched = []
    seen = set()
    for sensor in status.get("sensors") or []:
        component = sensor.get("component")
        ident = sensor.get("id")
        if component is None or ident is None:
            enriched.append(sensor)
            continue
        key = sensor_key(str(component), int(ident))
        seen.add(key)
        current = dict(sensor)
        metric = "temperature_c" if component == "temperature" else "humidity" if component == "humidity" else None
        last = live.get(key) if isinstance(live.get(key), dict) else {}
        if metric and current.get(metric) is None and last.get(metric) is not None:
            current[metric] = last.get(metric)
            current["recorded_at"] = last.get("at")
        elif metric and current.get(metric) is not None:
            current["recorded_at"] = utcnow()
        elif metric:
            current["recorded_at"] = last.get("at")
        current["name"] = names.get(key) or ""
        current["temperature_unit"] = unit
        if current.get("temperature_c") is not None:
            current["temperature"] = _display_temperature(current["temperature_c"], unit)
        if current.get("recorded_at"):
            current["age_seconds"] = max(0, int((now - _parse_stamp(current["recorded_at"])).total_seconds()))
            current["stale"] = current["age_seconds"] >= stale_after
        elif metric:
            current["stale"] = True
        enriched.append(current)
    for key, reading in live.items():
        if key in seen or not isinstance(reading, dict):
            continue
        component = reading.get("component") or str(key).split(":")[0]
        ident = reading.get("id")
        enriched.append(_present_sensor(hub, component, ident, reading, names.get(key) or "", unit))
    status["sensors"] = enriched
    status["temperature_unit"] = unit
    status["sensor_names"] = names
    return status


def _stale_after(hub: Hub) -> int:
    try:
        from wakehub.alerts import alert_settings

        return int(alert_settings(hub)["alert_stale_seconds"])
    except Exception:
        return 1800


def _present_sensor(hub: Hub, component, ident, reading: dict, name: str, unit: str) -> dict[str, Any]:
    row = {
        "component": component,
        "id": ident,
        "name": name,
        "temperature_unit": unit,
        "recorded_at": reading.get("at"),
        "stale": True,
    }
    if reading.get("temperature_c") is not None:
        row["temperature_c"] = reading["temperature_c"]
        row["temperature"] = _display_temperature(reading["temperature_c"], unit)
    if reading.get("humidity") is not None:
        row["humidity"] = reading["humidity"]
    if row.get("recorded_at"):
        row["age_seconds"] = max(0, int((datetime.now(timezone.utc) - _parse_stamp(row["recorded_at"])).total_seconds()))
        row["stale"] = row["age_seconds"] >= _stale_after(hub)
    return row


def _display_temperature(celsius: float, unit: str) -> float:
    if unit == "F":
        return round(float(celsius) * 9 / 5 + 32, 1)
    return round(float(celsius), 1)


def _plug_sensor_logs(
    hub: Hub,
    plug_id: int,
    *,
    since: str | None,
    until: str | None,
    limit: int,
    offset: int,
    newest: bool,
) -> list[dict[str, Any]]:
    kinds = [
        (row["source_kind"], row["metric"])
        for row in hub.query(
            """
            SELECT source_kind, metric FROM sensor_buckets WHERE source_id = ?
            UNION
            SELECT source_kind, metric FROM sensor_rollups WHERE source_id = ?
            ORDER BY source_kind, metric
            """,
            (plug_id, plug_id),
        )
    ]
    names = {}
    stored = hub.query_one("SELECT sensor_names FROM plugs WHERE id = ?", (plug_id,))
    if stored:
        names = _json_object(stored["sensor_names"])
    series = []
    for kind, metric in kinds:
        parsed = parse_sensor_source(kind)
        if parsed is None:
            continue
        component, ident = parsed
        log = sensor_log(hub, kind, plug_id, metric, since=since, until=until, limit=limit, offset=offset, newest=newest)
        series.append(
            {
                "component": component,
                "id": ident,
                "name": names.get(sensor_key(component, ident)) or "",
                "metric": metric,
                "unit": "C" if metric == "temperature_c" else "%",
                "points": log["points"],
                "rollups": log["rollups"],
                "points_total": log["points_total"],
                "rollups_total": log["rollups_total"],
                "has_more": log["has_more"],
            }
        )
    return series


def sensor_log(
    hub: Hub,
    source_kind: str,
    source_id: int,
    metric: str,
    *,
    since: str | None = None,
    until: str | None = None,
    limit: int = 2000,
    offset: int = 0,
    newest: bool = False,
) -> dict[str, Any]:
    limit = max(1, min(int(limit), 30000))
    offset = max(0, int(offset))
    start = _utc_bound(since)
    end = _utc_bound(until)
    newest_first = bool(newest) or (start is None and end is None)
    fine_where = ["source_kind = ?", "source_id = ?", "metric = ?"]
    roll_where = ["source_kind = ?", "source_id = ?", "metric = ?"]
    fine_params: list[Any] = [source_kind, source_id, metric]
    roll_params: list[Any] = [source_kind, source_id, metric]
    if start:
        fine_where.append("bucket_start >= ?")
        roll_where.append("window_start >= ?")
        fine_params.append(start)
        roll_params.append(start)
    if end:
        fine_where.append("bucket_start < ?")
        roll_where.append("window_start < ?")
        fine_params.append(end)
        roll_params.append(end)
    fine_rows = _series_page(
        hub,
        "SELECT bucket_start AS at, min_v, mean_v, max_v FROM sensor_buckets WHERE " + " AND ".join(fine_where),
        fine_params,
        newest_first=newest_first,
        limit=limit,
        offset=offset,
    )
    roll_rows = _series_page(
        hub,
        "SELECT window_start AS at, window_hours, min_v, mean_v, max_v FROM sensor_rollups WHERE " + " AND ".join(roll_where),
        roll_params,
        newest_first=newest_first,
        limit=limit,
        offset=offset,
    )
    points = [{"at": row["at"], "min": _round(row["min_v"]), "mean": _round(row["mean_v"]), "max": _round(row["max_v"])} for row in fine_rows]
    rollups = [
        {"at": row["at"], "min": _round(row["min_v"]), "mean": _round(row["mean_v"]), "max": _round(row["max_v"]), "hours": row["window_hours"]}
        for row in roll_rows
    ]
    points_total = _series_count(hub, "sensor_buckets", fine_where, fine_params)
    rollups_total = _series_count(hub, "sensor_rollups", roll_where, roll_params)
    return {
        "points": points,
        "rollups": rollups,
        "points_total": points_total,
        "rollups_total": rollups_total,
        "has_more": offset + len(points) < points_total or offset + len(rollups) < rollups_total,
    }


def start_poller(hub: Hub) -> threading.Event:
    stop = hub._background_stop

    def loop() -> None:
        while not stop.is_set():
            try:
                if stop.is_set():
                    return
                collect_once(hub)
            except Exception:
                log.exception("metric collection failed")
            if stop.is_set():
                return
            from wakehub.inventory import public_settings

            # Read the interval only while this thread is still meant to run.
            seconds = 60 if stop.is_set() else public_settings(hub)["metrics_poll_seconds"]
            if stop.is_set():
                return
            stop.wait(seconds)

    thread = threading.Thread(target=loop, name="wakehub-metrics", daemon=True)
    hub.track_background(thread)
    thread.start()
    return stop
