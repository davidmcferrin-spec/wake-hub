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
    from wakehub.errors import WakeHubError

    assert is_full_error(OSError(errno.ENOSPC, "full"))
    assert is_full_error(sqlite3.OperationalError("database or disk is full"))
    wrapped = WakeHubError("disk is full")
    wrapped.__cause__ = sqlite3.OperationalError("database or disk is full")
    assert is_full_error(wrapped)
    assert is_full_error(WakeHubError("disk is full"))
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


def test_sensor_sample_pauses_on_a_full_disk(hub, monkeypatch):
    from wakehub.metrics import note_sensor, record_plug_sensors, sensor_source_kind

    plug = add_plug(hub, {"name": "Freezer", "kind": "shelly", "host": "10.9.9.63"})
    monkeypatch.setattr(hub, "free_space", lambda: 0)
    hub.pause_logging()
    note_sensor(hub, sensor_source_kind("temperature", 100), plug["id"], None, "temperature_c", -18.0)
    written = record_plug_sensors(
        hub,
        plug,
        {"sensors": [{"component": "temperature", "id": 100, "temperature_c": -18.0}]},
    )
    assert written == 0
    assert hub.query("SELECT id FROM sensor_buckets WHERE source_id = ?", (plug["id"],)) == []
    assert hub.query("SELECT id FROM metric_samples WHERE source_id = ?", (plug["id"],)) == []
    assert hub.logging_paused is True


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
    monkeypatch.setattr(hub, "free_space", lambda: 6_000_000)
    assert hub.space_ok() is False
    assert hub.logging_paused is True
    monkeypatch.setattr(hub, "free_space", lambda: 11_000_000)
    assert hub.space_ok() is True
    assert hub.logging_paused is False
    note_power(hub, "plug", 1, None, 4)
    assert hub.query_one("SELECT power_w FROM power_buckets WHERE source_id = 1")["power_w"] == 4


def test_health_and_settings_recheck_recovery_without_log_spam(client, hub, monkeypatch, caplog):
    hub.pause_logging()
    monkeypatch.setattr(hub, "free_space", lambda: 11_000_000)
    with caplog.at_level("INFO"):
        health = client.get("/healthz").json()
        settings = client.get("/api/v1/settings").json()
        client.get("/healthz")
        client.get("/api/v1/settings")
    assert health["logging_paused"] is False
    assert settings["logging_paused"] is False
    assert caplog.text.count("logging paused") == 1
    assert caplog.text.count("disk space recovered") <= 1


def test_existing_database_boots_when_the_disk_is_full(tmp_path, monkeypatch):
    from wakehub.config import Settings
    from wakehub.hub import Hub

    settings = Settings(
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
        host="127.0.0.1",
        port=0,
        secret_key="test-secret",
        cors_origins=(),
    )
    first = Hub.open(settings)
    token = first.token
    first.close()

    real_connect = sqlite3.connect

    class FullConn:
        def __init__(self, inner):
            self.inner = inner

        @property
        def row_factory(self):
            return self.inner.row_factory

        @row_factory.setter
        def row_factory(self, value):
            self.inner.row_factory = value

        def execute(self, sql, params=()):
            text = str(sql).lstrip().upper()
            if text.startswith(("INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "DROP")) or text.startswith("PRAGMA JOURNAL"):
                raise sqlite3.OperationalError("database or disk is full")
            return self.inner.execute(sql, params)

        def executescript(self, _sql):
            raise sqlite3.OperationalError("database or disk is full")

        def commit(self):
            raise sqlite3.OperationalError("database or disk is full")

        def rollback(self):
            return self.inner.rollback()

        def close(self):
            return self.inner.close()

    def connect_full(path, **kwargs):
        return FullConn(real_connect(path, **kwargs))

    monkeypatch.setattr("wakehub.db.sqlite3.connect", connect_full)
    opened = Hub.open(settings)
    try:
        assert opened.logging_paused is True
        assert opened.token == token
        assert opened.query_one("SELECT value FROM settings WHERE key = 'api_token'") is not None
    finally:
        opened.close()


def test_metric_batch_write_survives_wakehub_disk_full(hub, monkeypatch):
    from wakehub.errors import WakeHubError

    def boom(*_args, **_kwargs):
        raise WakeHubError("disk is full")

    monkeypatch.setattr(hub, "write_many", boom)
    monkeypatch.setattr(hub, "space_ok", lambda: True)
    record(hub, "plug", 1, None, [("power_w", 3, "W")])
    assert hub.logging_paused is True


def test_salvo_and_samsung_control_survive_a_full_disk(hub, monkeypatch):
    from wakehub.endpoints import add_samsung
    from wakehub.power import samsung_key
    from wakehub.salvos import add_salvo, run_salvo

    plug = add_plug(hub, {"name": "Lamp", "kind": "shelly", "host": "10.9.9.61"})
    fake = _Plug()
    monkeypatch.setattr("wakehub.power.plug_client", lambda *_a, **_k: (hub.query_one("SELECT * FROM plugs WHERE id = ?", (plug["id"],)), fake))
    salvo = add_salvo(hub, {"name": "Night", "steps": [{"target_kind": "plug", "target_id": plug["id"], "action": "on"}]})

    class Tv:
        def send_key(self, key):
            return "tok"

        def close(self):
            return None

    tv = add_samsung(hub, {"name": "TV", "host": "10.9.9.62"})
    monkeypatch.setattr("wakehub.power.samsung_client", lambda *_a, **_k: (hub.query_one("SELECT * FROM samsung_tvs WHERE id = ?", (tv["id"],)), Tv()))
    monkeypatch.setattr(hub, "free_space", lambda: 0)
    hub.pause_logging()
    result = run_salvo(hub, salvo["id"], confirm=True, dry_run=False, source="test")
    assert result["results"][0]["ok"] is True
    assert fake.on is True
    keyed = samsung_key(hub, tv["id"], "KEY_POWER", source="test")
    assert keyed["ok"] is True


def test_safe_log_handler_keeps_formatter_and_ignores_enospc():
    import io
    import logging

    from wakehub.disk import SafeLogHandler, SafeStreamHandler, safe_uvicorn_log_config

    stream = io.StringIO()
    inner = logging.StreamHandler(stream)
    inner.setFormatter(logging.Formatter("SAFE %(message)s"))
    handler = SafeLogHandler(inner)
    assert handler.formatter is inner.formatter
    record = logging.LogRecord("wakehub", logging.INFO, __file__, 1, "hello", (), None)
    handler.emit(record)
    assert "SAFE hello" in stream.getvalue()

    class FullStream(io.StringIO):
        def write(self, _text):
            raise OSError(errno.ENOSPC, "No space left on device")

    unsafe = SafeStreamHandler(FullStream())
    unsafe.emit(record)
    config = safe_uvicorn_log_config()
    assert config["handlers"]["default"]["class"] == "wakehub.disk.SafeStreamHandler"
    assert config["handlers"]["access"]["class"] == "wakehub.disk.SafeStreamHandler"
