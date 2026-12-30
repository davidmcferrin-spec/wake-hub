from wakehub.clients.android_tv import (
    AndroidTvSession,
    key_command,
    parse_foreground,
    parse_packages,
    parse_wakefulness,
    require_key,
    require_package,
    text_command,
    text_commands,
)
from wakehub.errors import ConfirmationRequired, UpstreamError, WakeHubError
import pytest


POWER = """
Power Manager State:
  mWakefulness=Awake
  mWakefulnessChanging=false
"""

WINDOW = """
  mCurrentFocus=Window{3a1b2c u0 com.google.android.tvlauncher/.MainActivity}
"""

PACKAGES = """
package:com.google.android.youtube.tv
package:com.netflix.ninja
"""


class FakeAdb:
    def __init__(self, replies=None, authorized=True, fail=None):
        self.replies = replies or {}
        self.authorized = authorized
        self.fail = fail
        self.commands = []

    def connect(self):
        if self.fail:
            raise UpstreamError(self.fail)

    def shell(self, command):
        self.commands.append(command)
        if command not in self.replies and command.startswith("input "):
            return ""
        if command not in self.replies and command.startswith("monkey "):
            return "Events injected: 1"
        return self.replies.get(command, "")

    def close(self):
        return None


class FakeRemote:
    def __init__(self, paired=True, fail=None):
        self.paired = paired
        self.fail = fail
        self.keys = []
        self.started = False

    def connect(self):
        if self.fail:
            raise UpstreamError(self.fail)

    def start_pairing(self):
        self.started = True

    def finish_pairing(self, code):
        self.paired = True
        self.code = code

    def send_key(self, key, direction):
        self.keys.append((key, direction))

    def send_text(self, text):
        self.text = text

    def launch(self, target):
        self.launched = target

    def status(self):
        return {"on": True, "app": "com.google.android.tvlauncher", "model": "Shield", "manufacturer": "NVIDIA"}

    def close(self):
        return None


def test_parsers_and_command_builders():
    assert parse_wakefulness(POWER)["power_state"] == "On"
    assert parse_foreground(WINDOW) == "com.google.android.tvlauncher"
    assert [item["id"] for item in parse_packages(PACKAGES)] == [
        "com.google.android.youtube.tv",
        "com.netflix.ninja",
    ]
    assert key_command("Home") == "input keyevent KEYCODE_HOME"
    assert key_command("Select", "down") == "input keyevent --down KEYCODE_DPAD_CENTER"
    assert "hello%sworld" in text_command("hello world")
    split = text_commands("50%sale")
    assert len(split) == 2
    assert "50%" in split[0]
    assert "sale" in split[1]
    with pytest.raises(WakeHubError):
        require_key("KEYCODE_POWER")
    with pytest.raises(WakeHubError):
        require_package("../bin")
    with pytest.raises(WakeHubError):
        text_command("bad\nline")


def test_adb_status_keys_and_launch():
    adb = FakeAdb(
        {
            "dumpsys power": POWER,
            "dumpsys window": WINDOW,
            "cmd package query-intent-activities -a android.intent.action.MAIN -c android.intent.category.LEANBACK_LAUNCHER": PACKAGES,
            "getprop ro.product.model": "SHIELD Android TV",
            "getprop ro.build.version.release": "11",
            "getprop ro.product.manufacturer": "NVIDIA",
        }
    )
    session = AndroidTvSession("10.0.0.8", transport="adb", adb=adb)
    status = session.status()
    assert status["on"] is True
    assert status["app"] == "com.google.android.tvlauncher"
    assert status["transport"] == "adb"
    session.send_key("Home")
    session.launch("com.netflix.ninja")
    assert "input keyevent KEYCODE_HOME" in adb.commands
    assert any(item.startswith("monkey -p com.netflix.ninja") for item in adb.commands)
    info = session.device_info()
    assert info["model"] == "SHIELD Android TV"
    assert info["android_version"] == "11"


def test_auto_falls_back_to_remote_and_names_the_transport():
    adb = FakeAdb(fail="unauthorized")
    remote = FakeRemote()
    session = AndroidTvSession("10.0.0.9", transport="auto", adb=adb, remote=remote)
    status = session.status()
    assert status["transport"] == "remote"
    assert status["model"] == "Shield"
    session.send_key("Back")
    assert remote.keys == [("KEYCODE_BACK", "SHORT")]


def test_sleep_needs_confirm_and_adb_only_does_not_fall_back():
    session = AndroidTvSession("10.0.0.10", transport="adb", adb=FakeAdb(fail="offline"), remote=FakeRemote())
    with pytest.raises(ConfirmationRequired):
        session.send_key("Sleep")
    with pytest.raises(UpstreamError, match="ADB failed"):
        session.status()


def test_remote_pair_code_is_checked():
    remote = FakeRemote(paired=False)
    session = AndroidTvSession("10.0.0.11", transport="remote", remote=remote)
    session.start_remote_pair()
    assert remote.started is True
    with pytest.raises(WakeHubError, match="6 hex"):
        session.finish_remote_pair("12")
    session.finish_remote_pair("A1B2C3")
    assert remote.code == "A1B2C3"


def test_android_tv_crud_and_confirm(client, monkeypatch):
    created = client.post("/api/v1/android-tvs", json={"name": "Shield", "host": "10.9.7.7", "transport": "adb"})
    assert created.status_code == 201, created.text
    tv_id = created.json()["id"]
    assert created.json()["transport"] == "adb"
    listed = client.get("/api/v1/android-tvs").json()
    assert listed[0]["name"] == "Shield"

    class Session:
        def status(self):
            return {"power_state": "On", "on": True, "app": "com.google.android.tvlauncher", "transport": "adb", "reachable": True}

        def power(self, action, confirm=False):
            return {"action": action, "ok": True, "power_state": "Standby" if action == "off" else "On"}

        def send_keys(self, keys, event="press", delay_ms=80, confirm=False):
            return keys

        def send_text(self, text):
            return text

        def launch(self, target):
            return target

        def apps(self):
            return [{"id": "com.netflix.ninja", "name": "com.netflix.ninja"}]

        def device_info(self):
            return {"model": "SHIELD", "android_version": "11", "manufacturer": "NVIDIA", "transport": "adb"}

        def pair_adb(self):
            return {"paired": True, "transport": "adb"}

        def start_remote_pair(self):
            return {"pairing": True, "transport": "remote"}

        def finish_remote_pair(self, code):
            return {"paired": True, "transport": "remote"}

        def close(self):
            return None

    monkeypatch.setattr("wakehub.endpoints.android_tv_session", lambda hub, tv_id: ({"name": "Shield", "id": tv_id}, Session()))
    assert client.get(f"/api/v1/android-tvs/{tv_id}/status").json()["power_state"] == "On"
    refused = client.post(f"/api/v1/android-tvs/{tv_id}/power", json={"action": "off", "confirm": False})
    assert refused.status_code == 409
    assert client.post(f"/api/v1/android-tvs/{tv_id}/power", json={"action": "off", "confirm": True}).status_code == 200
    sleep = client.post(f"/api/v1/android-tvs/{tv_id}/key", json={"key": "Sleep"})
    assert sleep.status_code == 409
    assert client.post(f"/api/v1/android-tvs/{tv_id}/key", json={"key": "Home"}).status_code == 200
    assert client.post(f"/api/v1/android-tvs/{tv_id}/text", json={"text": "hello"}).status_code == 200
    assert client.post(f"/api/v1/android-tvs/{tv_id}/launch", json={"app": "com.netflix.ninja"}).status_code == 200
    assert client.get(f"/api/v1/android-tvs/{tv_id}/apps").json()["apps"][0]["id"] == "com.netflix.ninja"
    assert client.get(f"/api/v1/android-tvs/{tv_id}/device-info").json()["model"] == "SHIELD"
    bad = client.post(f"/api/v1/android-tvs/{tv_id}/key", json={"key": "Home", "delay_ms": True})
    assert bad.status_code == 422


def test_salvo_can_launch_an_android_tv_app(client, monkeypatch):
    tv = client.post("/api/v1/android-tvs", json={"name": "Shield", "host": "10.9.7.8"}).json()
    created = client.post(
        "/api/v1/salvos",
        json={
            "name": "Shield movie",
            "steps": [
                {"target_kind": "android_tv", "target_id": tv["id"], "action": "launch", "app_id": "com.netflix.ninja", "delay_seconds": 0},
                {"target_kind": "android_tv", "target_id": tv["id"], "action": "key", "key": "Play", "delay_seconds": 0},
            ],
        },
    )
    assert created.status_code == 201, created.text
    seen = []
    monkeypatch.setattr("wakehub.power.android_tv_launch", lambda *args, **kwargs: seen.append("launch"))
    monkeypatch.setattr("wakehub.power.android_tv_key", lambda *args, **kwargs: seen.append("key"))
    ran = client.post(f"/api/v1/salvos/{created.json()['slug']}/run", json={"confirm": True, "dry_run": False})
    assert ran.status_code == 200, ran.text
    assert seen == ["launch", "key"]


def test_tag_salvo_accepts_android_package_and_sleep(client):
    created = client.post(
        "/api/v1/salvos",
        json={
            "name": "Tagged shield",
            "steps": [
                {"target_kind": "tag", "tags": ["#TV"], "action": "launch", "app_id": "com.netflix.ninja", "delay_seconds": 0},
                {"target_kind": "tag", "tags": ["#TV"], "action": "key", "key": "Sleep", "delay_seconds": 0},
            ],
        },
    )
    assert created.status_code == 201, created.text


def test_text_budget_covers_the_remote_fallback(monkeypatch):
    class SlowAdb(FakeAdb):
        def shell(self, command):
            import time

            time.sleep(0.05)
            raise UpstreamError("slow")

    remote = FakeRemote()
    session = AndroidTvSession("10.0.0.12", transport="auto", adb=SlowAdb(fail=None), remote=remote)
    monkeypatch.setattr("wakehub.clients.android_tv.TEXT_BUDGET_S", 0.01)
    with pytest.raises(UpstreamError, match="ran out of time"):
        session.send_text("hello")
    assert not hasattr(remote, "text")


def test_remote_transport_uses_the_real_library_on_the_shared_loop(tmp_path, monkeypatch):
    from androidtvremote2 import AndroidTVRemote
    from androidtvremote2.certificate_generator import generate_selfsigned_cert

    from wakehub.clients.android_remote import RemoteProtocolTransport

    cert, key = generate_selfsigned_cert("wake-hub-test")
    certfile = tmp_path / "remote.crt"
    keyfile = tmp_path / "remote.key"
    certfile.write_bytes(cert)
    keyfile.write_bytes(key)
    seen = {}

    async def stub_connect(self):
        seen["loop"] = self._loop
        seen["host"] = self.host

    monkeypatch.setattr(AndroidTVRemote, "async_connect", stub_connect)
    transport = RemoteProtocolTransport("10.0.0.13", str(certfile), str(keyfile))
    transport.connect()
    assert seen["host"] == "10.0.0.13"
    assert seen["loop"] is not None
    assert seen["loop"].is_running()
    transport.close()


def test_remote_pair_keeps_one_client_between_start_and_finish(client, monkeypatch):
    tv = client.post("/api/v1/android-tvs", json={"name": "Shield", "host": "10.9.7.9"}).json()
    created = []

    class Remote:
        def __init__(self):
            created.append(self)
            self.started = False

        def start_pairing(self):
            self.started = True

        def finish_pairing(self, code):
            if not self.started:
                raise UpstreamError("Called async_finish_pairing after disconnect")
            self.code = code

        def close(self):
            return None

    class Session:
        def __init__(self):
            self.remote = Remote()
            self.adb = None

        def start_remote_pair(self):
            self.remote.start_pairing()

        def close(self):
            if self.remote is not None:
                self.remote.close()

    monkeypatch.setattr(
        "wakehub.endpoints.android_tv_session",
        lambda hub, tv_id: ({"name": "Shield", "id": tv_id}, Session()),
    )
    started = client.post(f"/api/v1/android-tvs/{tv['id']}/remote-pair", json={})
    assert started.status_code == 200, started.text
    finished = client.post(f"/api/v1/android-tvs/{tv['id']}/remote-pair", json={"code": "A1B2C3"})
    assert finished.status_code == 200, finished.text
    assert len(created) == 1
    assert created[0].code == "A1B2C3"


def test_secrets_are_not_cached_when_the_disk_is_full(hub, monkeypatch):
    from wakehub.endpoints import ensure_android_secrets
    from wakehub.errors import WakeHubError

    def full(*_args, **_kwargs):
        raise WakeHubError("disk is full")

    monkeypatch.setattr(hub, "write", full)
    with pytest.raises(WakeHubError, match="disk is full"):
        ensure_android_secrets(hub)
    assert getattr(hub, "_android_secrets", None) is None
    assert hub.setting("android_adb_key") is None


def test_remote_cert_files_stay_private_and_reuse_one_path(hub):
    from wakehub.endpoints import _materialize_remote_cert, ensure_android_secrets

    secrets = ensure_android_secrets(hub)
    first = _materialize_remote_cert(hub, secrets)
    second = _materialize_remote_cert(hub, secrets)
    assert first == second
    from pathlib import Path

    assert Path(first[0]).stat().st_mode & 0o777 == 0o600
    assert Path(first[1]).stat().st_mode & 0o777 == 0o600


def _varint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def test_dead_remote_connection_reconnects_or_fails(tmp_path):
    import asyncio
    import socket
    import ssl
    import threading
    import time

    from androidtvremote2.certificate_generator import generate_selfsigned_cert
    from androidtvremote2.remotemessage_pb2 import RemoteMessage

    from wakehub.clients.android_remote import RemoteProtocolTransport

    cert, key = generate_selfsigned_cert("wake-hub-tv")
    certfile = tmp_path / "server.crt"
    keyfile = tmp_path / "server.key"
    certfile.write_bytes(cert)
    keyfile.write_bytes(key)
    client_cert, client_key = generate_selfsigned_cert("wake-hub")
    client_certfile = tmp_path / "client.crt"
    client_keyfile = tmp_path / "client.key"
    client_certfile.write_bytes(client_cert)
    client_keyfile.write_bytes(client_key)

    state = {"on": True, "writers": [], "keys": 0}
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    def frame(message: RemoteMessage) -> bytes:
        payload = message.SerializeToString()
        return _varint(len(payload)) + payload

    async def handle(reader, writer):
        state["writers"].append(writer)
        configure = RemoteMessage()
        configure.remote_configure.code1 = 1 | 2 | 32 | 512
        configure.remote_configure.device_info.model = "Shield"
        configure.remote_configure.device_info.vendor = "NVIDIA"
        writer.write(frame(configure))
        started = RemoteMessage()
        started.remote_start.started = state["on"]
        writer.write(frame(started))
        await writer.drain()
        try:
            while True:
                header = await reader.read(1)
                if not header:
                    break
                length = header[0]
                body = await reader.readexactly(length)
                incoming = RemoteMessage()
                incoming.ParseFromString(body)
                if incoming.HasField("remote_key_inject"):
                    state["keys"] += 1
        except (asyncio.IncompleteReadError, ConnectionError):
            return

    loop = asyncio.new_event_loop()

    def serve():
        asyncio.set_event_loop(loop)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(certfile), str(keyfile))
        server = loop.run_until_complete(asyncio.start_server(handle, "127.0.0.1", port, ssl=context))
        state["server"] = server
        loop.run_forever()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    deadline = time.monotonic() + 3
    while "server" not in state and time.monotonic() < deadline:
        time.sleep(0.02)

    transport = RemoteProtocolTransport(
        "127.0.0.1",
        str(client_certfile),
        str(client_keyfile),
        api_port=port,
    )
    try:
        first = transport.status()
        assert first["on"] is True
        writer = state["writers"][-1]
        loop.call_soon_threadsafe(writer.close)
        time.sleep(0.2)
        state["on"] = False
        second = transport.status()
        assert second["on"] is False
        transport.send_key("KEYCODE_HOME", "SHORT")
        deadline = time.monotonic() + 2
        while state["keys"] < 1 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert state["keys"] >= 1
        loop.call_soon_threadsafe(state["server"].close)
        for writer in list(state["writers"]):
            loop.call_soon_threadsafe(writer.close)
        time.sleep(0.2)
        with pytest.raises(UpstreamError):
            transport.status()
    finally:
        transport.close()
        loop.call_soon_threadsafe(loop.stop)


def test_remove_and_host_update_close_the_cached_session(client, hub, monkeypatch):
    tv = client.post("/api/v1/android-tvs", json={"name": "Shield", "host": "10.9.7.30"}).json()
    closed = []

    class Session:
        def status(self):
            return {"power_state": "On", "on": True, "app": "", "transport": "adb", "reachable": True}

        def close(self):
            closed.append(True)

    monkeypatch.setattr(
        "wakehub.endpoints.android_tv_session",
        lambda hub, tv_id: (
            {"name": "Shield", "host": "10.9.7.30", "adb_port": 5555, "transport": "auto", "id": tv_id},
            Session(),
        ),
    )
    assert client.get(f"/api/v1/android-tvs/{tv['id']}/status").status_code == 200
    assert tv["id"] in hub._android_sessions
    patched = client.patch(f"/api/v1/android-tvs/{tv['id']}", json={"host": "10.9.7.31"})
    assert patched.status_code == 200, patched.text
    assert tv["id"] not in getattr(hub, "_android_sessions", {})
    assert closed
    closed.clear()
    assert client.get(f"/api/v1/android-tvs/{tv['id']}/status").status_code == 200
    removed = client.delete(f"/api/v1/android-tvs/{tv['id']}")
    assert removed.status_code == 204
    assert tv["id"] not in getattr(hub, "_android_sessions", {})
    assert closed


def test_mixed_tag_skips_targets_the_step_does_not_apply_to(client, monkeypatch):
    roku = client.post("/api/v1/rokus", json={"name": "Roku", "host": "10.9.7.40", "tags": ["#TV"]}).json()
    tv = client.post("/api/v1/android-tvs", json={"name": "Shield", "host": "10.9.7.41", "tags": ["#TV"]}).json()
    created = client.post(
        "/api/v1/salvos",
        json={
            "name": "Mixed TV",
            "on_error": "stop",
            "steps": [
                {"target_kind": "tag", "tags": ["#TV"], "action": "launch", "app_id": "com.netflix.ninja", "delay_seconds": 0},
                {"target_kind": "tag", "tags": ["#TV"], "action": "key", "key": "Sleep", "delay_seconds": 0},
            ],
        },
    )
    assert created.status_code == 201, created.text
    seen = []
    monkeypatch.setattr("wakehub.power.roku_launch", lambda *args, **kwargs: seen.append("roku-launch"))
    monkeypatch.setattr("wakehub.power.roku_key", lambda *args, **kwargs: seen.append("roku-key"))
    monkeypatch.setattr("wakehub.power.android_tv_launch", lambda *args, **kwargs: seen.append(("android-launch", args[2])))
    monkeypatch.setattr("wakehub.power.android_tv_key", lambda *args, **kwargs: seen.append(("android-key", kwargs.get("key"))))
    ran = client.post(f"/api/v1/salvos/{created.json()['slug']}/run", json={"confirm": True, "dry_run": False})
    assert ran.status_code == 200, ran.text
    body = ran.json()
    assert body["stopped"] is False
    skipped = [item for item in body["results"] if item.get("detail") == "skipped"]
    assert {item["kind"] for item in skipped} == {"roku"}
    assert ("android-launch", "com.netflix.ninja") in seen
    assert ("android-key", "Sleep") in seen
    assert "roku-launch" not in seen
    assert "roku-key" not in seen
    assert roku["id"] and tv["id"]


def test_empty_tag_launch_is_skipped_and_the_salvo_continues(client, monkeypatch):
    lamp = client.post("/api/v1/plugs", json={"name": "Lamp", "kind": "shelly", "host": "10.9.7.50"}).json()
    created = client.post(
        "/api/v1/salvos",
        json={
            "name": "Empty tag",
            "on_error": "stop",
            "steps": [
                {"target_kind": "tag", "tags": ["#Nobody"], "action": "launch", "app_id": "12", "delay_seconds": 0},
                {"target_kind": "plug", "target_id": lamp["id"], "action": "off", "delay_seconds": 0},
            ],
        },
    )
    assert created.status_code == 201, created.text
    seen = []
    monkeypatch.setattr("wakehub.power.plug_power", lambda *args, **kwargs: seen.append("plug"))
    ran = client.post(f"/api/v1/salvos/{created.json()['slug']}/run", json={"confirm": True, "dry_run": False})
    assert ran.status_code == 200, ran.text
    body = ran.json()
    assert body["stopped"] is False
    assert body["results"][0]["detail"] == "skipped: no tagged devices"
    assert body["results"][0]["ok"] is True
    assert seen == ["plug"]
