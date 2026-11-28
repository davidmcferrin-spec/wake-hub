"""Shared mocks for the Home Assistant integration tests."""

BASE = "http://hub.example:8765"
TOKEN = "super-secret-token"


LISTS = (
    "/api/v1/devices",
    "/api/v1/status",
    "/api/v1/pdus",
    "/api/v1/amt",
    "/api/v1/jetkvm",
    "/api/v1/plugs",
    "/api/v1/ups",
    "/api/v1/rokus",
    "/api/v1/samsung",
    "/api/v1/tags",
    "/api/v1/salvos",
)


def mock_lists(aioclient_mock, base=BASE, overrides=None):
    payloads = {path: [] for path in LISTS}
    payloads.update(overrides or {})
    for path, body in payloads.items():
        aioclient_mock.get(f"{base}{path}", json=body)
