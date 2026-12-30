"""Stored PDU, AMT, JetKVM, plug and UPS endpoints. Passwords stay encrypted."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from wakehub.clients.amt import AmtClient
from wakehub.clients.jetkvm import JetKvmClient
from wakehub.clients.kasa import KasaClient
from wakehub.clients.shelly import ShellyClient
from wakehub.clients.roku import RokuClient
from wakehub.clients.samsung import SamsungClient
from wakehub.clients.synaccess import SynaccessClient
from wakehub.clients.ups import PysnmpTransport, UpsClient
from wakehub.credentials import remember_profile
from wakehub.crypto import decrypt, encrypt
from wakehub.errors import NotFound, UpstreamError, WakeHubError
from wakehub.identity import assert_available, bind_identity
from wakehub.tags import canonical_tags
from wakehub.hub import Hub
from wakehub.inventory import host_for_url, utcnow, validate_host

TABLES = {
    "pdu": "pdus",
    "amt": "amt_endpoints",
    "jetkvm": "jetkvm_endpoints",
    "plug": "plugs",
    "ups": "ups_cards",
    "roku": "rokus",
    "samsung": "samsung_tvs",
    "android_tv": "android_tvs",
}


def _secret(hub: Hub, value: str | None) -> str | None:
    if value is None or value == "":
        return None
    return encrypt(hub.cipher, value)


def _plain(hub: Hub, token: str | None) -> str:
    if not token:
        return ""
    return decrypt(hub.cipher, token)


def _row(hub: Hub, kind: str, item_id: int):
    row = hub.query_one(f"SELECT * FROM {TABLES[kind]} WHERE id = ?", (item_id,))
    if row is None:
        raise NotFound(f"{kind} {item_id} was not found")
    return row


def _stored_tags(row) -> list[str]:
    return json.loads(row["tags"] or "[]")


def _apply_tags(hub: Hub, table: str, item_id: int, payload: dict[str, Any]) -> None:
    if "tags" not in payload or payload["tags"] is None:
        return
    with hub.transaction():
        cleaned = canonical_tags(hub, payload["tags"])
        hub.write(f"UPDATE {table} SET tags = ? WHERE id = ?", (json.dumps(cleaned), item_id))


def _stamp(fields: dict[str, Any]) -> dict[str, Any]:
    now = utcnow()
    fields["created_at"] = now
    fields["updated_at"] = now
    return fields


def _outlet_record(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "pdu_id": row["pdu_id"],
        "number": row["number"],
        "name": row["name"],
        "tags": json.loads(row["tags"] or "[]"),
    }


def list_outlet_records(hub: Hub, pdu_id: int | None = None) -> list[dict[str, Any]]:
    if pdu_id is None:
        rows = hub.query("SELECT * FROM pdu_outlets ORDER BY pdu_id, number")
    else:
        rows = hub.query("SELECT * FROM pdu_outlets WHERE pdu_id = ? ORDER BY number", (pdu_id,))
    return [_outlet_record(row) for row in rows]


def public_pdu(row, hub: Hub | None = None) -> dict[str, Any]:
    outlets = list_outlet_records(hub, row["id"]) if hub is not None else []
    return {
        "id": row["id"],
        "name": row["name"],
        "host": row["host"],
        "port": row["port"],
        "use_tls": bool(row["use_tls"]),
        "insecure_tls": bool(row["insecure_tls"]),
        "username": row["username"],
        "password_set": bool(row["password_enc"]),
        "outlet_names": json.loads(row["outlet_names"] or "{}"),
        "device_outlet_names": json.loads(row["device_outlet_names"] or "{}"),
        "outlet_names_error": row["outlet_names_error"] if "outlet_names_error" in row.keys() else "",
        "outlets": outlets,
        "credential_profile_id": row["credential_profile_id"],
        "tags": _stored_tags(row),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def public_amt(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "host": row["host"],
        "port": row["port"],
        "use_tls": bool(row["use_tls"]),
        "insecure_tls": bool(row["insecure_tls"]),
        "username": row["username"],
        "password_set": bool(row["password_enc"]),
        "credential_profile_id": row["credential_profile_id"],
        "device_id": row["device_id"],
        "tags": _stored_tags(row),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def public_jetkvm(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "host": row["host"],
        "port": row["port"],
        "use_tls": bool(row["use_tls"]),
        "insecure_tls": bool(row["insecure_tls"]),
        "username": row["username"] or "",
        "password_set": bool(row["password_enc"]),
        "credential_profile_id": row["credential_profile_id"],
        "extension": row["extension"] or "",
        "poll_metrics": bool(row["poll_metrics"]),
        "device_id": row["device_id"],
        "console_url": _console(row),
        "tags": _stored_tags(row),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def public_plug(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "kind": row["kind"],
        "host": row["host"],
        "port": row["port"],
        "username": row["username"],
        "password_set": bool(row["password_enc"]),
        "insecure_tls": bool(row["insecure_tls"]),
        "protocol": row["protocol"],
        "switch_id": row["switch_id"],
        "credential_profile_id": row["credential_profile_id"],
        "device_id": row["device_id"],
        "tags": _stored_tags(row),
        "firmware": row["firmware"] or "",
        "firmware_id": row["firmware_id"] or "",
        "firmware_status": (row["firmware_status"] or "unread") if row["kind"] == "shelly" else "",
        "power_w": row["live_watts"],
        "power_w_at": row["live_watts_at"],
        "shelly_model": row["shelly_model"] or "",
        "shelly_profile": row["shelly_profile"] or "",
        "shelly_gen": row["shelly_gen"],
        "shelly_label": row["shelly_label"] or "",
        "sensor_names": _plug_json(row, "sensor_names"),
        "sensor_alerts": _plug_json(row, "sensor_alerts"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _plug_json(row, key: str) -> dict:
    try:
        raw = row[key]
    except (KeyError, IndexError):
        return {}
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def present_plug(hub: Hub, row) -> dict[str, Any]:
    from wakehub.metrics import card_power_log, live_plug_sensors

    item = public_plug(row)
    item["power_log"] = card_power_log(hub, row["id"])
    item["sensors"] = live_plug_sensors(hub, row["id"])
    from wakehub.alerts import list_alerts

    item["alerts"] = [alert for alert in list_alerts(hub, active=True) if alert["plug_id"] == row["id"]]
    return item


def public_ups(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "host": row["host"],
        "port": row["port"],
        "snmp_version": row["snmp_version"],
        "community_set": bool(row["community_enc"]),
        "v3_user": row["v3_user"],
        "v3_auth_proto": row["v3_auth_proto"],
        "v3_auth_set": bool(row["v3_auth_enc"]),
        "v3_priv_proto": row["v3_priv_proto"],
        "v3_priv_set": bool(row["v3_priv_enc"]),
        "credential_profile_id": row["credential_profile_id"],
        "device_id": row["device_id"],
        "tags": _stored_tags(row),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _console(row) -> str:
    scheme = "https" if row["use_tls"] else "http"
    return f"{scheme}://{host_for_url(row['host'])}:{row['port']}/"


def _updated_host(payload: dict[str, Any], current) -> str:
    raw = payload.get("host")
    if raw is None or str(raw).strip() == "":
        return current["host"]
    return validate_host(str(raw))


def _jet_extension(value: str | None) -> str:
    text = (value or "").strip()
    if text not in {"", "atx-power", "dc-power"}:
        raise WakeHubError("JetKVM extension must be atx-power, dc-power, or empty")
    return text


def _require_host(payload: dict[str, Any]) -> str:
    host = (payload.get("host") or "").strip()
    if not host:
        raise WakeHubError("host is required")
    return validate_host(host)


def _require_name(payload: dict[str, Any]) -> str:
    name = (payload.get("name") or "").strip()
    if not name:
        raise WakeHubError("name is required")
    return name


def list_pdus(hub: Hub) -> list[dict[str, Any]]:
    return [public_pdu(row, hub) for row in hub.query("SELECT * FROM pdus ORDER BY name COLLATE NOCASE")]


def add_pdu(hub: Hub, payload: dict[str, Any]) -> dict[str, Any]:
    fields = _stamp(
        {
            "name": _require_name(payload),
            "host": _require_host(payload),
            "port": int(payload.get("port") or 80),
            "use_tls": 1 if payload.get("use_tls") else 0,
            "insecure_tls": 1 if payload.get("insecure_tls") else 0,
            "username": payload.get("username") or "admin",
            "password_enc": _secret(hub, payload.get("password")),
            "outlet_names": json.dumps(payload.get("outlet_names") or {}),
        }
    )
    assert_available(hub, "pdu", fields["host"])
    item_id = hub.write(
        """
        INSERT INTO pdus (name, host, port, use_tls, insecure_tls, username, password_enc, outlet_names, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        tuple(fields[key] for key in ("name", "host", "port", "use_tls", "insecure_tls", "username", "password_enc", "outlet_names", "created_at", "updated_at")),
    )
    bind_identity(hub, "pdu", item_id, fields["host"])
    remember_profile(hub, "pdus", item_id, payload)
    _apply_tags(hub, "pdus", item_id, payload)

    def _read_names() -> None:
        try:
            # A dead address must not sit on hub.lock. This runs after the save commits.
            refresh_pdu_outlet_names(hub, item_id, timeout=4)
        except Exception:
            pass

    hub.after_commit(_read_names)
    return public_pdu(_row(hub, "pdu", item_id), hub)


def update_pdu(hub: Hub, pdu_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    current = _row(hub, "pdu", pdu_id)
    password = current["password_enc"]
    if "password" in payload:
        password = _secret(hub, payload.get("password"))
    names = payload.get("outlet_names")
    host = _updated_host(payload, current)
    assert_available(hub, "pdu", host, exclude_id=pdu_id)
    hub.write(
        """
        UPDATE pdus SET name=?, host=?, port=?, use_tls=?, insecure_tls=?, username=?, password_enc=?, outlet_names=?, updated_at=?
        WHERE id=?
        """,
        (
            payload.get("name") or current["name"],
            host,
            int(payload.get("port") if payload.get("port") is not None else current["port"]),
            int(payload["use_tls"]) if "use_tls" in payload else current["use_tls"],
            int(payload["insecure_tls"]) if "insecure_tls" in payload else current["insecure_tls"],
            payload.get("username") if payload.get("username") is not None else current["username"],
            password,
            json.dumps(names) if names is not None else current["outlet_names"],
            utcnow(),
            pdu_id,
        ),
    )
    bind_identity(hub, "pdu", pdu_id, host)
    remember_profile(hub, "pdus", pdu_id, payload)
    _apply_tags(hub, "pdus", pdu_id, payload)
    return public_pdu(_row(hub, "pdu", pdu_id), hub)


def outlet_labels(row) -> dict[int, str]:
    # A name typed in Wake Hub replaces the name read from the PDU.
    merged: dict[int, str] = {}
    for raw in (row["device_outlet_names"], row["outlet_names"]):
        for key, value in json.loads(raw or "{}").items():
            if value is None or not str(value).strip():
                continue
            merged[int(key)] = str(value)
    return merged


def sync_pdu_outlets(hub: Hub, pdu_id: int, count: int, names: dict[int, str], *, apply_device: bool = True) -> None:
    current = {row["number"]: row for row in hub.query("SELECT * FROM pdu_outlets WHERE pdu_id = ?", (pdu_id,))}
    row = _row(hub, "pdu", pdu_id)
    user = {}
    for key, value in json.loads(row["outlet_names"] or "{}").items():
        if value is not None and str(value).strip():
            user[int(key)] = str(value).strip()
    previous = {int(key): str(value) for key, value in json.loads(row["device_outlet_names"] or "{}").items() if value}
    for number in range(1, max(int(count or 0), max(names) if names else 0, 0) + 1):
        existing = current.get(number)
        device_name = names.get(number) or ""
        if device_name.lower() in {"0", "1", "on", "off", "true", "false"} or _device_placeholder(device_name, number):
            device_name = ""
        kept = ""
        if existing and existing["name"] and not _device_placeholder(existing["name"], number):
            kept = existing["name"]
        if number in user:
            chosen = user[number]
        elif not apply_device and kept:
            chosen = kept
        elif kept and kept not in {"", f"Outlet {number}", previous.get(number, "")}:
            # A name typed in Wake Hub stays when the PDU is read again.
            chosen = kept
        elif device_name:
            chosen = device_name
        elif kept and kept != previous.get(number, ""):
            chosen = kept
        else:
            chosen = f"Outlet {number}"
        if existing is None:
            hub.write(
                "INSERT INTO pdu_outlets (pdu_id, number, name, tags) VALUES (?, ?, ?, '[]')",
                (pdu_id, number, chosen),
            )
        elif chosen and existing["name"] != chosen:
            hub.write("UPDATE pdu_outlets SET name = ? WHERE id = ?", (chosen, existing["id"]))


_NAME_PAGES: dict[int, list[dict[str, object]]] = {}
_STATUS_PAGES: dict[int, list[dict[str, object]]] = {}


def remember_name_pages(pdu_id: int, pages: list[dict[str, object]]) -> None:
    _NAME_PAGES[pdu_id] = pages


def remember_status_pages(pdu_id: int, pages: list[dict[str, object]]) -> None:
    _STATUS_PAGES[pdu_id] = pages


def pdu_name_diagnostics(hub: Hub, pdu_id: int) -> dict[str, Any]:
    from wakehub.clients.synaccess import redact_diagnostics

    row = _row(hub, "pdu", pdu_id)
    username, secret = _resolved_login(hub, row)
    pages = []
    for page in _NAME_PAGES.get(pdu_id, []):
        cleaned = dict(page)
        cleaned["body"] = redact_diagnostics(str(page.get("body") or ""), secret, username)
        pages.append(cleaned)
    status = []
    for page in _STATUS_PAGES.get(pdu_id, []):
        cleaned = dict(page)
        cleaned["body"] = redact_diagnostics(str(page.get("body") or ""), secret, username)
        status.append(cleaned)
    return {"pdu_id": pdu_id, "pages": pages, "status": status}


def refresh_pdu_outlet_names(hub: Hub, pdu_id: int, *, timeout: float | None = None) -> dict[str, Any]:
    _current, client = pdu_client(hub, pdu_id, timeout=timeout)
    names: dict[int, str] = {}
    count = 0
    names_error = ""
    read_ok = True
    try:
        try:
            names = client.read_outlet_names()
        except UpstreamError as exc:
            names_error = str(exc)
            names = {}
            read_ok = False
        count = int(getattr(client, "outlet_count", 0) or 0)
        if not count:
            try:
                count = len(client.status().outlets)
            except Exception:
                count = max(names) if names else 0
    finally:
        remember_name_pages(pdu_id, list(getattr(client, "name_pages", [])))
        client.close()
    if not names and count == 0:
        message = _names_failure(names_error)
        _store_names_error(hub, pdu_id, message)
        raise UpstreamError(message)
    # Sync while device_outlet_names is still the previous read, so a name
    # the user changed is not treated as the device's last name.
    sync_pdu_outlets(hub, pdu_id, count or (max(names) if names else 0), names, apply_device=read_ok)
    current = _row(hub, "pdu", pdu_id)
    if names:
        stored = {str(number): label for number, label in sorted(names.items())}
        previous = json.loads(current["device_outlet_names"] or "{}")
        if previous != stored or (current["outlet_names_error"] or ""):
            hub.write(
                "UPDATE pdus SET device_outlet_names = ?, outlet_names_error = '', updated_at = ? WHERE id = ?",
                (json.dumps(stored), utcnow(), pdu_id),
            )
    elif names_error:
        _store_names_error(hub, pdu_id, _names_failure(names_error))
    body = public_pdu(_row(hub, "pdu", pdu_id), hub)
    if body.get("outlet_names_error"):
        body["names_error"] = body["outlet_names_error"]
    return body


def _device_placeholder(label: str, number: int) -> bool:
    from wakehub.clients.synaccess import firmware_default_name

    return firmware_default_name(label, number)


def _names_failure(detail: str) -> str:
    from wakehub.clients.synaccess import AUTH_MESSAGE, LOGIN_MESSAGE

    text = (detail or "the PDU did not return outlet names").strip()
    if text in {LOGIN_MESSAGE, AUTH_MESSAGE} or text.startswith("Couldn't read outlet names from the PDU"):
        return text
    return f"Couldn't read outlet names from the PDU ({text})"


def _store_names_error(hub: Hub, pdu_id: int, message: str) -> None:
    current = _row(hub, "pdu", pdu_id)
    if (current["outlet_names_error"] or "") == message:
        return
    hub.write(
        "UPDATE pdus SET outlet_names_error = ?, updated_at = ? WHERE id = ?",
        (message, utcnow(), pdu_id),
    )


def update_pdu_outlet(hub: Hub, pdu_id: int, outlet: int, payload: dict[str, Any]) -> dict[str, Any]:
    row = hub.query_one("SELECT * FROM pdu_outlets WHERE pdu_id = ? AND number = ?", (pdu_id, outlet))
    if row is None:
        raise NotFound(f"outlet {outlet} was not found on PDU {pdu_id}")
    if payload.get("tags") is not None:
        with hub.transaction():
            cleaned = canonical_tags(hub, payload["tags"])
            hub.write(
                "UPDATE pdu_outlets SET tags = ? WHERE id = ?",
                (json.dumps(cleaned), row["id"]),
            )
    saved = hub.query_one("SELECT * FROM pdu_outlets WHERE id = ?", (row["id"],))
    return _outlet_record(saved)


def remove_pdu(hub: Hub, pdu_id: int) -> None:
    _row(hub, "pdu", pdu_id)
    from wakehub.removal import detach

    for outlet in hub.query("SELECT id FROM pdu_outlets WHERE pdu_id = ?", (pdu_id,)):
        detach(hub, "outlet", outlet["id"])
    hub.write("DELETE FROM pdu_outlets WHERE pdu_id = ?", (pdu_id,))
    detach(hub, "pdu", pdu_id)
    hub.write("DELETE FROM pdus WHERE id = ?", (pdu_id,))


def _resolved_login(hub: Hub, row, username_key: str = "username", secret_key: str = "password_enc") -> tuple[str, str]:
    from wakehub.credentials import profile_login

    profile_id = row["credential_profile_id"]
    if profile_id:
        try:
            shared = profile_login(hub, int(profile_id))
        except NotFound:
            # The saved login was removed. The device's own username and password still work.
            shared = None
        if shared and shared[1]:
            return shared[0] or str(row[username_key] or ""), shared[1]
    return str(row[username_key] or ""), _plain(hub, row[secret_key])


def pdu_client(hub: Hub, pdu_id: int, *, timeout: float | None = None) -> tuple[Any, SynaccessClient]:
    row = _row(hub, "pdu", pdu_id)
    username, password = _resolved_login(hub, row)
    client = SynaccessClient(
        row["host"],
        username,
        password,
        port=row["port"],
        use_tls=bool(row["use_tls"]),
        insecure_tls=bool(row["insecure_tls"]),
        **({} if timeout is None else {"timeout": timeout}),
    )
    return row, client


def list_amt(hub: Hub) -> list[dict[str, Any]]:
    return [public_amt(row) for row in hub.query("SELECT * FROM amt_endpoints ORDER BY name COLLATE NOCASE")]


def add_amt(hub: Hub, payload: dict[str, Any]) -> dict[str, Any]:
    if not payload.get("password"):
        raise WakeHubError("AMT password is required")
    fields = _stamp(
        {
            "name": _require_name(payload),
            "host": _require_host(payload),
            "port": int(payload.get("port") or (16993 if payload.get("use_tls") else 16992)),
            "use_tls": 1 if payload.get("use_tls") else 0,
            "insecure_tls": 1 if payload.get("insecure_tls") else 0,
            "username": payload.get("username") or "admin",
            "password_enc": _secret(hub, payload.get("password")),
            "device_id": payload.get("device_id"),
        }
    )
    assert_available(hub, "amt", fields["host"])
    item_id = hub.write(
        """
        INSERT INTO amt_endpoints (
            name, host, port, use_tls, insecure_tls, username, password_enc, device_id, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            fields["name"],
            fields["host"],
            fields["port"],
            fields["use_tls"],
            fields["insecure_tls"],
            fields["username"],
            fields["password_enc"],
            fields["device_id"],
            fields["created_at"],
            fields["updated_at"],
        ),
    )
    _link(hub, fields["device_id"], {"kind": "amt", "amt_id": item_id})
    bind_identity(hub, "amt", item_id, fields["host"])
    remember_profile(hub, "amt_endpoints", item_id, payload)
    _apply_tags(hub, "amt_endpoints", item_id, payload)
    return public_amt(_row(hub, "amt", item_id))


def update_amt(hub: Hub, amt_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    current = _row(hub, "amt", amt_id)
    password = current["password_enc"] if "password" not in payload else _secret(hub, payload.get("password"))
    if password is None:
        raise WakeHubError("AMT password is required")
    host = _updated_host(payload, current)
    assert_available(hub, "amt", host, exclude_id=amt_id)
    hub.write(
        """
        UPDATE amt_endpoints
        SET name=?, host=?, port=?, use_tls=?, insecure_tls=?, username=?, password_enc=?, device_id=?, updated_at=?
        WHERE id=?
        """,
        (
            payload.get("name") or current["name"],
            host,
            int(payload.get("port") if payload.get("port") is not None else current["port"]),
            int(payload["use_tls"]) if "use_tls" in payload else current["use_tls"],
            int(payload["insecure_tls"]) if "insecure_tls" in payload else current["insecure_tls"],
            payload.get("username") or current["username"],
            password,
            payload["device_id"] if "device_id" in payload else current["device_id"],
            utcnow(),
            amt_id,
        ),
    )
    bind_identity(hub, "amt", amt_id, host)
    remember_profile(hub, "amt_endpoints", amt_id, payload)
    _apply_tags(hub, "amt_endpoints", amt_id, payload)
    return public_amt(_row(hub, "amt", amt_id))


def remove_amt(hub: Hub, amt_id: int) -> None:
    _row(hub, "amt", amt_id)
    from wakehub.removal import detach

    detach(hub, "amt", amt_id)
    hub.write("DELETE FROM amt_endpoints WHERE id = ?", (amt_id,))


def amt_client(hub: Hub, amt_id: int) -> tuple[Any, AmtClient]:
    row = _row(hub, "amt", amt_id)
    username, password = _resolved_login(hub, row)
    client = AmtClient(
        row["host"],
        username or "admin",
        password,
        port=row["port"],
        use_tls=bool(row["use_tls"]),
        insecure_tls=bool(row["insecure_tls"]),
    )
    return row, client


def list_jetkvm(hub: Hub) -> list[dict[str, Any]]:
    return [public_jetkvm(row) for row in hub.query("SELECT * FROM jetkvm_endpoints ORDER BY name COLLATE NOCASE")]


def add_jetkvm(hub: Hub, payload: dict[str, Any]) -> dict[str, Any]:
    fields = _stamp(
        {
            "name": _require_name(payload),
            "host": _require_host(payload),
            "port": int(payload.get("port") or (443 if payload.get("use_tls") else 80)),
            "use_tls": 1 if payload.get("use_tls") else 0,
            "insecure_tls": 1 if payload.get("insecure_tls") else 0,
            "username": str(payload.get("username") or ""),
            "password_enc": _secret(hub, payload.get("password")),
            "extension": _jet_extension(payload.get("extension")),
            "poll_metrics": 1 if payload.get("poll_metrics") else 0,
            "device_id": payload.get("device_id"),
        }
    )
    assert_available(hub, "jetkvm", fields["host"])
    item_id = hub.write(
        """
        INSERT INTO jetkvm_endpoints (
            name, host, port, use_tls, insecure_tls, username, password_enc, extension, poll_metrics, device_id, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            fields["name"],
            fields["host"],
            fields["port"],
            fields["use_tls"],
            fields["insecure_tls"],
            fields["username"],
            fields["password_enc"],
            fields["extension"],
            fields["poll_metrics"],
            fields["device_id"],
            fields["created_at"],
            fields["updated_at"],
        ),
    )
    _link(hub, fields["device_id"], {"kind": "jetkvm", "jetkvm_id": item_id})
    bind_identity(hub, "jetkvm", item_id, fields["host"])
    remember_profile(hub, "jetkvm_endpoints", item_id, payload)
    _apply_tags(hub, "jetkvm_endpoints", item_id, payload)
    return public_jetkvm(_row(hub, "jetkvm", item_id))


def update_jetkvm(hub: Hub, jetkvm_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    current = _row(hub, "jetkvm", jetkvm_id)
    password = current["password_enc"] if "password" not in payload else _secret(hub, payload.get("password"))
    extension = _jet_extension(payload["extension"]) if "extension" in payload else (current["extension"] or "")
    poll_metrics = (1 if payload.get("poll_metrics") else 0) if "poll_metrics" in payload else current["poll_metrics"]
    host = _updated_host(payload, current)
    assert_available(hub, "jetkvm", host, exclude_id=jetkvm_id)
    hub.write(
        """
        UPDATE jetkvm_endpoints
        SET name=?, host=?, port=?, use_tls=?, insecure_tls=?, username=?, password_enc=?, extension=?, poll_metrics=?, device_id=?, updated_at=?
        WHERE id=?
        """,
        (
            payload.get("name") or current["name"],
            host,
            int(payload.get("port") if payload.get("port") is not None else current["port"]),
            int(payload["use_tls"]) if "use_tls" in payload else current["use_tls"],
            int(payload["insecure_tls"]) if "insecure_tls" in payload else current["insecure_tls"],
            payload.get("username") if payload.get("username") is not None else (current["username"] or ""),
            password,
            extension,
            poll_metrics,
            payload["device_id"] if "device_id" in payload else current["device_id"],
            utcnow(),
            jetkvm_id,
        ),
    )
    bind_identity(hub, "jetkvm", jetkvm_id, host)
    remember_profile(hub, "jetkvm_endpoints", jetkvm_id, payload)
    _apply_tags(hub, "jetkvm_endpoints", jetkvm_id, payload)
    return public_jetkvm(_row(hub, "jetkvm", jetkvm_id))


def remove_jetkvm(hub: Hub, jetkvm_id: int) -> None:
    _row(hub, "jetkvm", jetkvm_id)
    from wakehub.removal import detach

    detach(hub, "jetkvm", jetkvm_id)
    hub.write("DELETE FROM jetkvm_endpoints WHERE id = ?", (jetkvm_id,))


def jetkvm_client(hub: Hub, jetkvm_id: int, rpc=None) -> tuple[Any, JetKvmClient]:
    row = _row(hub, "jetkvm", jetkvm_id)
    _username, password = _resolved_login(hub, row)
    client = JetKvmClient(
        row["host"],
        password,
        port=row["port"],
        use_tls=bool(row["use_tls"]),
        insecure_tls=bool(row["insecure_tls"]),
        rpc=rpc,
    )
    return row, client


def list_plugs(hub: Hub) -> list[dict[str, Any]]:
    return [present_plug(hub, row) for row in hub.query("SELECT * FROM plugs ORDER BY name COLLATE NOCASE")]


def add_plug(hub: Hub, payload: dict[str, Any]) -> dict[str, Any]:
    kind = payload.get("kind")
    if kind not in {"shelly", "kasa"}:
        raise WakeHubError("plug kind must be shelly or kasa")
    protocol = payload.get("protocol") or "auto"
    if kind == "kasa" and protocol not in {"auto", "xor", "klap"}:
        raise WakeHubError("Kasa protocol must be auto, xor, or klap")
    fields = _stamp(
        {
            "name": _require_name(payload),
            "kind": kind,
            "host": _require_host(payload),
            "port": int(payload.get("port") or 80),
            "username": payload.get("username") or "",
            "password_enc": _secret(hub, payload.get("password")),
            "insecure_tls": 1 if payload.get("insecure_tls") else 0,
            "protocol": protocol,
            "switch_id": int(payload.get("switch_id") or 0),
            "device_id": payload.get("device_id"),
        }
    )
    assert_available(hub, "plug", fields["host"])
    item_id = hub.write(
        """
        INSERT INTO plugs (
            name, kind, host, port, username, password_enc, insecure_tls, protocol, switch_id, device_id, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            fields["name"],
            fields["kind"],
            fields["host"],
            fields["port"],
            fields["username"],
            fields["password_enc"],
            fields["insecure_tls"],
            fields["protocol"],
            fields["switch_id"],
            fields["device_id"],
            fields["created_at"],
            fields["updated_at"],
        ),
    )
    _link(hub, fields["device_id"], {"kind": "plug", "plug_id": item_id})
    bind_identity(hub, "plug", item_id, fields["host"])
    remember_profile(hub, "plugs", item_id, payload)
    _apply_tags(hub, "plugs", item_id, payload)
    if kind == "shelly":
        remember_shelly(hub, item_id)
    return present_plug(hub, _row(hub, "plug", item_id))


def update_plug(hub: Hub, plug_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    current = _row(hub, "plug", plug_id)
    password = current["password_enc"] if "password" not in payload else _secret(hub, payload.get("password"))
    kind = payload.get("kind") or current["kind"]
    if kind not in {"shelly", "kasa"}:
        raise WakeHubError("plug kind must be shelly or kasa")
    host = _updated_host(payload, current)
    assert_available(hub, "plug", host, exclude_id=plug_id)
    hub.write(
        """
        UPDATE plugs
        SET name=?, kind=?, host=?, port=?, username=?, password_enc=?, insecure_tls=?, protocol=?, switch_id=?, device_id=?, updated_at=?
        WHERE id=?
        """,
        (
            payload.get("name") or current["name"],
            kind,
            host,
            int(payload.get("port") if payload.get("port") is not None else current["port"]),
            payload.get("username") if payload.get("username") is not None else current["username"],
            password,
            int(payload["insecure_tls"]) if "insecure_tls" in payload else current["insecure_tls"],
            payload.get("protocol") or current["protocol"],
            int(payload.get("switch_id") if payload.get("switch_id") is not None else current["switch_id"]),
            payload["device_id"] if "device_id" in payload else current["device_id"],
            utcnow(),
            plug_id,
        ),
    )
    bind_identity(hub, "plug", plug_id, host)
    remember_profile(hub, "plugs", plug_id, payload)
    _apply_tags(hub, "plugs", plug_id, payload)
    if "sensor_names" in payload:
        hub.write("UPDATE plugs SET sensor_names = ? WHERE id = ?", (json.dumps(_clean_sensor_names(payload.get("sensor_names"))), plug_id))
    if "sensor_alerts" in payload:
        from wakehub.alerts import clean_rules

        hub.write("UPDATE plugs SET sensor_alerts = ? WHERE id = ?", (json.dumps(clean_rules(payload.get("sensor_alerts"))), plug_id))
    if kind == "shelly":
        remember_shelly(hub, plug_id)
    return present_plug(hub, _row(hub, "plug", plug_id))


def _clean_sensor_names(raw) -> dict[str, str]:
    if raw is None:
        return {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise WakeHubError("sensor names must be an object") from exc
    if not isinstance(raw, dict):
        raise WakeHubError("sensor names must be an object")
    cleaned = {}
    for key, value in raw.items():
        name = str(value or "").strip()
        if not name:
            continue
        if len(name) > 80:
            raise WakeHubError("a sensor name must be 80 characters or fewer")
        cleaned[str(key)] = name
    return cleaned


def remove_plug(hub: Hub, plug_id: int) -> None:
    _row(hub, "plug", plug_id)
    from wakehub.removal import detach

    detach(hub, "plug", plug_id)
    hub.write("DELETE FROM sensor_alerts WHERE plug_id = ?", (plug_id,))
    hub.write("DELETE FROM sensor_buckets WHERE source_id = ? AND source_kind LIKE 'plug_sensor:%'", (plug_id,))
    hub.write("DELETE FROM sensor_rollups WHERE source_id = ? AND source_kind LIKE 'plug_sensor:%'", (plug_id,))
    hub.write("DELETE FROM plugs WHERE id = ?", (plug_id,))


def remember_shelly_fields(hub: Hub, plug_id: int, info: dict | None) -> None:
    if not isinstance(info, dict):
        return
    if not (info.get("model") or info.get("profile") or info.get("label") or info.get("generation") is not None):
        return
    hub.write(
        "UPDATE plugs SET shelly_model = ?, shelly_profile = ?, shelly_gen = ?, shelly_label = ? WHERE id = ?",
        (info.get("model") or "", info.get("profile") or "", info.get("generation"), info.get("label") or "", plug_id),
    )


def remember_shelly(hub: Hub, plug_id: int) -> dict | None:
    row, client = plug_client(hub, plug_id)
    if hasattr(client, "_http"):
        client._http.timeout = 1.5
    if row["kind"] != "shelly":
        return None
    try:
        info = client.identify()
    except Exception:
        return None
    remember_shelly_fields(hub, plug_id, info)
    return info


def plug_client(hub: Hub, plug_id: int):
    row = _row(hub, "plug", plug_id)
    username, password = _resolved_login(hub, row)
    if row["kind"] == "shelly":
        client = ShellyClient(
            row["host"],
            username,
            password,
            port=row["port"],
            switch_id=row["switch_id"],
            insecure_tls=bool(row["insecure_tls"]),
        )
    elif row["kind"] == "kasa":
        client = KasaClient(row["host"], username, password, protocol=row["protocol"], port=row["port"])
    else:
        raise WakeHubError(f"unknown plug kind {row['kind']}")
    return row, client


def list_ups(hub: Hub) -> list[dict[str, Any]]:
    return [public_ups(row) for row in hub.query("SELECT * FROM ups_cards ORDER BY name COLLATE NOCASE")]


def add_ups(hub: Hub, payload: dict[str, Any]) -> dict[str, Any]:
    version = str(payload.get("snmp_version") or "2c")
    if version not in {"1", "2c", "3"}:
        raise WakeHubError("SNMP version must be 1, 2c, or 3")
    fields = _stamp(
        {
            "name": _require_name(payload),
            "host": _require_host(payload),
            "port": int(payload.get("port") or 161),
            "snmp_version": version,
            "community_enc": _secret(hub, payload.get("community") or "public"),
            "v3_user": payload.get("v3_user") or "",
            "v3_auth_proto": payload.get("v3_auth_proto") or "sha",
            "v3_auth_enc": _secret(hub, payload.get("v3_auth")),
            "v3_priv_proto": payload.get("v3_priv_proto") or "aes",
            "v3_priv_enc": _secret(hub, payload.get("v3_priv")),
            "device_id": payload.get("device_id"),
        }
    )
    assert_available(hub, "ups", fields["host"])
    item_id = hub.write(
        """
        INSERT INTO ups_cards (
            name, host, port, snmp_version, community_enc, v3_user, v3_auth_proto, v3_auth_enc,
            v3_priv_proto, v3_priv_enc, device_id, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            fields["name"],
            fields["host"],
            fields["port"],
            fields["snmp_version"],
            fields["community_enc"],
            fields["v3_user"],
            fields["v3_auth_proto"],
            fields["v3_auth_enc"],
            fields["v3_priv_proto"],
            fields["v3_priv_enc"],
            fields["device_id"],
            fields["created_at"],
            fields["updated_at"],
        ),
    )
    _link(hub, fields["device_id"], {"kind": "ups", "ups_id": item_id})
    bind_identity(hub, "ups", item_id, fields["host"])
    remember_profile(hub, "ups_cards", item_id, payload)
    _apply_tags(hub, "ups_cards", item_id, payload)
    return public_ups(_row(hub, "ups", item_id))


def update_ups(hub: Hub, ups_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    current = _row(hub, "ups", ups_id)
    version = payload.get("snmp_version") or current["snmp_version"]
    if version not in {"1", "2c", "3"}:
        raise WakeHubError("SNMP version must be 1, 2c, or 3")
    host = _updated_host(payload, current)
    assert_available(hub, "ups", host, exclude_id=ups_id)
    hub.write(
        """
        UPDATE ups_cards SET
            name=?, host=?, port=?, snmp_version=?, community_enc=?, v3_user=?, v3_auth_proto=?,
            v3_auth_enc=?, v3_priv_proto=?, v3_priv_enc=?, device_id=?, updated_at=?
        WHERE id=?
        """,
        (
            payload.get("name") or current["name"],
            host,
            int(payload.get("port") if payload.get("port") is not None else current["port"]),
            version,
            current["community_enc"] if "community" not in payload else _secret(hub, payload.get("community")),
            payload.get("v3_user") if payload.get("v3_user") is not None else current["v3_user"],
            payload.get("v3_auth_proto") or current["v3_auth_proto"],
            current["v3_auth_enc"] if "v3_auth" not in payload else _secret(hub, payload.get("v3_auth")),
            payload.get("v3_priv_proto") or current["v3_priv_proto"],
            current["v3_priv_enc"] if "v3_priv" not in payload else _secret(hub, payload.get("v3_priv")),
            payload["device_id"] if "device_id" in payload else current["device_id"],
            utcnow(),
            ups_id,
        ),
    )
    bind_identity(hub, "ups", ups_id, host)
    remember_profile(hub, "ups_cards", ups_id, payload)
    _apply_tags(hub, "ups_cards", ups_id, payload)
    return public_ups(_row(hub, "ups", ups_id))


def remove_ups(hub: Hub, ups_id: int) -> None:
    _row(hub, "ups", ups_id)
    from wakehub.removal import detach

    detach(hub, "ups", ups_id)
    hub.write("DELETE FROM ups_cards WHERE id = ?", (ups_id,))


def ups_client(hub: Hub, ups_id: int) -> tuple[Any, UpsClient]:
    row = _row(hub, "ups", ups_id)
    from wakehub.credentials import profile_login

    community = _plain(hub, row["community_enc"]) or "public"
    v3_user = row["v3_user"]
    v3_auth = _plain(hub, row["v3_auth_enc"])
    if row["credential_profile_id"]:
        shared = profile_login(hub, int(row["credential_profile_id"]))
        if shared:
            if shared[0]:
                v3_user = shared[0]
            if shared[1] and row["snmp_version"] == "3":
                v3_auth = shared[1]
            elif shared[1]:
                community = shared[1]
    transport = PysnmpTransport(
        row["host"],
        row["port"],
        row["snmp_version"],
        community,
        v3_user,
        row["v3_auth_proto"],
        v3_auth,
        row["v3_priv_proto"],
        _plain(hub, row["v3_priv_enc"]),
    )
    return row, UpsClient(transport)


def public_roku(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "host": row["host"],
        "port": row["port"],
        "device_id": row["device_id"],
        "tags": _stored_tags(row),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_rokus(hub: Hub) -> list[dict[str, Any]]:
    return [public_roku(row) for row in hub.query("SELECT * FROM rokus ORDER BY name COLLATE NOCASE")]


def add_roku(hub: Hub, payload: dict[str, Any]) -> dict[str, Any]:
    fields = _stamp(
        {
            "name": _require_name(payload),
            "host": _require_host(payload),
            "port": int(payload.get("port") or 8060),
            "device_id": payload.get("device_id"),
            "tags": "[]",
        }
    )
    assert_available(hub, "roku", fields["host"])
    with hub.transaction():
        fields["tags"] = json.dumps(canonical_tags(hub, payload.get("tags")))
        item_id = hub.write(
            """
            INSERT INTO rokus (name, host, port, device_id, tags, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (fields["name"], fields["host"], fields["port"], fields["device_id"], fields["tags"], fields["created_at"], fields["updated_at"]),
        )
    _link(hub, fields["device_id"], {"kind": "roku", "roku_id": item_id})
    bind_identity(hub, "roku", item_id, fields["host"])
    return public_roku(_row(hub, "roku", item_id))


def update_roku(hub: Hub, roku_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    current = _row(hub, "roku", roku_id)
    host = _updated_host(payload, current)
    assert_available(hub, "roku", host, exclude_id=roku_id)
    hub.write(
        """
        UPDATE rokus SET name=?, host=?, port=?, device_id=?, updated_at=? WHERE id=?
        """,
        (
            payload.get("name") or current["name"],
            host,
            int(payload.get("port") if payload.get("port") is not None else current["port"]),
            payload["device_id"] if "device_id" in payload else current["device_id"],
            utcnow(),
            roku_id,
        ),
    )
    _apply_tags(hub, "rokus", roku_id, payload)
    bind_identity(hub, "roku", roku_id, host)
    return public_roku(_row(hub, "roku", roku_id))


def remove_roku(hub: Hub, roku_id: int) -> None:
    _row(hub, "roku", roku_id)
    from wakehub.removal import detach

    detach(hub, "roku", roku_id)
    hub.write("DELETE FROM rokus WHERE id = ?", (roku_id,))


def roku_client(hub: Hub, roku_id: int) -> tuple[Any, RokuClient]:
    row = _row(hub, "roku", roku_id)
    return row, RokuClient(row["host"], port=row["port"])


def public_samsung(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "host": row["host"],
        "mac": row["mac"],
        "token_set": bool(row["token_enc"]),
        "device_id": row["device_id"],
        "tags": _stored_tags(row),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_samsung(hub: Hub) -> list[dict[str, Any]]:
    return [public_samsung(row) for row in hub.query("SELECT * FROM samsung_tvs ORDER BY name COLLATE NOCASE")]


def _samsung_mac(value: object) -> str | None:
    from wakehub.wol import normalize_mac

    if value is None or not str(value).strip():
        return None
    return normalize_mac(str(value))


def add_samsung(hub: Hub, payload: dict[str, Any]) -> dict[str, Any]:
    fields = _stamp(
        {
            "name": _require_name(payload),
            "host": _require_host(payload),
            "mac": _samsung_mac(payload.get("mac")),
            "device_id": payload.get("device_id"),
            "tags": "[]",
        }
    )
    assert_available(hub, "samsung", fields["host"], fields["mac"])
    with hub.transaction():
        fields["tags"] = json.dumps(canonical_tags(hub, payload.get("tags")))
        item_id = hub.write(
            """
            INSERT INTO samsung_tvs (name, host, mac, token_enc, device_id, tags, created_at, updated_at)
            VALUES (?, ?, ?, NULL, ?, ?, ?, ?)
            """,
            (fields["name"], fields["host"], fields["mac"], fields["device_id"], fields["tags"], fields["created_at"], fields["updated_at"]),
        )
    _link(hub, fields["device_id"], {"kind": "samsung", "samsung_id": item_id})
    bind_identity(hub, "samsung", item_id, fields["host"], fields["mac"])
    return public_samsung(_row(hub, "samsung", item_id))


def update_samsung(hub: Hub, samsung_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    current = _row(hub, "samsung", samsung_id)
    host = _updated_host(payload, current)
    mac = _samsung_mac(payload["mac"]) if "mac" in payload else current["mac"]
    assert_available(hub, "samsung", host, mac, exclude_id=samsung_id)
    device_id = payload["device_id"] if "device_id" in payload else current["device_id"]
    hub.write(
        """
        UPDATE samsung_tvs SET name=?, host=?, mac=?, device_id=?, updated_at=? WHERE id=?
        """,
        (
            payload.get("name") or current["name"],
            host,
            mac,
            device_id,
            utcnow(),
            samsung_id,
        ),
    )
    _apply_tags(hub, "samsung_tvs", samsung_id, payload)
    bind_identity(hub, "samsung", samsung_id, host, mac)
    if device_id:
        _link(hub, int(device_id), {"kind": "samsung", "samsung_id": samsung_id})
    return public_samsung(_row(hub, "samsung", samsung_id))


def remove_samsung(hub: Hub, samsung_id: int) -> None:
    _row(hub, "samsung", samsung_id)
    from wakehub.removal import detach

    detach(hub, "samsung", samsung_id)
    hub.write("DELETE FROM samsung_tvs WHERE id = ?", (samsung_id,))


def store_samsung_token(hub: Hub, samsung_id: int, token: str) -> None:
    if not token:
        return
    hub.write_log(
        "UPDATE samsung_tvs SET token_enc = ?, updated_at = ? WHERE id = ?",
        (encrypt(hub.cipher, token), utcnow(), samsung_id),
    )


def public_android_tv(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "host": row["host"],
        "adb_port": row["adb_port"],
        "transport": row["transport"],
        "device_id": row["device_id"],
        "tags": _stored_tags(row),
        "remote_paired": bool(row["remote_paired"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_android_tvs(hub: Hub) -> list[dict[str, Any]]:
    return [public_android_tv(row) for row in hub.query("SELECT * FROM android_tvs ORDER BY name COLLATE NOCASE")]


def add_android_tv(hub: Hub, payload: dict[str, Any]) -> dict[str, Any]:
    from wakehub.clients.android_tv import require_transport

    fields = _stamp(
        {
            "name": _require_name(payload),
            "host": _require_host(payload),
            "adb_port": int(payload.get("adb_port") or payload.get("port") or 5555),
            "transport": require_transport(payload.get("transport") or "auto"),
            "device_id": payload.get("device_id"),
            "tags": "[]",
        }
    )
    assert_available(hub, "android_tv", fields["host"])
    with hub.transaction():
        fields["tags"] = json.dumps(canonical_tags(hub, payload.get("tags")))
        item_id = hub.write(
            """
            INSERT INTO android_tvs (name, host, adb_port, transport, device_id, tags, remote_paired, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                fields["name"],
                fields["host"],
                fields["adb_port"],
                fields["transport"],
                fields["device_id"],
                fields["tags"],
                fields["created_at"],
                fields["updated_at"],
            ),
        )
    _link(hub, fields["device_id"], {"kind": "android_tv", "android_tv_id": item_id})
    bind_identity(hub, "android_tv", item_id, fields["host"])
    ensure_android_secrets(hub)
    return public_android_tv(_row(hub, "android_tv", item_id))


def update_android_tv(hub: Hub, tv_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    from wakehub.clients.android_tv import require_transport

    current = _row(hub, "android_tv", tv_id)
    host = _updated_host(payload, current)
    assert_available(hub, "android_tv", host, exclude_id=tv_id)
    transport = require_transport(payload["transport"]) if "transport" in payload else current["transport"]
    hub.write(
        """
        UPDATE android_tvs SET name=?, host=?, adb_port=?, transport=?, device_id=?, updated_at=? WHERE id=?
        """,
        (
            payload.get("name") or current["name"],
            host,
            int(payload.get("adb_port") if payload.get("adb_port") is not None else payload.get("port") if payload.get("port") is not None else current["adb_port"]),
            transport,
            payload["device_id"] if "device_id" in payload else current["device_id"],
            utcnow(),
            tv_id,
        ),
    )
    _apply_tags(hub, "android_tvs", tv_id, payload)
    bind_identity(hub, "android_tv", tv_id, host)
    updated = _row(hub, "android_tv", tv_id)
    if (
        current["host"] != updated["host"]
        or current["adb_port"] != updated["adb_port"]
        or current["transport"] != updated["transport"]
    ):
        from wakehub.power import drop_android_session

        drop_android_session(hub, tv_id)
    return public_android_tv(updated)


def remove_android_tv(hub: Hub, tv_id: int) -> None:
    _row(hub, "android_tv", tv_id)
    from wakehub.clients.android_remote import drop_pairing
    from wakehub.clients.android_tv import device_lock
    from wakehub.power import _drop_android_session
    from wakehub.removal import detach

    with device_lock(tv_id):
        _drop_android_session(hub, tv_id)
        drop_pairing(tv_id)
        detach(hub, "android_tv", tv_id)
        hub.write("DELETE FROM android_tvs WHERE id = ?", (tv_id,))


def mark_android_remote_paired(hub: Hub, tv_id: int) -> None:
    hub.write(
        "UPDATE android_tvs SET remote_paired = 1, updated_at = ? WHERE id = ?",
        (utcnow(), tv_id),
    )


def ensure_android_secrets(hub: Hub) -> dict[str, str]:
    cached = getattr(hub, "_android_secrets", None)
    if cached:
        return cached
    private = _plain(hub, hub.setting("android_adb_key"))
    public = hub.setting("android_adb_pub") or ""
    cert = _plain(hub, hub.setting("android_remote_cert"))
    key = _plain(hub, hub.setting("android_remote_key"))
    created = False
    if not private or not public:
        private, public = _new_adb_key()
        created = True
    if not cert or not key:
        cert, key = _new_remote_cert()
        created = True
    if created:
        _store_setting(hub, "android_adb_key", encrypt(hub.cipher, private))
        _store_setting(hub, "android_adb_pub", public)
        _store_setting(hub, "android_remote_cert", encrypt(hub.cipher, cert))
        _store_setting(hub, "android_remote_key", encrypt(hub.cipher, key))
        if not hub.setting("android_adb_key") or not hub.setting("android_remote_cert"):
            raise WakeHubError("disk is full")
    secrets = {"adb_private": private, "adb_public": public, "remote_cert": cert, "remote_key": key}
    hub._android_secrets = secrets
    return secrets


def _store_setting(hub: Hub, key: str, value: str) -> None:
    hub.write(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def _new_adb_key() -> tuple[str, str]:
    import tempfile
    from pathlib import Path

    from adb_shell.auth.keygen import keygen

    with tempfile.TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "adbkey")
        keygen(path)
        return Path(path).read_text(encoding="utf-8"), Path(path + ".pub").read_text(encoding="utf-8")


def _new_remote_cert() -> tuple[str, str]:
    from androidtvremote2.certificate_generator import generate_selfsigned_cert

    cert, key = generate_selfsigned_cert("wake-hub")
    return cert.decode("utf-8"), key.decode("utf-8")


def android_tv_session(hub: Hub, tv_id: int):
    from wakehub.clients.android_adb import AdbShellTransport
    from wakehub.clients.android_remote import RemoteProtocolTransport
    from wakehub.clients.android_tv import AndroidTvSession

    row = _row(hub, "android_tv", tv_id)
    secrets = ensure_android_secrets(hub)
    certfile, keyfile = _materialize_remote_cert(hub, secrets)
    adb = AdbShellTransport(row["host"], secrets["adb_private"], secrets["adb_public"], port=row["adb_port"])
    remote = RemoteProtocolTransport(row["host"], certfile, keyfile, paired=bool(row["remote_paired"]))
    return row, AndroidTvSession(row["host"], transport=row["transport"], adb=adb, remote=remote)


def _materialize_remote_cert(hub: Hub, secrets: dict[str, str]) -> tuple[str, str]:
    folder = getattr(hub, "_android_cert_dir", None)
    if folder is None:
        folder = hub.settings.data_dir / "androidtv"
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            import tempfile

            folder = Path(tempfile.mkdtemp(prefix="wakehub-atv-"))
        hub._android_cert_dir = folder
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    certfile = folder / "remote.crt"
    keyfile = folder / "remote.key"
    certfile.write_text(secrets["remote_cert"], encoding="utf-8")
    keyfile.write_text(secrets["remote_key"], encoding="utf-8")
    certfile.chmod(0o600)
    keyfile.chmod(0o600)
    return str(certfile), str(keyfile)


def samsung_client(hub: Hub, samsung_id: int) -> tuple[Any, SamsungClient]:
    row = _row(hub, "samsung", samsung_id)
    token = decrypt(hub.cipher, row["token_enc"]) if row["token_enc"] else ""
    return row, SamsungClient(row["host"], token=token)


def _link(hub: Hub, device_id: int | None, method: dict[str, Any]) -> None:
    if not device_id:
        return
    from wakehub.controls import place_method
    from wakehub.inventory import get_device, normalize_methods, update_device

    device = get_device(hub, int(device_id))
    methods = list(device["methods"])
    updated = place_method(methods, method)
    if updated != methods:
        update_device(hub, int(device_id), {"methods": normalize_methods(updated)})
