"""Constants for the Wake Hub integration."""

DOMAIN = "wakehub"

CONF_URL = "url"
CONF_TOKEN = "token"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_KINDS = "kinds"

DEFAULT_SCAN_INTERVAL = 30

KINDS = (
    "device",
    "pdu",
    "amt",
    "jetkvm",
    "plug",
    "ups",
    "roku",
    "samsung",
    "tag",
    "salvo",
)

PLATFORMS = ("switch", "button", "binary_sensor", "sensor")
