import httpx
import pytest

from wakehub.clients.roku import (
    RokuClient,
    parse_active_app,
    parse_apps,
    parse_device_info,
    parse_media_player,
    parse_tv_active_channel,
    parse_tv_channels,
    require_app_id,
    require_key,
)
from wakehub.errors import UpstreamError, WakeHubError


DEVICE_INFO = """
<device-info>
  <udn>015e5108-9000-1046-8035-b0a737964dfb</udn>
  <serial-number>YN00TEST01</serial-number>
  <device-id>YN00TEST01</device-id>
  <vendor-name>Roku</vendor-name>
  <model-number>4800X</model-number>
  <model-name>Roku Ultra</model-name>
  <model-region>US</model-region>
  <ui-resolution>1080p</ui-resolution>
  <supports-ethernet>true</supports-ethernet>
  <wifi-mac>b0:a7:37:96:4d:fb</wifi-mac>
  <ethernet-mac>b0:a7:37:96:4d:fa</ethernet-mac>
  <network-type>ethernet</network-type>
  <user-device-name>Den</user-device-name>
  <software-version>14.1.4</software-version>
  <software-build>04100</software-build>
  <language>en</language>
  <country>US</country>
  <locale>en_US</locale>
  <time-zone>US/Pacific</time-zone>
  <power-mode>PowerOn</power-mode>
  <supports-suspend>false</supports-suspend>
  <supports-find-remote>true</supports-find-remote>
  <is-tv>false</is-tv>
  <supports-tv-power-control>false</supports-tv-power-control>
  <supports-audio-volume-control>true</supports-audio-volume-control>
  <developer-enabled>false</developer-enabled>
  <search-enabled>true</search-enabled>
  <ecp-setting-mode>enabled</ecp-setting-mode>
</device-info>
"""

LIMITED_INFO = DEVICE_INFO.replace("<ecp-setting-mode>enabled</ecp-setting-mode>", "<ecp-setting-mode>Limited</ecp-setting-mode>")

APPS = """
<apps>
  <app id="12" type="appl" version="5.0.1">Cinema</app>
  <app id="837" type="appl" version="1.2.0">Local News</app>
</apps>
"""

ACTIVE_APP = """
<active-app>
  <app id="12" type="appl" version="5.0.1">Cinema</app>
</active-app>
"""

MEDIA = """
<player error="false" state="play">
  <plugin id="12" name="Cinema" bandwidth="44692475 bps"/>
  <format audio="aac" captions="none" container="mp4" drm="none" video="mpeg4_15" video_res="1280x546"/>
  <buffering current="1000" max="1000" target="0"/>
  <new_stream speed="128000 bps"/>
  <position>6916 ms</position>
  <duration>887999 ms</duration>
  <is_live>false</is_live>
  <runtime>887999 ms</runtime>
  <stream_segment bitrate="0" media_sequence="1" segment_type="mux" time="0"/>
</player>
"""

CHANNELS = """
<tv-channels>
  <channel>
    <number>5.1</number>
    <name>Harbor</name>
    <type>air-digital</type>
    <user-hidden>false</user-hidden>
  </channel>
  <channel>
    <number>8.1</number>
    <name>Field</name>
    <type>air-digital</type>
    <user-hidden>false</user-hidden>
  </channel>
</tv-channels>
"""

ACTIVE_CHANNEL = """
<tv-channel>
  <channel>
    <number>5.1</number>
    <name>Harbor</name>
    <type>air-digital</type>
    <user-hidden>false</user-hidden>
    <active-input>true</active-input>
    <signal-state>valid</signal-state>
    <signal-mode>1080i</signal-mode>
    <program-title>Evening Report</program-title>
  </channel>
</tv-channel>
"""

ICON = b"\xff\xd8\xff fake-jpeg"


def _client(handler) -> RokuClient:
    return RokuClient("10.1.1.8", http=httpx.Client(transport=httpx.MockTransport(handler)))


def test_recorded_xml_fixtures_parse():
    info = parse_device_info(DEVICE_INFO)
    assert info["name"] == "Den"
    assert info["model"] == "Roku Ultra"
    assert info["software_version"] == "14.1.4"
    assert info["network_type"] == "ethernet"
    assert info["supports_tv"] is False
    assert info["supports_find_remote"] is True
    apps = parse_apps(APPS)
    assert [item["id"] for item in apps] == ["12", "837"]
    assert parse_active_app(ACTIVE_APP)["app"]["name"] == "Cinema"
    media = parse_media_player(MEDIA)
    assert media["state"] == "play"
    assert media["position"] == "6916 ms"
    channels = parse_tv_channels(CHANNELS)
    assert channels[0]["number"] == "5.1"
    active = parse_tv_active_channel(ACTIVE_CHANNEL)
    assert active["program_title"] == "Evening Report"


def test_keys_text_launch_and_queries_use_documented_paths(monkeypatch):
    monkeypatch.undo()
    sent = []

    def handler(request):
        sent.append((request.method, str(request.url.path), str(request.url.query)))
        path = request.url.path
        if path == "/query/device-info":
            return httpx.Response(200, text=DEVICE_INFO)
        if path == "/query/apps":
            return httpx.Response(200, text=APPS)
        if path == "/query/active-app":
            return httpx.Response(200, text=ACTIVE_APP)
        if path == "/query/media-player":
            return httpx.Response(200, text=MEDIA)
        if path == "/query/tv-channels":
            return httpx.Response(200, text=CHANNELS)
        if path == "/query/tv-active-channel":
            return httpx.Response(200, text=ACTIVE_CHANNEL)
        if path == "/query/icon/12":
            return httpx.Response(200, content=ICON, headers={"content-type": "image/jpeg"})
        return httpx.Response(200, text="")

    client = _client(handler)
    client.send_key("Home")
    client.send_key("Left", event="down")
    client.send_key("Left", event="up")
    client.send_text("Hi")
    client.launch("12", content_id="abc123", media_type="movie")
    client.install("837")
    client.send_input({"contentId": "abc123"})
    client.search("harbor", kind="tv-show")
    assert client.apps()[0]["name"] == "Cinema"
    assert client.active_app()["app"]["id"] == "12"
    assert client.media_player()["state"] == "play"
    icon = client.icon("12")
    assert icon["content_type"] == "image/jpeg"
    assert icon["size"] == len(ICON)
    channels = client.tv_channels()
    assert channels["active"]["name"] == "Harbor"
    paths = [item[1] for item in sent]
    assert "/keypress/Home" in paths
    assert "/keydown/Left" in paths
    assert "/keyup/Left" in paths
    assert "/keypress/Lit_H" in paths
    assert "/keypress/Lit_i" in paths
    assert "/launch/12" in paths
    assert "/install/837" in paths
    assert "/input" in paths
    assert "/search/browse" in paths
    launch = next(item for item in sent if item[1] == "/launch/12")
    assert "contentId=abc123" in launch[2]
    assert "MediaType=movie" in launch[2]
    client.close()


def test_text_entry_url_encodes_lit_keys(monkeypatch):
    monkeypatch.undo()
    sent = []

    def handler(request):
        sent.append(request.url.raw_path.decode("ascii"))
        return httpx.Response(200, text="")

    client = _client(handler)
    client.send_text("a b")
    assert sent == ["/keypress/Lit_a", "/keypress/Lit_%20", "/keypress/Lit_b"]
    client.close()


def test_rejects_unknown_keys_and_bad_app_ids():
    with pytest.raises(WakeHubError, match="documented remote set"):
        require_key("KEY_HOME")
    with pytest.raises(WakeHubError, match="digits or dev"):
        require_app_id("../etc")
    client = _client(lambda request: httpx.Response(200, text=""))
    with pytest.raises(WakeHubError, match="sequence"):
        client.send_keys(["Home"] * 17)
    with pytest.raises(WakeHubError, match="media type"):
        client.launch("12", media_type="trailer")
    client.close()


def test_maps_403_to_mobile_apps_and_limited_mode(monkeypatch):
    monkeypatch.undo()

    def blocked(request):
        if request.url.path == "/query/device-info":
            return httpx.Response(200, text=DEVICE_INFO)
        return httpx.Response(403, text="")

    client = _client(blocked)
    with pytest.raises(UpstreamError, match="Control by mobile apps"):
        client.send_key("Home")
    client.close()

    def limited(request):
        if request.url.path == "/query/device-info":
            return httpx.Response(200, text=LIMITED_INFO)
        return httpx.Response(403, text="")

    client = _client(limited)
    with pytest.raises(UpstreamError, match="Limited mode"):
        client.send_key("Home")
    client.close()


def test_icon_is_size_capped(monkeypatch):
    monkeypatch.undo()

    def handler(request):
        return httpx.Response(200, content=b"x" * 300000, headers={"content-type": "image/jpeg", "content-length": "300000"})

    client = _client(handler)
    with pytest.raises(UpstreamError, match="size cap"):
        client.icon("12")
    client.close()


def test_roku_rest_and_mcp_cover_the_new_actions(client, hub, monkeypatch):
    created = client.post("/api/v1/rokus", json={"name": "Den", "host": "10.9.8.8"}).json()
    roku_id = created["id"]
    calls = []

    class Fake:
        def __init__(self, *args, **kwargs):
            pass

        def close(self):
            return None

        def send_keys(self, keys, event="press", delay_ms=80):
            calls.append(("keys", keys, event))
            return keys

        def send_text(self, text, delay_ms=40):
            calls.append(("text", text))
            return text

        def launch(self, app_id, content_id=None, media_type=None):
            calls.append(("launch", app_id, content_id, media_type))

        def install(self, app_id):
            calls.append(("install", app_id))

        def send_input(self, params):
            calls.append(("input", params))

        def search(self, keyword, kind=None, title=None, season=None):
            calls.append(("search", keyword, kind))

        def apps(self):
            return parse_apps(APPS)

        def active_app(self):
            return parse_active_app(ACTIVE_APP)

        def icon(self, app_id):
            return {"app_id": app_id, "content_type": "image/jpeg", "size": 3, "data_base64": "Zm9v"}

        def media_player(self):
            return parse_media_player(MEDIA)

        def tv_channels(self):
            return {"channels": parse_tv_channels(CHANNELS), "active": parse_tv_active_channel(ACTIVE_CHANNEL)}

        def device_info(self):
            return parse_device_info(DEVICE_INFO)

    monkeypatch.setattr("wakehub.endpoints.RokuClient", Fake)
    assert client.post(f"/api/v1/rokus/{roku_id}/key", json={"key": "Home"}).status_code == 200
    assert client.post(f"/api/v1/rokus/{roku_id}/text", json={"text": "Hi"}).status_code == 200
    assert client.post(f"/api/v1/rokus/{roku_id}/launch", json={"app_id": "12"}).status_code == 200
    assert client.post(f"/api/v1/rokus/{roku_id}/install", json={"app_id": "12"}).status_code == 200
    assert client.post(f"/api/v1/rokus/{roku_id}/input", json={"params": {"contentId": "z"}}).status_code == 200
    assert client.post(f"/api/v1/rokus/{roku_id}/search", json={"keyword": "harbor"}).status_code == 200
    assert client.get(f"/api/v1/rokus/{roku_id}/apps").json()["apps"][0]["id"] == "12"
    assert client.get(f"/api/v1/rokus/{roku_id}/active-app").json()["app"]["name"] == "Cinema"
    assert client.get(f"/api/v1/rokus/{roku_id}/icon", params={"app_id": "12"}).json()["app_id"] == "12"
    assert client.get(f"/api/v1/rokus/{roku_id}/media").json()["state"] == "play"
    assert client.get(f"/api/v1/rokus/{roku_id}/channels").json()["channels"][0]["name"] == "Harbor"
    info = client.get(f"/api/v1/rokus/{roku_id}/device-info").json()
    assert info["software_version"] == "14.1.4"
    refused = client.post(f"/api/v1/rokus/{roku_id}/key", json={"key": "Nope"})
    assert refused.status_code == 400
    from wakehub.mcp_server import build_server
    import asyncio

    tools = {tool.name for tool in asyncio.run(build_server().list_tools())}
    for name in (
        "roku_key",
        "roku_text",
        "roku_launch",
        "roku_install",
        "roku_input",
        "roku_search",
        "roku_apps",
        "roku_active_app",
        "roku_icon",
        "roku_media",
        "roku_channels",
        "roku_device_info",
    ):
        assert name in tools
    assert ("keys", ["Home"], "press") in calls


def test_salvo_can_launch_and_send_a_roku_key(client, monkeypatch):
    roku = client.post("/api/v1/rokus", json={"name": "Den", "host": "10.9.8.9"}).json()
    created = client.post(
        "/api/v1/salvos",
        json={
            "name": "Movie night",
            "steps": [
                {"target_kind": "roku", "target_id": roku["id"], "action": "launch", "app_id": "12", "delay_seconds": 0},
                {"target_kind": "roku", "target_id": roku["id"], "action": "key", "key": "Play", "delay_seconds": 0},
            ],
        },
    )
    assert created.status_code == 201, created.text
    seen = []
    monkeypatch.setattr("wakehub.power.roku_launch", lambda *args, **kwargs: seen.append("launch"))
    monkeypatch.setattr("wakehub.power.roku_key", lambda *args, **kwargs: seen.append("key"))
    ran = client.post(f"/api/v1/salvos/{created.json()['slug']}/run", json={"confirm": True, "dry_run": False})
    assert ran.status_code == 200, ran.text
    assert seen == ["launch", "key"]
