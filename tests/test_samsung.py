import json

import httpx

from wakehub.clients.samsung import SamsungClient, parse_device_info, samsung_ssdp, validate_key
from wakehub.crypto import decrypt
from wakehub.fingerprint import suggest


INFO_ON = {
    "device": {"PowerState": "on", "name": "Living Room", "modelName": "UN32", "OS": "Tizen", "type": "Samsung SmartTV"},
    "type": "Samsung SmartTV",
    "name": "Living Room",
}
INFO_STANDBY = {"device": {"PowerState": "standby", "name": "Living Room", "type": "Samsung SmartTV"}, "type": "Samsung SmartTV"}


class _Socket:
    def __init__(self, messages):
        self.messages = list(messages)
        self.sent = []

    def recv(self, timeout=None):
        return self.messages.pop(0)

    def send(self, data):
        self.sent.append(json.loads(data))

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def _connect(messages):
    def connect(url, secure, timeout):
        return _Socket(messages)

    return connect


def test_device_info_maps_power_state():
    on = parse_device_info(INFO_ON)
    assert on["power_state"] == "On" and on["on"] is True and on["name"] == "Living Room"
    standby = parse_device_info(INFO_STANDBY)
    assert standby["power_state"] == "Standby" and standby["on"] is False
    assert samsung_ssdp("ST: urn:samsung.com:device:RemoteControlReceiver:1\r\n")
    assert not samsung_ssdp("ST: roku:ecp\r\n")
    assert validate_key("KEY_VOLUP") == "KEY_VOLUP"


def test_pair_stores_an_encrypted_token_and_status_is_off_when_unreachable(client, hub, monkeypatch):
    created = client.post("/api/v1/samsung", json={"name": "Living Room", "host": "10.9.4.20", "mac": "02:00:00:00:00:51", "tags": ["#TV"]})
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["token_set"] is False
    assert "token" not in body

    class Down:
        def device_info(self):
            raise httpx.ConnectError("down")

        def close(self):
            return None

    monkeypatch.setattr(
        "wakehub.power.samsung_client",
        lambda hub, samsung_id: ({"name": "Living Room"}, Down()),
    )
    status = client.get(f"/api/v1/samsung/{body['id']}/status")
    assert status.status_code == 200, status.text
    assert status.json()["power_state"] == "Off"
    assert status.json()["reachable"] is False

    token = "issued-token"
    monkeypatch.setattr(
        "wakehub.power.samsung_client",
        lambda hub, samsung_id: (
            type("Row", (), {"__getitem__": lambda self, key: {"name": "Living Room", "mac": "02:00:00:00:00:51", "token_enc": None, "host": "10.9.4.20"}[key]})(),
            SamsungClient("10.9.4.20", connect=_connect([json.dumps({"event": "ms.channel.connect", "data": {"token": token}})])),
        ),
    )
    paired = client.post(f"/api/v1/samsung/{body['id']}/pair")
    assert paired.status_code == 200, paired.text
    assert paired.json()["token_set"] is True
    stored = hub.query_one("SELECT token_enc FROM samsung_tvs WHERE id = ?", (body["id"],))["token_enc"]
    assert decrypt(hub.cipher, stored) == token
    listed = client.get("/api/v1/samsung").json()
    assert listed[0]["token_set"] is True
    assert "token" not in listed[0]


def test_power_on_sends_wol_and_key_power_only_in_standby(client, monkeypatch):
    created = client.post("/api/v1/samsung", json={"name": "Den", "host": "10.9.4.21", "mac": "02:00:00:00:00:52"}).json()
    packets = []
    keys = []

    class Client:
        def __init__(self, state):
            self.state = state

        def device_info(self):
            return dict(self.state)

        def send_key(self, key):
            keys.append(key)
            return ""

        def close(self):
            return None

    monkeypatch.setattr("wakehub.wol.send_magic_packet", lambda packet, broadcast, port: packets.append((broadcast, port)))
    monkeypatch.setattr("wakehub.wol.build_magic_packet", lambda mac: b"packet")
    monkeypatch.setattr("wakehub.power.samsung_client", lambda hub, samsung_id: ( {"name": "Den", "mac": "02:00:00:00:00:52"}, Client({"reachable": True, "power_state": "On", "on": True, "name": "Den", "model": ""})))
    on = client.post(f"/api/v1/samsung/{created['id']}/power", json={"action": "on", "confirm": False})
    assert on.status_code == 200, on.text
    assert packets == [("255.255.255.255", 9)]
    assert keys == []

    monkeypatch.setattr("wakehub.power.samsung_client", lambda hub, samsung_id: ({"name": "Den", "mac": "02:00:00:00:00:52"}, Client({"reachable": True, "power_state": "Standby", "on": False, "name": "Den", "model": ""})))
    again = client.post(f"/api/v1/samsung/{created['id']}/power", json={"action": "on"})
    assert again.status_code == 200, again.text
    assert keys == ["KEY_POWER"]

    refused = client.post(f"/api/v1/samsung/{created['id']}/power", json={"action": "off", "confirm": False})
    assert refused.status_code == 409
    monkeypatch.setattr("wakehub.power.samsung_client", lambda hub, samsung_id: ({"name": "Den", "mac": "02:00:00:00:00:52"}, Client({"reachable": True, "power_state": "On", "on": True, "name": "Den", "model": ""})))
    off = client.post(f"/api/v1/samsung/{created['id']}/power", json={"action": "off", "confirm": True})
    assert off.status_code == 200, off.text
    assert keys == ["KEY_POWER", "KEY_POWER"]


def test_send_key_and_reject_a_free_form_string(client, monkeypatch):
    created = client.post("/api/v1/samsung", json={"name": "Kitchen", "host": "10.9.4.22", "mac": "02:00:00:00:00:53"}).json()
    sent = []

    class Client:
        def send_key(self, key):
            sent.append(key)
            return ""

        def close(self):
            return None

    monkeypatch.setattr("wakehub.power.samsung_client", lambda hub, samsung_id: ({"name": "Kitchen"}, Client()))
    volume = client.post(f"/api/v1/samsung/{created['id']}/key", json={"key": "KEY_VOLUP"})
    assert volume.status_code == 200, volume.text
    assert sent == ["KEY_VOLUP"]
    rejected = client.post(f"/api/v1/samsung/{created['id']}/key", json={"key": "drop table"})
    assert rejected.status_code == 400


def test_samsung_info_page_is_suggested_as_a_tv():
    found = suggest(vendor="", mac="", ports={8001}, http_kinds=["samsung"], mdns=[])
    assert found["type"] == "samsung" and found["confidence"] == "high" and found["prefill"]["kind"] == "samsung"
    vendor = suggest(vendor="Samsung Electronics", mac="00:00:00:00:00:01", ports={8001}, http_kinds=[], mdns=[])
    assert vendor["type"] == "samsung"
