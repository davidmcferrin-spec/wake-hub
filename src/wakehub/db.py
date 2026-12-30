"""SQLite schema. Later tables are created the same way, if they are missing."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from wakehub.disk import is_full_error

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    mac TEXT,
    host TEXT,
    broadcast TEXT NOT NULL DEFAULT '255.255.255.255',
    wol_port INTEGER NOT NULL DEFAULT 9,
    secureon_enc TEXT,
    notes TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    reach_mode TEXT NOT NULL DEFAULT 'icmp',
    reach_port INTEGER,
    reach_timeout REAL NOT NULL DEFAULT 30,
    wake_strategy TEXT NOT NULL DEFAULT 'wol_only',
    methods TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL,
    device_id INTEGER,
    target_kind TEXT NOT NULL,
    target_id INTEGER,
    target_name TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    ok INTEGER NOT NULL,
    detail TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS actions_created ON actions (id DESC);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pdus (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    host TEXT NOT NULL,
    port INTEGER NOT NULL DEFAULT 80,
    use_tls INTEGER NOT NULL DEFAULT 0,
    insecure_tls INTEGER NOT NULL DEFAULT 0,
    username TEXT NOT NULL DEFAULT '',
    password_enc TEXT,
    outlet_names TEXT NOT NULL DEFAULT '{}',
    device_outlet_names TEXT NOT NULL DEFAULT '{}',
    outlet_names_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pdu_outlets (
    id INTEGER PRIMARY KEY,
    pdu_id INTEGER NOT NULL,
    number INTEGER NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    UNIQUE (pdu_id, number)
);

CREATE TABLE IF NOT EXISTS amt_endpoints (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    host TEXT NOT NULL,
    port INTEGER NOT NULL DEFAULT 16992,
    use_tls INTEGER NOT NULL DEFAULT 0,
    insecure_tls INTEGER NOT NULL DEFAULT 0,
    username TEXT NOT NULL DEFAULT 'admin',
    password_enc TEXT NOT NULL,
    device_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jetkvm_endpoints (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    host TEXT NOT NULL,
    port INTEGER NOT NULL DEFAULT 80,
    use_tls INTEGER NOT NULL DEFAULT 0,
    insecure_tls INTEGER NOT NULL DEFAULT 0,
    password_enc TEXT,
    extension TEXT NOT NULL DEFAULT '',
    poll_metrics INTEGER NOT NULL DEFAULT 0,
    device_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plugs (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    host TEXT NOT NULL,
    port INTEGER NOT NULL DEFAULT 80,
    username TEXT NOT NULL DEFAULT '',
    password_enc TEXT,
    insecure_tls INTEGER NOT NULL DEFAULT 0,
    protocol TEXT NOT NULL DEFAULT 'auto',
    switch_id INTEGER NOT NULL DEFAULT 0,
    device_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ups_cards (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    host TEXT NOT NULL,
    port INTEGER NOT NULL DEFAULT 161,
    snmp_version TEXT NOT NULL DEFAULT '2c',
    community_enc TEXT,
    v3_user TEXT NOT NULL DEFAULT '',
    v3_auth_proto TEXT NOT NULL DEFAULT 'sha',
    v3_auth_enc TEXT,
    v3_priv_proto TEXT NOT NULL DEFAULT 'aes',
    v3_priv_enc TEXT,
    device_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY,
    cidr TEXT NOT NULL,
    status TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS scan_hosts (
    id INTEGER PRIMARY KEY,
    scan_id INTEGER NOT NULL,
    ip TEXT NOT NULL,
    mac TEXT,
    hostname TEXT,
    vendor TEXT,
    kinds TEXT NOT NULL DEFAULT '[]',
    detail TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS metric_samples (
    id INTEGER PRIMARY KEY,
    recorded_at TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    source_id INTEGER NOT NULL,
    device_id INTEGER,
    metric TEXT NOT NULL,
    value REAL NOT NULL,
    unit TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS metric_lookup ON metric_samples (source_kind, source_id, recorded_at);

CREATE TABLE IF NOT EXISTS power_buckets (
    id INTEGER PRIMARY KEY,
    source_kind TEXT NOT NULL,
    source_id INTEGER NOT NULL,
    device_id INTEGER,
    bucket_start TEXT NOT NULL,
    power_w REAL NOT NULL,
    high_w REAL NOT NULL,
    samples INTEGER NOT NULL,
    UNIQUE (source_kind, source_id, bucket_start)
);

CREATE INDEX IF NOT EXISTS power_buckets_start ON power_buckets (bucket_start);

CREATE TABLE IF NOT EXISTS power_rollups (
    id INTEGER PRIMARY KEY,
    source_kind TEXT NOT NULL,
    source_id INTEGER NOT NULL,
    device_id INTEGER,
    window_start TEXT NOT NULL,
    window_hours INTEGER NOT NULL DEFAULT 3,
    mean_w REAL NOT NULL,
    high_w REAL NOT NULL,
    samples INTEGER NOT NULL,
    UNIQUE (source_kind, source_id, window_start, window_hours)
);

CREATE TABLE IF NOT EXISTS sensor_buckets (
    id INTEGER PRIMARY KEY,
    source_kind TEXT NOT NULL,
    source_id INTEGER NOT NULL,
    device_id INTEGER,
    metric TEXT NOT NULL,
    bucket_start TEXT NOT NULL,
    min_v REAL NOT NULL,
    mean_v REAL NOT NULL,
    max_v REAL NOT NULL,
    samples INTEGER NOT NULL,
    UNIQUE (source_kind, source_id, metric, bucket_start)
);

CREATE INDEX IF NOT EXISTS sensor_buckets_start ON sensor_buckets (bucket_start);

CREATE TABLE IF NOT EXISTS sensor_rollups (
    id INTEGER PRIMARY KEY,
    source_kind TEXT NOT NULL,
    source_id INTEGER NOT NULL,
    device_id INTEGER,
    metric TEXT NOT NULL,
    window_start TEXT NOT NULL,
    window_hours INTEGER NOT NULL DEFAULT 3,
    min_v REAL NOT NULL,
    mean_v REAL NOT NULL,
    max_v REAL NOT NULL,
    samples INTEGER NOT NULL,
    UNIQUE (source_kind, source_id, metric, window_start, window_hours)
);

CREATE TABLE IF NOT EXISTS sensor_alerts (
    id INTEGER PRIMARY KEY,
    plug_id INTEGER NOT NULL,
    sensor_key TEXT NOT NULL,
    kind TEXT NOT NULL,
    started_at TEXT NOT NULL,
    cleared_at TEXT,
    reading_c REAL,
    message TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS sensor_alerts_open ON sensor_alerts (cleared_at, plug_id);

CREATE TABLE IF NOT EXISTS ui_sessions (
    id INTEGER PRIMARY KEY,
    token_hash TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS credential_profiles (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    username TEXT NOT NULL DEFAULT '',
    password_enc TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rokus (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    host TEXT NOT NULL,
    port INTEGER NOT NULL DEFAULT 8060,
    device_id INTEGER,
    tags TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS android_tvs (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    host TEXT NOT NULL,
    adb_port INTEGER NOT NULL DEFAULT 5555,
    transport TEXT NOT NULL DEFAULT 'auto',
    device_id INTEGER,
    tags TEXT NOT NULL DEFAULT '[]',
    remote_paired INTEGER NOT NULL DEFAULT 0,
    host_key TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS samsung_tvs (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    host TEXT NOT NULL,
    mac TEXT,
    token_enc TEXT,
    device_id INTEGER,
    tags TEXT NOT NULL DEFAULT '[]',
    host_key TEXT,
    mac_key TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS salvos (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    slug TEXT NOT NULL UNIQUE,
    steps TEXT NOT NULL DEFAULT '[]',
    on_error TEXT NOT NULL DEFAULT 'stop',
    schedule TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _ensure_column(conn: sqlite3.Connection, table: str, name: str, declaration: str) -> None:
    have = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    if name not in have:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")


def _backfill_salvo_slugs(conn: sqlite3.Connection) -> None:
    # A database created before slugs existed still needs a stable path key.
    from wakehub.salvos import slugify

    have = {row[1] for row in conn.execute("PRAGMA table_info(salvos)")}
    if "slug" not in have:
        return
    used = {row["slug"] for row in conn.execute("SELECT slug FROM salvos") if row["slug"]}
    for row in conn.execute("SELECT id, name, slug FROM salvos ORDER BY id"):
        if row["slug"]:
            continue
        base = slugify(row["name"])
        slug = base
        number = 2
        while slug in used:
            slug = f"{base}-{number}"
            number += 1
        used.add(slug)
        conn.execute("UPDATE salvos SET slug = ? WHERE id = ?", (slug, row["id"]))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS salvos_slug ON salvos (slug)")


def _migrate_power_rollups(conn: sqlite3.Connection) -> None:
    have = {row[1] for row in conn.execute("PRAGMA table_info(power_rollups)")}
    if not have or "window_hours" in have:
        return
    # Rows written before this column used the 3-hour setting. Keep that alignment.
    conn.execute(
        """
        CREATE TABLE power_rollups_v2 (
            id INTEGER PRIMARY KEY,
            source_kind TEXT NOT NULL,
            source_id INTEGER NOT NULL,
            device_id INTEGER,
            window_start TEXT NOT NULL,
            window_hours INTEGER NOT NULL DEFAULT 3,
            mean_w REAL NOT NULL,
            high_w REAL NOT NULL,
            samples INTEGER NOT NULL,
            UNIQUE (source_kind, source_id, window_start, window_hours)
        )
        """
    )
    conn.execute(
        """
        INSERT INTO power_rollups_v2 (source_kind, source_id, device_id, window_start, window_hours, mean_w, high_w, samples)
        SELECT source_kind, source_id, device_id, window_start, 3, mean_w, high_w, samples FROM power_rollups
        """
    )
    conn.execute("DROP TABLE power_rollups")
    conn.execute("ALTER TABLE power_rollups_v2 RENAME TO power_rollups")


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    existed = path.exists() and path.stat().st_size > 0
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        _migrate_power_rollups(conn)
        _ensure_column(conn, "pdus", "insecure_tls", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "pdus", "device_outlet_names", "TEXT NOT NULL DEFAULT '{}'")
        _ensure_column(conn, "pdus", "outlet_names_error", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "plugs", "insecure_tls", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "plugs", "firmware", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "plugs", "firmware_id", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "plugs", "firmware_status", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "plugs", "firmware_at", "TEXT")
        _ensure_column(conn, "plugs", "live_watts", "REAL")
        _ensure_column(conn, "plugs", "live_watts_at", "TEXT")
        _ensure_column(conn, "plugs", "shelly_model", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "plugs", "shelly_profile", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "plugs", "shelly_gen", "INTEGER")
        _ensure_column(conn, "plugs", "shelly_label", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "plugs", "sensor_names", "TEXT NOT NULL DEFAULT '{}'")
        _ensure_column(conn, "plugs", "live_sensors", "TEXT NOT NULL DEFAULT '{}'")
        _ensure_column(conn, "plugs", "sensor_alerts", "TEXT NOT NULL DEFAULT '{}'")
        _ensure_column(conn, "plugs", "alert_pending", "TEXT NOT NULL DEFAULT '{}'")
        _ensure_column(conn, "jetkvm_endpoints", "extension", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "jetkvm_endpoints", "poll_metrics", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "jetkvm_endpoints", "username", "TEXT NOT NULL DEFAULT ''")
        for table in ("pdus", "amt_endpoints", "jetkvm_endpoints", "plugs", "ups_cards", "rokus", "samsung_tvs", "android_tvs"):
            _ensure_column(conn, table, "credential_profile_id", "INTEGER")
            _ensure_column(conn, table, "host_key", "TEXT")
            _ensure_column(conn, table, "tags", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "devices", "power_method", "TEXT NOT NULL DEFAULT 'auto'")
        _ensure_column(conn, "devices", "reach_timeout_set", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "devices", "host_key", "TEXT")
        _ensure_column(conn, "devices", "mac_key", "TEXT")
        from wakehub.identity import migrate_identity

        migrate_identity(conn)
        _ensure_column(conn, "salvos", "slug", "TEXT")
        _ensure_column(conn, "salvos", "last_run", "TEXT")
        _backfill_salvo_slugs(conn)
        # Office and office used to be stored as two tags. Keep the oldest spelling.
        from wakehub.tags import migrate_tag_case

        migrate_tag_case(conn)
        conn.commit()
    except (OSError, sqlite3.Error) as exc:
        if existed and is_full_error(exc):
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            connect.disk_full = True
            return conn
        raise
    connect.disk_full = False
    return conn
