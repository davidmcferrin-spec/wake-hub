"""Disk-full handling: login, control, REST and MCP keep working while logging pauses."""

import errno
import json
import sqlite3

from wakehub.disk import is_full_error
from wakehub.endpoints import add_plug
from wakehub.inventory import ui_setup
from wakehub.mcp_server import build_server
from wakehub.metrics import collect_once, note_power, record
from wakehub.hub import set_hub


class _Plug:
    def __init__(self):
        self.on = False

    def status(self):
        return {"on": self.on, "power_w": 1.5}

    def set_on(self, on):
        self.on = on
        return {"on": on}

    def toggle(self):
        self.on = not self.on
        return {"on": self.on}

    def firmware(self):
        return {"firmware": "1.0", "firmware_id": "x"}


def _full_sqlite(*_args, **_kwargs):
    raise sqlite3.OperationalError("database or disk is full")


def _enospc(*_args, **_kwargs):
    raise OSError(errno.ENOSPC, "No space left on device")


def test_full_errors_are_recognized():
    assert is_full_error(OSError(errno.ENOSPC, "full"))
    assert is_full_error(sqlite3.OperationalError("database or disk is full"))
    assert not is_full_error(OSError(errno.EACCES, "denied"))


def test_login_control_rest_and_mcp_survive_a_full_disk(client, hub, monkeypatch):
    import asyncio

    ui_setup(hub, hub.token, "correct horse", client="setup")
    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.60"})
    fake = _Plug()
    monkeypatch.setattr("wakehub.power.plug_client", lambda *_a, **_k: (hub.query_one("SELECT * FROM plugs WHERE id = ?", (plug["id"],)), fake))
    monkeypatch.setattr("wakehub.endpoints.plug_client", lambda *_a, **_k: (hub.query_one("SELECT * FROM plugs WHERE id = ?", (plug["id"],)), fake))

    monkeypatch.setattr(hub, "free_space", lambda: 0)
    hub.pause_logging()

    class FullDB:
        def __init__(self, inner):
            self.inner = inner

        def execute(self, sql, params=()):
            text = str(sql).lstrip().upper()
            if text.startswith(("INSERT", "UPDATE", "DELETE")):
                raise sqlite3.OperationalError("database or disk is full")
            return self.inner.execute(sql, params)

        def commit(self):
            return self.inner.commit()

        def rollback(self):
            return self.inner.rollback()

        def close(self):
            return self.inner.close()

    hub.db = FullDB(hub.db)

    login = client.post("/api/v1/ui/login", json={"password": "correct horse"})
    assert login.status_code == 200, login.text
    session = client.get("/api/v1/ui/session")
    assert session.status_code == 200
    assert session.json()["token"]

    status = client.get(f"/api/v1/plugs/{plug['id']}/status")
    assert status.status_code == 200, status.text
    switched = client.post(f"/api/v1/plugs/{plug['id']}/power", json={"action": "on"})
    assert switched.status_code == 200, switched.text
    assert fake.on is True

    settings = client.get("/api/v1/settings").json()
    assert settings["logging_paused"] is True
    assert settings["free_bytes"] == 0
    health = client.get("/healthz").json()
    assert health["status"] == "ok"
    assert health["logging_paused"] is True

    set_hub(hub)
    server = build_server()
    tool = json.loads(asyncio.run(server.call_tool("plug_power", {"plug_id": plug["id"], "action": "off", "confirm": True})).content[0].text)
    assert tool["on"] is False
    listed = json.loads(asyncio.run(server.call_tool("get_settings", {})).content[0].text)
    assert listed["logging_paused"] is True

    before = hub.query("SELECT id FROM metric_samples")
    record(hub, "plug", plug["id"], None, [("power_w", 3, "W")])
    note_power(hub, "plug", plug["id"], None, 3)
    assert collect_once(hub) == 0
    assert hub.query("SELECT id FROM metric_samples") == before


def test_enospc_on_session_and_log_writes_does_not_block_login(client, hub, monkeypatch):
    ui_setup(hub, hub.token, "correct horse", client="setup")
    monkeypatch.setattr(hub, "write", _enospc)
    monkeypatch.setattr(hub, "free_space", lambda: 0)
    response = client.post("/api/v1/ui/login", json={"password": "correct horse"})
    assert response.status_code == 200, response.text
    assert client.get("/api/v1/devices").status_code == 200
    assert hub.logging_paused is True


def test_logging_resumes_when_space_returns(hub, monkeypatch):
    hub.pause_logging()
    monkeypatch.setattr(hub, "free_space", lambda: 2_000_000)
    assert hub.space_ok() is True
    assert hub.logging_paused is False
    note_power(hub, "plug", 1, None, 4)
    assert hub.query_one("SELECT power_w FROM power_buckets WHERE source_id = 1")["power_w"] == 4
