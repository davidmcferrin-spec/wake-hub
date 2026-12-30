"""REST routes for PDUs, AMT, JetKVM, plugs, UPS, scans and metrics."""

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, field_validator, model_validator

from wakehub.api import require_bearer, request_source
from wakehub.endpoints import (
    add_amt,
    add_jetkvm,
    add_pdu,
    add_plug,
    add_android_tv,
    add_roku,
    add_samsung,
    add_ups,
    list_amt,
    list_jetkvm,
    list_pdus,
    list_plugs,
    list_android_tvs,
    list_rokus,
    list_samsung,
    list_ups,
    public_jetkvm,
    remove_amt,
    remove_jetkvm,
    pdu_name_diagnostics,
    refresh_pdu_outlet_names,
    remove_pdu,
    remove_plug,
    remove_android_tv,
    remove_roku,
    remove_samsung,
    remove_ups,
    update_amt,
    update_jetkvm,
    update_pdu,
    update_plug,
    update_android_tv,
    update_roku,
    update_samsung,
    update_ups,
)
from wakehub.hub import get_hub
from wakehub.metrics import device_metrics, power_log, query_metrics
from wakehub.power import (
    amt_power,
    amt_state,
    jetkvm_power,
    jetkvm_status,
    list_pdu_outlets,
    plug_power,
    plug_status,
    roku_active_app,
    roku_apps,
    roku_channels,
    roku_device_info,
    roku_icon,
    roku_input,
    roku_install,
    roku_key,
    roku_launch,
    roku_media,
    roku_power,
    roku_search,
    roku_status,
    roku_text,
    roku_tune,
    android_tv_apps,
    android_tv_device_info,
    android_tv_key,
    android_tv_launch,
    android_tv_pair,
    android_tv_power,
    android_tv_remote_pair,
    android_tv_status,
    android_tv_text,
    samsung_key,
    samsung_pair,
    samsung_power,
    samsung_status,
    set_pdu_outlet,
    tag_action,
    ups_action,
    ups_status,
)
from wakehub.salvos import add_salvo, duplicate_salvo, get_salvo, list_salvos, remove_salvo, run_salvo, update_salvo
from wakehub.tags import list_tags
from wakehub.scan import add_from_scan, clear_scans, delete_scan, get_scan, list_scans, rescan, start_scan
from fastapi import Request


class PduIn(BaseModel):
    name: str
    host: str
    port: int = 80
    use_tls: bool = False
    insecure_tls: bool = False
    username: str = "admin"
    password: str | None = None
    outlet_names: dict[str, str] | None = None
    credential_profile_id: int | None = None
    tags: list[str] | None = None


class PduPatch(BaseModel):
    name: str | None = None
    host: str | None = None
    port: int | None = None
    use_tls: bool | None = None
    insecure_tls: bool | None = None
    username: str | None = None
    password: str | None = None
    outlet_names: dict[str, str] | None = None
    credential_profile_id: int | None = None
    tags: list[str] | None = None


class OutletIn(BaseModel):
    action: str
    confirm: bool = False


class OutletPatch(BaseModel):
    tags: list[str] | None = None


class AmtIn(BaseModel):
    name: str
    host: str
    port: int | None = None
    use_tls: bool = False
    insecure_tls: bool = False
    username: str = "admin"
    password: str
    device_id: int | None = None
    credential_profile_id: int | None = None
    tags: list[str] | None = None


class AmtPowerIn(BaseModel):
    action: str
    confirm: bool = False


class AmtPatch(BaseModel):
    name: str | None = None
    host: str | None = None
    port: int | None = None
    use_tls: bool | None = None
    insecure_tls: bool | None = None
    username: str | None = None
    password: str | None = None
    device_id: int | None = None
    credential_profile_id: int | None = None
    tags: list[str] | None = None


class JetIn(BaseModel):
    name: str
    host: str
    port: int | None = None
    use_tls: bool = False
    insecure_tls: bool = False
    username: str = ""
    password: str | None = None
    extension: str = ""
    poll_metrics: bool = False
    device_id: int | None = None
    credential_profile_id: int | None = None
    tags: list[str] | None = None


class JetPatch(BaseModel):
    name: str | None = None
    host: str | None = None
    port: int | None = None
    use_tls: bool | None = None
    insecure_tls: bool | None = None
    username: str | None = None
    password: str | None = None
    extension: str | None = None
    poll_metrics: bool | None = None
    device_id: int | None = None
    credential_profile_id: int | None = None
    tags: list[str] | None = None


class JetPowerIn(BaseModel):
    action: str
    confirm: bool = False
    extension: str = "auto"


class PlugIn(BaseModel):
    name: str
    kind: str
    host: str
    port: int = 80
    username: str = ""
    password: str | None = None
    protocol: str = "auto"
    insecure_tls: bool = False
    switch_id: int = 0
    device_id: int | None = None
    credential_profile_id: int | None = None
    tags: list[str] | None = None


class PlugPatch(BaseModel):
    name: str | None = None
    kind: str | None = None
    host: str | None = None
    port: int | None = None
    username: str | None = None
    password: str | None = None
    protocol: str | None = None
    insecure_tls: bool | None = None
    switch_id: int | None = None
    device_id: int | None = None
    credential_profile_id: int | None = None
    tags: list[str] | None = None
    sensor_names: dict[str, str] | None = None
    sensor_alerts: dict[str, Any] | None = None


class PlugPowerIn(BaseModel):
    action: str
    confirm: bool = False
    cycle_seconds: float = 5
    channel: Any = None
    component: Any = None
    brightness: Any = None
    rgb: Any = None
    white: Any = None
    ct: Any = None

    @model_validator(mode="before")
    @classmethod
    def _check_fields(cls, data):
        if isinstance(data, dict):
            from wakehub.power import validate_plug_power_fields

            validate_plug_power_fields(
                channel=data.get("channel"),
                component=data.get("component"),
                brightness=data.get("brightness"),
                rgb=data.get("rgb"),
                white=data.get("white"),
                ct=data.get("ct"),
            )
        return data


class UpsIn(BaseModel):
    name: str
    host: str
    port: int = 161
    snmp_version: str = "2c"
    community: str | None = None
    v3_user: str = ""
    v3_auth_proto: str = "sha"
    v3_auth: str | None = None
    v3_priv_proto: str = "aes"
    v3_priv: str | None = None
    device_id: int | None = None
    credential_profile_id: int | None = None
    tags: list[str] | None = None


class UpsPatch(BaseModel):
    name: str | None = None
    host: str | None = None
    port: int | None = None
    snmp_version: str | None = None
    community: str | None = None
    v3_user: str | None = None
    v3_auth_proto: str | None = None
    v3_auth: str | None = None
    v3_priv_proto: str | None = None
    v3_priv: str | None = None
    device_id: int | None = None
    credential_profile_id: int | None = None
    tags: list[str] | None = None


class UpsActionIn(BaseModel):
    action: str
    confirm: bool = False
    delay_seconds: int | None = None
    outlet: int | None = None


class RokuIn(BaseModel):
    name: str
    host: str
    port: int = 8060
    device_id: int | None = None
    tags: list[str] | None = None


class RokuPatch(BaseModel):
    name: str | None = None
    host: str | None = None
    port: int | None = None
    device_id: int | None = None
    tags: list[str] | None = None


class RokuPowerIn(BaseModel):
    action: str
    confirm: bool = False


def _reject_bool_delay(value: object) -> object:
    if isinstance(value, bool):
        raise ValueError("delay_ms must be a number of milliseconds")
    return value


class RokuKeyIn(BaseModel):
    key: str | None = None
    keys: list[str] | None = None
    event: str = "press"
    delay_ms: int = 80
    confirm: bool = False

    @field_validator("delay_ms", mode="before")
    @classmethod
    def delay_not_bool(cls, value: object) -> object:
        return _reject_bool_delay(value)


class RokuTextIn(BaseModel):
    text: str
    delay_ms: int = 40

    @field_validator("delay_ms", mode="before")
    @classmethod
    def delay_not_bool(cls, value: object) -> object:
        return _reject_bool_delay(value)


class RokuTuneIn(BaseModel):
    channel: str


class RokuLaunchIn(BaseModel):
    app_id: str
    content_id: str | None = None
    media_type: str | None = None


class RokuInstallIn(BaseModel):
    app_id: str


class RokuInputIn(BaseModel):
    params: dict[str, str]


class AndroidTvIn(BaseModel):
    name: str
    host: str
    adb_port: int = 5555
    transport: str = "auto"
    device_id: int | None = None
    tags: list[str] | None = None


class AndroidTvPatch(BaseModel):
    name: str | None = None
    host: str | None = None
    adb_port: int | None = None
    transport: str | None = None
    device_id: int | None = None
    tags: list[str] | None = None


class AndroidTvPowerIn(BaseModel):
    action: str
    confirm: bool = False


class AndroidTvKeyIn(BaseModel):
    key: str | None = None
    keys: list[str] | None = None
    event: str = "press"
    delay_ms: int = 80
    confirm: bool = False

    @field_validator("delay_ms", mode="before")
    @classmethod
    def delay_not_bool(cls, value: object) -> object:
        return _reject_bool_delay(value)


class AndroidTvTextIn(BaseModel):
    text: str


class AndroidTvLaunchIn(BaseModel):
    app: str


class AndroidTvRemotePairIn(BaseModel):
    code: str | None = None


class RokuSearchIn(BaseModel):
    keyword: str
    type: str | None = None
    title: str | None = None
    season: str | None = None


class SamsungIn(BaseModel):
    name: str
    host: str
    mac: str | None = None
    device_id: int | None = None
    tags: list[str] | None = None


class SamsungPatch(BaseModel):
    name: str | None = None
    host: str | None = None
    mac: str | None = None
    device_id: int | None = None
    tags: list[str] | None = None


class SamsungPowerIn(BaseModel):
    action: str
    confirm: bool = False


class SamsungKeyIn(BaseModel):
    key: str


class TagActionIn(BaseModel):
    tags: list[str]
    action: str
    confirm: bool = False


class SalvoStepIn(BaseModel):
    target_kind: str
    target_id: int | None = None
    tags: list[str] = []
    action: str
    delay_seconds: float = 0
    method: str = "auto"
    app_id: str | None = None
    key: str | None = None
    content_id: str | None = None
    media_type: str | None = None


class SalvoIn(BaseModel):
    name: str
    steps: list[SalvoStepIn] = []
    on_error: str = "stop"
    slug: str | None = None


class SalvoPatch(BaseModel):
    name: str | None = None
    steps: list[SalvoStepIn] | None = None
    on_error: str | None = None
    slug: str | None = None


class SalvoRunIn(BaseModel):
    confirm: bool = False
    dry_run: bool = False


class ScanIn(BaseModel):
    cidr: str | None = None
    replace: bool = False


class BulkTarget(BaseModel):
    kind: str
    id: int


class BulkRemoveIn(BaseModel):
    confirm: bool = False
    targets: list[BulkTarget] = []
    tags: list[str] = []


class ClearScansIn(BaseModel):
    confirm: bool = False


class RescanIn(BaseModel):
    replace: bool = True


class TestIn(BaseModel):
    kind: str
    host: str | None = None
    mac: str | None = None
    broadcast: str | None = None
    username: str | None = None
    password: str | None = None
    port: int | None = None
    use_tls: bool = False
    insecure_tls: bool = False
    confirm: bool = False
    plug_kind: str | None = None
    community: str | None = None
    snmp_version: str | None = None


class ProfileIn(BaseModel):
    name: str
    username: str = ""
    password: str | None = None


class ProfilePatch(BaseModel):
    name: str | None = None
    username: str | None = None
    password: str | None = None


class AddFromScanIn(BaseModel):
    kind: str
    name: str | None = None
    password: str | None = None
    username: str | None = None
    community: str | None = None
    plug_kind: str | None = None
    device_id: int | None = None


def control_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_bearer)])

    @router.get("/homeassistant.yaml", tags=["homeassistant"])
    def homeassistant_yaml(
        request: Request,
        base_url: str = "",
        kinds: str = "",
        exclude_kinds: str = "",
        tags: str = "",
        exclude_tags: str = "",
        scan_interval: int = 30,
    ):
        from fastapi.responses import PlainTextResponse

        from wakehub.homeassistant import build_package

        fallback = str(request.base_url).rstrip("/")
        text = build_package(
            get_hub(),
            base_url=base_url.strip() or fallback,
            kinds=kinds,
            exclude_kinds=exclude_kinds,
            tags=tags,
            exclude_tags=exclude_tags,
            scan_interval=scan_interval,
        )
        return PlainTextResponse(text, media_type="text/yaml")

    @router.get("/pdus", tags=["pdu"])
    def pdus() -> list[dict[str, Any]]:
        return list_pdus(get_hub())

    @router.post("/pdus", tags=["pdu"], status_code=201)
    def create_pdu(body: PduIn) -> dict[str, Any]:
        return add_pdu(get_hub(), body.model_dump())

    @router.patch("/pdus/{pdu_id}", tags=["pdu"])
    def patch_pdu(pdu_id: int, body: PduPatch) -> dict[str, Any]:
        return update_pdu(get_hub(), pdu_id, body.model_dump(exclude_unset=True))

    @router.delete("/pdus/{pdu_id}", tags=["pdu"], status_code=204)
    def delete_pdu(pdu_id: int):
        remove_pdu(get_hub(), pdu_id)
        from fastapi import Response

        return Response(status_code=204)

    @router.post("/pdus/{pdu_id}/outlet-names", tags=["pdu"])
    def refresh_outlet_names(pdu_id: int) -> dict[str, Any]:
        return refresh_pdu_outlet_names(get_hub(), pdu_id)

    @router.get("/pdus/{pdu_id}/name-diagnostics", tags=["pdu"])
    def name_diagnostics(pdu_id: int) -> dict[str, Any]:
        return pdu_name_diagnostics(get_hub(), pdu_id)

    @router.get("/pdus/{pdu_id}/outlets", tags=["pdu"])
    def outlets(pdu_id: int) -> dict[str, Any]:
        return list_pdu_outlets(get_hub(), pdu_id)

    @router.post("/pdus/{pdu_id}/outlets/{outlet}", tags=["pdu"])
    def outlet_power(pdu_id: int, outlet: int, body: OutletIn, request: Request) -> dict[str, Any]:
        return set_pdu_outlet(get_hub(), pdu_id, outlet, body.action, confirm=body.confirm, source=request_source(request))

    @router.patch("/pdus/{pdu_id}/outlets/{outlet}", tags=["pdu"])
    def patch_outlet(pdu_id: int, outlet: int, body: OutletPatch) -> dict[str, Any]:
        from wakehub.endpoints import update_pdu_outlet

        return update_pdu_outlet(get_hub(), pdu_id, outlet, body.model_dump(exclude_unset=True))

    @router.get("/amt", tags=["amt"])
    def amts() -> list[dict[str, Any]]:
        return list_amt(get_hub())

    @router.post("/amt", tags=["amt"], status_code=201)
    def create_amt(body: AmtIn) -> dict[str, Any]:
        return add_amt(get_hub(), body.model_dump())

    @router.patch("/amt/{amt_id}", tags=["amt"])
    def patch_amt(amt_id: int, body: AmtPatch) -> dict[str, Any]:
        return update_amt(get_hub(), amt_id, body.model_dump(exclude_unset=True))

    @router.delete("/amt/{amt_id}", tags=["amt"], status_code=204)
    def delete_amt(amt_id: int):
        remove_amt(get_hub(), amt_id)
        from fastapi import Response

        return Response(status_code=204)

    @router.get("/amt/{amt_id}/power", tags=["amt"])
    def amt_power_state(amt_id: int) -> dict[str, Any]:
        return amt_state(get_hub(), amt_id)

    @router.post("/amt/{amt_id}/power", tags=["amt"])
    def change_amt_power(amt_id: int, body: AmtPowerIn, request: Request) -> dict[str, Any]:
        return amt_power(get_hub(), amt_id, body.action, confirm=body.confirm, source=request_source(request))

    @router.get("/jetkvm", tags=["jetkvm"])
    def jetkvms() -> list[dict[str, Any]]:
        return list_jetkvm(get_hub())

    @router.post("/jetkvm", tags=["jetkvm"], status_code=201)
    def create_jet(body: JetIn) -> dict[str, Any]:
        return add_jetkvm(get_hub(), body.model_dump())

    @router.patch("/jetkvm/{jetkvm_id}", tags=["jetkvm"])
    def patch_jet(jetkvm_id: int, body: JetPatch) -> dict[str, Any]:
        return update_jetkvm(get_hub(), jetkvm_id, body.model_dump(exclude_unset=True))

    @router.delete("/jetkvm/{jetkvm_id}", tags=["jetkvm"], status_code=204)
    def delete_jet(jetkvm_id: int):
        remove_jetkvm(get_hub(), jetkvm_id)
        from fastapi import Response

        return Response(status_code=204)

    @router.get("/jetkvm/{jetkvm_id}/status", tags=["jetkvm"])
    def jet_status(jetkvm_id: int) -> dict[str, Any]:
        return jetkvm_status(get_hub(), jetkvm_id)

    @router.post("/jetkvm/{jetkvm_id}/power", tags=["jetkvm"])
    def jet_power(jetkvm_id: int, body: JetPowerIn, request: Request) -> dict[str, Any]:
        return jetkvm_power(
            get_hub(),
            jetkvm_id,
            body.action,
            confirm=body.confirm,
            source=request_source(request),
            extension=body.extension,
        )

    @router.get("/jetkvm/{jetkvm_id}/console", tags=["jetkvm"])
    def jet_console(jetkvm_id: int) -> dict[str, Any]:
        from wakehub.endpoints import _row

        row = _row(get_hub(), "jetkvm", jetkvm_id)
        public = public_jetkvm(row)
        return {"url": public["console_url"], "jetkvm_id": jetkvm_id}

    @router.get("/plugs", tags=["plugs"])
    def plugs() -> list[dict[str, Any]]:
        return list_plugs(get_hub())

    @router.post("/plugs", tags=["plugs"], status_code=201)
    def create_plug(body: PlugIn) -> dict[str, Any]:
        return add_plug(get_hub(), body.model_dump())

    @router.patch("/plugs/{plug_id}", tags=["plugs"])
    def patch_plug(plug_id: int, body: PlugPatch) -> dict[str, Any]:
        return update_plug(get_hub(), plug_id, body.model_dump(exclude_unset=True))

    @router.delete("/plugs/{plug_id}", tags=["plugs"], status_code=204)
    def delete_plug(plug_id: int):
        remove_plug(get_hub(), plug_id)
        from fastapi import Response

        return Response(status_code=204)

    @router.get("/plugs/{plug_id}/status", tags=["plugs"])
    def one_plug(plug_id: int) -> dict[str, Any]:
        return plug_status(get_hub(), plug_id)

    @router.get("/plugs/{plug_id}/power-log", tags=["plugs"])
    def plug_power_log(
        plug_id: int,
        since: str | None = None,
        until: str | None = None,
        limit: int = Query(default=2000, ge=1, le=30000),
        offset: int = Query(default=0, ge=0),
        newest: bool = False,
    ) -> dict[str, Any]:
        from wakehub.endpoints import _row

        _row(get_hub(), "plug", plug_id)
        return power_log(get_hub(), "plug", plug_id, since=since, until=until, limit=limit, offset=offset, newest=newest)

    @router.post("/plugs/{plug_id}/power", tags=["plugs"])
    def plug_switch(plug_id: int, body: PlugPowerIn, request: Request) -> dict[str, Any]:
        return plug_power(
            get_hub(),
            plug_id,
            body.action,
            confirm=body.confirm,
            source=request_source(request),
            cycle_seconds=body.cycle_seconds,
            channel=body.channel,
            component=body.component,
            brightness=body.brightness,
            rgb=body.rgb,
            white=body.white,
            ct=body.ct,
        )

    @router.get("/ups", tags=["ups"])
    def ups_list() -> list[dict[str, Any]]:
        return list_ups(get_hub())

    @router.post("/ups", tags=["ups"], status_code=201)
    def create_ups(body: UpsIn) -> dict[str, Any]:
        return add_ups(get_hub(), body.model_dump())

    @router.patch("/ups/{ups_id}", tags=["ups"])
    def patch_ups(ups_id: int, body: UpsPatch) -> dict[str, Any]:
        return update_ups(get_hub(), ups_id, body.model_dump(exclude_unset=True))

    @router.delete("/ups/{ups_id}", tags=["ups"], status_code=204)
    def delete_ups(ups_id: int):
        remove_ups(get_hub(), ups_id)
        from fastapi import Response

        return Response(status_code=204)

    @router.get("/ups/{ups_id}/status", tags=["ups"])
    def one_ups(ups_id: int) -> dict[str, Any]:
        return ups_status(get_hub(), ups_id)

    @router.post("/ups/{ups_id}/action", tags=["ups"])
    def one_ups_action(ups_id: int, body: UpsActionIn, request: Request) -> dict[str, Any]:
        return ups_action(
            get_hub(),
            ups_id,
            body.action,
            confirm=body.confirm,
            source=request_source(request),
            delay_seconds=body.delay_seconds,
            outlet=body.outlet,
        )

    @router.get("/rokus", tags=["roku"])
    def rokus() -> list[dict[str, Any]]:
        return list_rokus(get_hub())

    @router.post("/rokus", tags=["roku"], status_code=201)
    def create_roku(body: RokuIn) -> dict[str, Any]:
        return add_roku(get_hub(), body.model_dump())

    @router.patch("/rokus/{roku_id}", tags=["roku"])
    def patch_roku(roku_id: int, body: RokuPatch) -> dict[str, Any]:
        return update_roku(get_hub(), roku_id, body.model_dump(exclude_unset=True))

    @router.delete("/rokus/{roku_id}", tags=["roku"], status_code=204)
    def delete_roku(roku_id: int):
        remove_roku(get_hub(), roku_id)
        from fastapi import Response

        return Response(status_code=204)

    @router.get("/rokus/{roku_id}/status", tags=["roku"])
    def read_roku(roku_id: int) -> dict[str, Any]:
        return roku_status(get_hub(), roku_id)

    @router.post("/rokus/{roku_id}/power", tags=["roku"])
    def roku_power_route(roku_id: int, body: RokuPowerIn, request: Request) -> dict[str, Any]:
        return roku_power(get_hub(), roku_id, body.action, confirm=body.confirm, source=request_source(request))

    @router.post("/rokus/{roku_id}/key", tags=["roku"])
    def roku_key_route(roku_id: int, body: RokuKeyIn, request: Request) -> dict[str, Any]:
        return roku_key(
            get_hub(),
            roku_id,
            key=body.key,
            keys=body.keys,
            event=body.event,
            delay_ms=body.delay_ms,
            confirm=body.confirm,
            source=request_source(request),
        )

    @router.post("/rokus/{roku_id}/text", tags=["roku"])
    def roku_text_route(roku_id: int, body: RokuTextIn, request: Request) -> dict[str, Any]:
        return roku_text(get_hub(), roku_id, body.text, delay_ms=body.delay_ms, source=request_source(request))

    @router.post("/rokus/{roku_id}/launch", tags=["roku"])
    def roku_launch_route(roku_id: int, body: RokuLaunchIn, request: Request) -> dict[str, Any]:
        return roku_launch(
            get_hub(),
            roku_id,
            body.app_id,
            content_id=body.content_id,
            media_type=body.media_type,
            source=request_source(request),
        )

    @router.post("/rokus/{roku_id}/install", tags=["roku"])
    def roku_install_route(roku_id: int, body: RokuInstallIn, request: Request) -> dict[str, Any]:
        return roku_install(get_hub(), roku_id, body.app_id, source=request_source(request))

    @router.post("/rokus/{roku_id}/input", tags=["roku"])
    def roku_input_route(roku_id: int, body: RokuInputIn, request: Request) -> dict[str, Any]:
        return roku_input(get_hub(), roku_id, body.params, source=request_source(request))

    @router.post("/rokus/{roku_id}/search", tags=["roku"])
    def roku_search_route(roku_id: int, body: RokuSearchIn, request: Request) -> dict[str, Any]:
        return roku_search(
            get_hub(),
            roku_id,
            body.keyword,
            search_type=body.type,
            title=body.title,
            season=body.season,
            source=request_source(request),
        )

    @router.get("/rokus/{roku_id}/apps", tags=["roku"])
    def roku_apps_route(roku_id: int) -> dict[str, Any]:
        return roku_apps(get_hub(), roku_id)

    @router.get("/rokus/{roku_id}/active-app", tags=["roku"])
    def roku_active_app_route(roku_id: int) -> dict[str, Any]:
        return roku_active_app(get_hub(), roku_id)

    @router.get("/rokus/{roku_id}/icon", tags=["roku"])
    def roku_icon_route(roku_id: int, app_id: str = Query(...)) -> dict[str, Any]:
        return roku_icon(get_hub(), roku_id, app_id)

    @router.get("/rokus/{roku_id}/media", tags=["roku"])
    def roku_media_route(roku_id: int) -> dict[str, Any]:
        return roku_media(get_hub(), roku_id)

    @router.post("/rokus/{roku_id}/tune", tags=["roku"])
    def roku_tune_route(roku_id: int, body: RokuTuneIn, request: Request) -> dict[str, Any]:
        return roku_tune(get_hub(), roku_id, body.channel, source=request_source(request))

    @router.get("/rokus/{roku_id}/channels", tags=["roku"])
    def roku_channels_route(roku_id: int) -> dict[str, Any]:
        return roku_channels(get_hub(), roku_id)

    @router.get("/rokus/{roku_id}/device-info", tags=["roku"])
    def roku_device_info_route(roku_id: int) -> dict[str, Any]:
        return roku_device_info(get_hub(), roku_id)

    @router.get("/android-tvs", tags=["android-tv"])
    def android_tvs() -> list[dict[str, Any]]:
        return list_android_tvs(get_hub())

    @router.post("/android-tvs", tags=["android-tv"], status_code=201)
    def create_android_tv(body: AndroidTvIn) -> dict[str, Any]:
        return add_android_tv(get_hub(), body.model_dump())

    @router.patch("/android-tvs/{android_tv_id}", tags=["android-tv"])
    def patch_android_tv(android_tv_id: int, body: AndroidTvPatch) -> dict[str, Any]:
        return update_android_tv(get_hub(), android_tv_id, body.model_dump(exclude_unset=True))

    @router.delete("/android-tvs/{android_tv_id}", tags=["android-tv"], status_code=204)
    def delete_android_tv(android_tv_id: int):
        remove_android_tv(get_hub(), android_tv_id)
        from fastapi import Response

        return Response(status_code=204)

    @router.get("/android-tvs/{android_tv_id}/status", tags=["android-tv"])
    def read_android_tv(android_tv_id: int) -> dict[str, Any]:
        return android_tv_status(get_hub(), android_tv_id)

    @router.post("/android-tvs/{android_tv_id}/power", tags=["android-tv"])
    def android_tv_power_route(android_tv_id: int, body: AndroidTvPowerIn, request: Request) -> dict[str, Any]:
        return android_tv_power(get_hub(), android_tv_id, body.action, confirm=body.confirm, source=request_source(request))

    @router.post("/android-tvs/{android_tv_id}/pair", tags=["android-tv"])
    def android_tv_pair_route(android_tv_id: int, request: Request) -> dict[str, Any]:
        return android_tv_pair(get_hub(), android_tv_id, source=request_source(request))

    @router.post("/android-tvs/{android_tv_id}/remote-pair", tags=["android-tv"])
    def android_tv_remote_pair_route(android_tv_id: int, body: AndroidTvRemotePairIn, request: Request) -> dict[str, Any]:
        return android_tv_remote_pair(get_hub(), android_tv_id, body.code, source=request_source(request))

    @router.post("/android-tvs/{android_tv_id}/key", tags=["android-tv"])
    def android_tv_key_route(android_tv_id: int, body: AndroidTvKeyIn, request: Request) -> dict[str, Any]:
        return android_tv_key(
            get_hub(),
            android_tv_id,
            key=body.key,
            keys=body.keys,
            event=body.event,
            delay_ms=body.delay_ms,
            confirm=body.confirm,
            source=request_source(request),
        )

    @router.post("/android-tvs/{android_tv_id}/text", tags=["android-tv"])
    def android_tv_text_route(android_tv_id: int, body: AndroidTvTextIn, request: Request) -> dict[str, Any]:
        return android_tv_text(get_hub(), android_tv_id, body.text, source=request_source(request))

    @router.post("/android-tvs/{android_tv_id}/launch", tags=["android-tv"])
    def android_tv_launch_route(android_tv_id: int, body: AndroidTvLaunchIn, request: Request) -> dict[str, Any]:
        return android_tv_launch(get_hub(), android_tv_id, body.app, source=request_source(request))

    @router.get("/android-tvs/{android_tv_id}/apps", tags=["android-tv"])
    def android_tv_apps_route(android_tv_id: int) -> dict[str, Any]:
        return android_tv_apps(get_hub(), android_tv_id)

    @router.get("/android-tvs/{android_tv_id}/device-info", tags=["android-tv"])
    def android_tv_device_info_route(android_tv_id: int) -> dict[str, Any]:
        return android_tv_device_info(get_hub(), android_tv_id)

    @router.get("/samsung", tags=["samsung"])
    def samsung_tvs() -> list[dict[str, Any]]:
        return list_samsung(get_hub())

    @router.post("/samsung", tags=["samsung"], status_code=201)
    def create_samsung(body: SamsungIn) -> dict[str, Any]:
        return add_samsung(get_hub(), body.model_dump())

    @router.patch("/samsung/{samsung_id}", tags=["samsung"])
    def patch_samsung(samsung_id: int, body: SamsungPatch) -> dict[str, Any]:
        return update_samsung(get_hub(), samsung_id, body.model_dump(exclude_unset=True))

    @router.delete("/samsung/{samsung_id}", tags=["samsung"], status_code=204)
    def delete_samsung(samsung_id: int):
        remove_samsung(get_hub(), samsung_id)

    @router.get("/samsung/{samsung_id}/status", tags=["samsung"])
    def read_samsung(samsung_id: int) -> dict[str, Any]:
        return samsung_status(get_hub(), samsung_id)

    @router.post("/samsung/{samsung_id}/power", tags=["samsung"])
    def samsung_power_route(samsung_id: int, body: SamsungPowerIn, request: Request) -> dict[str, Any]:
        return samsung_power(get_hub(), samsung_id, body.action, confirm=body.confirm, source=request_source(request))

    @router.post("/samsung/{samsung_id}/pair", tags=["samsung"])
    def pair_samsung(samsung_id: int, request: Request) -> dict[str, Any]:
        return samsung_pair(get_hub(), samsung_id, source=request_source(request))

    @router.post("/samsung/{samsung_id}/key", tags=["samsung"])
    def samsung_key_route(samsung_id: int, body: SamsungKeyIn, request: Request) -> dict[str, Any]:
        return samsung_key(get_hub(), samsung_id, body.key, source=request_source(request))

    @router.get("/tags", tags=["tags"])
    def tags() -> list[str]:
        return list_tags(get_hub())

    @router.post("/tags/action", tags=["tags"])
    def tags_action(body: TagActionIn, request: Request) -> dict[str, Any]:
        return tag_action(get_hub(), body.tags, body.action, confirm=body.confirm, source=request_source(request))

    @router.get("/salvos", tags=["salvos"])
    def salvos() -> list[dict[str, Any]]:
        return list_salvos(get_hub())

    @router.post("/salvos", tags=["salvos"], status_code=201)
    def create_salvo(body: SalvoIn) -> dict[str, Any]:
        return add_salvo(get_hub(), body.model_dump())

    @router.get("/salvos/{salvo}", tags=["salvos"])
    def one_salvo(salvo: str) -> dict[str, Any]:
        return get_salvo(get_hub(), salvo)

    @router.patch("/salvos/{salvo}", tags=["salvos"])
    def patch_salvo(salvo: str, body: SalvoPatch) -> dict[str, Any]:
        return update_salvo(get_hub(), salvo, body.model_dump(exclude_unset=True))

    @router.delete("/salvos/{salvo}", tags=["salvos"], status_code=204)
    def delete_salvo(salvo: str):
        remove_salvo(get_hub(), salvo)
        from fastapi import Response

        return Response(status_code=204)

    @router.post("/salvos/{salvo}/duplicate", tags=["salvos"], status_code=201)
    def copy_salvo(salvo: str) -> dict[str, Any]:
        return duplicate_salvo(get_hub(), salvo)

    @router.post("/salvos/{salvo}/run", tags=["salvos"])
    def run_one_salvo(salvo: str, body: SalvoRunIn, request: Request) -> dict[str, Any]:
        return run_salvo(get_hub(), salvo, confirm=body.confirm, dry_run=body.dry_run, source=request_source(request))

    @router.get("/interfaces", tags=["scan"])
    def interfaces() -> list[dict[str, Any]]:
        from wakehub.scan import list_interfaces

        return list_interfaces()

    @router.post("/test", tags=["scan"])
    def test_connection(body: TestIn) -> dict[str, Any]:
        from wakehub.probe import test_target

        return test_target(get_hub(), body.model_dump())

    @router.get("/credential-profiles", tags=["credentials"])
    def profiles() -> list[dict[str, Any]]:
        from wakehub.credentials import list_profiles

        return list_profiles(get_hub())

    @router.post("/credential-profiles", tags=["credentials"], status_code=201)
    def create_profile(body: ProfileIn) -> dict[str, Any]:
        from wakehub.credentials import add_profile

        return add_profile(get_hub(), body.model_dump())

    @router.patch("/credential-profiles/{profile_id}", tags=["credentials"])
    def edit_profile(profile_id: int, body: ProfilePatch) -> dict[str, Any]:
        from wakehub.credentials import update_profile

        return update_profile(get_hub(), profile_id, body.model_dump(exclude_unset=True))

    @router.delete("/credential-profiles/{profile_id}", tags=["credentials"], status_code=204)
    def delete_profile(profile_id: int, force: bool = False):
        from fastapi import Response
        from wakehub.credentials import remove_profile

        remove_profile(get_hub(), profile_id, force=force)
        return Response(status_code=204)

    @router.post("/inventory/remove", tags=["inventory"])
    def bulk_remove_records(body: BulkRemoveIn) -> dict[str, Any]:
        from wakehub.removal import bulk_remove

        return bulk_remove(
            get_hub(),
            confirm=body.confirm,
            targets=[item.model_dump() for item in body.targets],
            tags=body.tags,
        )

    @router.post("/scans/clear", tags=["scan"])
    def clear_scan_history(body: ClearScansIn) -> dict[str, Any]:
        return clear_scans(get_hub(), confirm=body.confirm)

    @router.post("/scans", tags=["scan"], status_code=202)
    def create_scan(body: ScanIn) -> dict[str, Any]:
        return start_scan(get_hub(), body.cidr, replace=body.replace)

    @router.get("/scans", tags=["scan"])
    def scans() -> list[dict[str, Any]]:
        return list_scans(get_hub())

    @router.get("/scans/{scan_id}", tags=["scan"])
    def scan(scan_id: int) -> dict[str, Any]:
        return get_scan(get_hub(), scan_id)

    @router.post("/scans/{scan_id}/hosts/{host_id}/add", tags=["scan"], status_code=201)
    def adopt(scan_id: int, host_id: int, body: AddFromScanIn) -> dict[str, Any]:
        return add_from_scan(get_hub(), scan_id, host_id, body.kind, body.model_dump(exclude={"kind"}, exclude_none=True))

    @router.delete("/scans/{scan_id}", tags=["scan"], status_code=200)
    def remove_scan(scan_id: int) -> dict[str, Any]:
        return delete_scan(get_hub(), scan_id)

    @router.post("/scans/{scan_id}/rescan", tags=["scan"], status_code=202)
    def rescan_one(scan_id: int, body: RescanIn) -> dict[str, Any]:
        return rescan(get_hub(), scan_id, replace=body.replace)

    @router.get("/metrics", tags=["metrics"])
    def metrics(
        source_kind: str | None = None,
        source_id: int | None = None,
        device_id: int | None = None,
        metric: str | None = None,
        limit: int = Query(default=400, ge=1, le=2000),
    ) -> list[dict[str, Any]]:
        return query_metrics(get_hub(), source_kind=source_kind, source_id=source_id, device_id=device_id, metric=metric, limit=limit)

    @router.get("/devices/{device_id}/metrics", tags=["metrics"])
    def one_device_metrics(device_id: int, limit: int = Query(default=400, ge=1, le=2000)) -> list[dict[str, Any]]:
        return device_metrics(get_hub(), device_id, limit=limit)

    @router.get("/alerts", tags=["alerts"])
    def active_alerts() -> list[dict[str, Any]]:
        from wakehub.alerts import list_alerts

        return list_alerts(get_hub(), active=True)

    @router.get("/alerts/history", tags=["alerts"])
    def alert_history(limit: int = Query(default=200, ge=1, le=2000)) -> list[dict[str, Any]]:
        from wakehub.alerts import list_alerts

        return list_alerts(get_hub(), active=False, limit=limit)

    return router
