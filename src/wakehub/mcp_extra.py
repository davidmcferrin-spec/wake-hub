"""MCP tools for PDUs, AMT, JetKVM, plugs, UPS, scans and metrics."""

from __future__ import annotations

from typing import Any

from wakehub import endpoints as ends
from wakehub import metrics as series
from wakehub import power as actions
from wakehub import scan as scansvc
from wakehub.hub import get_hub


def register(server) -> None:
    from wakehub.mcp_server import expose

    @server.tool()
    @expose
    def list_pdus() -> list[dict[str, Any]]:
        """List Synaccess PDUs. Passwords are not included."""
        return ends.list_pdus(get_hub())

    @server.tool()
    @expose
    def add_pdu(name: str, host: str, username: str = "admin", password: str = "", port: int = 80, use_tls: bool = False, insecure_tls: bool = False, outlet_names: dict[str, str] | None = None, credential_profile_id: int | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        """Add a Synaccess netBooter by IP. The password is stored encrypted. insecure_tls skips certificate checks for that PDU only. credential_profile_id uses a saved login instead. tags are free-form, such as #Office."""
        return ends.add_pdu(get_hub(), {"name": name, "host": host, "username": username, "password": password, "port": port, "use_tls": use_tls, "insecure_tls": insecure_tls, "outlet_names": outlet_names, "credential_profile_id": credential_profile_id, "tags": tags})

    @server.tool()
    @expose
    def update_pdu(pdu_id: int, name: str | None = None, host: str | None = None, username: str | None = None, password: str | None = None, port: int | None = None, use_tls: bool | None = None, insecure_tls: bool | None = None, outlet_names: dict[str, str] | None = None, credential_profile_id: int | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        """Edit a PDU. Omit a field to leave it unchanged."""
        payload = {key: value for key, value in {"name": name, "host": host, "username": username, "password": password, "port": port, "use_tls": use_tls, "insecure_tls": insecure_tls, "outlet_names": outlet_names, "credential_profile_id": credential_profile_id, "tags": tags}.items() if value is not None}
        return ends.update_pdu(get_hub(), pdu_id, payload)

    @server.tool()
    @expose
    def remove_pdu(pdu_id: int) -> dict[str, Any]:
        """Remove a PDU record. This does not switch its outlets."""
        ends.remove_pdu(get_hub(), pdu_id)
        return {"removed": pdu_id}

    @server.tool()
    @expose
    def list_pdu_outlets(pdu_id: int) -> dict[str, Any]:
        """List outlet names and on/off state from the status command. Current is per inlet bank, not per outlet, on an NP-1601DU. This does not read names from the web UI."""
        return actions.list_pdu_outlets(get_hub(), pdu_id)

    @server.tool()
    @expose
    def pdu_name_diagnostics(pdu_id: int) -> dict[str, Any]:
        """Status code, content type and the first 8 KB of each page from the last outlet-name read. Credentials and cookies are redacted."""
        return ends.pdu_name_diagnostics(get_hub(), pdu_id)

    @server.tool()
    @expose
    def refresh_pdu_outlet_names(pdu_id: int) -> dict[str, Any]:
        """Read outlet names from the PDU and store them. Names typed on the PDU record are kept and win over the device."""
        return ends.refresh_pdu_outlet_names(get_hub(), pdu_id)

    @server.tool()
    @expose
    def update_pdu_outlet(pdu_id: int, outlet: int, tags: list[str] | None = None) -> dict[str, Any]:
        """Set the tags on one PDU outlet. Tags are matched without a leading # and are case-insensitive."""
        from wakehub.endpoints import update_pdu_outlet as save_outlet

        return save_outlet(get_hub(), pdu_id, outlet, {"tags": tags or []})

    @server.tool()
    @expose
    def set_pdu_outlet(pdu_id: int, outlet: int, action: str, confirm: bool = False) -> dict[str, Any]:
        """Turn a PDU outlet on or off, or reboot it. off and reboot require confirm=true."""
        return actions.set_pdu_outlet(get_hub(), pdu_id, outlet, action, confirm=confirm, source="mcp")

    @server.tool()
    @expose
    def list_amt() -> list[dict[str, Any]]:
        """List Intel AMT endpoints. Passwords are not included."""
        return ends.list_amt(get_hub())

    @server.tool()
    @expose
    def add_amt(name: str, host: str, password: str, username: str = "admin", port: int | None = None, use_tls: bool = False, insecure_tls: bool = False, device_id: int | None = None, credential_profile_id: int | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        """Add an Intel AMT or vPro endpoint. Port 16992 is HTTP and 16993 is TLS. insecure_tls allows that device's self-signed certificate."""
        return ends.add_amt(get_hub(), {"name": name, "host": host, "password": password, "username": username, "port": port, "use_tls": use_tls, "insecure_tls": insecure_tls, "device_id": device_id, "credential_profile_id": credential_profile_id, "tags": tags})

    @server.tool()
    @expose
    def update_amt(amt_id: int, name: str | None = None, host: str | None = None, password: str | None = None, port: int | None = None, use_tls: bool | None = None, insecure_tls: bool | None = None, username: str | None = None, device_id: int | None = None, credential_profile_id: int | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        """Edit an AMT endpoint."""
        payload = {key: value for key, value in {"name": name, "host": host, "password": password, "port": port, "use_tls": use_tls, "insecure_tls": insecure_tls, "username": username, "device_id": device_id, "credential_profile_id": credential_profile_id, "tags": tags}.items() if value is not None}
        return ends.update_amt(get_hub(), amt_id, payload)

    @server.tool()
    @expose
    def remove_amt(amt_id: int) -> dict[str, Any]:
        """Remove an AMT endpoint."""
        ends.remove_amt(get_hub(), amt_id)
        return {"removed": amt_id}

    @server.tool()
    @expose
    def amt_power_state(amt_id: int) -> dict[str, Any]:
        """Read the AMT power state and which power changes the firmware advertises."""
        return actions.amt_state(get_hub(), amt_id)

    @server.tool()
    @expose
    def amt_power(amt_id: int, action: str, confirm: bool = False) -> dict[str, Any]:
        """Change AMT power. action is on (2), off (8, hard off), reboot (10, reset), cycle (5), or shutdown (12, graceful). off, reboot, cycle, and shutdown require confirm=true. off_hard is refused: use off. An action the firmware does not list in AvailableRequestedPowerStates is refused. Works whether or not the endpoint is linked to a computer."""
        return actions.amt_power(get_hub(), amt_id, action, confirm=confirm, source="mcp")

    @server.tool()
    @expose
    def list_jetkvm() -> list[dict[str, Any]]:
        """List JetKVM endpoints, including the console URL. Passwords are not included."""
        return ends.list_jetkvm(get_hub())

    @server.tool()
    @expose
    def add_jetkvm(name: str, host: str, password: str = "", username: str = "", port: int | None = None, use_tls: bool = False, insecure_tls: bool = False, extension: str = "", poll_metrics: bool = False, device_id: int | None = None, credential_profile_id: int | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        """Add a JetKVM by IP. Leave password empty when the device is in no-password mode. insecure_tls skips certificate checks for that device only. extension is atx-power or dc-power. poll_metrics opens a WebRTC session on the metrics interval and should stay off unless the DC extension is installed."""
        return ends.add_jetkvm(get_hub(), {"name": name, "host": host, "password": password, "username": username, "port": port, "use_tls": use_tls, "insecure_tls": insecure_tls, "extension": extension, "poll_metrics": poll_metrics, "device_id": device_id, "credential_profile_id": credential_profile_id, "tags": tags})

    @server.tool()
    @expose
    def update_jetkvm(jetkvm_id: int, name: str | None = None, host: str | None = None, password: str | None = None, username: str | None = None, port: int | None = None, use_tls: bool | None = None, insecure_tls: bool | None = None, extension: str | None = None, poll_metrics: bool | None = None, device_id: int | None = None, credential_profile_id: int | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        """Edit a JetKVM endpoint. poll_metrics is off by default because a poll takes the device's single WebRTC session."""
        payload = {key: value for key, value in {"name": name, "host": host, "password": password, "username": username, "port": port, "use_tls": use_tls, "insecure_tls": insecure_tls, "extension": extension, "poll_metrics": poll_metrics, "device_id": device_id, "credential_profile_id": credential_profile_id, "tags": tags}.items() if value is not None}
        return ends.update_jetkvm(get_hub(), jetkvm_id, payload)

    @server.tool()
    @expose
    def remove_jetkvm(jetkvm_id: int) -> dict[str, Any]:
        """Remove a JetKVM endpoint."""
        ends.remove_jetkvm(get_hub(), jetkvm_id)
        return {"removed": jetkvm_id}

    @server.tool()
    @expose
    def jetkvm_status(jetkvm_id: int) -> dict[str, Any]:
        """Read JetKVM reachability. When the WebRTC session connects, also returns ATX power and HDD LEDs or DC power."""
        return actions.jetkvm_status(get_hub(), jetkvm_id)

    @server.tool()
    @expose
    def jetkvm_power(jetkvm_id: int, action: str, confirm: bool = False, extension: str = "auto") -> dict[str, Any]:
        """JetKVM power. ATX actions are power-short, power-long and reset. DC actions are dc-on and dc-off. power-long, reset and dc-off require confirm=true. extension is auto, atx-power, or dc-power."""
        return actions.jetkvm_power(get_hub(), jetkvm_id, action, confirm=confirm, source="mcp", extension=extension)

    @server.tool()
    @expose
    def jetkvm_console(jetkvm_id: int) -> dict[str, Any]:
        """Return the URL that opens this JetKVM's web console in a browser."""
        from wakehub.endpoints import _row, public_jetkvm

        row = _row(get_hub(), "jetkvm", jetkvm_id)
        return {"url": public_jetkvm(row)["console_url"], "jetkvm_id": jetkvm_id}

    @server.tool()
    @expose
    def list_plugs() -> list[dict[str, Any]]:
        """List Shelly and Kasa smart plugs. Credentials are not included. power_w is the latest watts the plug reported, or null. power_w_at is the UTC time of that reading."""
        return ends.list_plugs(get_hub())

    @server.tool()
    @expose
    def add_plug(name: str, kind: str, host: str, username: str = "", password: str = "", protocol: str = "auto", port: int = 80, insecure_tls: bool = False, switch_id: int = 0, device_id: int | None = None, credential_profile_id: int | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        """Add a plug. kind is shelly or kasa. Kasa protocol is auto, xor (port 9999) or klap. Kasa username is the TP-Link account email."""
        return ends.add_plug(get_hub(), {"name": name, "kind": kind, "host": host, "username": username, "password": password, "protocol": protocol, "port": port, "insecure_tls": insecure_tls, "switch_id": switch_id, "device_id": device_id, "credential_profile_id": credential_profile_id, "tags": tags})

    @server.tool()
    @expose
    def update_plug(plug_id: int, name: str | None = None, host: str | None = None, password: str | None = None, protocol: str | None = None, kind: str | None = None, port: int | None = None, username: str | None = None, insecure_tls: bool | None = None, switch_id: int | None = None, device_id: int | None = None, credential_profile_id: int | None = None, tags: list[str] | None = None, sensor_names: dict[str, str] | None = None, sensor_alerts: dict[str, Any] | None = None) -> dict[str, Any]:
        """Edit a plug. sensor_names maps a sensor key such as temperature:100 to a friendly name. sensor_alerts maps that key to role, high_c, optional low_c, and delay_seconds."""
        payload = {key: value for key, value in {"name": name, "host": host, "password": password, "protocol": protocol, "kind": kind, "port": port, "username": username, "insecure_tls": insecure_tls, "switch_id": switch_id, "device_id": device_id, "credential_profile_id": credential_profile_id, "tags": tags, "sensor_names": sensor_names, "sensor_alerts": sensor_alerts}.items() if value is not None}
        return ends.update_plug(get_hub(), plug_id, payload)

    @server.tool()
    @expose
    def remove_plug(plug_id: int) -> dict[str, Any]:
        """Remove a plug record. This does not switch the plug."""
        ends.remove_plug(get_hub(), plug_id)
        return {"removed": plug_id}

    @server.tool()
    @expose
    def plug_status(plug_id: int) -> dict[str, Any]:
        """Read a plug's on/off state and any power, voltage or energy the model reports. power_w is the current reading when the plug reports one, and power_w_at is its UTC time. A Shelly also returns the firmware version when the plug reported one. A Pill reports each temperature and humidity sensor, with a friendly name, Celsius value, display unit, last-reading time, and stale when the probe stopped reporting."""
        return actions.plug_status(get_hub(), plug_id)

    @server.tool()
    @expose
    def plug_power_log(plug_id: int, since: str | None = None, until: str | None = None, limit: int = 2000, offset: int = 0, newest: bool = False) -> dict[str, Any]:
        """Read plug power history. Stamps are UTC. since is inclusive and until is exclusive. limit pages each series, up to 30000 rows. newest=true returns the newest page of that window in chronological order; offset then walks older and has_more means older rows remain. With no since or until, the newest page is returned either way. A bounded query without newest starts at the oldest row. points_total and rollups_total count the window. points and rollups are the summed plug watts. channels, when present, lists each Shelly channel's own series. sensors, when present, lists each Pill temperature or humidity series in Celsius or percent, with 5-minute and 3-hour min, mean and max."""
        from wakehub.endpoints import _row
        from wakehub.metrics import power_log

        _row(get_hub(), "plug", plug_id)
        return power_log(get_hub(), "plug", plug_id, since=since, until=until, limit=limit, offset=offset, newest=newest)

    @server.tool()
    @expose
    def plug_power(plug_id: int, action: str, confirm: bool = False, cycle_seconds: float = 5, channel: Any = None, component: Any = None, brightness: Any = None, rgb: Any = None, white: Any = None, ct: Any = None) -> dict[str, Any]:
        """Switch a plug or a Shelly light channel. action is on, off, toggle, cycle, or set. channel and component select one output. brightness is 0-100. rgb is [red, green, blue] from 0 to 255. white is 0-255. ct is color temperature in Kelvin. off, cycle, and a toggle that would turn the output off require confirm=true."""
        return actions.plug_power(get_hub(), plug_id, action, confirm=confirm, source="mcp", cycle_seconds=cycle_seconds, channel=channel, component=component, brightness=brightness, rgb=rgb, white=white, ct=ct)

    @server.tool()
    @expose
    def list_ups() -> list[dict[str, Any]]:
        """List CyberPower RCCARD UPS endpoints. Community strings and SNMPv3 keys are not included."""
        return ends.list_ups(get_hub())

    @server.tool()
    @expose
    def add_ups(name: str, host: str, snmp_version: str = "2c", community: str = "public", port: int = 161, v3_user: str = "", v3_auth_proto: str = "sha", v3_auth: str = "", v3_priv_proto: str = "aes", v3_priv: str = "", device_id: int | None = None, credential_profile_id: int | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        """Add a CyberPower network card. snmp_version is 1, 2c or 3. v3_auth and v3_priv are stored encrypted."""
        return ends.add_ups(get_hub(), {"name": name, "host": host, "snmp_version": snmp_version, "community": community, "port": port, "v3_user": v3_user, "v3_auth_proto": v3_auth_proto, "v3_auth": v3_auth, "v3_priv_proto": v3_priv_proto, "v3_priv": v3_priv, "device_id": device_id, "credential_profile_id": credential_profile_id, "tags": tags})

    @server.tool()
    @expose
    def update_ups(ups_id: int, name: str | None = None, host: str | None = None, community: str | None = None, snmp_version: str | None = None, port: int | None = None, v3_user: str | None = None, v3_auth_proto: str | None = None, v3_auth: str | None = None, v3_priv_proto: str | None = None, v3_priv: str | None = None, device_id: int | None = None, credential_profile_id: int | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        """Edit a UPS card."""
        payload = {key: value for key, value in {"name": name, "host": host, "community": community, "snmp_version": snmp_version, "port": port, "v3_user": v3_user, "v3_auth_proto": v3_auth_proto, "v3_auth": v3_auth, "v3_priv_proto": v3_priv_proto, "v3_priv": v3_priv, "device_id": device_id, "credential_profile_id": credential_profile_id, "tags": tags}.items() if value is not None}
        return ends.update_ups(get_hub(), ups_id, payload)

    @server.tool()
    @expose
    def remove_ups(ups_id: int) -> dict[str, Any]:
        """Remove a UPS card record. This does not change the UPS output."""
        ends.remove_ups(get_hub(), ups_id)
        return {"removed": ups_id}

    @server.tool()
    @expose
    def list_rokus() -> list[dict[str, Any]]:
        """List Roku players and TVs. Control uses the local External Control Protocol on port 8060."""
        return ends.list_rokus(get_hub())

    @server.tool()
    @expose
    def add_roku(name: str, host: str, port: int = 8060, device_id: int | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        """Add a Roku by IP. Control by mobile apps must be enabled on the TV. Some models need network standby to power back on."""
        return ends.add_roku(get_hub(), {"name": name, "host": host, "port": port, "device_id": device_id, "tags": tags})

    @server.tool()
    @expose
    def update_roku(roku_id: int, name: str | None = None, host: str | None = None, port: int | None = None, device_id: int | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        """Edit a Roku. Omit a field to leave it unchanged."""
        payload = {key: value for key, value in {"name": name, "host": host, "port": port, "device_id": device_id, "tags": tags}.items() if value is not None}
        return ends.update_roku(get_hub(), roku_id, payload)

    @server.tool()
    @expose
    def remove_roku(roku_id: int) -> dict[str, Any]:
        """Remove a Roku record. This does not change the TV."""
        ends.remove_roku(get_hub(), roku_id)
        return {"removed": roku_id}

    @server.tool()
    @expose
    def roku_status(roku_id: int) -> dict[str, Any]:
        """Read Roku power-mode, model and name from query/device-info."""
        return actions.roku_status(get_hub(), roku_id)

    @server.tool()
    @expose
    def roku_power(roku_id: int, action: str, confirm: bool = False) -> dict[str, Any]:
        """Send PowerOn, PowerOff or Power. off and toggle require confirm=true because they can turn the TV off."""
        return actions.roku_power(get_hub(), roku_id, action, confirm=confirm, source="mcp")

    @server.tool()
    @expose
    def roku_key(
        roku_id: int,
        key: str | None = None,
        keys: list[str] | None = None,
        event: str = "press",
        delay_ms: int = 80,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Send one documented ECP key, or a short sequence. event is press, down, or up. PowerOff or Power require confirm=true."""
        return actions.roku_key(get_hub(), roku_id, key=key, keys=keys, event=event, delay_ms=delay_ms, confirm=confirm, source="mcp")

    @server.tool()
    @expose
    def roku_text(roku_id: int, text: str, delay_ms: int = 40) -> dict[str, Any]:
        """Type text with Lit_ keys while the Roku on-screen keyboard is open."""
        return actions.roku_text(get_hub(), roku_id, text, delay_ms=delay_ms, source="mcp")

    @server.tool()
    @expose
    def roku_launch(roku_id: int, app_id: str, content_id: str | None = None, media_type: str | None = None) -> dict[str, Any]:
        """Launch a Roku app. Optional content_id and media_type deep-link into that app."""
        return actions.roku_launch(get_hub(), roku_id, app_id, content_id=content_id, media_type=media_type, source="mcp")

    @server.tool()
    @expose
    def roku_install(roku_id: int, app_id: str) -> dict[str, Any]:
        """Open the Roku install page for an app id."""
        return actions.roku_install(get_hub(), roku_id, app_id, source="mcp")

    @server.tool()
    @expose
    def roku_input(roku_id: int, params: dict[str, str]) -> dict[str, Any]:
        """Send named input parameters to the app currently running on the Roku."""
        return actions.roku_input(get_hub(), roku_id, params, source="mcp")

    @server.tool()
    @expose
    def roku_search(
        roku_id: int,
        keyword: str,
        type: str | None = None,
        title: str | None = None,
        season: str | None = None,
    ) -> dict[str, Any]:
        """Open Roku search/browse. Newer Roku OS versions may refuse this command."""
        return actions.roku_search(get_hub(), roku_id, keyword, search_type=type, title=title, season=season, source="mcp")

    @server.tool()
    @expose
    def roku_apps(roku_id: int) -> dict[str, Any]:
        """List apps installed on the Roku."""
        return actions.roku_apps(get_hub(), roku_id)

    @server.tool()
    @expose
    def roku_active_app(roku_id: int) -> dict[str, Any]:
        """Read the app currently in the foreground."""
        return actions.roku_active_app(get_hub(), roku_id)

    @server.tool()
    @expose
    def roku_icon(roku_id: int, app_id: str) -> dict[str, Any]:
        """Read a size-capped app icon as base64."""
        return actions.roku_icon(get_hub(), roku_id, app_id)

    @server.tool()
    @expose
    def roku_media(roku_id: int) -> dict[str, Any]:
        """Read media-player state: play, pause, position and duration."""
        return actions.roku_media(get_hub(), roku_id)

    @server.tool()
    @expose
    def roku_channels(roku_id: int) -> dict[str, Any]:
        """Read tuner channels and the active channel on a Roku TV."""
        return actions.roku_channels(get_hub(), roku_id)

    @server.tool()
    @expose
    def roku_tune(roku_id: int, channel: str) -> dict[str, Any]:
        """Tune a Roku TV to a channel such as 5 or 5.1. Players without a tuner cannot tune."""
        return actions.roku_tune(get_hub(), roku_id, channel, source="mcp")

    @server.tool()
    @expose
    def roku_device_info(roku_id: int) -> dict[str, Any]:
        """Read model, software version, network, TV support and power mode."""
        return actions.roku_device_info(get_hub(), roku_id)

    @server.tool()
    @expose
    def list_samsung() -> list[dict[str, Any]]:
        """List Samsung TVs. Tokens are not included; token_set says whether Pair has stored one."""
        return ends.list_samsung(get_hub())

    @server.tool()
    @expose
    def add_samsung(name: str, host: str, mac: str | None = None, device_id: int | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        """Add a Samsung TV by IP and MAC. Power on uses Wake-on-LAN, so the TV needs Power On with Mobile or network standby. Pair before sending keys."""
        return ends.add_samsung(get_hub(), {"name": name, "host": host, "mac": mac, "device_id": device_id, "tags": tags})

    @server.tool()
    @expose
    def update_samsung(samsung_id: int, name: str | None = None, host: str | None = None, mac: str | None = None, device_id: int | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        """Edit a Samsung TV. Omit a field to leave it unchanged. The token is not edited here."""
        payload = {key: value for key, value in {"name": name, "host": host, "mac": mac, "device_id": device_id, "tags": tags}.items() if value is not None}
        return ends.update_samsung(get_hub(), samsung_id, payload)

    @server.tool()
    @expose
    def remove_samsung(samsung_id: int) -> dict[str, Any]:
        """Remove a Samsung TV record. This does not change the TV."""
        ends.remove_samsung(get_hub(), samsung_id)
        return {"removed": samsung_id}

    @server.tool()
    @expose
    def samsung_status(samsung_id: int) -> dict[str, Any]:
        """Read Samsung power state from the TV's device info page. Unreachable is reported as off."""
        return actions.samsung_status(get_hub(), samsung_id)

    @server.tool()
    @expose
    def samsung_power(samsung_id: int, action: str, confirm: bool = False) -> dict[str, Any]:
        """Turn a Samsung TV on or off. On sends KEY_POWER when the TV is reachable and not on, and Wake-on-LAN only when it is unreachable and a MAC is stored. Off sends KEY_POWER and requires confirm=true."""
        return actions.samsung_power(get_hub(), samsung_id, action, confirm=confirm, source="mcp")

    @server.tool()
    @expose
    def samsung_pair(samsung_id: int) -> dict[str, Any]:
        """Connect so the TV shows Allow. Press Allow on the TV. The token that comes back is stored encrypted."""
        return actions.samsung_pair(get_hub(), samsung_id, source="mcp")

    @server.tool()
    @expose
    def list_android_tvs() -> list[dict[str, Any]]:
        """List Android TV and Google TV devices. Secrets are not included."""
        return ends.list_android_tvs(get_hub())

    @server.tool()
    @expose
    def add_android_tv(
        name: str,
        host: str,
        adb_port: int = 5555,
        transport: str = "auto",
        device_id: int | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """Add an Android TV by IP. transport is auto, adb, or remote. Pair ADB or the remote protocol before keys."""
        return ends.add_android_tv(get_hub(), {"name": name, "host": host, "adb_port": adb_port, "transport": transport, "device_id": device_id, "tags": tags})

    @server.tool()
    @expose
    def update_android_tv(
        android_tv_id: int,
        name: str | None = None,
        host: str | None = None,
        adb_port: int | None = None,
        transport: str | None = None,
        device_id: int | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """Edit an Android TV. Omit a field to leave it unchanged."""
        payload = {key: value for key, value in {"name": name, "host": host, "adb_port": adb_port, "transport": transport, "device_id": device_id, "tags": tags}.items() if value is not None}
        return ends.update_android_tv(get_hub(), android_tv_id, payload)

    @server.tool()
    @expose
    def remove_android_tv(android_tv_id: int) -> dict[str, Any]:
        """Remove an Android TV record. This does not change the TV."""
        ends.remove_android_tv(get_hub(), android_tv_id)
        return {"removed": android_tv_id}

    @server.tool()
    @expose
    def android_tv_status(android_tv_id: int) -> dict[str, Any]:
        """Read wakefulness and the foreground app. Auto tries ADB, then the remote protocol."""
        return actions.android_tv_status(get_hub(), android_tv_id)

    @server.tool()
    @expose
    def android_tv_power(android_tv_id: int, action: str, confirm: bool = False) -> dict[str, Any]:
        """Wake or sleep an Android TV. on sends KEYCODE_WAKEUP. off sends KEYCODE_SLEEP and requires confirm=true."""
        return actions.android_tv_power(get_hub(), android_tv_id, action, confirm=confirm, source="mcp")

    @server.tool()
    @expose
    def android_tv_pair(android_tv_id: int) -> dict[str, Any]:
        """Connect over ADB. Enable Developer options and Network debugging, then accept Allow on the TV."""
        return actions.android_tv_pair(get_hub(), android_tv_id, source="mcp")

    @server.tool()
    @expose
    def android_tv_remote_pair(android_tv_id: int, code: str | None = None) -> dict[str, Any]:
        """Start Google TV remote pairing, or finish it with the 6-character code shown on the TV."""
        return actions.android_tv_remote_pair(get_hub(), android_tv_id, code, source="mcp")

    @server.tool()
    @expose
    def android_tv_key(
        android_tv_id: int,
        key: str | None = None,
        keys: list[str] | None = None,
        event: str = "press",
        delay_ms: int = 80,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Send one allowlisted key, or a short sequence. Sleep requires confirm=true. event is press, down, or up."""
        return actions.android_tv_key(get_hub(), android_tv_id, key=key, keys=keys, event=event, delay_ms=delay_ms, confirm=confirm, source="mcp")

    @server.tool()
    @expose
    def android_tv_text(android_tv_id: int, text: str) -> dict[str, Any]:
        """Type text on the Android TV. The text is quoted and length-capped."""
        return actions.android_tv_text(get_hub(), android_tv_id, text, source="mcp")

    @server.tool()
    @expose
    def android_tv_launch(android_tv_id: int, app: str) -> dict[str, Any]:
        """Launch an app by package name, or by deep link on the remote protocol."""
        return actions.android_tv_launch(get_hub(), android_tv_id, app, source="mcp")

    @server.tool()
    @expose
    def android_tv_apps(android_tv_id: int) -> dict[str, Any]:
        """List launcher apps. This needs ADB."""
        return actions.android_tv_apps(get_hub(), android_tv_id)

    @server.tool()
    @expose
    def android_tv_device_info(android_tv_id: int) -> dict[str, Any]:
        """Read model, manufacturer and Android version."""
        return actions.android_tv_device_info(get_hub(), android_tv_id)

    @server.tool()
    @expose
    def samsung_key(samsung_id: int, key: str) -> dict[str, Any]:
        """Send one remote key, such as KEY_VOLUP, KEY_MUTE, KEY_HOME, or KEY_ENTER. The TV must already be paired."""
        return actions.samsung_key(get_hub(), samsung_id, key, source="mcp")

    @server.tool()
    @expose
    def list_tags() -> list[str]:
        """List the tags used on computers and hardware. Matching is case-insensitive."""
        from wakehub.tags import list_tags as collect

        return collect(get_hub())

    @server.tool()
    @expose
    def tag_action(tags: list[str], action: str, confirm: bool = False) -> dict[str, Any]:
        """Wake computers, or power plugs and Rokus, that have every named tag. wake, on and off all require confirm=true."""
        return actions.tag_action(get_hub(), tags, action, confirm=confirm, source="mcp")

    @server.tool()
    @expose
    def list_salvos() -> list[dict[str, Any]]:
        """List saved salvos, the named scenes such as Home Away or All Lights Off. Call this before run_salvo and use the slug it returns. This does not change power. schedule is unused."""
        from wakehub.salvos import list_salvos as collect

        return collect(get_hub())

    @server.tool()
    @expose
    def get_salvo(salvo: str) -> dict[str, Any]:
        """Read one salvo by slug or numeric id, including its ordered steps. Does not change power."""
        from wakehub.salvos import get_salvo as read

        return read(get_hub(), salvo)

    @server.tool()
    @expose
    def add_salvo(name: str, steps: list[dict] | None = None, on_error: str = "stop", slug: str | None = None) -> dict[str, Any]:
        """Save a salvo. Each step targets one device, plug, or Roku, or a tag list that must all match. action is wake, on, off, cycle, or shutdown. A Roku step can also use launch with app_id, or key with a remote key. delay_seconds waits before that step. on_error is stop or continue. slug is the stable path; leave it empty to build one from the name."""
        from wakehub.salvos import add_salvo as create

        return create(get_hub(), {"name": name, "steps": steps or [], "on_error": on_error, "slug": slug})

    @server.tool()
    @expose
    def update_salvo(salvo: str, name: str | None = None, steps: list[dict] | None = None, on_error: str | None = None, slug: str | None = None) -> dict[str, Any]:
        """Edit a salvo by slug or numeric id. Omit a field to leave it unchanged. Renaming does not change the slug unless slug is sent."""
        from wakehub.salvos import update_salvo as edit

        payload = {key: value for key, value in {"name": name, "steps": steps, "on_error": on_error, "slug": slug}.items() if value is not None}
        return edit(get_hub(), salvo, payload)

    @server.tool()
    @expose
    def remove_salvo(salvo: str) -> dict[str, Any]:
        """Remove a salvo by slug or numeric id. This does not change power state."""
        from wakehub.salvos import remove_salvo as delete

        delete(get_hub(), salvo)
        return {"removed": salvo}

    @server.tool()
    @expose
    def duplicate_salvo(salvo: str) -> dict[str, Any]:
        """Copy a salvo to a new name and a new slug. The copy is not scheduled and does not run."""
        from wakehub.salvos import duplicate_salvo as copy

        return copy(get_hub(), salvo)

    @server.tool()
    @expose
    def run_salvo(salvo: str, confirm: bool = False, dry_run: bool = False) -> dict[str, Any]:
        """Run one saved salvo by its slug, or by numeric id. Use this when the user asks to run a scene, a salvo, or a named sequence such as Home Away or All Lights Off. Do not wake or power devices one by one when a salvo already covers the request. dry_run=true lists each device that would be hit and changes nothing. A real run requires confirm=true. The results list is one entry per device, with action, kind, id, name, ok, and detail, and each device is also written to history."""
        from wakehub.salvos import run_salvo as execute

        return execute(get_hub(), salvo, confirm=confirm, dry_run=dry_run, source="mcp")

    @server.tool()
    @expose
    def ups_status(ups_id: int) -> dict[str, Any]:
        """Read UPS line/battery state, capacity, runtime, voltages, load and power from the CyberPower MIB."""
        return actions.ups_status(get_hub(), ups_id)

    @server.tool()
    @expose
    def ups_action(ups_id: int, action: str, confirm: bool = False, delay_seconds: int | None = None, outlet: int | None = None) -> dict[str, Any]:
        """UPS command. shutdown, turn_off, reboot, sleep, battery_test, outlet_off and outlet_cycle require confirm=true. delay_seconds uses the card's graceful delay. This can drop every load on the UPS."""
        return actions.ups_action(get_hub(), ups_id, action, confirm=confirm, source="mcp", delay_seconds=delay_seconds, outlet=outlet)

    @server.tool()
    @expose
    def scan_subnet(cidr: str | None = None, replace: bool = False) -> dict[str, Any]:
        """Start a background subnet scan. Omit cidr to use this host's subnet. replace=true removes finished scans of that same subnet first and does not remove inventory devices. Requires host networking for ARP. Returns the scan id immediately; poll scan_results."""
        return scansvc.start_scan(get_hub(), cidr, replace=replace)

    @server.tool()
    @expose
    def bulk_remove(confirm: bool = False, targets: list[dict] | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        """Delete devices and hardware by id or by tag. confirm=false lists what would be deleted, including salvos that would lose a step, and changes nothing. confirm=true deletes them, unlinks plug and PDU outlet mappings, and drops salvo steps that targeted them. Tags must all match. Inventory is not affected by scan deletion; this tool is the one that deletes records."""
        from wakehub.removal import bulk_remove as remove

        return remove(get_hub(), confirm=confirm, targets=targets or [], tags=tags or [])

    @server.tool()
    @expose
    def delete_scan(scan_id: int) -> dict[str, Any]:
        """Delete one finished scan and its discovered hosts. Inventory devices are not removed. A running scan cannot be deleted."""
        return scansvc.delete_scan(get_hub(), scan_id)

    @server.tool()
    @expose
    def clear_scans(confirm: bool = False) -> dict[str, Any]:
        """Delete every finished scan and its discovered hosts. Requires confirm=true. Inventory devices are not removed. A scan that is still running is left in place."""
        return scansvc.clear_scans(get_hub(), confirm=confirm)

    @server.tool()
    @expose
    def rescan(scan_id: int, replace: bool = True) -> dict[str, Any]:
        """Run a past scan again with the same subnet. replace=true removes finished results for that subnet first. replace=false keeps them and starts a new scan. Inventory devices are not removed."""
        return scansvc.rescan(get_hub(), scan_id, replace=replace)

    @server.tool()
    @expose
    def list_scans() -> list[dict[str, Any]]:
        """List recent subnet scans and their progress."""
        return scansvc.list_scans(get_hub())

    @server.tool()
    @expose
    def scan_results(scan_id: int) -> dict[str, Any]:
        """Read a scan, including discovered hosts and the kinds detected (wol, synaccess, amt, jetkvm, shelly, kasa, ups)."""
        return scansvc.get_scan(get_hub(), scan_id)

    @server.tool()
    @expose
    def add_from_scan(scan_id: int, host_id: int, kind: str, name: str | None = None, password: str | None = None, username: str | None = None, community: str | None = None, plug_kind: str | None = None, device_id: int | None = None) -> dict[str, Any]:
        """Add one discovered host. kind is device, pdu, amt, jetkvm, plug or ups. Pass device_id to attach the hardware to that device. AMT needs password."""
        payload = {key: value for key, value in {"name": name, "password": password, "username": username, "community": community, "plug_kind": plug_kind, "device_id": device_id}.items() if value is not None}
        return scansvc.add_from_scan(get_hub(), scan_id, host_id, kind, payload)

    @server.tool()
    @expose
    def device_metrics(device_id: int, limit: int = 400) -> list[dict[str, Any]]:
        """Electrical history for a device and the PDU, plug or UPS linked to it."""
        return series.device_metrics(get_hub(), device_id, limit=limit)

    @server.tool()
    @expose
    def list_metrics(source_kind: str | None = None, source_id: int | None = None, device_id: int | None = None, metric: str | None = None, limit: int = 400) -> list[dict[str, Any]]:
        """Read stored current, power, voltage, energy or load samples."""
        return series.query_metrics(get_hub(), source_kind=source_kind, source_id=source_id, device_id=device_id, metric=metric, limit=limit)

    @server.tool()
    @expose
    def list_interfaces() -> list[dict[str, Any]]:
        """Host IPv4 subnets that are safe to scan. Docker, veth and bridge interfaces are skipped. primary is the default route."""
        return scansvc.list_interfaces()

    @server.tool()
    @expose
    def test_target(kind: str, host: str | None = None, mac: str | None = None, broadcast: str | None = None, username: str | None = None, password: str | None = None, port: int | None = None, use_tls: bool = False, insecure_tls: bool = False, confirm: bool = False, plug_kind: str | None = None, community: str | None = None, snmp_version: str | None = None) -> dict[str, Any]:
        """Check settings without saving. kind is wol, amt, pdu, plug, jetkvm or ups. WOL only sends a packet when confirm is true."""
        from wakehub.probe import test_target as run_test

        return run_test(get_hub(), {"kind": kind, "host": host, "mac": mac, "broadcast": broadcast, "username": username, "password": password, "port": port, "use_tls": use_tls, "insecure_tls": insecure_tls, "confirm": confirm, "plug_kind": plug_kind, "community": community, "snmp_version": snmp_version})

    @server.tool()
    @expose
    def list_credential_profiles() -> list[dict[str, Any]]:
        """List saved logins. Passwords are not included."""
        from wakehub.credentials import list_profiles

        return list_profiles(get_hub())

    @server.tool()
    @expose
    def add_credential_profile(name: str, username: str = "", password: str | None = None) -> dict[str, Any]:
        """Save a username and password that several devices can share."""
        from wakehub.credentials import add_profile

        return add_profile(get_hub(), {"name": name, "username": username, "password": password})

    @server.tool()
    @expose
    def update_credential_profile(profile_id: int, name: str | None = None, username: str | None = None, password: str | None = None) -> dict[str, Any]:
        """Edit a saved login."""
        from wakehub.credentials import update_profile

        payload = {key: value for key, value in {"name": name, "username": username, "password": password}.items() if value is not None}
        return update_profile(get_hub(), profile_id, payload)

    @server.tool()
    @expose
    def remove_credential_profile(profile_id: int, force: bool = False) -> dict[str, Any]:
        """Remove a saved login. Refuses when a device still uses it, naming those devices, unless force is true. force clears the link on every hardware record and leaves each device's own password in place."""
        from wakehub.credentials import remove_profile

        remove_profile(get_hub(), profile_id, force=force)
        return {"removed": profile_id}

    @server.tool()
    @expose
    def list_alerts() -> list[dict[str, Any]]:
        """List active Pill temperature and stale-sensor alerts."""
        from wakehub.alerts import list_alerts as read_alerts

        return read_alerts(get_hub(), active=True)

    @server.tool()
    @expose
    def list_alert_history(limit: int = 200) -> list[dict[str, Any]]:
        """List Pill alert history, including cleared alerts."""
        from wakehub.alerts import list_alerts as read_alerts

        return read_alerts(get_hub(), active=False, limit=limit)

    @server.tool()
    @expose
    def homeassistant_yaml(base_url: str = "", kinds: str = "", exclude_kinds: str = "", tags: str = "", exclude_tags: str = "", scan_interval: int = 30) -> str:
        """Build a Home Assistant package for the current inventory. The token is not included; the file uses !secret wakehub_token. Pass base_url as the address Home Assistant will call. If you omit it, a saved public_url or base_url setting is used when one is set; otherwise the default is http://127.0.0.1:8765, which is this machine and not a LAN address. kinds and exclude_kinds are comma-separated (device, pdu, amt, jetkvm, plug, ups, roku, samsung, tag, salvo). tags and exclude_tags filter records. scan_interval is how often Home Assistant polls status, in seconds."""
        from wakehub.homeassistant import build_package, default_base_url

        hub = get_hub()
        return build_package(
            hub,
            base_url=base_url.strip() or default_base_url(hub),
            kinds=kinds,
            exclude_kinds=exclude_kinds,
            tags=tags,
            exclude_tags=exclude_tags,
            scan_interval=scan_interval,
        )
