"""Pill temperature alerts. Readings stay in Celsius; the UI converts for display."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

import httpx

from wakehub.errors import WakeHubError
from wakehub.hub import Hub
from wakehub.inventory import utcnow

log = logging.getLogger("wakehub.alerts")

# USDA FSIS and FDA: refrigerator 40 F (4 C) or below, freezer 0 F (-18 C) or below.
ROLE_HIGH_C = {"refrigerator": 4.0, "freezer": -18.0}
HYSTERESIS_C = 1.0
ROLES = ("refrigerator", "freezer", "other")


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


def _parse(stamp: str) -> datetime:
    when = datetime.fromisoformat(stamp)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc)


def alert_settings(hub: Hub) -> dict[str, Any]:
    delay = int(hub.setting("alert_delay_seconds", "900") or 900)
    stale = int(hub.setting("alert_stale_seconds", "1800") or 1800)
    return {
        "alert_delay_seconds": max(0, delay),
        "alert_stale_seconds": max(60, stale),
        "alert_webhook_url": hub.setting("alert_webhook_url", "") or "",
        "alert_hysteresis_c": HYSTERESIS_C,
    }


def default_rule(role: str) -> dict[str, Any]:
    role = role if role in ROLES else "other"
    return {
        "role": role,
        "high_c": ROLE_HIGH_C.get(role),
        "low_c": None,
        "delay_seconds": None,
    }


def clean_rules(raw) -> dict[str, dict[str, Any]]:
    if raw is None:
        return {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise WakeHubError("sensor alerts must be an object") from exc
    if not isinstance(raw, dict):
        raise WakeHubError("sensor alerts must be an object")
    cleaned = {}
    for key, value in raw.items():
        if not isinstance(value, dict):
            raise WakeHubError("each sensor alert rule must be an object")
        role = str(value.get("role") or "other")
        if role not in ROLES:
            raise WakeHubError("sensor role must be refrigerator, freezer, or other")
        rule = default_rule(role)
        if value.get("high_c") is not None:
            rule["high_c"] = _temp(value.get("high_c"), "high set point")
        if value.get("low_c") is not None:
            rule["low_c"] = _temp(value.get("low_c"), "low set point")
        if value.get("delay_seconds") is not None:
            delay = int(value["delay_seconds"])
            if delay < 0 or delay > 86400:
                raise WakeHubError("alert delay must be between 0 and 86400 seconds")
            rule["delay_seconds"] = delay
        if rule["high_c"] is not None and rule["low_c"] is not None and rule["low_c"] >= rule["high_c"]:
            raise WakeHubError("the low set point must be below the high set point")
        cleaned[str(key)] = rule
    return cleaned


def _temp(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WakeHubError(f"{label} must be a number in Celsius")
    number = float(value)
    if number < -80 or number > 80:
        raise WakeHubError(f"{label} must be between -80 and 80 Celsius")
    return number


def list_alerts(hub: Hub, *, active: bool = True, limit: int = 200) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 2000))
    if active:
        rows = hub.query(
            """
            SELECT sensor_alerts.*, plugs.name AS plug_name
            FROM sensor_alerts JOIN plugs ON plugs.id = sensor_alerts.plug_id
            WHERE cleared_at IS NULL
            ORDER BY started_at DESC LIMIT ?
            """,
            (limit,),
        )
    else:
        rows = hub.query(
            """
            SELECT sensor_alerts.*, plugs.name AS plug_name
            FROM sensor_alerts JOIN plugs ON plugs.id = sensor_alerts.plug_id
            ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        )
    return [_public(row) for row in rows]


def _public(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "plug_id": row["plug_id"],
        "plug_name": row["plug_name"] if "plug_name" in row.keys() else "",
        "sensor_key": row["sensor_key"],
        "kind": row["kind"],
        "started_at": row["started_at"],
        "cleared_at": row["cleared_at"],
        "reading_c": row["reading_c"],
        "message": row["message"],
        "active": row["cleared_at"] is None,
    }


def evaluate_hub(hub: Hub) -> list[dict[str, Any]]:
    changed = []
    for row in hub.query("SELECT id, name, sensor_names, sensor_alerts, live_sensors, alert_pending FROM plugs"):
        changed.extend(evaluate_plug(hub, row))
    return changed


def evaluate_plug(hub: Hub, row) -> list[dict[str, Any]]:
    settings = alert_settings(hub)
    rules = _json_object(row["sensor_alerts"])
    names = _json_object(row["sensor_names"])
    live = _json_object(row["live_sensors"])
    pending = _json_object(row["alert_pending"])
    now = utcnow()
    moment = _parse(now)
    changed = []
    keys = set(live) | set(rules)
    for key in keys:
        if not str(key).startswith("temperature:"):
            continue
        rule = rules.get(key) or default_rule("other")
        if isinstance(rule, dict) and rule.get("role") in ROLE_HIGH_C and rule.get("high_c") is None:
            rule = {**default_rule(rule["role"]), **{k: v for k, v in rule.items() if v is not None}}
        reading = live.get(key) if isinstance(live.get(key), dict) else {}
        label = names.get(key) or key
        delay = rule.get("delay_seconds")
        if delay is None:
            delay = settings["alert_delay_seconds"]
        stamp = reading.get("at")
        age = None if not stamp else (moment - _parse(stamp)).total_seconds()
        stale = stamp is None or age is None or age >= settings["alert_stale_seconds"]
        changed.extend(_eval_kind(hub, row, key, "stale", stale, None, label, 0, pending, now, clear_when=not stale))
        value = reading.get("temperature_c")
        high = rule.get("high_c")
        low = rule.get("low_c")
        if value is None or stale:
            continue
        if high is not None:
            hot = float(value) > float(high)
            cool = float(value) <= float(high) - HYSTERESIS_C
            changed.extend(_eval_kind(hub, row, key, "high", hot, float(value), label, delay, pending, now, clear_when=cool))
        if low is not None:
            cold = float(value) < float(low)
            warm = float(value) >= float(low) + HYSTERESIS_C
            changed.extend(_eval_kind(hub, row, key, "low", cold, float(value), label, delay, pending, now, clear_when=warm))
    hub.write("UPDATE plugs SET alert_pending = ? WHERE id = ?", (json.dumps(pending), row["id"]))
    return changed


def _eval_kind(hub, row, key, kind, bad, reading, label, delay, pending, now, *, clear_when) -> list[dict[str, Any]]:
    token = f"{key}:{kind}"
    open_row = hub.query_one(
        "SELECT * FROM sensor_alerts WHERE plug_id = ? AND sensor_key = ? AND kind = ? AND cleared_at IS NULL",
        (row["id"], key, kind),
    )
    changed = []
    if open_row:
        pending.pop(token, None)
        if clear_when:
            hub.write(
                "UPDATE sensor_alerts SET cleared_at = ?, reading_c = ? WHERE id = ?",
                (now, reading, open_row["id"]),
            )
            alert = _public({**dict(open_row), "cleared_at": now, "reading_c": reading, "plug_name": row["name"]})
            _notify(hub, "clear", alert)
            changed.append(alert)
        return changed
    if not bad:
        pending.pop(token, None)
        return changed
    started = pending.get(token)
    if not started:
        pending[token] = now
        started = now
    waited = (_parse(now) - _parse(started)).total_seconds()
    if waited < delay:
        return changed
    message = _message(kind, label, reading)
    alert_id = hub.write(
        """
        INSERT INTO sensor_alerts (plug_id, sensor_key, kind, started_at, reading_c, message)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (row["id"], key, kind, now, reading, message),
    )
    pending.pop(token, None)
    alert = {
        "id": alert_id,
        "plug_id": row["id"],
        "plug_name": row["name"],
        "sensor_key": key,
        "kind": kind,
        "started_at": now,
        "cleared_at": None,
        "reading_c": reading,
        "message": message,
        "active": True,
    }
    _notify(hub, "start", alert)
    changed.append(alert)
    return changed


def _message(kind: str, label: str, reading: float | None) -> str:
    if kind == "stale":
        return f"{label} stopped reporting"
    if kind == "high":
        return f"{label} stayed above its high set point ({reading} C)"
    return f"{label} stayed below its low set point ({reading} C)"


def _notify(hub: Hub, event: str, alert: dict[str, Any]) -> None:
    url = alert_settings(hub)["alert_webhook_url"]
    if not url:
        return
    try:
        httpx.post(url, json={"event": event, "alert": alert}, timeout=3)
    except httpx.HTTPError as exc:
        log.info("alert webhook skipped: %s", type(exc).__name__)
