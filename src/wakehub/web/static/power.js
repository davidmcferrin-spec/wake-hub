state.scans = [];
state.scan = null;
state.power = { pdus: [], amts: [], jetkvms: [], plugs: [], ups: [], rokus: [], samsung: [], androidTvs: [] };

async function refreshScans() {
  state.scans = await api("GET", "/api/v1/scans");
  state.interfaces = await api("GET", "/api/v1/interfaces");
  if (state.scan) state.scan = await api("GET", `/api/v1/scans/${state.scan.id}`);
}

let powerLoad = 0;

async function refreshPower() {
  // An older hardware read must not replace a list a later read already showed.
  const load = ++powerLoad;
  const pdus = await api("GET", "/api/v1/pdus");
  if (load !== powerLoad) return;
  state.power.pdus = pdus;
  const amts = await api("GET", "/api/v1/amt");
  if (load !== powerLoad) return;
  state.power.amts = amts;
  const jetkvms = await api("GET", "/api/v1/jetkvm");
  if (load !== powerLoad) return;
  state.power.jetkvms = jetkvms;
  const plugs = await api("GET", "/api/v1/plugs");
  if (load !== powerLoad) return;
  state.power.plugs = plugs;
  const ups = await api("GET", "/api/v1/ups");
  if (load !== powerLoad) return;
  state.power.ups = ups;
  const rokus = await api("GET", "/api/v1/rokus");
  if (load !== powerLoad) return;
  state.power.rokus = rokus;
  const samsung = await api("GET", "/api/v1/samsung");
  if (load !== powerLoad) return;
  state.power.samsung = samsung;
  const androidTvs = await api("GET", "/api/v1/android-tvs");
  if (load !== powerLoad) return;
  state.power.androidTvs = androidTvs;
  const profiles = await api("GET", "/api/v1/credential-profiles");
  if (load !== powerLoad) return;
  state.power.profiles = profiles;
  const allDevices = await api("GET", "/api/v1/devices");
  if (load !== powerLoad) return;
  state.allDevices = allDevices;
}

function formatPairs(names) {
  if (!names) return "";
  return Object.keys(names).sort((a, b) => Number(a) - Number(b)).map((key) => `${key}=${names[key]}`).join(", ");
}

function deviceNamesText(names) {
  const text = formatPairs(names);
  return text ? `Names on the device: ${text}` : "No names have been read from the device yet.";
}

window.findHardware = function (kind, id) {
  const lists = {
    pdu: state.power.pdus,
    amt: state.power.amts,
    jetkvm: state.power.jetkvms,
    plug: state.power.plugs,
    ups: state.power.ups,
    roku: state.power.rokus,
    samsung: state.power.samsung,
    android_tv: state.power.androidTvs,
  };
  return (lists[kind] || []).find((item) => item.id === Number(id)) || null;
};

window.hardwareKindLabel = function (kind) {
  return { pdu: "PDU", amt: "AMT", jetkvm: "JetKVM", plug: "Plug", ups: "UPS", roku: "Roku", samsung: "Samsung TV", android_tv: "Android TV" }[kind] || "Hardware";
};

function hardwareFields(kind, record) {
  const current = record || {};
  const editing = Boolean(record);
  const shown = (name, fallback = "") => {
    const value = current[name];
    if (value == null || value === "") return escapeHtml(fallback);
    return escapeHtml(value);
  };
  const checked = (name) => (current[name] ? "checked" : "");
  const password = (name) => (editing
    ? `<input name="${name}" type="password" value="" placeholder="unchanged" autocomplete="new-password">`
    : `<input name="${name}" type="password" placeholder="Password" autocomplete="new-password">`);
  const choice = (name, options, selected) => {
    const items = options.map(([value, label]) => `<option value="${escapeHtml(value)}" ${String(selected ?? "") === String(value) ? "selected" : ""}>${escapeHtml(label)}</option>`).join("");
    return `<select name="${name}">${items}</select>`;
  };
  const name = `<label>Name<input name="name" required value="${shown("name")}"></label>`;
  const portFallback = kind === "ups" ? "161" : kind === "roku" ? "8060" : (kind === "pdu" || kind === "plug" ? "80" : "");
  const hostPort = `<div class="pair"><label>Host<input name="host" required value="${shown("host")}"></label><label>Port<input name="port" type="number" value="${shown("port", portFallback)}"></label></div>`;
  const tls = `<div class="pair"><label class="check"><input type="checkbox" name="use_tls" ${checked("use_tls")}> TLS</label><label class="check"><input type="checkbox" name="insecure_tls" ${checked("insecure_tls")}> Allow self-signed certificate</label></div>`;
  const login = `<div class="pair"><label>Username<input name="username" value="${shown("username", editing ? "" : "admin")}"></label><label>Password${password("password")}</label></div>`;
  const profiles = (state.power && state.power.profiles) || [];
  const computers = state.allDevices || state.devices || [];
  const recordSelect = (field, rows, selected) => choice(field, [["", "None"], ...rows.map((row) => [String(row.id), row.name])], selected ?? "");
  const saved = `<label>Saved login${recordSelect("credential_profile_id", profiles, current.credential_profile_id)}</label>`;
  const tagText = editing ? (current.tags || []).map((tag) => (String(tag).startsWith("#") ? tag : `#${tag}`)).join(" ") : "";
  const tagsField = `<label>Tags<input name="tags" value="${escapeHtml(tagText)}" placeholder="#Office #TV"></label>`;
  const linked = `<label>Linked device${recordSelect("device_id", computers, current.device_id)}</label>`;
  if (kind === "pdu") {
    const names = editing ? escapeHtml(formatPairs(current.outlet_names)) : "";
    const fromDevice = editing
      ? `<p class="sub device-names">${escapeHtml(deviceNamesText(current.device_outlet_names))}</p>`
      : `<p class="sub">Outlet names are read from the PDU when it is added.</p>`;
    const namesError = `<p class="name-error error" role="alert">${editing ? escapeHtml(current.outlet_names_error || "") : ""}</p>`;
    const outletTags = editing
      ? (current.outlets || []).map((outlet) => {
        const tags = (outlet.tags || []).join(" ");
        return `<label>${escapeHtml(outlet.name)} tags<input data-outlet-tag="${outlet.number}" value="${escapeHtml(tags)}" aria-label="Tags for ${escapeHtml(outlet.name)}"></label>`;
      }).join("")
      : "";
    const saveTags = editing
      ? `<button type="button" data-cap="update_pdu_outlet" data-fields="tags" data-pdu="${current.id}" data-outlet="1">Save tags</button>`
      : "";
    const limit = `<p class="sub">A netBooter keeps only the first 16 characters of an outlet name.</p>`;
    return `${name}${hostPort}${tls}${login}${fromDevice}${namesError}${limit}<label>Local outlet names<input name="outlet_names" value="${names}" placeholder="1=NAS, 2=Desk"></label>${outletTags}${saveTags}${saved}${tagsField}`;
  }
  if (kind === "roku") {
    const help = editing ? "" : `<button type="button" class="ghost icon-button" id="roku-help" aria-expanded="false" aria-controls="roku-help-text">Info</button><p id="roku-help-text" class="sub hidden">Control by mobile apps must be enabled on the TV. Some models need network standby turned on to power back on.</p>`;
    return `${name}${hostPort}${help}${linked}${tagsField}`;
  }
  if (kind === "android_tv") {
    const transport = choice("transport", [["auto", "Auto"], ["adb", "ADB"], ["remote", "Remote"]], current.transport || "auto");
    const help = `<p class="sub">ADB: open Settings, Device Preferences, Developer options, then Network debugging, and accept Allow on the TV. Remote: start pairing and enter the code shown on the TV.</p>`;
    const pair = editing
      ? `<button type="button" data-cap="android_tv_pair" data-fields="" data-id="${current.id}">Pair ADB</button>
         <label>Remote code<input name="remote_code" maxlength="6" placeholder="Code on TV"></label>
         <button type="button" data-cap="android_tv_remote_pair" data-fields="code" data-id="${current.id}">Pair remote</button>`
      : "";
    return `${name}<div class="pair"><label>Host<input name="host" required value="${shown("host")}"></label><label>ADB port<input name="adb_port" type="number" value="${shown("adb_port", "5555")}"></label></div><label>Transport${transport}</label>${help}${pair}${linked}${tagsField}`;
  }
  if (kind === "samsung") {
    const hostMac = `<div class="pair"><label>Host<input name="host" required value="${shown("host")}"></label><label>MAC<input name="mac" value="${shown("mac")}" placeholder="AA:BB:CC:DD:EE:FF"></label></div>`;
    const help = `<p class="sub">Power on sends Wake-on-LAN. Enable Power On with Mobile, or network standby, on the TV. Pair shows Allow on the TV; press Allow so later keys can connect.</p>`;
    const pair = editing
      ? `<button type="button" data-cap="samsung_pair" data-fields="" data-id="${current.id}">Pair</button>`
      : "";
    return `${name}${hostMac}${help}${pair}${linked}${tagsField}`;
  }
  if (kind === "amt") return `${name}${hostPort}${tls}${login}<div class="pair">${linked}${saved}</div>${tagsField}`;
  if (kind === "jetkvm") {
    const extension = choice("extension", [["", "Not set"], ["atx-power", "ATX"], ["dc-power", "DC"]], current.extension || "");
    const user = `<div class="pair"><label>Username<input name="username" value="${shown("username")}"></label><label>Password${password("password")}</label></div>`;
    return `${name}${hostPort}${tls}<div class="pair"><label>Extension${extension}</label><label class="check"><input type="checkbox" name="poll_metrics" ${checked("poll_metrics")}> Poll DC metrics</label></div>${user}<div class="pair">${linked}${saved}</div>${tagsField}`;
  }
  if (kind === "plug") {
    const plugKind = choice("kind", [["shelly", "Shelly"], ["kasa", "Kasa"]], current.kind || "shelly");
    const protocol = choice("protocol", [["auto", "Auto"], ["xor", "XOR 9999"], ["klap", "KLAP"]], current.protocol || "auto");
    const user = `<div class="pair"><label>Username<input name="username" value="${shown("username")}"></label><label>Password${password("password")}</label></div>`;
    const switchId = `<label>Switch<input name="switch_id" type="number" value="${shown("switch_id", "0")}"></label>`;
    const sensors = editing ? sensorNameFields(current) : "";
    return `${name}${hostPort}<div class="pair"><label>Kind${plugKind}</label><label>Protocol${protocol}</label></div><label class="check"><input type="checkbox" name="insecure_tls" ${checked("insecure_tls")}> Allow self-signed certificate</label>${user}<div class="pair">${switchId}${linked}</div>${saved}${tagsField}${sensors}`;
  }
  const version = choice("snmp_version", [["1", "SNMP v1"], ["2c", "SNMP v2c"], ["3", "SNMP v3"]], current.snmp_version || "2c");
  const authProto = choice("v3_auth_proto", [["sha", "sha"], ["md5", "md5"], ["none", "none"]], current.v3_auth_proto || "sha");
  const privProto = choice("v3_priv_proto", [["aes", "aes"], ["des", "des"], ["none", "none"]], current.v3_priv_proto || "aes");
  const community = editing
    ? `<input name="community" type="password" value="" placeholder="unchanged" autocomplete="new-password">`
    : `<input name="community" value="public">`;
  const identity = `<div class="pair"><label>Username<input name="v3_user" value="${shown("v3_user")}"></label><label>Community${community}</label></div>`;
  const secrets = `<div class="pair"><label>Password${password("v3_auth")}</label><label>Privacy password${password("v3_priv")}</label></div>`;
  return `${name}${hostPort}<label>SNMP version${version}</label>${identity}${secrets}<div class="pair"><label>Auth protocol${authProto}</label><label>Privacy protocol${privProto}</label></div><div class="pair">${linked}${saved}</div>${tagsField}`;
}

const HARDWARE_FIELDS = {
  pdu: "credential_profile_id,host,insecure_tls,name,outlet_names,password,port,tags,use_tls,username",
  amt: "credential_profile_id,device_id,host,insecure_tls,name,password,port,tags,use_tls,username",
  jetkvm: "credential_profile_id,device_id,extension,host,insecure_tls,name,password,poll_metrics,port,tags,use_tls,username",
  plug: "credential_profile_id,device_id,host,insecure_tls,kind,name,password,port,protocol,sensor_alerts,sensor_names,switch_id,tags,username",
  ups: "community,credential_profile_id,device_id,host,name,port,snmp_version,tags,v3_auth,v3_auth_proto,v3_priv,v3_priv_proto,v3_user",
  roku: "device_id,host,name,port,tags",
  samsung: "device_id,host,mac,name,tags",
  android_tv: "adb_port,device_id,host,name,tags,transport",
};

window.hardwareEditor = function (kind, record) {
  const cap = { pdu: "update_pdu", amt: "update_amt", jetkvm: "update_jetkvm", plug: "update_plug", ups: "update_ups", roku: "update_roku", samsung: "update_samsung", android_tv: "update_android_tv" }[kind];
  const path = { pdu: "pdus", amt: "amt", jetkvm: "jetkvm", plug: "plugs", ups: "ups", roku: "rokus", samsung: "samsung", android_tv: "android-tvs" }[kind];
  const reread = kind === "pdu"
    ? `<button type="button" data-cap="refresh_pdu_outlet_names" data-fields="" data-id="${record.id}">Re-read from device</button><button type="button" data-cap="pdu_name_diagnostics" data-fields="" data-id="${record.id}">Download PDU diagnostics</button>`
    : "";
  return `<form class="hardware-edit hardware-form editor">
    ${hardwareFields(kind, record)}
    <div class="row-actions">
      <button type="button" data-save="1" data-cap="${cap}" data-fields="${HARDWARE_FIELDS[kind]}" data-id="${record.id}" data-path="${path}">Save</button>
      <button type="button" class="danger delete" data-cap="${{ pdu: "remove_pdu", amt: "remove_amt", jetkvm: "remove_jetkvm", plug: "remove_plug", ups: "remove_ups", roku: "remove_roku", samsung: "remove_samsung", android_tv: "remove_android_tv" }[kind]}" data-fields="" data-id="${record.id}">Delete ${escapeHtml(record.name)}</button>
      ${reread}
    </div>
  </form>`;
};

function payloadFrom(form) {
  const payload = {};
  const data = Object.fromEntries(new FormData(form).entries());
  for (const [key, value] of Object.entries(data)) {
    if (key === "password" || key === "v3_auth" || key === "v3_priv" || (key === "community" && value === "")) {
      if (value !== "") payload[key] = value;
      continue;
    }
    payload[key] = value;
  }
  for (const key of ["use_tls", "insecure_tls", "poll_metrics"]) {
    const box = form.elements[key];
    if (box && box.type === "checkbox") payload[key] = box.checked;
  }
  if (form.elements.outlet_names) {
    const names = {};
    String(form.elements.outlet_names.value || "").split(",").forEach((part) => {
      const splitAt = part.indexOf("=");
      if (splitAt <= 0) return;
      const num = part.slice(0, splitAt).trim();
      const label = part.slice(splitAt + 1).trim();
      if (num && label) names[num] = label;
    });
    payload.outlet_names = names;
  }
  if (form.elements.tags) {
    payload.tags = String(form.elements.tags.value || "").split(/[\s,]+/).map((item) => item.trim()).filter(Boolean);
  }
  const sensorBoxes = [...form.querySelectorAll("[data-sensor-name]")];
  if (sensorBoxes.length) {
    payload.sensor_names = {};
    sensorBoxes.forEach((box) => {
      payload.sensor_names[box.dataset.sensorName] = box.value.trim();
    });
  }
  const alertBoxes = [...form.querySelectorAll("[data-sensor-alert]")];
  if (alertBoxes.length) {
    payload.sensor_alerts = payload.sensor_alerts || {};
    alertBoxes.forEach((box) => {
      const key = box.dataset.sensorAlert;
      payload.sensor_alerts[key] = payload.sensor_alerts[key] || {};
      const field = box.dataset.alertField;
      if (field === "role") payload.sensor_alerts[key].role = box.value;
      if (field === "high_c" || field === "low_c") {
        payload.sensor_alerts[key][field] = box.value === "" ? null : setpointCelsius(box.value);
      }
      if (field === "delay_seconds") {
        payload.sensor_alerts[key][field] = box.value === "" ? null : Number(box.value);
      }
    });
  }
  for (const key of ["port", "device_id", "switch_id", "credential_profile_id"]) {
    if (!form.elements[key]) continue;
    const raw = String(form.elements[key].value || "").trim();
    if (key === "switch_id") payload[key] = raw === "" ? 0 : Number(raw);
    else payload[key] = raw === "" ? null : Number(raw);
  }
  return payload;
}

window.saveHardware = async function (button) {
  const form = button.closest("form");
  if (!form) return;
  try {
    await api("PATCH", `/api/v1/${button.dataset.path}/${button.dataset.id}`, payloadFrom(form));
    const tagBoxes = [...form.querySelectorAll("[data-outlet-tag]")];
    await Promise.all(tagBoxes.map((box) => api("PATCH", `/api/v1/pdus/${button.dataset.id}/outlets/${box.dataset.outletTag}`, {
      tags: box.value.split(/[\s,]+/).filter(Boolean),
    })));
    await refreshPower();
    if (state.page === "power") renderPower();
    if (state.page === "devices") render();
    showBanner("Saved");
  } catch (error) {
    showBanner(error.message, true, error.existing);
  }
};

function scanPhase(scan) {
  if (!scan) return "";
  if (scan.status === "running") return "probing";
  if (scan.status === "done") return "finished";
  if (scan.status === "error") return "failed";
  return scan.status || "";
}

function scanLine(scan, found) {
  const total = Number(scan.total || 0);
  const done = Number(scan.progress || 0);
  const pct = total ? Math.round((100 * done) / total) : 0;
  const foundText = found === "" || found == null ? "" : `, ${found} found`;
  return `${scan.cidr || ""} · ${done} of ${total} probed${foundText}, ${scanPhase(scan)}, ${pct}%`;
}

window.pollScan = async function () {
  if (state.scanQuiet && Date.now() < state.scanQuiet) return;
  try {
    const scans = await api("GET", "/api/v1/scans");
    state.scans = scans;
    scans.forEach((scan) => {
      const line = document.querySelector(`[data-scan-row="${scan.id}"] .scan-line`);
      if (line) line.textContent = scanLine(scan, "");
    });
    const running = scans.find((scan) => scan.status === "running");
    const focusId = running ? running.id : (state.scan && state.scan.id);
    if (!focusId) return;
    const detail = await api("GET", `/api/v1/scans/${focusId}`);
    state.scan = detail;
    const found = (detail.hosts || []).length;
    const text = scanLine(detail, found);
    const progress = document.getElementById("scan-progress");
    if (progress && progress.textContent !== text) progress.textContent = text;
    const row = document.querySelector(`[data-scan-row="${detail.id}"] .scan-line`);
    if (row) row.textContent = text;
    const slot = document.getElementById("scan-hosts");
    const marker = (detail.hosts || []).map((host) => host.id).join(",");
    if (slot && slot.dataset.hosts !== marker) {
      slot.dataset.hosts = marker;
      slot.innerHTML = hostSections(detail);
      const empty = document.getElementById("scan-empty");
      if (empty && marker) empty.remove();
    }
  } catch (_error) {
    state.scanQuiet = Date.now() + 20000;
  }
};

function hostSections(scan) {
  const hosts = scan && scan.hosts ? scan.hosts : [];
  const groups = {};
  hosts.forEach((host) => {
    const suggestion = (host.detail && host.detail.suggestion) || { type: "unknown", confidence: "low", reason: "", prefill: { kind: "device" } };
    const key = suggestion.type || "unknown";
    (groups[key] ||= []).push({ host, suggestion });
  });
  return Object.keys(groups).sort().map((key) => {
    const cards = groups[key].map(({ host, suggestion }) => {
      const matches = host.matches || (host.known ? [host.known] : []);
      const addKind = (suggestion.prefill && suggestion.prefill.kind) || "device";
      const blocked = matches.filter((item) => item.kind === addKind);
      const known = matches.length
        ? matches.map((item) => `Already a ${item.kind}: ${item.name}`).join("; ")
        : "New";
      const links = matches.map((item) => `<button type="button" class="ghost" data-open-kind="${escapeHtml(item.kind)}" data-id="${item.id}">Open ${escapeHtml(item.name)}</button>`).join("");
      const attach = host.attach;
      const addLabel = attach ? attach.label : "Add";
      const add = blocked.length ? "" : `<button type="button" class="ghost" data-cap="add_from_scan" data-fields="community,device_id,kind,name,password,plug_kind,username" data-scan="${scan.id}" data-host="${host.id}" data-kind="${escapeHtml(addKind)}" data-device-id="${attach ? attach.device_id : ""}" data-plug-kind="${escapeHtml((suggestion.prefill && suggestion.prefill.plug_kind) || "")}">${escapeHtml(addLabel)}</button>`;
      return `
      <article class="card" data-host-id="${host.id}">
        <header><h2>${escapeHtml(host.ip)}</h2><span class="pill">${escapeHtml(suggestion.confidence || "")}</span></header>
        <p class="meta">${escapeHtml(host.hostname || "")} ${escapeHtml(host.vendor || "unknown vendor")} · ${escapeHtml(host.mac || "no MAC")} · ${escapeHtml(known)}</p>
        <p class="sub">${escapeHtml(suggestion.reason || "")}</p>
        <div class="row-actions">${links}${add}</div>
      </article>`;
    }).join("");
    return `<section><h2>${escapeHtml(key)}</h2><div class="grid">${cards}</div></section>`;
  }).join("");
}

function renderScan() {
  const typed = document.getElementById("cidr");
  const kept = typed ? typed.value : "";
  const interfaces = state.interfaces || [];
  const primary = interfaces.find((item) => item.primary) || interfaces[0];
  const cidrValue = kept || (primary ? primary.cidr : "");
  const options = interfaces.map((item) => `<option value="${escapeHtml(item.cidr)}"${item.primary ? " selected" : ""}>${escapeHtml(item.name)} ${escapeHtml(item.cidr)}</option>`).join("");
  const picker = interfaces.length > 1
    ? `<label>Subnet <select id="cidr-pick" aria-label="Choose a subnet">${options}</select></label>`
    : "";
  const sections = hostSections(state.scan);
  const scans = state.scans.map((scan) => `
    <div class="row-actions" data-scan-row="${scan.id}">
      <button type="button" class="ghost" data-cap="scan_results" data-fields="" data-id="${scan.id}"><span class="scan-line">${escapeHtml(scanLine(scan, ""))}</span></button>
      <button type="button" data-cap="rescan" data-fields="replace" data-id="${scan.id}" data-replace="1">Re-scan</button>
      <button type="button" class="danger" data-cap="delete_scan" data-fields="" data-id="${scan.id}">Delete</button>
    </div>
  `).join("");
  $("view").innerHTML = `
    <p class="lede">Scan finds machines on your network. Deleting a scan does not delete devices you already added.</p>
    <form id="scan-form" class="toolbar">
      ${picker}
      <label>CIDR <input id="cidr" name="cidr" value="${escapeHtml(cidrValue)}" aria-label="CIDR"></label>
      <label class="check"><input type="checkbox" name="replace"> Replace earlier results for this subnet</label>
      <button type="submit" data-cap="scan_subnet" data-fields="cidr,replace">Scan subnet</button>
      <button type="button" class="ghost" data-cap="list_interfaces" data-fields="">Refresh subnets</button>
      <button type="button" class="danger" data-cap="clear_scans" data-fields="confirm">Clear scan history</button>
    </form>
    <div class="stack">${scans || ""}</div>
    <p id="scan-progress" class="sub">${state.scan ? escapeHtml(scanLine(state.scan, (state.scan.hosts || []).length)) : ""}</p>
    <div id="scan-hosts">${sections}</div>
    ${sections ? "" : `<div class="empty" id="scan-empty"><p>No scans yet. Enter your network, such as 192.168.1.0/24, and scan.</p></div>`}`;
  const pick = $("cidr-pick");
  if (pick) pick.addEventListener("change", () => { $("cidr").value = pick.value; });
}

function outletShown(outlet) {
  const wanted = (typeof state !== "undefined" && state.tagFilter) || [];
  if (!wanted.length) return true;
  const owned = (outlet.tags || []).map((tag) => tagKey(tag));
  return wanted.every((tag) => owned.includes(tagKey(tag)));
}

function displayOutletName(name, number) {
  const compact = String(name || "").replace(/\s+/g, "").toLowerCase();
  if (!name || compact === `outlet${number}`) return `Outlet ${number}`;
  return name;
}

function outletStateLabel(outlet) {
  const stateText = outlet.on === true ? "on" : outlet.on === false ? "off" : "state unknown";
  return `${displayOutletName(outlet.name, outlet.number)} · ${stateText}`;
}

function outletRow(pduId, outlet) {
  if (!outletShown(outlet)) return "";
  const pdu = ((state.power && state.power.pdus) || []).find((row) => Number(row.id) === Number(pduId));
  const pduName = pdu && pdu.name ? pdu.name : "PDU";
  const shownName = displayOutletName(outlet.name, outlet.number);
  const button = (action, label, tone) => `<button type="button" class="${tone}" data-cap="set_pdu_outlet" data-fields="action,confirm" data-pdu="${pduId}" data-pdu-name="${escapeHtml(pduName)}" data-outlet="${outlet.number}" data-outlet-name="${escapeHtml(shownName)}" data-action="${action}">${label}</button>`;
  return `<div class="outlet-line" data-outlet-row="${outlet.number}">
    <span class="outlet-state" data-outlet-state>${escapeHtml(outletStateLabel(outlet))}</span>
    <div class="outlet-ops">
      ${button("on", "On", "")}
      ${button("off", "Off", "danger")}
      ${button("cycle", "Cycle", "danger")}
    </div>
  </div>`;
}

function outletsOpenMap() {
  try {
    return JSON.parse(localStorage.getItem("wakehub.outlets") || "{}");
  } catch (_error) {
    return {};
  }
}

window.bindOutlets = function (root) {
  const saved = outletsOpenMap();
  const scope = root || document;
  const nodes = [...scope.querySelectorAll("details.outlets")];
  if (scope.matches && scope.matches("details.outlets")) nodes.unshift(scope);
  nodes.forEach((node) => {
    const id = node.dataset.pduLive;
    if (!id) return;
    if (saved[id] === "1") node.open = true;
    if (node.dataset.bound) return;
    node.dataset.bound = "1";
    node.addEventListener("toggle", () => {
      const next = outletsOpenMap();
      next[id] = node.open ? "1" : "0";
      localStorage.setItem("wakehub.outlets", JSON.stringify(next));
    });
  });
};

function pduMeterText(data) {
  const ranges = (data.bank_ranges || []).filter((value) => String(value).trim());
  const banks = ranges.length ? ranges : (data.bank_amps || []);
  const bits = [];
  if (banks.length) bits.push(`Banks ${banks.map((value) => `${value} A`).join(", ")}`);
  if (data.temperature_text) bits.push(data.temperature_text);
  else if (data.temperature_c != null) bits.push(`${data.temperature_c}°C`);
  return bits.join(" · ");
}

function setLivePill(key, label, tone) {
  const node = document.querySelector(`[data-live-status="${key}"]`);
  if (!node || (node.textContent === label && node.className === tone)) return;
  node.textContent = label;
  node.className = tone;
}

window.loadLivePdus = async function () {
  const nodes = [...document.querySelectorAll("[data-pdu-live]")];
  const now = Date.now();
  await Promise.all(nodes.map(async (node) => {
    const id = node.dataset.pduLive;
    state.pduQuietUntil = state.pduQuietUntil || {};
    if (state.pduQuietUntil[id] && now < state.pduQuietUntil[id]) return;
    const bank = document.getElementById(`pdu-bank-${id}`);
    try {
      const data = await api("GET", `/api/v1/pdus/${id}/outlets`);
      delete state.pduQuietUntil[id];
      setLivePill(`pdu-${id}`, "Online", "pill up");
      const meter = document.getElementById(`pdu-meter-${id}`);
      if (meter) meter.textContent = pduMeterText(data);
      if (bank) bank.textContent = pduMeterText(data) || "Bank current unknown.";
      const shown = (data.outlets || []).filter(outletShown);
      const rows = [...node.querySelectorAll("[data-outlet-row]")];
      const sameShape = rows.length === shown.length && rows.every((row, index) => row.dataset.outletRow === String(shown[index].number));
      if (sameShape && rows.length) {
        rows.forEach((row, index) => {
          const outlet = shown[index];
          const label = row.querySelector("[data-outlet-state]");
          const text = outletStateLabel(outlet);
          if (label && label.textContent !== text) label.textContent = text;
          row.querySelectorAll("[data-outlet-name]").forEach((button) => { button.dataset.outletName = outlet.name; });
        });
      } else {
        const markup = shown.map((outlet) => outletRow(id, outlet)).join("") || `<p class="sub">No outlets stored yet.</p>`;
        const summary = node.querySelector("summary");
        if (summary) {
          node.innerHTML = "";
          node.append(summary);
          node.insertAdjacentHTML("beforeend", markup);
        } else node.innerHTML = markup;
        if (window.bindOutlets) window.bindOutlets(node);
      }
    } catch (error) {
      state.pduQuietUntil[id] = Date.now() + 60000;
      setLivePill(`pdu-${id}`, "Unreachable", "pill bad");
      if (bank) bank.textContent = error.message;
    }
  }));
};

function statusPill(key, label) {
  const extra = key.startsWith("amt-") ? ` id="amt-status-${key.slice(4)}"` : "";
  return `<span class="pill off"${extra} data-live-status="${key}">${escapeHtml(label)}</span>`;
}

window.hardwareControls = function (kind, item, full) {
  const id = item.id;
  if (kind === "amt") {
    const status = full
      ? `<button type="button" class="ghost" data-cap="amt_power_state" data-fields="" data-id="${id}">Read status</button>`
      : `<button type="button" class="ghost" data-cap="amt_power_state" data-fields="" data-id="${id}">Status</button>`;
    return `
      ${statusPill(`amt-${id}`, "Checking")}
      <div class="row-actions" data-amt-actions="${id}">
        <button type="button" class="primary" data-cap="amt_power" data-fields="action,confirm" data-id="${id}" data-action="on" data-amt-code="2">Power on</button>
        <button type="button" class="danger" data-cap="amt_power" data-fields="action,confirm" data-id="${id}" data-action="off" data-amt-code="8">Off</button>
        <button type="button" class="danger" data-cap="amt_power" data-fields="action,confirm" data-id="${id}" data-action="reboot" data-amt-code="10">Reset</button>
        <button type="button" class="danger" data-cap="amt_power" data-fields="action,confirm" data-id="${id}" data-action="shutdown" data-amt-code="12">Shut down</button>
        <button type="button" class="danger" data-cap="amt_power" data-fields="action,confirm" data-id="${id}" data-action="cycle" data-amt-code="5">Power cycle</button>
        ${status}
      </div>`;
  }
  if (kind === "pdu") {
    const rows = (item.outlets || []).map((outlet) => outletRow(id, outlet)).join("");
    const open = (() => {
      try { return JSON.parse(localStorage.getItem("wakehub.outlets") || "{}")[id] === "1"; } catch (_error) { return false; }
    })() ? "open" : "";
    return `
      ${statusPill(`pdu-${id}`, "Checking")}
      <p class="sub pdu-meter" id="pdu-meter-${id}"></p>
      <details class="outlets" id="pdu-${id}" data-pdu-live="${id}" ${open}>
        <summary>Outlets</summary>
        ${rows || `<p class="sub">No outlets stored yet.</p>`}
      </details>`;
  }
  if (kind === "jetkvm") {
    const more = full ? `
        <button type="button" class="ghost" data-cap="jetkvm_status" data-fields="" data-id="${id}">Read status</button>
        <button type="button" class="ghost" data-cap="jetkvm_power" data-fields="action,confirm,extension" data-id="${id}" data-action="dc-on" data-extension="dc-power">DC on</button>
        <button type="button" class="danger" data-cap="jetkvm_power" data-fields="action,confirm,extension" data-id="${id}" data-action="dc-off" data-extension="dc-power">DC off</button>
        <a class="ghost" data-cap="jetkvm_console" data-fields="" href="${escapeHtml(item.console_url || "")}" target="_blank" rel="noopener">Open console</a>` : `
        <button type="button" class="ghost" data-cap="jetkvm_status" data-fields="" data-id="${id}">Status</button>`;
    return `
      ${statusPill(`jetkvm-${id}`, "Checking")}
      <div class="row-actions">
        <button type="button" class="primary" data-cap="jetkvm_power" data-fields="action,confirm,extension" data-id="${id}" data-action="power-short">Power</button>
        <button type="button" class="danger" data-cap="jetkvm_power" data-fields="action,confirm,extension" data-id="${id}" data-action="power-long">Off</button>
        <button type="button" class="danger" data-cap="jetkvm_power" data-fields="action,confirm,extension" data-id="${id}" data-action="reset">Reset</button>
        ${more}
      </div>`;
  }
  if (kind === "plug") {
    const log = item.power_log || {};
    const meter = typeof meterDetail === "function" ? meterDetail({
      firmware: item.firmware,
      firmware_id: item.firmware_id,
      firmware_status: item.kind === "shelly" ? (item.firmware_status || "unread") : "",
      history: (log.points || []).map((point) => ({ watts: point.mean_w })),
      rollups: log.rollups || [],
      log_minutes: log.minutes,
      log_hours: log.hours,
    }) : "";
    const more = full ? `
        <button type="button" class="ghost" data-cap="plug_status" data-fields="" data-id="${id}">Read status</button>
        <button type="button" class="ghost" data-cap="plug_power" data-fields="action,brightness,channel,component,confirm,ct,cycle_seconds,rgb,white" data-id="${id}" data-action="toggle">Toggle</button>
        <button type="button" class="danger" data-cap="plug_power" data-fields="action,brightness,channel,component,confirm,ct,cycle_seconds,rgb,white" data-id="${id}" data-action="cycle">Cycle</button>` : `
        <button type="button" class="ghost" data-cap="plug_status" data-fields="" data-id="${id}">Status</button>`;
    return `
      ${statusPill(`plug-${id}`, "Checking")}
      ${typeof liveWatts === "function" ? liveWatts(id, item.power_w, item.power_w_at) : ""}
      ${(() => { const modelText = [item.shelly_label, item.shelly_profile].filter(Boolean).join(" · "); return `<p class="sub${modelText ? "" : " hidden"}" data-shelly-model="plug-${id}">${escapeHtml(modelText)}</p>`; })()}
      <div class="shelly-sensors" data-shelly-sensors="plug-${id}">${(item.sensors || []).map(shellySensorHtml).join("")}</div>
      <div class="shelly-channels" data-shelly-channels="plug-${id}"></div>
      <div id="plug-log-${id}">${meter}</div>
      ${typeof historyButton === "function" ? historyButton(id) : ""}
      <div class="row-actions">
        <button type="button" class="primary" data-cap="plug_power" data-fields="action,brightness,channel,component,confirm,ct,cycle_seconds,rgb,white" data-id="${id}" data-action="on">On</button>
        <button type="button" class="danger" data-cap="plug_power" data-fields="action,brightness,channel,component,confirm,ct,cycle_seconds,rgb,white" data-id="${id}" data-action="off">Off</button>
        ${more}
      </div>`;
  }
  if (kind === "ups") {
    const more = full ? `
        <label class="sub">Delay <input class="ups-delay" name="delay_seconds" type="number" placeholder="seconds" aria-label="Delay seconds"></label>
        <button type="button" class="primary" data-cap="ups_action" data-fields="action,confirm,delay_seconds,outlet" data-id="${id}" data-action="turn_on">Turn on</button>
        <button type="button" class="danger" data-cap="ups_action" data-fields="action,confirm,delay_seconds,outlet" data-id="${id}" data-action="shutdown">Shutdown</button>
        <button type="button" class="danger" data-cap="ups_action" data-fields="action,confirm,delay_seconds,outlet" data-id="${id}" data-action="reboot">Reboot</button>
        <button type="button" class="danger" data-cap="ups_action" data-fields="action,confirm,delay_seconds,outlet" data-id="${id}" data-action="turn_off">Turn off</button>` : "";
    return `
      ${statusPill(`ups-${id}`, "Checking")}
      <div class="row-actions">
        <button type="button" class="ghost" data-cap="ups_status" data-fields="" data-id="${id}">Status</button>
        <label class="sub">Bank <input class="ups-outlet" name="outlet" type="number" placeholder="bank" aria-label="Outlet bank"></label>
        <button type="button" class="primary" data-cap="ups_action" data-fields="action,confirm,delay_seconds,outlet" data-id="${id}" data-action="outlet_on">Bank on</button>
        <button type="button" class="danger" data-cap="ups_action" data-fields="action,confirm,delay_seconds,outlet" data-id="${id}" data-action="outlet_off">Bank off</button>
        ${more}
      </div>`;
  }
  if (kind === "roku") {
    return `
      ${statusPill(`roku-${id}`, "Checking")}
      <div class="row-actions">
        <button type="button" class="primary" data-cap="roku_power" data-fields="action,confirm" data-id="${id}" data-action="on">On</button>
        <button type="button" class="danger" data-cap="roku_power" data-fields="action,confirm" data-id="${id}" data-action="off">Off</button>
        <button type="button" class="ghost" data-cap="roku_power" data-fields="action,confirm" data-id="${id}" data-action="toggle">Toggle</button>
        <button type="button" class="ghost" data-cap="roku_status" data-fields="" data-id="${id}">Status</button>
        <button type="button" class="ghost" data-cap="roku_apps" data-fields="" data-id="${id}" data-roku-remote="1">Remote</button>
      </div>`;
  }
  if (kind === "android_tv") {
    return `
      ${statusPill(`android_tv-${id}`, "Checking")}
      <div class="row-actions">
        <button type="button" class="primary" data-cap="android_tv_power" data-fields="action,confirm" data-id="${id}" data-action="on">On</button>
        <button type="button" class="danger" data-cap="android_tv_power" data-fields="action,confirm" data-id="${id}" data-action="off">Off</button>
        <button type="button" class="ghost" data-cap="android_tv_status" data-fields="" data-id="${id}">Status</button>
        <button type="button" class="ghost" data-cap="android_tv_apps" data-fields="" data-id="${id}" data-android-remote="1">Remote</button>
      </div>`;
  }
  if (kind === "samsung") {
    const key = (code, label) => `<button type="button" data-cap="samsung_key" data-fields="key" data-id="${id}" data-key="${code}">${label}</button>`;
    const remote = full ? `
        ${key("KEY_CHUP", "Ch +")}
        ${key("KEY_CHDOWN", "Ch -")}
        ${key("KEY_HOME", "Home")}
        ${key("KEY_RETURN", "Back")}
        ${key("KEY_UP", "Up")}
        ${key("KEY_DOWN", "Down")}
        ${key("KEY_LEFT", "Left")}
        ${key("KEY_RIGHT", "Right")}
        ${key("KEY_ENTER", "Enter")}
        ${key("KEY_SOURCE", "Source")}
        <label class="sub">Key <input class="samsung-key" aria-label="Key name" placeholder="KEY_HDMI"></label>
        <button type="button" data-cap="samsung_key" data-fields="key" data-id="${id}">Send key</button>` : "";
    return `
      ${statusPill(`samsung-${id}`, "Checking")}
      <div class="row-actions">
        <button type="button" class="primary" data-cap="samsung_power" data-fields="action,confirm" data-id="${id}" data-action="on">On</button>
        <button type="button" class="danger" data-cap="samsung_power" data-fields="action,confirm" data-id="${id}" data-action="off">Off</button>
        ${key("KEY_VOLUP", "Vol +")}
        ${key("KEY_VOLDOWN", "Vol -")}
        ${key("KEY_MUTE", "Mute")}
        <button type="button" class="ghost" data-cap="samsung_status" data-fields="" data-id="${id}">Status</button>
        ${remote}
      </div>`;
  }
  return "";
};

const AMT_POLL_MS = 30000;

const LIVE_POLL_MS = 8000;

function paintLive(node, label) {
  const tone = label === "On" || label === "Ready" || label === "Online" ? "pill up" : label === "Off" ? "pill down" : label === "Standby" ? "pill off" : "pill bad";
  if (node.textContent === label && node.className === tone) return;
  node.textContent = label;
  node.className = tone;
}

function freshResult(node, intervalMs) {
  return node.dataset.amtFresh === "1" && Date.now() - Number(node.dataset.freshAt || 0) < intervalMs;
}

function paintFailure(node, intervalMs) {
  if (freshResult(node, intervalMs)) return;
  paintLive(node, "Unreachable");
}

function markFresh(node) {
  if (!node) return;
  node.dataset.amtFresh = "1";
  node.dataset.freshAt = String(Date.now());
}

function paintShelly(id, data) {
  const label = [data.label, data.profile, data.pill_mode].filter(Boolean).join(" · ");
  document.querySelectorAll(`[data-shelly-model="plug-${id}"]`).forEach((node) => {
    if (label) {
      node.textContent = label;
      node.classList.remove("hidden");
    }
  });
  document.querySelectorAll(`[data-shelly-channels="plug-${id}"]`).forEach((root) => {
    const channels = data.channels || [];
    if (!channels.length && data.controllable !== false) {
      root.innerHTML = "";
    } else {
      const signature = channels.map((channel) => `${channel.component}:${channel.id}`).join(",") + (data.controllable === false ? "|ro" : "");
      if (root.dataset.signature !== signature) {
        root.dataset.signature = signature;
        root.innerHTML = channels.map((channel) => shellyChannelHtml(id, channel)).join("") + (data.controllable === false ? `<p class="sub">No switch output in this mode.</p>` : "");
      }
    }
    channels.forEach((channel) => {
      const rowKey = `${String(channel.component || "")}-${Number(channel.id)}`;
      const row = root.querySelector(`[data-channel-row="${CSS.escape(rowKey)}"]`);
      if (!row) return;
      const watts = row.querySelector("[data-channel-watts]");
      if (watts) watts.textContent = typeof channel.power_w === "number" ? `${channel.power_w} W` : "";
      const state = row.querySelector("[data-channel-state]");
      if (state) state.textContent = channel.on ? "On" : "Off";
      row.querySelectorAll("input").forEach((input) => {
        if (document.activeElement === input) return;
        if (input.dataset.field === "brightness" && channel.brightness != null) input.value = Number(channel.brightness);
        if (input.dataset.field === "white" && channel.white != null) input.value = Number(channel.white);
        if (input.dataset.field === "ct") {
          const span = Array.isArray(channel.ct_range) ? channel.ct_range : [];
          const low = Number(span[0]);
          const high = Number(span[1]);
          if (Number.isFinite(low)) input.min = String(low);
          if (Number.isFinite(high)) input.max = String(high);
          if (channel.ct != null) input.value = Number(channel.ct);
        }
        if (input.dataset.field === "rgb" && Array.isArray(channel.rgb)) input.value = rgbHex(channel.rgb);
      });
    });
  });
  document.querySelectorAll(`[data-shelly-sensors="plug-${id}"]`).forEach((root) => {
    const sensors = data.sensors || [];
    if (!sensors.length) return;
    const signature = sensors.map((sensor) => `${sensor.component}:${sensor.id}`).join(",");
    if (root.dataset.signature !== signature) {
      root.dataset.signature = signature;
      root.innerHTML = sensors.map(shellySensorHtml).join("");
    }
    sensors.forEach((sensor) => {
      const sensorKey = `${String(sensor.component || "")}-${Number(sensor.id)}`;
      const node = root.querySelector(`[data-sensor="${CSS.escape(sensorKey)}"]`);
      if (node) {
        node.textContent = sensorText(sensor);
        node.dataset.stale = sensor.stale ? "1" : "";
      }
    });
  });
}

function shellyNumber(value, fallback) {
  const number = Number(value);
  return Number.isFinite(number) ? number : fallback;
}

function shellyChannelHtml(plugId, channel) {
  const fields = "action,brightness,channel,component,confirm,ct,cycle_seconds,rgb,white";
  const component = String(channel.component || "");
  const ident = shellyNumber(channel.id, 0);
  const plug = shellyNumber(plugId, 0);
  const brightness = shellyNumber(channel.brightness, 0);
  const whiteLevel = shellyNumber(channel.white, 0);
  const span = Array.isArray(channel.ct_range) ? channel.ct_range : [];
  const ctMin = shellyNumber(span[0], 1000);
  const ctMax = shellyNumber(span[1], 20000);
  const ctValue = channel.ct == null || channel.ct === "" ? "" : shellyNumber(channel.ct, "");
  const bright = component === "switch" ? "" : `<label>Level <input data-field="brightness" type="range" min="0" max="100" value="${brightness}" aria-label="Brightness"></label>`;
  const color = component === "rgb" || component === "rgbw" ? `<label>Color <input data-field="rgb" type="color" value="${escapeHtml(rgbHex(channel.rgb || [0, 0, 0]))}" aria-label="Color"></label>` : "";
  const white = component === "rgbw" ? `<label>White <input data-field="white" type="range" min="0" max="255" value="${whiteLevel}" aria-label="White"></label>` : "";
  const ct = component === "cct" ? `<label>K <input data-field="ct" type="number" min="${ctMin}" max="${ctMax}" value="${ctValue}" aria-label="Color temperature"></label>` : "";
  const watts = typeof channel.power_w === "number" ? `${shellyNumber(channel.power_w, 0)} W` : "";
  return `<div class="shelly-channel" data-channel-row="${escapeHtml(component)}-${ident}">
    <span class="sub">${escapeHtml(channelTitle(channel))}</span>
    <span class="sub" data-channel-state>${channel.on ? "On" : "Off"}</span>
    <button type="button" class="ghost" data-cap="plug_power" data-fields="${fields}" data-id="${plug}" data-action="on" data-channel="${ident}" data-component="${escapeHtml(component)}">On</button>
    <button type="button" class="ghost" data-cap="plug_power" data-fields="${fields}" data-id="${plug}" data-action="off" data-channel="${ident}" data-component="${escapeHtml(component)}">Off</button>
    ${bright}${color}${white}${ct}
    <span class="sub" data-channel-watts>${escapeHtml(watts)}</span>
  </div>`;
}

function shellySensorHtml(sensor) {
  const component = String(sensor.component || "");
  const ident = shellyNumber(sensor.id, 0);
  return `<p class="sub" data-sensor="${escapeHtml(component)}-${ident}">${escapeHtml(sensorText(sensor))}</p>`;
}

function channelTitle(channel) {
  const names = { light: "Light", rgb: "Color", rgbw: "Color", cct: "White", switch: "Switch" };
  return `${names[channel.component] || channel.component} ${Number(channel.id) + 1}`;
}

function rgbHex(rgb) {
  return `#${rgb.slice(0, 3).map((value) => Number(value).toString(16).padStart(2, "0")).join("")}`;
}

function temperatureUnit() {
  return (window.state && state.settings && state.settings.temperature_unit) || "F";
}

function displayTemperature(celsius) {
  const value = Number(celsius);
  if (!Number.isFinite(value)) return "";
  if (temperatureUnit() === "C") return `${value.toFixed(1)} °C`;
  return `${(value * 9 / 5 + 32).toFixed(1)} °F`;
}

function setpointDisplay(celsius) {
  if (celsius == null || celsius === "") return "";
  const value = Number(celsius);
  if (!Number.isFinite(value)) return "";
  if (temperatureUnit() === "C") return String(Math.round(value * 10) / 10);
  return String(Math.round((value * 9 / 5 + 32) * 10) / 10);
}

function setpointCelsius(display) {
  const value = Number(display);
  if (!Number.isFinite(value)) return null;
  if (temperatureUnit() === "C") return Math.round(value * 10) / 10;
  return Math.round(((value - 32) * 5 / 9) * 10) / 10;
}

function sensorAge(sensor) {
  if (!sensor.recorded_at) return "";
  const age = typeof wattsAge === "function" ? wattsAge(sensor.recorded_at, Boolean(sensor.stale)) : "";
  return sensor.stale ? `stale${age ? ` · ${age}` : ""}` : age;
}

function sensorText(sensor) {
  const title = sensor.name || (sensor.component === "temperature" ? `Temperature ${Number(sensor.id) + 1}` : sensor.component === "humidity" ? `Humidity ${Number(sensor.id) + 1}` : sensor.component);
  let reading = "";
  if (sensor.component === "temperature") reading = sensor.temperature_c == null ? "Temperature unavailable" : displayTemperature(sensor.temperature_c);
  else if (sensor.component === "humidity") reading = sensor.humidity == null ? "Humidity unavailable" : `${sensor.humidity}% humidity`;
  else if (sensor.component === "voltmeter") reading = sensor.voltage_v == null ? "Voltage unavailable" : `${sensor.voltage_v} V`;
  else if (sensor.component === "input") reading = sensor.state == null ? "Input" : sensor.state ? "Input on" : "Input off";
  else reading = sensor.component;
  const age = sensor.component === "temperature" || sensor.component === "humidity" ? sensorAge(sensor) : "";
  const alert = sensor.alert ? sensor.alert : "";
  return [title, reading, age, alert].filter(Boolean).join(" · ");
}

function sensorNameFields(record) {
  const names = record.sensor_names || {};
  const sensors = (record.sensors || []).filter((sensor) => sensor.component === "temperature" || sensor.component === "humidity");
  if (!sensors.length) return `<p class="sub">Sensor names appear after this plug reports a temperature or humidity probe.</p>`;
  const rules = record.sensor_alerts || {};
  return sensors.map((sensor) => {
    const key = `${sensor.component}:${Number(sensor.id)}`;
    const label = names[key] || sensor.name || key;
    const rule = rules[key] || {};
    const role = rule.role || "other";
    const unit = temperatureUnit();
    const high = escapeHtml(setpointDisplay(rule.high_c));
    const low = escapeHtml(setpointDisplay(rule.low_c));
    const delay = rule.delay_seconds == null || rule.delay_seconds === "" ? "" : escapeHtml(Number(rule.delay_seconds));
    return `<label>${escapeHtml(key)} name<input data-sensor-name="${escapeHtml(key)}" value="${escapeHtml(names[key] || "")}" placeholder="${escapeHtml(label)}" aria-label="Name for ${escapeHtml(key)}"></label>
      <label>${escapeHtml(key)} role<select data-sensor-alert="${escapeHtml(key)}" data-alert-field="role"><option value="refrigerator"${role === "refrigerator" ? " selected" : ""}>Refrigerator</option><option value="freezer"${role === "freezer" ? " selected" : ""}>Freezer</option><option value="other"${role === "other" ? " selected" : ""}>Other</option></select></label>
      <label>${escapeHtml(key)} high ${escapeHtml(unit)}<input data-sensor-alert="${escapeHtml(key)}" data-alert-field="high_c" type="number" step="0.1" value="${high}" aria-label="High set point for ${escapeHtml(key)}"></label>
      <label>${escapeHtml(key)} low ${escapeHtml(unit)}<input data-sensor-alert="${escapeHtml(key)}" data-alert-field="low_c" type="number" step="0.1" value="${low}" aria-label="Low set point for ${escapeHtml(key)}"></label>
      <label>${escapeHtml(key)} delay seconds<input data-sensor-alert="${escapeHtml(key)}" data-alert-field="delay_seconds" type="number" min="0" value="${delay}" aria-label="Alert delay for ${escapeHtml(key)}"></label>`;
  }).join("");
}

window.pollAlerts = async function () {
  const banner = document.getElementById("alert-banner");
  if (!banner) return;
  try {
    const alerts = await api("GET", "/api/v1/alerts");
    if (!alerts.length) {
      banner.classList.add("hidden");
      banner.textContent = "";
      return;
    }
    banner.textContent = alerts.map((alert) => alert.message).join(" · ");
    banner.classList.remove("hidden");
  } catch (_error) {
    /* a missed alert poll leaves the last banner in place */
  }
};

function paintPlugWatts(id, watts, at, failed) {
  const number = typeof watts === "number";
  document.querySelectorAll(`[data-live-watts="plug-${id}"]`).forEach((node) => {
    if (number) {
      node.textContent = `${watts} W`;
      delete node.dataset.stale;
    } else if (failed) {
      if (node.textContent.trim()) node.dataset.stale = "1";
    } else {
      node.textContent = "";
      delete node.dataset.stale;
    }
  });
  document.querySelectorAll(`[data-live-watts-at="plug-${id}"]`).forEach((node) => {
    if (number) {
      if (at) node.dataset.stamp = String(at);
      node.textContent = typeof wattsAge === "function" ? wattsAge(at, false) : "";
    } else if (failed) {
      const reading = document.querySelector(`[data-live-watts="plug-${id}"]`);
      if ((reading && reading.textContent.trim()) || node.dataset.stamp) {
        node.textContent = typeof wattsAge === "function" ? wattsAge(node.dataset.stamp || "", true) : "last read failed";
      }
    } else {
      node.textContent = "";
      delete node.dataset.stamp;
    }
  });
}

function historyBounds(range) {
  const now = new Date();
  const untilNow = now.toISOString();
  const day = 24 * 60 * 60 * 1000;
  if (range === "24h") return { since: new Date(now.getTime() - day).toISOString(), until: untilNow };
  if (range === "7d") return { since: new Date(now.getTime() - 7 * day).toISOString(), until: untilNow };
  if (range === "90d") return { since: new Date(now.getTime() - 90 * day).toISOString(), until: untilNow };
  if (range === "older") return { since: "2000-01-01T00:00:00.000Z", until: new Date(now.getTime() - 90 * day).toISOString() };
  const sinceInput = document.getElementById("power-since");
  const untilInput = document.getElementById("power-until");
  return {
    since: sinceInput && sinceInput.value ? new Date(sinceInput.value).toISOString() : "",
    until: untilInput && untilInput.value ? new Date(untilInput.value).toISOString() : "",
  };
}

let historyRows = [];

async function loadPowerHistory(plugId, append) {
  const dialog = document.getElementById("power-history");
  const range = (document.getElementById("power-range") || {}).value || "90d";
  const offset = append ? Number(dialog.dataset.offset || 0) : 0;
  const bounds = historyBounds(range);
  const params = new URLSearchParams();
  if (bounds.since) params.set("since", bounds.since);
  if (bounds.until) params.set("until", bounds.until);
  params.set("limit", "2000");
  params.set("offset", String(offset));
  params.set("newest", "true");
  const data = await api("GET", `/api/v1/plugs/${plugId}/power-log?${params}`);
  const channelRows = (data.channels || []).flatMap((channel) => {
    const name = channelTitle(channel);
    return [
      ...(channel.points || []).map((point) => ({ at: point.at, series: name, min: "", mean: point.mean_w, max: point.high_w, window: `${data.minutes} min` })),
      ...(channel.rollups || []).map((point) => ({ at: point.at, series: name, min: "", mean: point.mean_w, max: point.high_w, window: `${point.hours || data.hours} h` })),
    ];
  });
  const sensorRows = (data.sensors || []).flatMap((sensor) => {
    const name = sensor.name || `${sensor.component} ${Number(sensor.id)}`;
    const show = (value) => sensor.metric === "temperature_c" ? displayTemperature(value) : (value == null ? "" : `${value}%`);
    return [
      ...(sensor.points || []).map((point) => ({ at: point.at, series: name, min: show(point.min), mean: show(point.mean), max: show(point.max), window: `${data.minutes} min` })),
      ...(sensor.rollups || []).map((point) => ({ at: point.at, series: name, min: show(point.min), mean: show(point.mean), max: show(point.max), window: `${point.hours || data.hours} h` })),
    ];
  });
  const page = [
    ...(data.points || []).map((point) => ({ at: point.at, series: "All", min: "", mean: point.mean_w, max: point.high_w, window: `${data.minutes} min` })),
    ...(data.rollups || []).map((point) => ({ at: point.at, series: "All", min: "", mean: point.mean_w, max: point.high_w, window: `${point.hours || data.hours} h` })),
    ...channelRows,
    ...sensorRows,
  ];
  historyRows = (append ? historyRows.concat(page) : page).sort((a, b) => String(a.at).localeCompare(String(b.at)) || String(a.series).localeCompare(String(b.series)));
  const body = document.getElementById("power-history-rows");
  const html = historyRows.map((point) => `<tr><td>${escapeHtml(point.at)}</td><td>${escapeHtml(point.series || "All")}</td><td>${escapeHtml(point.min)}</td><td>${escapeHtml(point.mean)}</td><td>${escapeHtml(point.max)}</td><td>${escapeHtml(point.window)}</td></tr>`).join("");
  body.innerHTML = html || `<tr><td colspan="6">No samples in this range.</td></tr>`;
  const log = body.closest(".log");
  if (!append && log) log.scrollTop = log.scrollHeight;
  const count = document.getElementById("power-history-count");
  if (count) {
    const sensorFine = (data.sensors || []).reduce((sum, sensor) => sum + (sensor.points || []).length, 0);
    const sensorFineTotal = (data.sensors || []).reduce((sum, sensor) => sum + (sensor.points_total || 0), 0);
    const sensorRoll = (data.sensors || []).reduce((sum, sensor) => sum + (sensor.rollups || []).length, 0);
    const sensorRollTotal = (data.sensors || []).reduce((sum, sensor) => sum + (sensor.rollups_total || 0), 0);
    const shownFine = Math.min(offset + (data.points || []).length + sensorFine, (data.points_total || 0) + sensorFineTotal);
    const shownRoll = Math.min(offset + (data.rollups || []).length + sensorRoll, (data.rollups_total || 0) + sensorRollTotal);
    count.textContent = `${shownFine} of ${(data.points_total || 0) + sensorFineTotal} five-minute points · ${shownRoll} of ${(data.rollups_total || 0) + sensorRollTotal} longer windows`;
  }
  dialog.dataset.offset = String(offset + 2000);
  const more = document.getElementById("power-history-more");
  const sensorMore = (data.sensors || []).some((sensor) => sensor.has_more);
  if (more) more.classList.toggle("hidden", !(data.has_more || sensorMore));
}

window.loadOperateStatus = async function () {
  const jobs = new Map();
  document.querySelectorAll("[data-live-status]").forEach((node) => {
    const raw = String(node.dataset.liveStatus);
    const kind = raw.startsWith("android_tv-") ? "android_tv" : raw.split("-")[0];
    const id = raw.startsWith("android_tv-") ? raw.slice("android_tv-".length) : raw.split("-")[1];
    if (!kind || !id || kind === "amt" || kind === "pdu") return;
    jobs.set(`${kind}-${id}`, { kind, id, node });
  });
  document.querySelectorAll("[data-live-watts]").forEach((node) => {
    const key = node.dataset.liveWatts || "";
    if (!key.startsWith("plug-") || jobs.has(key)) return;
    jobs.set(key, { kind: "plug", id: key.slice(5), node: null });
  });
  document.querySelectorAll("[data-shelly-sensors]").forEach((node) => {
    const key = node.dataset.shellySensors || "";
    if (!key.startsWith("plug-") || jobs.has(key)) return;
    jobs.set(key, { kind: "plug", id: key.slice(5), node: null });
  });
  await Promise.all([...jobs.values()].map(async (job) => {
    const path = { roku: "rokus", plug: "plugs", ups: "ups", jetkvm: "jetkvm", samsung: "samsung", android_tv: "android-tvs" }[job.kind];
    if (!path) return;
    try {
      const data = await api("GET", `/api/v1/${path}/${job.id}/status`);
      let label = "Ready";
      if (job.kind === "roku") {
        const mode = data.power_mode || "";
        label = mode === "PowerOn" ? "On" : mode === "DisplayOff" || mode === "Ready" ? "Standby" : mode === "Suspend" || mode === "Headless" ? "Off" : "Unreachable";
      } else if (job.kind === "samsung" || job.kind === "android_tv") {
        label = data.power_state === "On" ? "On" : data.power_state === "Standby" ? "Standby" : "Off";
      } else if (job.kind === "plug") {
        label = data.on ? "On" : "Off";
        paintPlugWatts(job.id, data.power_w, data.power_w_at, false);
        paintShelly(job.id, data);
      }
      if (job.node) {
        paintLive(job.node, label);
        delete job.node.dataset.amtFresh;
      }
    } catch (_error) {
      if (job.kind === "plug") paintPlugWatts(job.id, null, null, true);
      if (job.node) paintFailure(job.node, LIVE_POLL_MS);
    }
  }));
};

window.pollAmt = function () {
  if (state.amtPollInFlight) return;
  const now = Date.now();
  const nodes = [...document.querySelectorAll("[data-live-status]")].filter((node) => String(node.dataset.liveStatus).startsWith("amt-"));
  const due = nodes.filter((node) => now - Number(node.dataset.amtPolled || 0) >= AMT_POLL_MS);
  if (!due.length) return;
  state.amtPollInFlight = true;
  Promise.all(due.map(async (node) => {
    const id = String(node.dataset.liveStatus).slice(4);
    node.dataset.amtPolled = String(Date.now());
    try {
      const data = await api("GET", `/api/v1/amt/${id}/power`);
      const name = data.power_name || "";
      const label = name === "on" ? "On" : name === "off" ? "Off" : name || "Ready";
      paintLive(node, label);
      delete node.dataset.amtFresh;
    } catch (_error) {
      paintFailure(node, AMT_POLL_MS);
    }
  })).finally(() => { state.amtPollInFlight = false; });
};

function renderPower() {
  const profiles = (state.power.profiles || []).map((item, index) => window.recordCard({
    kind: "login",
    id: item.id,
    name: item.name,
    check: false,
    open: false,
    meta: `${item.username || "no username"} · ${item.password_set ? "password stored" : "no password"}`,
    primary: index === 0 ? `<button type="button" class="ghost" data-cap="update_credential_profile" data-fields="name,password,username" data-id="${item.id}">Replace this login</button>` : "",
    more: `<button type="button" class="danger delete" data-cap="remove_credential_profile" data-fields="force" data-id="${item.id}">Delete</button>`,
  })).join("");
  const pduCards = state.power.pdus.map((pdu) => window.recordCard({
    kind: "pdu",
    id: pdu.id,
    name: pdu.name,
    meta: pdu.host,
    body: tagChips(pdu.tags),
    primary: `<button type="button" class="ghost" data-cap="refresh_pdu_outlet_names" data-fields="" data-id="${pdu.id}">Refresh names from device</button>`,
    more: `
      <button type="button" class="ghost" data-cap="update_pdu" data-fields="credential_profile_id,host,insecure_tls,name,outlet_names,password,port,tags,use_tls,username" data-id="${pdu.id}">Edit</button>
      <button type="button" class="ghost" data-cap="list_pdu_outlets" data-fields="" data-id="${pdu.id}" hidden>Show outlets</button>
      <button type="button" class="danger delete" data-cap="remove_pdu" data-fields="" data-id="${pdu.id}">Delete</button>`,
  })).join("");
  const amtCards = state.power.amts.map((item) => window.recordCard({
    kind: "amt",
    id: item.id,
    name: item.name,
    meta: `${item.host}:${item.port}`,
    body: tagChips(item.tags),
    more: `
      <button type="button" class="ghost" data-cap="update_amt" data-fields="credential_profile_id,device_id,host,insecure_tls,name,password,port,tags,use_tls,username" data-id="${item.id}">Edit</button>
      <button type="button" class="danger delete" data-cap="remove_amt" data-fields="" data-id="${item.id}">Delete</button>`,
  })).join("");
  const jetCards = state.power.jetkvms.map((item) => window.recordCard({
    kind: "jetkvm",
    id: item.id,
    name: item.name,
    meta: item.host,
    body: tagChips(item.tags),
    more: `
      <button type="button" class="ghost" data-cap="update_jetkvm" data-fields="credential_profile_id,device_id,extension,host,insecure_tls,name,password,poll_metrics,port,tags,use_tls,username" data-id="${item.id}">Edit</button>
      <button type="button" class="danger delete" data-cap="remove_jetkvm" data-fields="" data-id="${item.id}">Delete</button>`,
  })).join("");
  const plugCard = (item) => window.recordCard({
    kind: "plug",
    id: item.id,
    name: item.name,
    meta: `${item.kind} · ${item.host}`,
    body: tagChips(item.tags),
    more: `
      <button type="button" class="ghost" data-cap="update_plug" data-fields="credential_profile_id,device_id,host,insecure_tls,kind,name,password,port,protocol,sensor_alerts,sensor_names,switch_id,tags,username" data-id="${item.id}">Edit</button>
      <button type="button" class="danger delete" data-cap="remove_plug" data-fields="" data-id="${item.id}">Delete</button>`,
  });
  const shellyPlugs = state.power.plugs.filter((item) => item.kind !== "kasa");
  const kasaPlugs = state.power.plugs.filter((item) => item.kind === "kasa");
  const upsCards = state.power.ups.map((item) => window.recordCard({
    kind: "ups",
    id: item.id,
    name: item.name,
    meta: `SNMP ${item.snmp_version} · ${item.host}`,
    body: tagChips(item.tags),
    more: `
      <button type="button" class="ghost" data-cap="update_ups" data-fields="community,credential_profile_id,device_id,host,name,port,snmp_version,tags,v3_auth,v3_auth_proto,v3_priv,v3_priv_proto,v3_user" data-id="${item.id}">Edit</button>
      <button type="button" class="danger delete" data-cap="remove_ups" data-fields="" data-id="${item.id}">Delete</button>`,
  })).join("");
  const rokuCards = (state.power.rokus || []).map((item) => window.recordCard({
    kind: "roku",
    id: item.id,
    name: item.name,
    meta: `${item.host}:${item.port}`,
    body: tagChips(item.tags),
    more: `
      <button type="button" class="ghost" data-cap="update_roku" data-fields="device_id,host,name,port,tags" data-id="${item.id}">Edit</button>
      <button type="button" class="danger delete" data-cap="remove_roku" data-fields="" data-id="${item.id}">Delete</button>`,
  })).join("");
  const androidCards = (state.power.androidTvs || []).map((item) => window.recordCard({
    kind: "android_tv",
    id: item.id,
    name: item.name,
    meta: `${item.host}:${item.adb_port || 5555} · ${item.transport || "auto"}`,
    body: tagChips(item.tags),
    more: `
      <button type="button" class="ghost" data-cap="update_android_tv" data-fields="adb_port,device_id,host,name,tags,transport" data-id="${item.id}">Edit</button>
      <button type="button" class="danger delete" data-cap="remove_android_tv" data-fields="" data-id="${item.id}">Delete</button>`,
  })).join("");
  const samsungCards = (state.power.samsung || []).map((item) => window.recordCard({
    kind: "samsung",
    id: item.id,
    name: item.name,
    meta: item.mac ? `${item.host} · ${item.mac}` : item.host,
    body: tagChips(item.tags),
    more: `
      <button type="button" class="ghost" data-cap="update_samsung" data-fields="device_id,host,mac,name,tags" data-id="${item.id}">Edit</button>
      <button type="button" class="danger delete" data-cap="remove_samsung" data-fields="" data-id="${item.id}">Delete</button>`,
  })).join("");
  const counts = {
    pdu: state.power.pdus.length,
    amt: state.power.amts.length,
    jetkvm: state.power.jetkvms.length,
    shelly: shellyPlugs.length,
    kasa: kasaPlugs.length,
    ups: state.power.ups.length,
    roku: (state.power.rokus || []).length,
    samsung: (state.power.samsung || []).length,
    android_tv: (state.power.androidTvs || []).length,
  };
  const typeList = [
    ["pdu", "PDU"],
    ["amt", "AMT"],
    ["jetkvm", "JetKVM"],
    ["shelly", "Shelly"],
    ["kasa", "Kasa"],
    ["ups", "UPS"],
    ["roku", "Roku"],
    ["samsung", "Samsung"],
    ["android_tv", "Android TV"],
  ];
  const allowed = ["all", ...typeList.map((item) => item[0])];
  let tab = state.hardwareTab || "all";
  if (!allowed.includes(tab)) tab = "all";
  state.hardwareTab = tab;
  const showType = (id) => tab === id || (tab === "all" && counts[id] > 0);
  const tabButton = (id, label, count) => {
    const selected = tab === id;
    return `<button type="button" class="ghost tab" role="tab" id="hw-tab-${id}" data-hw-tab="${id}" aria-selected="${selected}" aria-controls="hw-panel-${id}" tabindex="${selected ? "0" : "-1"}">${escapeHtml(label)}<span class="count">${count}</span></button>`;
  };
  const visibleTypes = typeList.filter(([id]) => counts[id] > 0 || tab === id);
  const hiddenTypes = typeList.filter(([id]) => counts[id] === 0 && tab !== id);
  const addType = hiddenTypes.length
    ? `<label class="add-type">Add type <select id="hw-add-type" aria-label="Add a hardware type"><option value="">Choose</option>${hiddenTypes.map(([id, label]) => `<option value="${id}">${escapeHtml(label)}</option>`).join("")}</select></label>`
    : "";
  const plugKind = tab === "kasa" || (tab === "all" && !counts.shelly && counts.kasa) ? "kasa" : "shelly";
  const plugCards = (tab === "kasa" ? kasaPlugs : tab === "shelly" ? shellyPlugs : state.power.plugs).map(plugCard).join("");
  const plugShown = tab === "shelly" || tab === "kasa" || (tab === "all" && (counts.shelly + counts.kasa) > 0);
  $("view").innerHTML = `
    <section class="panel" style="padding:1rem" data-cap="list_credential_profiles" data-fields="">
      <h2>Saved logins</h2>
      <p class="lede">A saved login is optional. Pick it when you add a box, instead of typing the password again.</p>
      <form id="profile-form" class="editor fields">
        <input name="name" placeholder="Name" required>
        <input name="username" placeholder="Username">
        <input name="password" type="password" placeholder="Password">
        <button type="submit" data-cap="add_credential_profile" data-fields="name,password,username">Save login</button>
      </form>
      <div class="grid">${profiles}</div>
    </section>
    <p class="lede">Hardware is where you add a box and set its address and login. Devices is where you turn things on and off.</p>
    <div id="hw-tabs" class="tablist" role="tablist" aria-label="Hardware types">
      ${tabButton("all", "All", Object.values(counts).reduce((sum, count) => sum + count, 0))}
      ${visibleTypes.map(([id, label]) => tabButton(id, label, counts[id])).join("")}
      ${addType}
    </div>
    <div id="hw-panel-all"></div>
    <section data-cap="list_pdus" data-fields="" id="hw-panel-pdu" role="tabpanel" aria-labelledby="hw-tab-pdu" class="${showType("pdu") ? "" : "hidden"}">
      <h2>PDU</h2>
      <p class="lede">A power strip. Outlet names are read from the device when you add it.</p>
      <button type="button" class="ghost" data-add-form="pdu-form">Add PDU</button>
      <form id="pdu-form" class="editor hardware-form hidden">
        ${hardwareFields("pdu", null)}
        <div class="row-actions">
          <button type="button" class="ghost" data-cap="test_target" data-fields="broadcast,community,confirm,host,insecure_tls,kind,mac,password,plug_kind,port,snmp_version,use_tls,username" data-kind="pdu">Test</button>
          <button type="submit" data-cap="add_pdu" data-fields="credential_profile_id,host,insecure_tls,name,outlet_names,password,port,tags,use_tls,username">Add PDU</button>
        </div>
      </form>
      <div class="grid">${pduCards}</div>
    </section>
    <section data-cap="list_amt" data-fields="" id="hw-panel-amt" role="tabpanel" aria-labelledby="hw-tab-amt" class="${showType("amt") ? "" : "hidden"}">
      <h2>AMT</h2>
      <p class="lede">Remote power for a vPro computer. The username and password belong to that computer.</p>
      <button type="button" class="ghost" data-add-form="amt-form">Add AMT</button>
      <form id="amt-form" class="editor hardware-form hidden">
        ${hardwareFields("amt", null)}
        <div class="row-actions">
          <button type="button" class="ghost" data-cap="test_target" data-fields="broadcast,community,confirm,host,insecure_tls,kind,mac,password,plug_kind,port,snmp_version,use_tls,username" data-kind="amt">Test</button>
          <button type="submit" data-cap="add_amt" data-fields="credential_profile_id,device_id,host,insecure_tls,name,password,port,tags,use_tls,username">Add AMT</button>
        </div>
      </form>
      <div class="grid">${amtCards}</div>
    </section>
    <section data-cap="list_jetkvm" data-fields="" id="hw-panel-jetkvm" role="tabpanel" aria-labelledby="hw-tab-jetkvm" class="${showType("jetkvm") ? "" : "hidden"}">
      <h2>JetKVM</h2>
      <p class="lede">A local keyboard and power button. Force off holds the button down.</p>
      <button type="button" class="ghost" data-add-form="jet-form">Add JetKVM</button>
      <form id="jet-form" class="editor hardware-form hidden">
        ${hardwareFields("jetkvm", null)}
        <div class="row-actions">
          <button type="button" class="ghost" data-cap="test_target" data-fields="broadcast,community,confirm,host,insecure_tls,kind,mac,password,plug_kind,port,snmp_version,use_tls,username" data-kind="jetkvm">Test</button>
          <button type="submit" data-cap="add_jetkvm" data-fields="credential_profile_id,device_id,extension,host,insecure_tls,name,password,poll_metrics,port,tags,use_tls,username">Add JetKVM</button>
        </div>
      </form>
      <div class="grid">${jetCards}</div>
    </section>
    <section data-cap="list_plugs" data-fields="" id="hw-panel-${plugKind}" role="tabpanel" aria-labelledby="hw-tab-${plugKind}" class="${plugShown ? "" : "hidden"}">
      <h2>${plugKind === "kasa" ? "Kasa" : "Shelly"}</h2>
      <p class="lede">A smart plug. Use its own login, or pick a saved one.</p>
      <button type="button" class="ghost" data-add-form="plug-form">Add plug</button>
      <form id="plug-form" class="editor hardware-form hidden">
        ${hardwareFields("plug", { kind: plugKind })}
        <div class="row-actions">
          <button type="button" class="ghost" data-cap="test_target" data-fields="broadcast,community,confirm,host,insecure_tls,kind,mac,password,plug_kind,port,snmp_version,use_tls,username" data-kind="plug">Test</button>
          <button type="submit" data-cap="add_plug" data-fields="credential_profile_id,device_id,host,insecure_tls,kind,name,password,port,protocol,switch_id,tags,username">Add plug</button>
        </div>
      </form>
      <div class="grid">${plugCards}</div>
    </section>
    <section data-cap="list_ups" data-fields="" id="hw-panel-ups" role="tabpanel" aria-labelledby="hw-tab-ups" class="${showType("ups") ? "" : "hidden"}">
      <h2>UPS</h2>
      <p class="lede">A battery backup. Shutdown and outlet-off ask you to confirm, because they can turn everything off.</p>
      <button type="button" class="ghost" data-add-form="ups-form">Add UPS</button>
      <form id="ups-form" class="editor hardware-form hidden">
        ${hardwareFields("ups", null)}
        <div class="row-actions">
          <button type="button" class="ghost" data-cap="test_target" data-fields="broadcast,community,confirm,host,insecure_tls,kind,mac,password,plug_kind,port,snmp_version,use_tls,username" data-kind="ups">Test</button>
          <button type="submit" data-cap="add_ups" data-fields="community,credential_profile_id,device_id,host,name,port,snmp_version,tags,v3_auth,v3_auth_proto,v3_priv,v3_priv_proto,v3_user">Add UPS</button>
        </div>
      </form>
      <div class="grid">${upsCards}</div>
      <button type="button" class="ghost" data-cap="list_metrics" data-fields="device_id,limit,metric,source_id,source_kind">Refresh readings</button>
    </section>
    <section data-cap="list_rokus" data-fields="" id="hw-panel-roku" role="tabpanel" aria-labelledby="hw-tab-roku" class="${showType("roku") ? "" : "hidden"}">
      <h2>Roku</h2>
      <p class="lede">A Roku on your network.</p>
      <button type="button" class="ghost" data-add-form="roku-form">Add Roku</button>
      <form id="roku-form" class="editor hardware-form hidden">
        ${hardwareFields("roku", null)}
        <div class="row-actions">
          <button type="button" class="ghost" data-cap="test_target" data-fields="broadcast,community,confirm,host,insecure_tls,kind,mac,password,plug_kind,port,snmp_version,use_tls,username" data-kind="roku">Test</button>
          <button type="submit" data-cap="add_roku" data-fields="device_id,host,name,port,tags">Add Roku</button>
        </div>
      </form>
      <div class="grid">${rokuCards}</div>
    </section>
    <section data-cap="list_samsung" data-fields="" id="hw-panel-samsung" role="tabpanel" aria-labelledby="hw-tab-samsung" class="${showType("samsung") ? "" : "hidden"}">
      <h2>Samsung TV</h2>
      <p class="lede">A Samsung TV on your network. Power on uses Wake-on-LAN, so enable Power On with Mobile or network standby. Pair and press Allow on the TV before sending keys.</p>
      <button type="button" class="ghost" data-add-form="samsung-form">Add Samsung TV</button>
      <form id="samsung-form" class="editor hardware-form hidden">
        ${hardwareFields("samsung", null)}
        <div class="row-actions">
          <button type="button" class="ghost" data-cap="test_target" data-fields="broadcast,community,confirm,host,insecure_tls,kind,mac,password,plug_kind,port,snmp_version,use_tls,username" data-kind="samsung">Test</button>
          <button type="submit" data-cap="add_samsung" data-fields="device_id,host,mac,name,tags">Add Samsung TV</button>
        </div>
      </form>
      <div class="grid">${samsungCards}</div>
    </section>
    <section data-cap="list_android_tvs" data-fields="" id="hw-panel-android_tv" role="tabpanel" aria-labelledby="hw-tab-android_tv" class="${showType("android_tv") ? "" : "hidden"}">
      <h2>Android TV</h2>
      <p class="lede">An Android TV or Google TV, including Nvidia Shield. ADB is tried first. The remote protocol is the fallback.</p>
      <button type="button" class="ghost" data-add-form="android-tv-form">Add Android TV</button>
      <form id="android-tv-form" class="editor hardware-form hidden">
        ${hardwareFields("android_tv", null)}
        <div class="row-actions">
          <button type="button" class="ghost" data-cap="test_target" data-fields="broadcast,community,confirm,host,insecure_tls,kind,mac,password,plug_kind,port,snmp_version,use_tls,username" data-kind="android_tv">Test</button>
          <button type="submit" data-cap="add_android_tv" data-fields="adb_port,device_id,host,name,tags,transport">Add Android TV</button>
        </div>
      </form>
      <div class="grid">${androidCards}</div>
    </section>`;
  wireHardwareTabs();
}

function selectHardwareTab(id) {
  state.hardwareTab = id;
  try { localStorage.setItem("wakehub-hardware-tab", id); } catch (_error) { /* private mode */ }
  writeRoute("power", id === "all" ? "" : id);
  renderPower();
  const selected = document.getElementById(`hw-tab-${id}`);
  if (selected) selected.focus();
}

function wireHardwareTabs() {
  const list = document.getElementById("hw-tabs");
  if (!list) return;
  list.querySelectorAll("[data-hw-tab]").forEach((button) => {
    button.addEventListener("click", () => selectHardwareTab(button.dataset.hwTab));
  });
  list.addEventListener("keydown", (event) => {
    if (!["ArrowRight", "ArrowLeft", "Home", "End"].includes(event.key)) return;
    const tabs = [...list.querySelectorAll("[role=tab]")];
    const index = Math.max(0, tabs.indexOf(document.activeElement));
    let next = index;
    if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
    if (event.key === "ArrowLeft") next = (index + tabs.length - 1) % tabs.length;
    if (event.key === "Home") next = 0;
    if (event.key === "End") next = tabs.length - 1;
    event.preventDefault();
    tabs[next].focus();
    selectHardwareTab(tabs[next].dataset.hwTab);
  });
  const menu = document.getElementById("hw-add-type");
  if (menu) {
    menu.addEventListener("change", () => {
      if (menu.value) selectHardwareTab(menu.value);
    });
  }
}

function sparkline(rows) {
  const values = rows.map((row) => Number(row.value)).filter((value) => Number.isFinite(value)).reverse();
  if (!values.length) return "";
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const points = values.map((value, index) => {
    const x = (index / Math.max(values.length - 1, 1)) * 240;
    const y = 48 - ((value - min) / span) * 40;
    return `${x},${y}`;
  }).join(" ");
  return `<svg viewBox="0 0 240 56" width="100%" style="max-width:100%;height:auto;display:block"><polyline fill="none" stroke="#0e6b4f" stroke-width="2" points="${points}"></polyline></svg>`;
}

function hardwareName(kind, id, fallback) {
  const rows = {
    pdu: state.power && state.power.pdus,
    amt: state.power && state.power.amts,
    jetkvm: state.power && state.power.jetkvms,
    plug: state.power && state.power.plugs,
    ups: state.power && state.power.ups,
    roku: state.power && state.power.rokus,
    samsung: state.power && state.power.samsung,
  }[kind] || [];
  const found = rows.find((row) => Number(row.id) === Number(id));
  return found && found.name ? found.name : fallback;
}

function amtConfirm(id, action) {
  const name = hardwareName("amt", id, "AMT");
  const verb = { shutdown: "Shut down", off: "Turn off", reboot: "Reset", cycle: "Power cycle" }[action] || action;
  const note = typeof effectNote === "function" ? effectNote("amt", action) : "";
  return note ? `${verb} ${name} via AMT (${note})?` : `${verb} ${name} via AMT?`;
}

const AMT_HINT = "firmware doesn't list this right now";

function clearAmtHints(id) {
  if (state.amtAvailable) delete state.amtAvailable[id];
  document.querySelectorAll(`button[data-cap=amt_power][data-id="${id}"]`).forEach((button) => {
    button.disabled = false;
    if (button.dataset.amtHint === "1") {
      button.removeAttribute("title");
      delete button.dataset.amtHint;
    }
  });
}

function applyAmtAvailable(id, available) {
  const listed = Array.isArray(available) ? available.map(Number) : [];
  if (!listed.length) {
    clearAmtHints(id);
    return;
  }
  state.amtAvailable = state.amtAvailable || {};
  state.amtAvailable[id] = listed;
  document.querySelectorAll(`button[data-cap=amt_power][data-id="${id}"]`).forEach((button) => {
    button.disabled = false;
    if (!listed.includes(Number(button.dataset.amtCode))) {
      button.title = AMT_HINT;
      button.dataset.amtHint = "1";
    } else if (button.dataset.amtHint === "1") {
      button.removeAttribute("title");
      delete button.dataset.amtHint;
    }
  });
}

function jetVerb(action) {
  return { "power-long": "Force off", reset: "Reset", "dc-off": "Turn off" }[action] || action;
}

window.handlePowerCap = async function handlePowerCap(button) {
  const cap = button.dataset.cap;
  const id = Number(button.dataset.id);
  const known = ["scan_results", "add_from_scan", "delete_scan", "clear_scans", "rescan", "list_pdu_outlets", "set_pdu_outlet", "update_pdu_outlet", "refresh_pdu_outlet_names", "pdu_name_diagnostics", "update_pdu", "remove_pdu", "amt_power_state", "amt_power", "update_amt", "remove_amt", "jetkvm_status", "jetkvm_power", "update_jetkvm", "remove_jetkvm", "plug_status", "plug_power", "plug_power_log", "update_plug", "remove_plug", "ups_status", "ups_action", "update_ups", "remove_ups", "roku_status", "roku_power", "update_roku", "remove_roku", "samsung_status", "samsung_power", "samsung_pair", "samsung_key", "update_samsung", "remove_samsung", "update_android_tv", "remove_android_tv", "list_metrics"];
  if (!known.includes(cap)) return false;
  try {
    if (cap === "scan_results") {
      state.scan = await api("GET", `/api/v1/scans/${id}`);
    } else if (cap === "delete_scan") {
      if (!window.confirm("Delete this scan? Devices already added stay in the inventory.")) return true;
      await api("DELETE", `/api/v1/scans/${id}`);
      if (state.scan && state.scan.id === id) state.scan = null;
      await refreshScans();
      showBanner("Scan deleted");
    } else if (cap === "clear_scans") {
      if (!window.confirm("Clear all scan history? Devices already added stay in the inventory.")) return true;
      const result = await api("POST", "/api/v1/scans/clear", { confirm: true });
      state.scan = null;
      await refreshScans();
      showBanner(`Cleared ${result.removed} scans`);
    } else if (cap === "rescan") {
      const replace = button.dataset.replace !== "0";
      state.scan = await api("POST", `/api/v1/scans/${id}/rescan`, { replace });
      showBanner(replace ? "Re-scan started. Earlier results for this subnet were removed." : "Re-scan started. Earlier results were kept.");
      if (window.pollStatus) window.pollStatus(true);
    } else if (cap === "add_from_scan") {
      const body = { kind: button.dataset.kind };
      if (button.dataset.plugKind) body.plug_kind = button.dataset.plugKind;
      if (button.dataset.deviceId) body.device_id = Number(button.dataset.deviceId);
      if (body.kind === "amt") {
        const password = window.prompt("AMT password");
        if (!password) return true;
        body.password = password;
      }
      await api("POST", `/api/v1/scans/${button.dataset.scan}/hosts/${button.dataset.host}/add`, body);
      showBanner("Added from scan");
    } else if (cap === "list_pdu_outlets") {
      const data = await api("GET", `/api/v1/pdus/${id}/outlets`);
      const slot = document.getElementById(`pdu-${id}`);
      if (slot) {
        slot.innerHTML = data.outlets.map((outlet) => `
          <div class="row-actions">
            <span>${escapeHtml(outlet.name)} ${outlet.on ? "on" : "off"}</span>
            <button type="button" data-cap="set_pdu_outlet" data-fields="action,confirm" data-pdu="${id}" data-pdu-name="${escapeHtml(hardwareName("pdu", id, "PDU"))}" data-outlet="${outlet.number}" data-outlet-name="${escapeHtml(outlet.name)}" data-action="on">On</button>
            <button type="button" class="danger" data-cap="set_pdu_outlet" data-fields="action,confirm" data-pdu="${id}" data-pdu-name="${escapeHtml(hardwareName("pdu", id, "PDU"))}" data-outlet="${outlet.number}" data-outlet-name="${escapeHtml(outlet.name)}" data-action="off">Off</button>
            <button type="button" class="danger" data-cap="set_pdu_outlet" data-fields="action,confirm" data-pdu="${id}" data-pdu-name="${escapeHtml(hardwareName("pdu", id, "PDU"))}" data-outlet="${outlet.number}" data-outlet-name="${escapeHtml(outlet.name)}" data-action="reboot">Reboot</button>
          </div>`).join("") + `<p class="sub">Bank current ${escapeHtml((data.bank_amps || []).join(" A, "))} A. Not per outlet.</p>`;
      }
      return true;
    } else if (cap === "update_pdu_outlet") {
      const form = button.closest("form");
      const boxes = form ? [...form.querySelectorAll("[data-outlet-tag]")] : [];
      if (boxes.length) {
        await Promise.all(boxes.map((box) => {
          const tags = String(box.value || "").split(/[\s,]+/).map((item) => item.trim()).filter(Boolean);
          return api("PATCH", `/api/v1/pdus/${button.dataset.pdu || button.dataset.id}/outlets/${box.dataset.outletTag}`, { tags });
        }));
      } else {
        const row = button.closest("[data-outlet-row]");
        const raw = row && row.querySelector(".outlet-tags") ? row.querySelector(".outlet-tags").value : "";
        const tags = String(raw).split(/[\s,]+/).map((item) => item.trim()).filter(Boolean);
        await api("PATCH", `/api/v1/pdus/${button.dataset.pdu}/outlets/${button.dataset.outlet}`, { tags });
      }
      showBanner("Outlet tags saved");
      return true;
    } else if (cap === "set_pdu_outlet") {
      const action = button.dataset.action;
      const outletName = button.dataset.outletName || `outlet ${button.dataset.outlet}`;
      const pduName = button.dataset.pduName || hardwareName("pdu", button.dataset.pdu, "the PDU");
      const outletPrompt = action === "off" ? `Turn off ${outletName} on ${pduName}?` : `Cycle ${outletName} on ${pduName}?`;
      if ((action === "off" || action === "reboot" || action === "cycle") && !window.confirm(outletPrompt)) return true;
      await api("POST", `/api/v1/pdus/${button.dataset.pdu}/outlets/${button.dataset.outlet}`, { action, confirm: action !== "on" });
      if (state.pduQuietUntil) delete state.pduQuietUntil[button.dataset.pdu];
      if (window.pollStatus) window.pollStatus(true);
      return true;
    } else if (cap === "remove_pdu" || cap === "remove_amt" || cap === "remove_jetkvm" || cap === "remove_plug" || cap === "remove_ups" || cap === "remove_roku" || cap === "remove_samsung" || cap === "remove_android_tv") {
      const kind = { remove_pdu: "pdu", remove_amt: "amt", remove_jetkvm: "jetkvm", remove_plug: "plug", remove_ups: "ups", remove_roku: "roku", remove_samsung: "samsung", remove_android_tv: "android_tv" }[cap];
      await window.confirmDelete([{ kind, id }], []);
      return true;
    } else if (cap === "amt_power_state") {
      const slot = document.getElementById(`amt-status-${id}`);
      try {
        const data = await api("GET", `/api/v1/amt/${id}/power`);
        const text = `${data.name || "AMT"} is ${data.power_name || "unknown"}`;
        if (slot) {
          slot.textContent = text;
          markFresh(slot);
          slot.dataset.amtPolled = String(Date.now());
        }
        applyAmtAvailable(id, data.available || []);
        showBanner(text);
      } catch (error) {
        clearAmtHints(id);
        if (slot) slot.textContent = error.message;
        throw error;
      }
      return true;
    } else if (cap === "amt_power") {
      const action = button.dataset.action;
      const destructive = action !== "on";
      if (destructive && !window.confirm(amtConfirm(id, action))) return true;
      let data;
      try {
        data = await api("POST", `/api/v1/amt/${id}/power`, { action, confirm: destructive });
      } finally {
        clearAmtHints(id);
      }
      const slot = document.getElementById(`amt-status-${id}`);
      const text = data.reason ? `${data.name || "AMT"}: ${data.reason}` : `${data.name || "AMT"} ${action}`;
      if (slot) slot.textContent = text;
      showBanner(text);
      return true;
    } else if (cap === "jetkvm_status") {
      const data = await api("GET", `/api/v1/jetkvm/${id}/status`);
      showBanner(data.reachable ? "JetKVM reachable" : "JetKVM did not answer");
    } else if (cap === "jetkvm_power") {
      const action = button.dataset.action;
      const destructive = action === "power-long" || action === "reset" || action === "dc-off";
      if (destructive && !window.confirm(`${jetVerb(action)} ${hardwareName("jetkvm", id, "JetKVM")} via JetKVM?`)) return true;
      await api("POST", `/api/v1/jetkvm/${id}/power`, { action, confirm: destructive, extension: button.dataset.extension || "auto" });
    } else if (cap === "plug_power_log") {
      const dialog = document.getElementById("power-history");
      if (!dialog) return true;
      if (button.dataset.more === "1") {
        await loadPowerHistory(Number(dialog.dataset.plugId), true);
        return true;
      }
      if (button.dataset.apply === "1") {
        await loadPowerHistory(Number(dialog.dataset.plugId || id), false);
        return true;
      }
      const plug = (state.power && state.power.plugs || []).find((row) => row.id === id);
      const title = document.getElementById("power-history-title");
      if (title) title.textContent = plug ? `${plug.name} power` : "Power history";
      dialog.dataset.plugId = String(id);
      dialog.dataset.offset = "0";
      const more = document.getElementById("power-history-more");
      if (more) more.dataset.id = String(id);
      const apply = document.getElementById("power-history-apply");
      if (apply) apply.dataset.id = String(id);
      if (typeof dialog.showModal === "function" && !dialog.open) dialog.showModal();
      await loadPowerHistory(id, false);
      return true;
    } else if (cap === "plug_status") {
      let data;
      try {
        data = await api("GET", `/api/v1/plugs/${id}/status`);
      } catch (error) {
        paintPlugWatts(id, null, null, true);
        throw error;
      }
      paintPlugWatts(id, data.power_w, data.power_w_at, false);
      paintShelly(id, data);
      const pill = document.querySelector(`[data-live-status="plug-${id}"]`);
      if (pill) {
        paintLive(pill, data.on ? "On" : "Off");
        markFresh(pill);
      }
      showBanner(data.on ? "Plug on" : "Plug off");
    } else if (cap === "plug_power") {
      const action = button.dataset.action;
      const channelName = button.dataset.component ? channelTitle({ component: button.dataset.component, id: button.dataset.channel }) : "";
      const target = channelName ? `${hardwareName("plug", id, "plug")} ${channelName}` : hardwareName("plug", id, "plug");
      if ((action === "off" || action === "cycle") && !window.confirm(`${action === "off" ? "Turn off" : "Cycle"} ${target}?`)) return true;
      const body = { action, confirm: action === "off" || action === "cycle" };
      if (button.dataset.channel !== undefined && button.dataset.channel !== "") body.channel = Number(button.dataset.channel);
      if (button.dataset.component) body.component = button.dataset.component;
      await api("POST", `/api/v1/plugs/${id}/power`, body);
      if (window.pollStatus) window.pollStatus(true);
    } else if (cap === "ups_status") {
      const data = await api("GET", `/api/v1/ups/${id}/status`);
      showBanner(`${data.output_status}, load ${data.load_pct ?? "?"}%`);
    } else if (cap === "roku_status") {
      const data = await api("GET", `/api/v1/rokus/${id}/status`);
      const mode = data.power_mode || "";
      const label = mode === "PowerOn" ? "On" : mode === "DisplayOff" || mode === "Ready" ? "Standby" : mode === "Suspend" || mode === "Headless" ? "Off" : "Unreachable";
      const pill = document.querySelector(`[data-live-status="roku-${id}"]`);
      if (pill) {
        paintLive(pill, label);
        markFresh(pill);
      }
      showBanner(`${data.name || "Roku"} ${data.model || ""} is ${mode || "unknown"}`.trim());
    } else if (cap === "roku_power") {
      const action = button.dataset.action;
      const destructive = action === "off" || action === "toggle";
      const rokuName = hardwareName("roku", id, "Roku");
      if (destructive && !window.confirm(action === "toggle" ? `Power can turn ${rokuName} off. Confirm?` : `Turn off ${rokuName}?`)) return true;
      const data = await api("POST", `/api/v1/rokus/${id}/power`, { action, confirm: destructive });
      showBanner(`${data.name || "Roku"} is ${data.power_mode || action}`);
    } else if (cap === "samsung_status") {
      const data = await api("GET", `/api/v1/samsung/${id}/status`);
      const label = data.power_state === "On" ? "On" : data.power_state === "Standby" ? "Standby" : "Off";
      const pill = document.querySelector(`[data-live-status="samsung-${id}"]`);
      if (pill) {
        paintLive(pill, label);
        markFresh(pill);
      }
      showBanner(`${data.name || "Samsung TV"} is ${label}`);
    } else if (cap === "samsung_power") {
      const action = button.dataset.action;
      const tvName = hardwareName("samsung", id, "Samsung TV");
      if (action === "off" && !window.confirm(`Turn off ${tvName}?`)) return true;
      const data = await api("POST", `/api/v1/samsung/${id}/power`, { action, confirm: action === "off" });
      const pill = document.querySelector(`[data-live-status="samsung-${id}"]`);
      if (pill && data.power_state) {
        paintLive(pill, data.power_state);
        markFresh(pill);
      }
      showBanner(data.power_state ? `${tvName} is ${data.power_state}` : `${tvName} ${action}`);
    } else if (cap === "samsung_pair") {
      showBanner("Press Allow on the TV.");
      await api("POST", `/api/v1/samsung/${id}/pair`);
      showBanner("Paired. The token is stored.");
    } else if (cap === "samsung_key") {
      let key = button.dataset.key || "";
      if (!key) {
        const field = button.parentElement && button.parentElement.querySelector(".samsung-key");
        key = field ? field.value.trim() : "";
      }
      if (!key) {
        showBanner("Enter a key name such as KEY_HDMI.", true);
        return true;
      }
      await api("POST", `/api/v1/samsung/${id}/key`, { key });
      showBanner(`Sent ${key}`);
    } else if (cap === "ups_action") {
      const action = button.dataset.action;
      if (!window.confirm(`This can drop every load on ${hardwareName("ups", id, "the UPS")}. Confirm ${action}?`)) return true;
      await api("POST", `/api/v1/ups/${id}/action`, { action, confirm: true });
    } else if (cap === "pdu_name_diagnostics") {
      const data = await api("GET", `/api/v1/pdus/${id}/name-diagnostics`);
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `pdu-${id}-diagnostics.json`;
      document.body.append(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      return true;
    } else if (cap === "refresh_pdu_outlet_names") {
      const data = await api("POST", `/api/v1/pdus/${id}/outlet-names`);
      await refreshPower();
      const note = document.querySelector("form.hardware-edit .device-names");
      const alert = document.querySelector("form.hardware-edit .name-error");
      if (note) note.textContent = deviceNamesText(data.device_outlet_names);
      if (data.names_error) {
        if (alert) alert.textContent = data.names_error;
        showBanner(data.names_error, true);
      } else {
        if (alert) alert.textContent = "";
        if (!note && state.page === "power") renderPower();
        else if (!note && state.page === "devices" && window.pollStatus) window.pollStatus(true);
        showBanner("Outlet names read from the PDU");
      }
      return true;
    } else if (cap === "list_metrics") {
      const rows = await api("GET", "/api/v1/metrics?limit=60");
      showBanner(rows.length ? `${rows.length} readings` : "No readings yet");
    } else if (cap.startsWith("update_")) {
      if (button.dataset.save === "1") {
        await window.saveHardware(button);
        return true;
      }
      const card = button.closest("article");
      if (!card || card.querySelector("form.hardware-edit")) return true;
      const record = window.findHardware(cap.slice("update_".length), id);
      if (!record) return true;
      card.insertAdjacentHTML("beforeend", window.hardwareEditor(cap.slice("update_".length), record));
      return true;
    }
    if (state.page === "power") renderPower();
    if (state.page === "scan") renderScan();
  } catch (error) {
    showBanner(error.message, true, error.existing);
  }
  return true;
};

document.body.addEventListener("submit", async (event) => {
  const edit = event.target.closest ? event.target.closest("form.hardware-edit") : null;
  if (edit) {
    const button = edit.querySelector("[data-save]");
    if (button) await window.saveHardware(button);
    return;
  }
  const form = event.target;
  if (form && form.id === "roku-remote-form") {
    const dialog = document.getElementById("roku-remote");
    if (dialog && dialog.open) dialog.close();
    return;
  }
  if (form && ["roku-text-form", "roku-search-form", "roku-install-form", "roku-input-form", "roku-launch-form", "roku-icon-form", "roku-tune-form"].includes(form.id)) {
    event.preventDefault();
    const dialog = document.getElementById("roku-remote");
    const id = dialog ? Number(dialog.dataset.rokuId) : 0;
    try {
      if (form.id === "roku-text-form") {
        const text = (form.elements.text && form.elements.text.value) || "";
        await api("POST", `/api/v1/rokus/${id}/text`, { text, delay_ms: 40 });
        showBanner("Text sent");
      } else if (form.id === "roku-search-form") {
        const keyword = (form.elements.keyword && form.elements.keyword.value) || "";
        await api("POST", `/api/v1/rokus/${id}/search`, { keyword });
        showBanner("Search opened");
      } else if (form.id === "roku-install-form") {
        const appId = (form.elements.app_id && form.elements.app_id.value) || "";
        await api("POST", `/api/v1/rokus/${id}/install`, { app_id: appId });
        showBanner("Install opened");
      } else if (form.id === "roku-input-form") {
        const names = [...form.querySelectorAll("[name=input_name]")].map((node) => node.value.trim());
        const values = [...form.querySelectorAll("[name=input_value]")].map((node) => node.value);
        const params = {};
        names.forEach((name, index) => {
          if (name) params[name] = values[index] || "";
        });
        await api("POST", `/api/v1/rokus/${id}/input`, { params });
        showBanner("Input sent");
      } else if (form.id === "roku-tune-form") {
        const channel = (form.elements.channel && form.elements.channel.value) || "";
        await api("POST", `/api/v1/rokus/${id}/tune`, { channel });
        showBanner(`Tuned to ${channel}`);
        await window.pollRokuRemote();
      } else if (form.id === "roku-launch-form") {
        const body = { app_id: (form.elements.app_id && form.elements.app_id.value) || "" };
        if (form.elements.content_id && form.elements.content_id.value.trim()) body.content_id = form.elements.content_id.value.trim();
        if (form.elements.media_type && form.elements.media_type.value.trim()) body.media_type = form.elements.media_type.value.trim();
        await api("POST", `/api/v1/rokus/${id}/launch`, body);
        showBanner("App launched");
        await window.pollRokuRemote();
      } else {
        const appId = (form.elements.app_id && form.elements.app_id.value) || "";
        const icon = await api("GET", `/api/v1/rokus/${id}/icon?app_id=${encodeURIComponent(appId)}`);
        const preview = document.getElementById("roku-icon-preview");
        if (preview) {
          preview.classList.remove("hidden");
          preview.innerHTML = `<img alt="" src="data:${icon.content_type};base64,${icon.data_base64}">`;
        }
      }
    } catch (error) {
      showBanner(error.message, true, error.existing);
    }
    return;
  }
  if (form && ["android-text-form", "android-launch-form"].includes(form.id)) {
    event.preventDefault();
    const dialog = document.getElementById("android-remote");
    const id = dialog ? Number(dialog.dataset.tvId) : 0;
    try {
      if (form.id === "android-text-form") {
        await api("POST", `/api/v1/android-tvs/${id}/text`, { text: (form.elements.text && form.elements.text.value) || "" });
        showBanner("Text sent");
      } else {
        await api("POST", `/api/v1/android-tvs/${id}/launch`, { app: (form.elements.app && form.elements.app.value) || "" });
        showBanner("App launched");
        await window.pollAndroidRemote();
      }
    } catch (error) {
      showBanner(error.message, true, error.existing);
    }
    return;
  }
  if (form && form.id === "android-remote-form") {
    const dialog = document.getElementById("android-remote");
    if (dialog && dialog.open) dialog.close();
    return;
  }
  if (!form || !["pdu-form", "amt-form", "jet-form", "plug-form", "ups-form", "roku-form", "samsung-form", "android-tv-form", "scan-form", "profile-form"].includes(form.id)) return;
  const data = Object.fromEntries(new FormData(form).entries());
  try {
    if (form.id === "scan-form") {
      state.scan = await api("POST", "/api/v1/scans", { cidr: data.cidr || null, replace: Boolean(form.elements.replace && form.elements.replace.checked) });
      showBanner("Scan started");
      if (window.pollStatus) window.pollStatus(true);
    } else if (form.id === "pdu-form") {
      await api("POST", "/api/v1/pdus", payloadFrom(form));
    } else if (form.id === "amt-form") {
      await api("POST", "/api/v1/amt", payloadFrom(form));
    } else if (form.id === "jet-form") {
      await api("POST", "/api/v1/jetkvm", payloadFrom(form));
    } else if (form.id === "plug-form") {
      await api("POST", "/api/v1/plugs", payloadFrom(form));
    } else if (form.id === "profile-form") {
      await api("POST", "/api/v1/credential-profiles", { name: data.name, username: data.username || "", password: data.password || null });
    } else if (form.id === "ups-form") {
      await api("POST", "/api/v1/ups", payloadFrom(form));
    } else if (form.id === "roku-form") {
      await api("POST", "/api/v1/rokus", payloadFrom(form));
    } else if (form.id === "samsung-form") {
      await api("POST", "/api/v1/samsung", payloadFrom(form));
    } else if (form.id === "android-tv-form") {
      await api("POST", "/api/v1/android-tvs", payloadFrom(form));
    }
    if (form.id !== "scan-form") {
      await refreshPower();
      renderPower();
      showBanner("Saved");
    } else {
      await refreshScans();
      renderScan();
    }
  } catch (error) {
    showBanner(error.message, true, error.existing);
  }
});

window.CONTROL_HANDLERS = {
  list_devices() { return show("devices"); },
  get_device(el) { state.focus = null; state.editing = Number(el.dataset.id); writeRoute("devices", ""); render(); },
  add_device() { state.editing = "new"; render(); },
  update_device(el) { state.editing = Number(el.dataset.id); render(); },
  remove_device(el) { return onClick({ target: el }); },
  bulk_remove(el) {
    if (el.id === "delete-tagged") return window.confirmDelete([], state.tagFilter || []);
    const checked = [...document.querySelectorAll(".select-record:checked")].map((box) => ({
      kind: box.dataset.kind,
      id: Number(box.dataset.id),
    }));
    return window.confirmDelete(checked.length ? checked : (state.selection || []), []);
  },
  set_device_enabled(el) { return onClick({ target: el }); },
  wake_device(el) { return onClick({ target: el }); },
  power_action(el) { return sendPower(el); },
  device_status(el) { return onClick({ target: el }); },
  list_status(el) { return onClick({ target: el }); },
  list_actions() { return show("history"); },
  list_alerts() { return window.pollAlerts(); },
  list_alert_history() { return window.pollAlerts(); },
  get_settings() { return show("settings"); },
  update_settings() { return show("settings"); },
  get_access_token() { return show("settings"); },
  rotate_token(el) { return onClick({ target: el }); },
  ui_login() { $("login").classList.remove("hidden"); },
  ui_setup() { $("setup").classList.remove("hidden"); },
  get_ui_session() {},
  ui_logout() { return window.signOut(); },
  list_interfaces() { return show("scan"); },
  test_target(el) { return window.runTest(el); },
  list_credential_profiles() { return show("power"); },
  add_credential_profile() { return show("power"); },
  update_credential_profile(el) { return window.saveProfile(el); },
  remove_credential_profile(el) { return window.removeProfile(el); },
  list_pdus() { return show("power"); },
  add_pdu() { return show("power"); },
  update_pdu(el) { return window.handlePowerCap(el); },
  remove_pdu(el) { return window.handlePowerCap(el); },
  list_pdu_outlets(el) { return window.handlePowerCap(el); },
  refresh_pdu_outlet_names(el) { return window.handlePowerCap(el); },
  pdu_name_diagnostics(el) { return window.handlePowerCap(el); },
  set_pdu_outlet(el) { return window.handlePowerCap(el); },
  list_amt() { return show("power"); },
  add_amt() { return show("power"); },
  update_amt(el) { return window.handlePowerCap(el); },
  remove_amt(el) { return window.handlePowerCap(el); },
  amt_power_state(el) { return window.handlePowerCap(el); },
  list_jetkvm() { return show("power"); },
  add_jetkvm() { return show("power"); },
  update_jetkvm(el) { return window.handlePowerCap(el); },
  remove_jetkvm(el) { return window.handlePowerCap(el); },
  jetkvm_status(el) { return window.handlePowerCap(el); },
  jetkvm_power(el) { return window.handlePowerCap(el); },
  jetkvm_console() {},
  list_plugs() { return show("power"); },
  add_plug() { return show("power"); },
  update_plug(el) { return window.handlePowerCap(el); },
  remove_plug(el) { return window.handlePowerCap(el); },
  plug_status(el) { return window.handlePowerCap(el); },
  plug_power(el) { return window.handlePowerCap(el); },
  plug_power_log(el) { return window.handlePowerCap(el); },
  list_ups() { return show("power"); },
  add_ups() { return show("power"); },
  update_ups(el) { return window.handlePowerCap(el); },
  remove_ups(el) { return window.handlePowerCap(el); },
  ups_status(el) { return window.handlePowerCap(el); },
  ups_action(el) { return sendUps(el); },
  list_rokus() { return show("power"); },
  add_roku() { return show("power"); },
  update_roku(el) { return window.handlePowerCap(el); },
  remove_roku(el) { return window.handlePowerCap(el); },
  roku_status(el) { return window.handlePowerCap(el); },
  roku_power(el) { return window.handlePowerCap(el); },
  roku_key(el) { return window.handleRokuRemote(el); },
  roku_text(el) { return window.handleRokuRemote(el); },
  roku_launch(el) { return window.handleRokuRemote(el); },
  roku_install(el) { return window.handleRokuRemote(el); },
  roku_input(el) { return window.handleRokuRemote(el); },
  roku_search(el) { return window.handleRokuRemote(el); },
  roku_apps(el) { return window.handleRokuRemote(el); },
  roku_active_app(el) { return window.handleRokuRemote(el); },
  roku_icon(el) { return window.handleRokuRemote(el); },
  roku_media(el) { return window.handleRokuRemote(el); },
  roku_channels(el) { return window.handleRokuRemote(el); },
  roku_tune(el) { return window.handleRokuRemote(el); },
  roku_device_info(el) { return window.handleRokuRemote(el); },
  list_samsung() { return show("power"); },
  add_samsung() { return show("power"); },
  update_samsung(el) { return window.handlePowerCap(el); },
  remove_samsung(el) { return window.handlePowerCap(el); },
  samsung_status(el) { return window.handlePowerCap(el); },
  samsung_power(el) { return window.handlePowerCap(el); },
  samsung_pair(el) { return window.handlePowerCap(el); },
  samsung_key(el) { return window.handlePowerCap(el); },
  list_android_tvs() { return show("power"); },
  add_android_tv() { return show("power"); },
  update_android_tv(el) { return window.handlePowerCap(el); },
  remove_android_tv(el) { return window.handlePowerCap(el); },
  android_tv_status(el) { return window.handleAndroidRemote(el); },
  android_tv_power(el) { return window.handleAndroidRemote(el); },
  android_tv_pair(el) { return window.handleAndroidRemote(el); },
  android_tv_remote_pair(el) { return window.handleAndroidRemote(el); },
  android_tv_key(el) { return window.handleAndroidRemote(el); },
  android_tv_text(el) { return window.handleAndroidRemote(el); },
  android_tv_launch(el) { return window.handleAndroidRemote(el); },
  android_tv_apps(el) { return window.handleAndroidRemote(el); },
  android_tv_device_info(el) { return window.handleAndroidRemote(el); },
  list_tags() {},
  tag_action(el) { return window.runTagAction(el); },
  list_salvos() { return refreshDevices().then(() => { if (state.page === "salvos") render(); }); },
  amt_power(el) { return window.handlePowerCap(el); },
  update_pdu_outlet(el) { return window.handlePowerCap(el); },
  get_salvo(el) { return window.editSalvo(el); },
  add_salvo() {},
  update_salvo(el) { return window.saveSalvo(el.dataset.id); },
  remove_salvo(el) { return window.deleteSalvo(el); },
  duplicate_salvo(el) { return window.duplicateSalvo(el); },
  run_salvo(el) { return window.runSalvo(el); },
  scan_subnet() { return show("scan"); },
  list_scans() { return show("scan"); },
  delete_scan(el) { return window.handlePowerCap(el); },
  clear_scans(el) { return window.handlePowerCap(el); },
  rescan(el) { return window.handlePowerCap(el); },
  scan_results(el) { return window.handlePowerCap(el); },
  add_from_scan(el) { return window.handlePowerCap(el); },
  device_metrics(el) { return onClick({ target: el }); },
  list_metrics(el) { return window.handlePowerCap(el); },
  homeassistant_yaml() { return loadHomeAssistant(); },
};

function powerConfirm(device, action, method) {
  const verb = { off: "Turn off", shutdown: "Shut down", reboot: "Reset", cycle: "Power cycle" }[action] || action;
  const name = device && device.name ? device.name : "this device";
  const chosen = method && method !== "auto" ? method : ((typeof methodForAction === "function" && methodForAction(device, action)) || {}).kind;
  const via = chosen ? ` via ${(typeof methodName === "function" ? methodName(chosen) : chosen)}` : "";
  const note = chosen && typeof effectNote === "function" ? effectNote(chosen, action) : "";
  if (note && (action === "off" || action === "shutdown")) return `${verb} ${name}${via} (${note})?`;
  return `${verb} ${name}${via}?`;
}

function chosenMethod(article, device, action) {
  const pick = article && article.querySelector(`.action-method[data-action="${action}"]`);
  const stored = device && state.methodPicks ? state.methodPicks[`${device.id}:${action}`] : "";
  const method = (pick && pick.value) || stored || "auto";
  const allowed = typeof methodsForAction === "function" ? methodsForAction(device, action) : null;
  if (method !== "auto" && allowed && !allowed.includes(method)) return "auto";
  return method;
}

async function sendPower(el) {
  const id = Number(el.dataset.id);
  const action = el.dataset.action || "on";
  const device = (state.devices || []).find((item) => item.id === id);
  const method = chosenMethod(el.closest("article"), device, action);
  const destructive = action !== "on";
  if (destructive && !window.confirm(powerConfirm(device, action, method))) return;
  const result = await api("POST", `/api/v1/devices/${id}/power`, { action, method, confirm: destructive });
  showBanner(reachText(result));
  if (window.pollStatus) window.pollStatus(true);
}

async function sendUps(el) {
  const card = el.closest("article");
  const action = el.dataset.action;
  const delay = card.querySelector(".ups-delay").value;
  const outlet = card.querySelector(".ups-outlet").value;
  const destructive = !["turn_on", "outlet_on"].includes(action);
  if (destructive && !window.confirm(`This can drop every load on ${hardwareName("ups", el.dataset.id, "the UPS")}. Confirm ${action}?`)) return;
  const body = { action, confirm: destructive };
  if (delay) body.delay_seconds = Number(delay);
  if (outlet) body.outlet = Number(outlet);
  const data = await api("POST", `/api/v1/ups/${el.dataset.id}/action`, body);
  showBanner(data.warning || action);
}

document.getElementById("power-history").addEventListener("click", (event) => {
  const dialog = event.currentTarget;
  if (!dialog.open || event.target !== dialog) return;
  const box = dialog.getBoundingClientRect();
  const inside = event.clientX >= box.left && event.clientX <= box.right && event.clientY >= box.top && event.clientY <= box.bottom;
  if (!inside) dialog.close();
});

document.addEventListener("change", (event) => {
  const input = event.target;
  const row = input && input.closest && input.closest(".shelly-channel");
  if (!row || !input.dataset.field) return;
  const button = row.querySelector("button[data-cap=plug_power]");
  if (!button) return;
  const body = { action: "set", confirm: false, channel: Number(button.dataset.channel), component: button.dataset.component };
  if (input.dataset.field === "brightness") body.brightness = Number(input.value);
  if (input.dataset.field === "white") body.white = Number(input.value);
  if (input.dataset.field === "ct") body.ct = Number(input.value);
  if (input.dataset.field === "rgb") {
    const hex = input.value.replace("#", "");
    body.rgb = [0, 2, 4].map((offset) => parseInt(hex.slice(offset, offset + 2), 16));
  }
  api("POST", `/api/v1/plugs/${button.dataset.id}/power`, body).then(() => {
    if (window.pollStatus) window.pollStatus(true);
  }).catch((error) => showBanner(error.message, true));
});

document.addEventListener("change", (event) => {
  if (event.target.id !== "power-range") return;
  const custom = event.target.value === "custom";
  const sinceLabel = document.getElementById("power-since-label");
  const untilLabel = document.getElementById("power-until-label");
  if (sinceLabel) sinceLabel.classList.toggle("hidden", !custom);
  if (untilLabel) untilLabel.classList.toggle("hidden", !custom);
  const dialog = document.getElementById("power-history");
  if (!custom && dialog && dialog.open) {
    loadPowerHistory(Number(dialog.dataset.plugId), false).catch((error) => showBanner(error.message, true));
  }
});

function rokuRemoteId() {
  const dialog = document.getElementById("roku-remote");
  return dialog ? Number(dialog.dataset.rokuId || 0) : 0;
}

function paintRokuNow(active, media) {
  const node = document.getElementById("roku-now");
  if (!node) return;
  const app = active && active.app ? (active.app.name || "Home") : "Home";
  const state = media && media.state ? media.state : "";
  const position = media && media.position ? media.position : "";
  const duration = media && media.duration ? media.duration : "";
  const time = position && duration ? ` · ${position} / ${duration}` : "";
  node.textContent = state ? `${app} · ${state}${time}` : app;
}

async function fillRokuApps(id) {
  const box = document.getElementById("roku-apps");
  if (!box) return;
  const data = await api("GET", `/api/v1/rokus/${id}/apps`);
  const apps = data.apps || [];
  const signature = apps.map((item) => `${item.id}:${item.name || ""}`).join(",");
  if (box.dataset.signature === signature && box.childElementCount) return;
  box.dataset.signature = signature;
  box.innerHTML = apps.map((item) => `
    <button type="button" class="roku-app" data-cap="roku_launch" data-fields="app_id,content_id,media_type" data-id="${id}" data-app-id="${escapeHtml(item.id)}">
      <span class="roku-fallback" aria-hidden="true">${escapeHtml((item.name || item.id).slice(0, 1))}</span>
      <img alt="" hidden data-roku-icon="${escapeHtml(item.id)}">
      <span>${escapeHtml(item.name || item.id)}</span>
    </button>`).join("") || `<p class="sub">No apps were listed.</p>`;
  apps.forEach((item) => {
    api("GET", `/api/v1/rokus/${id}/icon?app_id=${encodeURIComponent(item.id)}`).then((icon) => {
      const img = box.querySelector(`[data-roku-icon="${CSS.escape(item.id)}"]`);
      if (!img || !icon || !icon.data_base64) return;
      img.onload = () => {
        img.hidden = false;
        const fallback = img.parentElement && img.parentElement.querySelector(".roku-fallback");
        if (fallback) fallback.hidden = true;
      };
      img.onerror = () => { img.hidden = true; };
      img.src = `data:${icon.content_type};base64,${icon.data_base64}`;
    }).catch(() => {});
  });
}

window.openRokuRemote = async function (id) {
  const dialog = document.getElementById("roku-remote");
  if (!dialog) return;
  dialog.dataset.rokuId = String(id);
  const title = document.getElementById("roku-remote-title");
  if (title) title.textContent = `${hardwareName("roku", id, "Roku")} remote`;
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  try {
    await fillRokuApps(id);
    await window.pollRokuRemote();
  } catch (error) {
    showBanner(error.message, true, error.existing);
  }
};

window.pollRokuRemote = async function () {
  const dialog = document.getElementById("roku-remote");
  if (!dialog || !dialog.open) return;
  const id = rokuRemoteId();
  if (!id) return;
  try {
    const active = await api("GET", `/api/v1/rokus/${id}/active-app`);
    let media = null;
    try {
      media = await api("GET", `/api/v1/rokus/${id}/media`);
    } catch (_error) {
      media = null;
    }
    paintRokuNow(active, media);
  } catch (_error) {
    /* a remote poll leaves the open drawer where the operator left it */
  }
};

window.handleRokuRemote = async function (button) {
  const cap = button.dataset.cap;
  const dialog = document.getElementById("roku-remote");
  const id = Number(button.dataset.id || (dialog && dialog.dataset.rokuId) || 0);
  if (cap === "roku_apps" && button.dataset.rokuRemote === "1") {
    await window.openRokuRemote(id);
    return;
  }
  if (!id) {
    showBanner("Open a Roku remote first.", true);
    return;
  }
  if (cap === "roku_key") {
    if (button.dataset.held === "1") {
      delete button.dataset.held;
      return;
    }
    const key = button.dataset.key;
    await api("POST", `/api/v1/rokus/${id}/key`, { key, event: "press", delay_ms: 80, confirm: false });
    showBanner(`Sent ${key}`);
    await window.pollRokuRemote();
    return;
  }
  if (cap === "roku_launch") {
    const appId = button.dataset.appId;
    await api("POST", `/api/v1/rokus/${id}/launch`, { app_id: appId });
    showBanner("App launched");
    await window.pollRokuRemote();
    return;
  }
  if (cap === "roku_apps") {
    await fillRokuApps(id);
    return;
  }
  if (cap === "roku_channels") {
    const data = await api("GET", `/api/v1/rokus/${id}/channels`);
    const active = data.active && data.active.number ? ` · now ${data.active.number} ${data.active.name || ""}` : "";
    showBanner(`${(data.channels || []).length} channels${active}`);
    return;
  }
  if (cap === "roku_device_info") {
    const data = await api("GET", `/api/v1/rokus/${id}/device-info`);
    showBanner(`${data.name || "Roku"} ${data.model || ""} ${data.software_version || ""}`.trim());
    return;
  }
  if (cap === "roku_active_app" || cap === "roku_media") {
    await window.pollRokuRemote();
    return;
  }
  if (cap === "roku_icon") {
    const form = document.getElementById("roku-icon-form");
    if (form) form.requestSubmit();
    return;
  }
  if (cap === "roku_text" || cap === "roku_search" || cap === "roku_install" || cap === "roku_input" || cap === "roku_launch") {
    return;
  }
};

(function bindRokuHold() {
  const dialog = document.getElementById("roku-remote");
  if (!dialog) return;
  let hold = null;
  const sendHold = async (button, eventName) => {
    const id = Number(dialog.dataset.rokuId || 0);
    if (!id || !button.dataset.key) return;
    await api("POST", `/api/v1/rokus/${id}/key`, { key: button.dataset.key, event: eventName, delay_ms: 80, confirm: false });
  };
  const releaseHold = async () => {
    if (!hold || hold.releasing) return;
    const current = hold;
    current.releasing = true;
    clearTimeout(current.timer);
    if (!current.down) {
      hold = null;
      return;
    }
    current.button.dataset.held = "1";
    current.button.blur();
    current.button.disabled = false;
    current.button.removeAttribute("aria-busy");
    try {
      if (current.downPromise) {
        try {
          await current.downPromise;
        } catch (_error) {
          /* keyup still runs so a failed keydown cannot leave the key stuck */
        }
      }
      try {
        await sendHold(current.button, "up");
      } catch (_first) {
        await sendHold(current.button, "up");
      }
      await window.pollRokuRemote();
    } catch (error) {
      showBanner(error.message, true, error.existing);
    } finally {
      if (hold === current) hold = null;
    }
  };
  dialog.addEventListener("pointerdown", (event) => {
    const button = event.target.closest("button[data-hold='1']");
    if (!button) return;
    if (hold) releaseHold();
    try {
      button.setPointerCapture(event.pointerId);
    } catch (_error) {
      /* capture is best-effort; release still listens on the window */
    }
    hold = {
      button,
      pointerId: event.pointerId,
      down: false,
      releasing: false,
      downPromise: null,
      timer: setTimeout(() => {
        if (!hold || hold.button !== button || hold.releasing) return;
        hold.down = true;
        button.dataset.held = "1";
        hold.downPromise = sendHold(button, "down");
        hold.downPromise.catch((error) => showBanner(error.message, true, error.existing));
      }, 350),
    };
  });
  const onPointerRelease = (event) => {
    if (!hold) return;
    if (event && event.pointerId != null && hold.pointerId != null && event.pointerId !== hold.pointerId) return;
    releaseHold();
  };
  dialog.addEventListener("pointerup", onPointerRelease);
  dialog.addEventListener("pointercancel", onPointerRelease);
  dialog.addEventListener("lostpointercapture", onPointerRelease);
  dialog.addEventListener("pointerleave", (event) => {
    const button = event.target.closest && event.target.closest("button[data-hold='1']");
    if (button && hold && hold.button === button) releaseHold();
  });
  window.addEventListener("pointerup", onPointerRelease);
  window.addEventListener("pointercancel", onPointerRelease);
  window.addEventListener("blur", () => { releaseHold(); });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) releaseHold();
  });
})();

window.handleAndroidRemote = async function (button) {
  const cap = button.dataset.cap;
  const id = Number(button.dataset.id || 0);
  if (cap === "android_tv_apps" && button.dataset.androidRemote === "1") {
    await window.openAndroidRemote(id);
    return;
  }
  if (cap === "android_tv_status") {
    const data = await api("GET", `/api/v1/android-tvs/${id}/status`);
    showBanner(`${data.name || "Android TV"} is ${data.power_state || "unknown"}`);
    return;
  }
  if (cap === "android_tv_power") {
    const action = button.dataset.action;
    const name = hardwareName("android_tv", id, "Android TV");
    if (action === "off" && !window.confirm(`Turn off ${name}?`)) return;
    const data = await api("POST", `/api/v1/android-tvs/${id}/power`, { action, confirm: action === "off" });
    showBanner(`${data.name || name} is ${data.power_state || action}`);
    return;
  }
  if (cap === "android_tv_pair") {
    showBanner("Accept Allow on the TV.");
    await api("POST", `/api/v1/android-tvs/${id}/pair`);
    showBanner("ADB paired.");
    return;
  }
  if (cap === "android_tv_remote_pair") {
    const form = button.closest("form");
    const code = form && form.elements.remote_code ? form.elements.remote_code.value.trim() : "";
    if (!code) {
      await api("POST", `/api/v1/android-tvs/${id}/remote-pair`, {});
      showBanner("Enter the code shown on the TV.");
      return;
    }
    await api("POST", `/api/v1/android-tvs/${id}/remote-pair`, { code });
    showBanner("Remote paired.");
    return;
  }
  if (cap === "android_tv_device_info") {
    const data = await api("GET", `/api/v1/android-tvs/${id}/device-info`);
    showBanner(`${data.manufacturer || ""} ${data.model || ""} ${data.android_version || ""}`.trim());
    return;
  }
  const dialog = document.getElementById("android-remote");
  const tvId = Number(button.dataset.id || (dialog && dialog.dataset.tvId) || 0);
  if (!tvId) {
    showBanner("Open an Android TV remote first.", true);
    return;
  }
  if (cap === "android_tv_key") {
    if (button.dataset.held === "1") {
      delete button.dataset.held;
      return;
    }
    const key = button.dataset.key;
    const confirm = key === "Sleep";
    if (confirm && !window.confirm("Sleep can turn the Android TV off. Confirm?")) return;
    await api("POST", `/api/v1/android-tvs/${tvId}/key`, { key, event: "press", delay_ms: 80, confirm });
    showBanner(`Sent ${key}`);
    await window.pollAndroidRemote();
    return;
  }
  if (cap === "android_tv_launch") {
    await api("POST", `/api/v1/android-tvs/${tvId}/launch`, { app: button.dataset.appId });
    showBanner("App launched");
    await window.pollAndroidRemote();
    return;
  }
  if (cap === "android_tv_apps") {
    await fillAndroidApps(tvId);
  }
};

async function fillAndroidApps(id) {
  const box = document.getElementById("android-apps");
  if (!box) return;
  try {
    const data = await api("GET", `/api/v1/android-tvs/${id}/apps`);
    const apps = data.apps || [];
    const signature = apps.map((item) => `${item.id}:${item.name || ""}`).join(",");
    if (box.dataset.signature === signature && box.childElementCount) return;
    box.dataset.signature = signature;
    box.innerHTML = apps.map((item) => `
      <button type="button" class="roku-app" data-cap="android_tv_launch" data-fields="app" data-id="${id}" data-app-id="${escapeHtml(item.id)}">
        <span class="roku-fallback" aria-hidden="true">${escapeHtml((item.name || item.id).slice(0, 1))}</span>
        <span>${escapeHtml(item.name || item.id)}</span>
      </button>`).join("") || `<p class="sub">No apps were listed. Launch by package name.</p>`;
  } catch (error) {
    box.innerHTML = `<p class="sub">${escapeHtml(error.message)}</p>`;
  }
}

window.openAndroidRemote = async function (id) {
  const dialog = document.getElementById("android-remote");
  if (!dialog) return;
  dialog.dataset.tvId = String(id);
  const title = document.getElementById("android-remote-title");
  if (title) title.textContent = `${hardwareName("android_tv", id, "Android TV")} remote`;
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  await fillAndroidApps(id);
  await window.pollAndroidRemote();
};

window.pollAndroidRemote = async function () {
  const dialog = document.getElementById("android-remote");
  if (!dialog || !dialog.open) return;
  const id = Number(dialog.dataset.tvId || 0);
  if (!id) return;
  try {
    const data = await api("GET", `/api/v1/android-tvs/${id}/status`);
    const node = document.getElementById("android-now");
    if (node) node.textContent = `${data.app || "Home"} · ${data.power_state || "unknown"}`;
  } catch (_error) {
    /* a remote poll leaves the open drawer where the operator left it */
  }
};

(function bindAndroidHold() {
  const dialog = document.getElementById("android-remote");
  if (!dialog) return;
  let hold = null;
  const sendHold = async (button, eventName) => {
    const id = Number(dialog.dataset.tvId || 0);
    if (!id || !button.dataset.key) return;
    await api("POST", `/api/v1/android-tvs/${id}/key`, { key: button.dataset.key, event: eventName, delay_ms: 80, confirm: false });
  };
  const releaseHold = async () => {
    if (!hold || hold.releasing) return;
    const current = hold;
    current.releasing = true;
    clearTimeout(current.timer);
    if (!current.down) {
      hold = null;
      return;
    }
    current.button.dataset.held = "1";
    current.button.blur();
    try {
      if (current.downPromise) {
        try { await current.downPromise; } catch (_error) { /* keyup still runs */ }
      }
      try {
        await sendHold(current.button, "up");
      } catch (_first) {
        await sendHold(current.button, "up");
      }
      await window.pollAndroidRemote();
    } catch (error) {
      showBanner(error.message, true, error.existing);
    } finally {
      if (hold === current) hold = null;
    }
  };
  dialog.addEventListener("pointerdown", (event) => {
    const button = event.target.closest("button[data-hold='1']");
    if (!button) return;
    if (hold) releaseHold();
    try { button.setPointerCapture(event.pointerId); } catch (_error) { /* release still listens on the window */ }
    hold = {
      button,
      pointerId: event.pointerId,
      down: false,
      releasing: false,
      downPromise: null,
      timer: setTimeout(() => {
        if (!hold || hold.button !== button || hold.releasing) return;
        hold.down = true;
        button.dataset.held = "1";
        hold.downPromise = sendHold(button, "down");
        hold.downPromise.catch((error) => showBanner(error.message, true, error.existing));
      }, 350),
    };
  });
  const onPointerRelease = (event) => {
    if (!hold) return;
    if (event && event.pointerId != null && hold.pointerId != null && event.pointerId !== hold.pointerId) return;
    releaseHold();
  };
  dialog.addEventListener("pointerup", onPointerRelease);
  dialog.addEventListener("pointercancel", onPointerRelease);
  dialog.addEventListener("lostpointercapture", onPointerRelease);
  dialog.addEventListener("pointerleave", (event) => {
    const button = event.target.closest && event.target.closest("button[data-hold='1']");
    if (button && hold && hold.button === button) releaseHold();
  });
  window.addEventListener("pointerup", onPointerRelease);
  window.addEventListener("pointercancel", onPointerRelease);
  window.addEventListener("blur", () => { releaseHold(); });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) releaseHold();
  });
})();
