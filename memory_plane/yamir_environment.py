"""Pure stdlib Yamir World & Environment module: Home Assistant sensors, weather, and R2 scenes (ADR-009, Wave 2).

Design & safety invariants:
- Strictly stdlib (no third-party deps).
- Read-only HA sensor polling uses an explicit allowlisted entity manifest — never dumps `/api/states`
  and fail-closed blocks sensitive domains (`camera`, `lock`, `alarm_control_panel`, `person`, `device_tracker`, etc.).
- Physical HA actions are restricted to `POST /api/services/script/turn_on` on an immutable
  `ALLOWED_HA_SCENES` allowlist and MUST be gated by 2-phase R2 owner confirmation in MCP.
- Outdoor weather is explicitly tagged `exposure_precision='city_outdoor'` (never conflated with indoor room sensors).
- All body-environment observations are cautious `C1`/`C2` notes (`not_a_diagnosis=True`).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .muse_tracker import _ensure_private_dir
from .types import ValidationError, utc_now_iso
from .yamir_probe import validate_safe_health_db_path
from .yamir_runtime_config import (
    get_yamir_host_profile,
    resolve_ha_scene_script,
    validate_ha_scene_script_entity,
)

MAX_HTTP_RESPONSE_BYTES = 1024 * 1024  # 1 MiB response cap
MAX_STATE_TEXT_CHARS = 120
DEFAULT_SNAPSHOT_WINDOW_DAYS = 2

_HOST_PROFILE = get_yamir_host_profile()
CANONICAL_HOME_INTENT_SCRIPTS: dict[str, str] = dict(_HOST_PROFILE.ha_scene_scripts)
ALLOWED_HA_SCENES: frozenset[str] = frozenset(
    k for k in CANONICAL_HOME_INTENT_SCRIPTS if k != "cancel"
)
SCENE_DESCRIPTIONS_RU: dict[str, str] = dict(_HOST_PROFILE.ha_scene_descriptions_ru)
_INITIAL_CANONICAL_SCRIPTS = CANONICAL_HOME_INTENT_SCRIPTS
_INITIAL_ALLOWED_HA_SCENES = ALLOWED_HA_SCENES
_INITIAL_SCENE_DESCRIPTIONS_RU = SCENE_DESCRIPTIONS_RU


def _active_ha_scenes() -> tuple[frozenset[str], dict[str, str], dict[str, str]]:
    prof = get_yamir_host_profile()
    scripts = dict(prof.ha_scene_scripts) if CANONICAL_HOME_INTENT_SCRIPTS is _INITIAL_CANONICAL_SCRIPTS else dict(CANONICAL_HOME_INTENT_SCRIPTS)
    allowed = frozenset(k for k in scripts if k != "cancel") if ALLOWED_HA_SCENES is _INITIAL_ALLOWED_HA_SCENES else ALLOWED_HA_SCENES
    descs = dict(prof.ha_scene_descriptions_ru) if SCENE_DESCRIPTIONS_RU is _INITIAL_SCENE_DESCRIPTIONS_RU else dict(SCENE_DESCRIPTIONS_RU)
    return allowed, scripts, descs

ALLOWED_SENSOR_DOMAINS: frozenset[str] = frozenset(
    {
        "sensor",
        "binary_sensor",
        "climate",
        "light",
        "humidifier",
        "fan",
    }
)

ALLOWED_SENSOR_KINDS: frozenset[str] = frozenset(
    {
        "temperature",
        "humidity",
        "co2",
        "pm25",
        "illuminance",
        "color_temp_kelvin",
        "pressure",
        "occupancy",
        "climate_mode",
        "light_state",
        "bedside_muse",
        "device_status",
    }
)

HOME_PRESENCE_ENTITY_ID = "input_select.home_presence"
ALLOWED_HOME_PRESENCE_STATES: frozenset[str] = frozenset({"home", "away", "unknown"})

_BLOCKED_ENTITY_FRAGMENTS: tuple[str, ...] = (
    "camera",
    "lock",
    "alarm",
    "code",
    "pin",
    "token",
    "secret",
    "password",
    "microphone",
    "audio",
    "person",
    "device_tracker",
    "gps",
    "location",
    "shell_command",
    "hassio",
)

_ENTITY_ID_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
_SCRIPT_PREFIX_RE = re.compile(r"^[a-z0-9_]{1,40}$")
_ROOM_RE = re.compile(r"^[a-z0-9_-]{1,40}$")
_CIVIL_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_civil_date_str(raw_date: str) -> date:
    if not isinstance(raw_date, str) or not _CIVIL_DATE_RE.fullmatch(raw_date.strip()):
        raise ValidationError(f"target_date must be a valid YYYY-MM-DD date, got {raw_date!r}")
    try:
        parsed = datetime.strptime(raw_date.strip(), "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValidationError(f"Invalid calendar date: {raw_date!r}") from exc
    if not (1900 <= parsed.year <= 2200):
        raise ValidationError(f"Date year out of supported range: {raw_date!r}")
    return parsed


def validate_ha_script_prefix(raw_prefix: str) -> str:
    if not isinstance(raw_prefix, str) or not _SCRIPT_PREFIX_RE.fullmatch(raw_prefix):
        raise ValidationError(f"Invalid HA script_prefix: {raw_prefix!r}")
    return raw_prefix


def validate_ha_base_url(raw_url: str) -> str:
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ValidationError("HA_BASE_URL must be a non-empty URL")
    cleaned = raw_url.strip().rstrip("/")
    if any(ord(c) <= 32 or ord(c) >= 127 for c in cleaned):
        raise ValidationError("HA_BASE_URL must contain printable ASCII characters only")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        raise ValidationError(f"Invalid HA_BASE_URL: {raw_url!r}")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValidationError("HA_BASE_URL must not contain userinfo, query parameters, or fragments")
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "http" and host not in ("127.0.0.1", "localhost", "::1"):
        raise ValidationError("Plain HTTP HA_BASE_URL is restricted to loopback hosts only")
    return cleaned


def validate_ha_token(raw_token: str | None) -> str | None:
    if raw_token is None:
        return None
    if not isinstance(raw_token, str):
        raise ValidationError("HA_TOKEN must be a string")
    token = raw_token.strip()
    if not token:
        return None
    if len(token.encode("utf-8")) > 2048 or any(ord(c) <= 32 or ord(c) >= 127 for c in token):
        raise ValidationError("Invalid HA_TOKEN format")
    return token


def validate_ha_entity_spec(spec: Mapping[str, Any]) -> dict[str, str]:
    if not isinstance(spec, Mapping):
        raise ValidationError("Each HA entity spec must be an object")
    entity_id = str(spec.get("entity_id") or "").strip().lower()
    room = str(spec.get("room") or "home").strip().lower()
    sensor_kind = str(spec.get("sensor_kind") or "").strip().lower()

    if not _ENTITY_ID_RE.fullmatch(entity_id):
        raise ValidationError(f"Invalid HA entity_id: {entity_id!r}")
    domain = entity_id.split(".", 1)[0]
    if domain not in ALLOWED_SENSOR_DOMAINS:
        raise ValidationError(f"HA entity domain is not allowlisted: {domain!r}")
    for blocked in _BLOCKED_ENTITY_FRAGMENTS:
        if blocked in entity_id:
            raise ValidationError(f"HA entity_id references a blocked sensitive fragment: {blocked!r}")
    if not _ROOM_RE.fullmatch(room):
        raise ValidationError(f"Invalid room identifier: {room!r}")
    if sensor_kind not in ALLOWED_SENSOR_KINDS:
        raise ValidationError(f"Unsupported sensor_kind: {sensor_kind!r}")
    return {"entity_id": entity_id, "room": room, "sensor_kind": sensor_kind}


def parse_ha_entities_env(raw_json: str | None) -> list[dict[str, str]]:
    if not raw_json or not raw_json.strip():
        return []
    try:
        decoded = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise ValidationError(f"Invalid YAMIR_HA_ENTITIES_JSON: {exc}") from exc
    if not isinstance(decoded, list):
        raise ValidationError("YAMIR_HA_ENTITIES_JSON must be a JSON list")
    return [validate_ha_entity_spec(item) for item in decoded]


def _ensure_environment_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS environment_snapshots (
            snapshot_id TEXT PRIMARY KEY,
            observed_at TEXT NOT NULL,
            date TEXT NOT NULL,
            room TEXT NOT NULL,
            sensor_kind TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            value_num REAL,
            value_text TEXT,
            unit TEXT NOT NULL,
            source TEXT NOT NULL,
            exposure_precision TEXT NOT NULL,
            ingested_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_env_date_room ON environment_snapshots(date, room, sensor_kind)"
    )


def _safe_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed):
        return None
    return parsed


_OUTDOOR_CO2_ROOMS: frozenset[str] = frozenset({"outdoor", "outside", "street", "city_outdoor"})

def classify_co2_ppm(ppm: float | None) -> str:
    val = _safe_float(ppm)
    return "missing" if (val is None or val <= 0.0 or val > 10000.0) else ("optimal" if val < 800.0 else ("elevated" if val < 1200.0 else "high"))

def _obs_matches_civil_date(obs_at: Any, ref_iso: str, tz_offset_minutes: int) -> bool:
    if not (s := str(obs_at or "").strip()): return False
    try:
        dt = datetime.fromisoformat(s[:-1] + "+00:00" if s.endswith("Z") else s)
        return (dt.astimezone(timezone(timedelta(minutes=int(tz_offset_minutes)))) if dt.tzinfo is not None else dt).date().isoformat() == ref_iso
    except ValueError: return s[:10] == ref_iso

def _summarize_co2_ro(live_db_path: Path | str | None, *, ref_date: date, live_readings: Sequence[Mapping[str, Any]], merged_readings: Sequence[Mapping[str, Any]], tz_offset_minutes: int = 180) -> dict[str, Any]:
    ref_iso, pts = ref_date.isoformat(), []
    if live_db_path is not None:
        raw_db = Path(str(live_db_path)).expanduser()
        if raw_db.is_symlink(): raise ValidationError("live_db_path must not be a symlink")
        resolved = validate_safe_health_db_path(raw_db)
        if not resolved.is_symlink() and resolved.is_file():
            conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
            try:
                conn.execute("PRAGMA query_only=ON")
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='environment_snapshots'").fetchone():
                    ecols = {str(c[1]) for c in conn.execute("PRAGMA table_info(environment_snapshots)").fetchall()}
                    prec_sql = " AND LOWER(COALESCE(exposure_precision,'room_sensor'))!='city_outdoor'" if "exposure_precision" in ecols else ""
                    for r in conn.execute(f"SELECT observed_at, value_num, room FROM environment_snapshots WHERE date=? AND sensor_kind='co2' AND value_num>0{prec_sql} ORDER BY observed_at ASC", (ref_iso,)).fetchall():
                        rm = str(r[2] or "home").strip().lower()
                        if rm not in _OUTDOOR_CO2_ROOMS and (v := _safe_float(r[1])) is not None and 0.0 < v <= 10000.0:
                            pts.append((str(r[0] or ""), v, rm))
            except sqlite3.Error: pass
            finally: conn.close()
    for check_date, src_seq in ((False, live_readings), (True, () if pts else merged_readings)):
        for it in src_seq:
            rm, prec = str(it.get("room") or "home").strip().lower(), str(it.get("exposure_precision") or "room_sensor").strip().lower()
            if str(it.get("sensor_kind") or "") != "co2" or rm in _OUTDOOR_CO2_ROOMS or prec == "city_outdoor": continue
            if check_date and str(it.get("date") or "")[:10] != ref_iso and not _obs_matches_civil_date(it.get("observed_at"), ref_iso, tz_offset_minutes): continue
            if (v := _safe_float(it.get("value_num"))) is not None and 0.0 < v <= 10000.0: pts.append((str(it.get("observed_at") or ""), v, rm))
    if not pts: return {"max_ppm": None, "latest_ppm": None, "band": "missing", "room": None}
    pts.sort(key=lambda x: x[0])
    peak = max(pts, key=lambda x: x[1])
    return {"max_ppm": round(peak[1], 1), "latest_ppm": round(pts[-1][1], 1), "band": classify_co2_ppm(round(peak[1], 1)), "room": peak[2]}


def _read_bounded_response(resp: Any, *, max_bytes: int = MAX_HTTP_RESPONSE_BYTES) -> bytes:
    try:
        raw = resp.read(max_bytes + 1)
    except TypeError:
        raw = resp.read()
    if len(raw) > max_bytes:
        raise ValueError("HTTP response exceeded maximum byte limit")
    return raw


def record_environment_readings(
    live_db_path: Path | str,
    readings: Sequence[Mapping[str, Any]],
    *,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Persist normalized room/outdoor environment readings into `health_live.db` (`environment_snapshots`)."""
    resolved = validate_safe_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)
    now_iso = utc_now_iso()
    local_tz = timezone(timedelta(minutes=tz_offset_minutes))

    conn = sqlite3.connect(str(resolved), timeout=5.0)
    conn.row_factory = sqlite3.Row
    inserted = 0
    try:
        _ensure_environment_schema(conn)
        for item in readings:
            if not isinstance(item, Mapping):
                continue
            observed_at = str(item.get("observed_at") or now_iso).strip()[:64]
            try:
                obs_dt = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
                if obs_dt.tzinfo is None:
                    obs_dt = obs_dt.replace(tzinfo=timezone.utc)
                local_date = obs_dt.astimezone(local_tz).date().isoformat()
            except ValueError:
                local_date = datetime.now(local_tz).date().isoformat()

            room = str(item.get("room") or "home").strip().lower()
            sensor_kind = str(item.get("sensor_kind") or "").strip().lower()
            entity_id = str(item.get("entity_id") or "").strip().lower()
            source = str(item.get("source") or "home_assistant").strip().lower()[:40]
            precision = str(item.get("exposure_precision") or "room_sensor").strip().lower()[:32]
            unit = str(item.get("unit") or "").strip()[:32]
            val_num = _safe_float(item.get("value_num"))
            val_text = (
                str(item.get("value_text")).strip()[:MAX_STATE_TEXT_CHARS]
                if item.get("value_text") is not None
                else None
            )

            if not _ROOM_RE.fullmatch(room) or sensor_kind not in ALLOWED_SENSOR_KINDS:
                continue
            snap_key = hashlib.sha256(
                f"{source}|{entity_id}|{sensor_kind}|{observed_at[:16]}".encode("utf-8")
            ).hexdigest()[:32]
            cur = conn.execute(
                """
                INSERT OR REPLACE INTO environment_snapshots (
                    snapshot_id, observed_at, date, room, sensor_kind, entity_id,
                    value_num, value_text, unit, source, exposure_precision, ingested_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snap_key,
                    observed_at,
                    local_date,
                    room,
                    sensor_kind,
                    entity_id,
                    val_num,
                    val_text,
                    unit,
                    source,
                    precision,
                    now_iso,
                ),
            )
            if cur.rowcount == 1:
                inserted += 1
        conn.commit()
    finally:
        conn.close()

    try:
        os.chmod(resolved, 0o600)
    except OSError:
        pass
    return {"ok": True, "inserted": inserted, "live_db": str(resolved)}


def poll_ha_allowlisted_sensors(
    *,
    ha_base_url: str,
    ha_token: str | None,
    entity_specs: Sequence[Mapping[str, Any]],
    opener: Any | None = None,
    timeout: float = 4.0,
) -> dict[str, Any]:
    """Poll ONLY explicitly allowlisted HA entities via `/api/states/{entity_id}`."""
    validated_url = validate_ha_base_url(ha_base_url)
    validated_token = validate_ha_token(ha_token)
    validated_specs = [validate_ha_entity_spec(s) for s in entity_specs]

    if not validated_token:
        return {
            "ha_status": "not_configured",
            "reachable": False,
            "readings": [],
            "errors": [],
        }
    if not validated_specs:
        return {
            "ha_status": "no_entities_configured",
            "reachable": True,
            "readings": [],
            "errors": [],
        }

    http_opener = opener if opener is not None else build_opener(_NoRedirect())
    readings: list[dict[str, Any]] = []
    errors: list[str] = []
    any_reachable = False

    for spec in validated_specs:
        entity_id = spec["entity_id"]
        req = Request(
            f"{validated_url}/api/states/{entity_id}",
            headers={
                "Authorization": f"Bearer {validated_token}",
                "Accept": "application/json",
                "Cache-Control": "no-store",
            },
            method="GET",
        )
        try:
            with http_opener.open(req, timeout=timeout) as resp:
                if resp.status != 200:
                    errors.append(f"{entity_id}:http_{resp.status}")
                    continue
                any_reachable = True
                raw_bytes = _read_bounded_response(resp)
                decoded = json.loads(raw_bytes.decode("utf-8"))
        except HTTPError as exc:
            if exc.code == 404:
                any_reachable = True
            errors.append(f"{entity_id}:http_{exc.code}")
            continue
        except (URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            errors.append(f"{entity_id}:{type(exc).__name__}")
            continue

        if not isinstance(decoded, Mapping):
            continue
        raw_state = str(decoded.get("state") or "").strip()[:MAX_STATE_TEXT_CHARS]
        if raw_state.lower() in ("", "unknown", "unavailable", "none"):
            continue
        attrs = decoded.get("attributes") if isinstance(decoded.get("attributes"), Mapping) else {}
        unit = str(attrs.get("unit_of_measurement") or "").strip()[:32]
        observed_at = str(decoded.get("last_updated") or decoded.get("last_changed") or utc_now_iso()).strip()[:64]

        val_num = _safe_float(raw_state)
        if val_num is None and spec["sensor_kind"] == "temperature":
            val_num = _safe_float(attrs.get("current_temperature"))
        if val_num is None and spec["sensor_kind"] == "color_temp_kelvin":
            val_num = _safe_float(attrs.get("color_temp_kelvin"))
            unit = unit or "K"

        readings.append(
            {
                "entity_id": entity_id,
                "room": spec["room"],
                "sensor_kind": spec["sensor_kind"],
                "value_num": val_num,
                "value_text": raw_state if val_num is None else None,
                "unit": unit,
                "observed_at": observed_at,
                "source": "home_assistant",
                "exposure_precision": "room_sensor",
            }
        )
        if spec["sensor_kind"] == "light_state" and raw_state.lower() == "on":
            kelvin = _safe_float(attrs.get("color_temp_kelvin"))
            if kelvin is not None:
                readings.append(
                    {
                        "entity_id": entity_id,
                        "room": spec["room"],
                        "sensor_kind": "color_temp_kelvin",
                        "value_num": kelvin,
                        "value_text": None,
                        "unit": "K",
                        "observed_at": observed_at,
                        "source": "home_assistant",
                        "exposure_precision": "room_sensor",
                    }
                )

    return {
        "ha_status": "connected" if any_reachable else "unreachable",
        "reachable": any_reachable,
        "readings": readings,
        "errors": errors,
    }


def _ensure_home_presence_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS home_presence_snapshots (
            snapshot_id TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            presence_state TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'home_assistant',
            ingested_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_home_presence_date_obs ON home_presence_snapshots(date, observed_at ASC)"
    )


def poll_ha_home_presence_mode(
    *,
    ha_base_url: str,
    ha_token: str | None,
    opener: Any | None = None,
    timeout: float = 3.0,
) -> dict[str, Any]:
    """Read strictly the single non-GPS HA entity `input_select.home_presence` (`home` | `away` | `unknown`)."""
    validated_url = validate_ha_base_url(ha_base_url)
    validated_token = validate_ha_token(ha_token)
    if not validated_token:
        return {"available": False, "presence_state": "unknown", "reason": "not_configured"}

    http_opener = opener if opener is not None else build_opener(_NoRedirect())
    req = Request(
        f"{validated_url}/api/states/{HOME_PRESENCE_ENTITY_ID}",
        headers={
            "Authorization": f"Bearer {validated_token}",
            "Accept": "application/json",
            "Cache-Control": "no-store",
        },
        method="GET",
    )
    try:
        with http_opener.open(req, timeout=timeout) as resp:
            if resp.status != 200:
                return {"available": False, "presence_state": "unknown", "reason": f"http_{resp.status}"}
            decoded = json.loads(_read_bounded_response(resp).decode("utf-8"))
    except HTTPError as exc:
        return {"available": False, "presence_state": "unknown", "reason": f"http_{exc.code}"}
    except (URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        return {"available": False, "presence_state": "unknown", "reason": type(exc).__name__}

    if not isinstance(decoded, Mapping):
        return {"available": False, "presence_state": "unknown", "reason": "invalid_payload"}
    raw_state = str(decoded.get("state") or "").strip().lower()
    if raw_state in ("home", "дома", "at_home"):
        norm_state = "home"
    elif raw_state in ("away", "not_home", "вне дома", "away_work"):
        norm_state = "away"
    else:
        norm_state = "unknown"
    observed_at = str(decoded.get("last_updated") or decoded.get("last_changed") or utc_now_iso()).strip()[:64]
    return {
        "available": True,
        "entity_id": HOME_PRESENCE_ENTITY_ID,
        "presence_state": norm_state,
        "observed_at": observed_at,
        "source": "home_assistant",
    }


def record_home_presence_snapshot(
    live_db_path: Path | str,
    presence_state: str,
    *,
    observed_at: str | None = None,
    source: str = "home_assistant",
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Persist discrete non-GPS home presence mode (`home` | `away` | `unknown`) into `health_live.db` (`0600`)."""
    clean_state = str(presence_state or "unknown").strip().lower()
    if clean_state not in ALLOWED_HOME_PRESENCE_STATES:
        raise ValidationError(f"presence_state must be one of {sorted(ALLOWED_HOME_PRESENCE_STATES)}")

    raw_db = Path(str(live_db_path)).expanduser()
    if raw_db.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved = validate_safe_health_db_path(raw_db)
    if resolved.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    _ensure_private_dir(resolved.parent)

    now_iso = utc_now_iso()
    obs_at = str(observed_at or now_iso).strip()[:64]
    local_tz = timezone(timedelta(minutes=int(tz_offset_minutes)))
    try:
        parsed_dt = datetime.fromisoformat(obs_at[:-1] + "+00:00" if obs_at.endswith("Z") else obs_at)
        if parsed_dt.tzinfo is None:
            parsed_dt = parsed_dt.replace(tzinfo=timezone.utc)
        civil_date = parsed_dt.astimezone(local_tz).date().isoformat()
    except ValueError:
        civil_date = datetime.now(timezone.utc).astimezone(local_tz).date().isoformat()

    clean_src = re.sub(r"[^a-z0-9_.-]", "", str(source or "home_assistant").strip().lower())[:40] or "home_assistant"
    snap_id = "hp-" + hashlib.sha256(f"{civil_date}|{obs_at}|{clean_state}|{clean_src}".encode("utf-8")).hexdigest()[:16]

    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    try:
        _ensure_home_presence_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT OR REPLACE INTO home_presence_snapshots (
                snapshot_id, date, observed_at, presence_state, source, ingested_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (snap_id, civil_date, obs_at, clean_state, clean_src, now_iso),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
        for p_cand in (resolved, Path(f"{resolved}-wal"), Path(f"{resolved}-shm")):
            try:
                if p_cand.exists() and not p_cand.is_symlink():
                    os.chmod(p_cand, 0o600)
            except OSError:
                pass

    return {
        "ok": True,
        "snapshot_id": snap_id,
        "date": civil_date,
        "observed_at": obs_at,
        "presence_state": clean_state,
        "source": clean_src,
    }


def load_home_presence_timeline_ro(
    live_db_path: Path | str | None,
    *,
    target_date: str | date,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Read non-GPS home presence snapshots for `target_date` (plus overnight carry-over) strictly in `mode=ro`."""
    d_obj = target_date if isinstance(target_date, date) else validate_civil_date_str(str(target_date))
    date_iso = d_obj.isoformat()
    prev_iso = (d_obj - timedelta(days=1)).isoformat()
    if live_db_path is None:
        return {"date": date_iso, "has_data": False, "carryover_state": None, "snapshots": []}
    raw_db = Path(str(live_db_path)).expanduser()
    if raw_db.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved = validate_safe_health_db_path(raw_db)
    if resolved.is_symlink() or not resolved.is_file():
        return {"date": date_iso, "has_data": False, "carryover_state": None, "snapshots": []}

    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='home_presence_snapshots'"
        ).fetchone()
        if not exists:
            return {"date": date_iso, "has_data": False, "carryover_state": None, "snapshots": []}

        prev_row = conn.execute(
            """
            SELECT presence_state, observed_at, source
            FROM home_presence_snapshots
            WHERE date = ?
            ORDER BY observed_at DESC, ingested_at DESC
            LIMIT 1
            """,
            (prev_iso,),
        ).fetchone()
        carryover = (
            {
                "presence_state": str(prev_row["presence_state"]),
                "observed_at": str(prev_row["observed_at"]),
                "source": str(prev_row["source"]),
            }
            if prev_row is not None
            else None
        )
        rows = conn.execute(
            """
            SELECT observed_at, presence_state, source
            FROM home_presence_snapshots
            WHERE date = ?
            ORDER BY observed_at ASC, ingested_at ASC
            LIMIT 192
            """,
            (date_iso,),
        ).fetchall()
        tz = timezone(timedelta(minutes=int(tz_offset_minutes)))
        snaps: list[dict[str, Any]] = []
        for r in rows:
            obs_s = str(r["observed_at"] or "")
            hhmm = None
            m_day = None
            try:
                dt = datetime.fromisoformat(obs_s[:-1] + "+00:00" if obs_s.endswith("Z") else obs_s)
                loc = dt.astimezone(tz) if dt.tzinfo is not None else dt
                hhmm = f"{loc.hour:02d}:{loc.minute:02d}"
                m_day = loc.hour * 60 + loc.minute
            except ValueError:
                pass
            snaps.append(
                {
                    "observed_at": obs_s,
                    "time_local": hhmm,
                    "minute_of_day": m_day,
                    "presence_state": str(r["presence_state"] or "unknown"),
                    "source": str(r["source"] or "home_assistant"),
                }
            )
        return {
            "date": date_iso,
            "has_data": bool(snaps or carryover is not None),
            "carryover_state": carryover,
            "snapshots": snaps,
        }
    except sqlite3.Error:
        return {"date": date_iso, "has_data": False, "carryover_state": None, "snapshots": []}
    finally:
        conn.close()


def _bounded_float(raw: Any, lo: float, hi: float) -> float | None:
    v = _safe_float(raw)
    if v is None or not (lo <= v <= hi):
        return None
    return v


def _clean_outdoor_str(raw: Any, *, max_len: int = 64) -> str:
    if not isinstance(raw, str):
        return ""
    s = re.sub(r"<[^>]+>", "", raw)
    s = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", s).strip()
    return s[:max_len]


def _parse_is_daylight_flag(raw: Any) -> bool | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        if raw == 1:
            return True
        if raw == 0:
            return False
        return None
    if isinstance(raw, str):
        low = raw.strip().lower()
        if low in ("1", "true"):
            return True
        if low in ("0", "false"):
            return False
    return None


def fetch_open_meteo_outdoor_context(
    *,
    latitude: float,
    longitude: float,
    opener: Any | None = None,
    timeout: float = 4.0,
) -> dict[str, Any]:
    """Fetch cautious outdoor weather/daylight context tagged `exposure_precision='city_outdoor'`."""
    if isinstance(latitude, bool) or isinstance(longitude, bool):
        raise ValidationError("Invalid latitude/longitude coordinates")
    lat_f = _safe_float(latitude)
    lon_f = _safe_float(longitude)
    if lat_f is None or lon_f is None or not (-90.0 <= lat_f <= 90.0) or not (-180.0 <= lon_f <= 180.0):
        raise ValidationError("Invalid latitude/longitude coordinates")
    query = urlencode(
        {
            "latitude": round(lat_f, 3),
            "longitude": round(lon_f, 3),
            "current": "temperature_2m,relative_humidity_2m,surface_pressure,cloud_cover,is_day",
            "timezone": "auto",
        }
    )
    url = f"https://api.open-meteo.com/v1/forecast?{query}"
    http_opener = opener if opener is not None else build_opener(_NoRedirect())
    req = Request(url, headers={"Accept": "application/json", "User-Agent": "yamir-world/1.0"}, method="GET")
    try:
        with http_opener.open(req, timeout=timeout) as resp:
            if resp.status != 200:
                return {"available": False, "error": f"http_{resp.status}"}
            decoded = json.loads(_read_bounded_response(resp).decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        return {"available": False, "error": type(exc).__name__}

    cur = decoded.get("current") if isinstance(decoded, Mapping) else None
    if not isinstance(cur, Mapping):
        return {"available": False, "error": "missing_current"}
    return {
        "available": True,
        "source": "open_meteo",
        "exposure_precision": "city_outdoor",
        "observed_at": _clean_outdoor_str(cur.get("time") or utc_now_iso(), max_len=64) or utc_now_iso(),
        "temperature_c": _bounded_float(cur.get("temperature_2m"), -95.0, 65.0),
        "humidity_pct": _bounded_float(cur.get("relative_humidity_2m"), 0.0, 100.0),
        "pressure_hpa": _bounded_float(cur.get("surface_pressure"), 800.0, 1150.0),
        "cloud_cover_pct": _bounded_float(cur.get("cloud_cover"), 0.0, 100.0),
        "is_daylight": _parse_is_daylight_flag(cur.get("is_day")),
    }


def _ensure_outdoor_weather_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS outdoor_weather_snapshots (
            snap_id TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            city_ru TEXT NOT NULL,
            lat REAL,
            lon REAL,
            temperature_c REAL,
            humidity_pct REAL,
            pressure_hpa REAL,
            cloud_cover_pct REAL,
            is_daylight INTEGER,
            source TEXT NOT NULL DEFAULT 'open_meteo',
            exposure_precision TEXT NOT NULL DEFAULT 'city_outdoor',
            ingested_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ows_date_obs ON outdoor_weather_snapshots(date, observed_at DESC)"
    )


def record_outdoor_weather_snapshot(
    live_db_path: Path | str,
    outdoor_snapshot: Mapping[str, Any],
    *,
    city_ru: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    target_date: str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Persist one `city_outdoor` Open-Meteo snapshot atomically into `health_live.db` (`0600`)."""
    if not isinstance(outdoor_snapshot, Mapping) or not outdoor_snapshot.get("available"):
        return {"ok": False, "inserted": 0, "reason": "snapshot_unavailable"}

    raw_db = Path(str(live_db_path)).expanduser()
    if raw_db.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved = validate_safe_health_db_path(raw_db)
    if resolved.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    _ensure_private_dir(resolved.parent)
    now_iso = utc_now_iso()
    obs_at = _clean_outdoor_str(outdoor_snapshot.get("observed_at") or now_iso, max_len=64) or now_iso
    if target_date and str(target_date).strip():
        civil_date = validate_civil_date_str(str(target_date)).isoformat()
    else:
        local_tz = timezone(timedelta(minutes=int(tz_offset_minutes)))
        civil_date = datetime.now(timezone.utc).astimezone(local_tz).date().isoformat()
        if len(obs_at) >= 10 and re.match(r"^\d{4}-\d{2}-\d{2}", obs_at):
            try:
                civil_date = validate_civil_date_str(obs_at[:10]).isoformat()
            except ValidationError:
                pass

    fallback_city = get_yamir_host_profile().default_city_ru
    clean_city = _clean_outdoor_str(city_ru or fallback_city, max_len=60) or fallback_city
    snap_id = "ow-" + hashlib.sha256(f"{civil_date}|{obs_at}|{clean_city}".encode("utf-8")).hexdigest()[:16]
    is_dl_parsed = _parse_is_daylight_flag(outdoor_snapshot.get("is_daylight"))
    is_dl_int = None if is_dl_parsed is None else (1 if is_dl_parsed else 0)
    raw_src = _clean_outdoor_str(outdoor_snapshot.get("source") or "open_meteo", max_len=32).lower()
    clean_src = raw_src if raw_src in ("open_meteo",) else "open_meteo"

    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    try:
        _ensure_outdoor_weather_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT OR REPLACE INTO outdoor_weather_snapshots (
                snap_id, date, observed_at, city_ru, lat, lon,
                temperature_c, humidity_pct, pressure_hpa, cloud_cover_pct,
                is_daylight, source, exposure_precision, ingested_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'city_outdoor', ?)
            """,
            (
                snap_id,
                civil_date,
                obs_at,
                clean_city,
                _bounded_float(lat, -90.0, 90.0),
                _bounded_float(lon, -180.0, 180.0),
                _bounded_float(outdoor_snapshot.get("temperature_c"), -95.0, 65.0),
                _bounded_float(outdoor_snapshot.get("humidity_pct"), 0.0, 100.0),
                _bounded_float(outdoor_snapshot.get("pressure_hpa"), 800.0, 1150.0),
                _bounded_float(outdoor_snapshot.get("cloud_cover_pct"), 0.0, 100.0),
                is_dl_int,
                clean_src,
                now_iso,
            ),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
        for p_cand in (resolved, Path(f"{resolved}-wal"), Path(f"{resolved}-shm")):
            try:
                if p_cand.exists() and not p_cand.is_symlink():
                    os.chmod(p_cand, 0o600)
            except OSError:
                pass
    return {"ok": True, "inserted": 1, "snap_id": snap_id, "date": civil_date, "observed_at": obs_at}


def load_latest_outdoor_weather_ro(
    live_db_path: Path | str | None,
    *,
    target_date: date,
) -> dict[str, Any] | None:
    """Read latest `city_outdoor` weather snapshot for `target_date` strictly in `mode=ro`."""
    if live_db_path is None:
        return None
    raw_db = Path(str(live_db_path)).expanduser()
    if raw_db.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved = validate_safe_health_db_path(raw_db)
    if resolved.is_symlink() or not resolved.is_file():
        return None
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='outdoor_weather_snapshots'"
        ).fetchone()
        if not exists:
            return None
        row = conn.execute(
            """
            SELECT date, observed_at, city_ru, temperature_c, humidity_pct,
                   pressure_hpa, cloud_cover_pct, is_daylight, source, exposure_precision, ingested_at
            FROM outdoor_weather_snapshots
            WHERE date = ?
            ORDER BY ingested_at DESC, observed_at DESC
            LIMIT 1
            """,
            (target_date.isoformat(),),
        ).fetchone()
        if row is None:
            return None
        return {
            "available": True,
            "date": str(row["date"]),
            "city_ru": str(row["city_ru"]),
            "source": str(row["source"] or "open_meteo"),
            "exposure_precision": str(row["exposure_precision"] or "city_outdoor"),
            "observed_at": str(row["observed_at"]),
            "ingested_at": str(row["ingested_at"]),
            "temperature_c": _safe_float(row["temperature_c"]),
            "humidity_pct": _safe_float(row["humidity_pct"]),
            "pressure_hpa": _safe_float(row["pressure_hpa"]),
            "cloud_cover_pct": _safe_float(row["cloud_cover_pct"]),
            "is_daylight": None if row["is_daylight"] is None else bool(int(row["is_daylight"])),
        }
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def load_synoptic_pressure_episodes_ro(
    live_db_path: Path | str | None, *, days: int = 14, end_date: date | str | None = None,
    drop_threshold_hpa: float = 6.0, rise_threshold_hpa: float = 6.0, min_separation_hours: float = 36.0,
) -> dict[str, Any]:
    """Read `outdoor_weather_snapshots` strictly `mode=ro` and cluster synoptic pressure episodes."""
    empty = {"available": False, "exposure_precision": "city_outdoor", "episodes": [], "episode_count": 0, "not_a_diagnosis": True}
    if live_db_path is None: return empty
    if isinstance(days, bool) or not isinstance(days, int) or not (1 <= days <= 365): raise ValidationError("days must be an integer in 1..365")
    raw_db = Path(str(live_db_path)).expanduser()
    if raw_db.is_symlink(): raise ValidationError("live_db_path must not be a symlink")
    resolved = validate_safe_health_db_path(raw_db)
    if resolved.is_symlink() or not resolved.is_file(): return empty
    ref_end = datetime.now(timezone.utc).date() if end_date is None else (end_date if isinstance(end_date, date) and not isinstance(end_date, datetime) else validate_civil_date_str(str(end_date)))
    start_iso, end_iso = (ref_end - timedelta(days=days - 1)).isoformat(), ref_end.isoformat()
    try:
        from yamir_core.n1_statespace import cluster_synoptic_episodes
    except ImportError:
        core_pkg = Path(__file__).resolve().parent.parent / "packages" / "yamir-core"
        if core_pkg.is_dir() and str(core_pkg) not in sys.path: sys.path.insert(0, str(core_pkg))
        try: from yamir_core.n1_statespace import cluster_synoptic_episodes
        except ImportError: return empty
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='outdoor_weather_snapshots'").fetchone(): return empty
        rows = conn.execute("SELECT date, observed_at, pressure_hpa FROM outdoor_weather_snapshots WHERE date >= ? AND date <= ? ORDER BY observed_at ASC", (start_iso, end_iso)).fetchall()
    except sqlite3.Error: return empty
    finally: conn.close()
    if not rows: return empty
    res = cluster_synoptic_episodes([dict(r) for r in rows], drop_threshold_hpa=drop_threshold_hpa, rise_threshold_hpa=rise_threshold_hpa, min_separation_hours=min_separation_hours)
    return {"available": True, "exposure_precision": "city_outdoor", **res, "not_a_diagnosis": True}


def _load_recent_environment_snapshots(
    live_db_path: Path | str | None,
    *,
    target_date: date,
    window_days: int = DEFAULT_SNAPSHOT_WINDOW_DAYS,
) -> list[dict[str, Any]]:
    if live_db_path is None:
        return []
    resolved = validate_safe_health_db_path(live_db_path)
    if not resolved.is_file():
        return []
    start_iso = (target_date - timedelta(days=max(0, window_days - 1))).isoformat()
    end_iso = target_date.isoformat()

    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='environment_snapshots'"
        ).fetchone()
        if not exists:
            return []
        rows = conn.execute(
            """
            SELECT e.room, e.sensor_kind, e.entity_id, e.value_num, e.value_text,
                   e.unit, e.observed_at, e.source, e.exposure_precision
            FROM environment_snapshots e
            INNER JOIN (
                SELECT room, sensor_kind, entity_id, MAX(observed_at) AS max_obs
                FROM environment_snapshots
                WHERE date >= ? AND date <= ?
                GROUP BY room, sensor_kind, entity_id
            ) latest
              ON e.room = latest.room
             AND e.sensor_kind = latest.sensor_kind
             AND e.entity_id = latest.entity_id
             AND e.observed_at = latest.max_obs
            ORDER BY e.room, e.sensor_kind, e.entity_id
            """,
            (start_iso, end_iso),
        ).fetchall()
        return [dict(row) for row in rows]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def _detect_recent_humidifier_on_ro(
    live_db_path: Path | str | None,
    *,
    target_date: date,
    pm25_observed_at: str | None = None,
    window_minutes: int = 60,
) -> bool:
    """Check in `mode=ro` whether an ultrasonic humidifier (`climate_mode=='on'`) was active near a PM2.5 reading."""
    if live_db_path is None:
        return False
    raw_p = Path(str(live_db_path)).expanduser()
    if raw_p.is_symlink() or not raw_p.is_file():
        return False
    conn = sqlite3.connect(f"{raw_p.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='environment_snapshots'"
        ).fetchone() is None:
            return False
        prev_day = (target_date - timedelta(days=1)).isoformat()
        rows = conn.execute(
            """
            SELECT observed_at, entity_id, value_text
            FROM environment_snapshots
            WHERE date >= ? AND date <= ?
              AND sensor_kind = 'climate_mode'
              AND LOWER(COALESCE(value_text, '')) = 'on'
              AND (LOWER(entity_id) LIKE 'humidifier.%' OR LOWER(entity_id) LIKE '%uvlazhn%')
            ORDER BY observed_at DESC
            LIMIT 120
            """,
            (prev_day, target_date.isoformat()),
        ).fetchall()
        if not rows:
            return False
        if not pm25_observed_at:
            return True
        pm_iso = pm25_observed_at[:-1] + "+00:00" if pm25_observed_at.endswith("Z") else pm25_observed_at
        try:
            pm_dt = datetime.fromisoformat(pm_iso)
            if pm_dt.tzinfo is None:
                pm_dt = pm_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return False
        for r in rows:
            h_raw = str(r["observed_at"] or "")
            h_iso = h_raw[:-1] + "+00:00" if h_raw.endswith("Z") else h_raw
            try:
                h_dt = datetime.fromisoformat(h_iso)
                if h_dt.tzinfo is None:
                    h_dt = h_dt.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            delta_min = (pm_dt - h_dt).total_seconds() / 60.0
            if -15.0 <= delta_min <= float(window_minutes):
                return True
        return False
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def evaluate_environment_context(
    *,
    target_date: str,
    live_db_path: Path | str | None = None,
    ha_base_url: str | None = None,
    ha_token: str | None = None,
    entity_specs: Sequence[Mapping[str, Any]] | None = None,
    outdoor_context: Mapping[str, Any] | None = None,
    now_local_hour: int | None = None,
    now_local_date: date | None = None,
    tz_offset_minutes: int = 180,
    opener: Any | None = None,
    persist_polled: bool = False,
) -> dict[str, Any]:
    """Build honest Yamir World snapshot combining HA room sensors, outdoor context, and C1-C2 cues."""
    ref_date = validate_civil_date_str(target_date)
    local_now = datetime.now(timezone(timedelta(minutes=tz_offset_minutes)))
    today_local = now_local_date or local_now.date()
    is_historical_query = ref_date < today_local

    ha_status = "historical_snapshot_only" if is_historical_query else "not_configured"
    poll_errors: list[str] = []
    live_readings: list[dict[str, Any]] = []

    if not is_historical_query and ha_base_url and ha_token and entity_specs:
        polled = poll_ha_allowlisted_sensors(
            ha_base_url=ha_base_url,
            ha_token=ha_token,
            entity_specs=entity_specs,
            opener=opener,
        )
        ha_status = polled["ha_status"]
        poll_errors = polled["errors"]
        live_readings = polled["readings"]
        if persist_polled and live_readings and live_db_path is not None:
            record_environment_readings(
                live_db_path,
                live_readings,
                tz_offset_minutes=tz_offset_minutes,
            )

    stored_readings = _load_recent_environment_snapshots(live_db_path, target_date=ref_date)
    merged_map: dict[tuple[str, str, str], dict[str, Any]] = {}
    for item in stored_readings:
        key = (str(item["room"]), str(item["sensor_kind"]), str(item["entity_id"]))
        merged_map[key] = dict(item)
    for item in live_readings:
        key = (str(item["room"]), str(item["sensor_kind"]), str(item["entity_id"]))
        merged_map[key] = dict(item)

    readings = sorted(
        merged_map.values(),
        key=lambda r: (str(r["room"]), str(r["sensor_kind"]), str(r["entity_id"])),
    )

    by_room: dict[str, dict[str, Any]] = {}
    for item in readings:
        room = str(item["room"])
        kind = str(item["sensor_kind"])
        room_bucket = by_room.setdefault(room, {})
        entry = {
            "entity_id": item["entity_id"],
            "value_num": item.get("value_num"),
            "value_text": item.get("value_text"),
            "unit": item.get("unit", ""),
            "observed_at": item.get("observed_at"),
            "exposure_precision": item.get("exposure_precision", "room_sensor"),
        }
        # Preserve deterministic first-by-entity_id primary slot AND full list under `sensors`
        if kind not in room_bucket:
            room_bucket[kind] = entry
        room_bucket.setdefault("sensors", []).append({"sensor_kind": kind, **entry})

    local_hour = int(now_local_hour) if now_local_hour is not None else local_now.hour

    observations: list[dict[str, Any]] = []
    suggested_scenes: list[dict[str, Any]] = []
    seen_scenes: set[str] = set()

    active_allowed_scenes, _, active_scene_descs = _active_ha_scenes()

    def _suggest_scene(intent_id: str, reason: str, evidence_level: str = "C2") -> None:
        if is_historical_query:
            return
        if intent_id not in active_allowed_scenes or intent_id in seen_scenes:
            return
        seen_scenes.add(intent_id)
        suggested_scenes.append(
            {
                "intent_id": intent_id,
                "description": active_scene_descs.get(intent_id, intent_id),
                "reason": reason,
                "evidence_level": evidence_level,
                "requires_r2_confirmation": True,
            }
        )

    humidifier_active_now = any(
        str(((metrics.get("climate_mode") or {}).get("value_text") or "")).lower() == "on"
        and (
            "humidifier" in str((metrics.get("climate_mode") or {}).get("entity_id") or "").lower()
            or "uvlazhn" in str((metrics.get("climate_mode") or {}).get("entity_id") or "").lower()
        )
        for metrics in by_room.values()
    )
    pm25_humidifier_artifact = False

    for room, metrics in by_room.items():
        temp = _safe_float((metrics.get("temperature") or {}).get("value_num"))
        hum = _safe_float((metrics.get("humidity") or {}).get("value_num"))
        co2 = _safe_float((metrics.get("co2") or {}).get("value_num"))
        pm25_entry = metrics.get("pm25")
        pm25 = _safe_float((pm25_entry or {}).get("value_num"))
        if pm25 is not None and pm25 >= 20.0 and isinstance(pm25_entry, dict):
            is_art = humidifier_active_now or _detect_recent_humidifier_on_ro(
                live_db_path,
                target_date=ref_date,
                pm25_observed_at=str(pm25_entry.get("observed_at") or "") or None,
                window_minutes=60,
            )
            if is_art:
                pm25_entry["humidifier_artifact_likely"] = True
                pm25_humidifier_artifact = True
        lux = _safe_float((metrics.get("illuminance") or {}).get("value_num"))
        kelvin = _safe_float((metrics.get("color_temp_kelvin") or {}).get("value_num"))
        light_state = str((metrics.get("light_state") or {}).get("value_text") or "").lower()

        if co2 is not None and co2 >= 1000.0:
            observations.append(
                {
                    "room": room,
                    "signal": "elevated_co2",
                    "evidence_level": "C2",
                    "text": (
                        f"В комнате «{room}» повышен CO₂ ({co2:.0f} ppm). "
                        f"Душный воздух часто совпадает со снижением концентрации и тяжестью при пробуждении."
                    ),
                }
            )
            _suggest_scene(
                "bedroom_presleep"
                if (room == "bedroom" and local_hour >= 20)
                else ("recovery_pause" if "recovery_pause" in active_allowed_scenes else "air_refresh"),
                f"Повышен CO₂ в комнате «{room}» ({co2:.0f} ppm)",
            )

        if room == "bedroom" and temp is not None and temp >= 22.5 and local_hour >= 20:
            observations.append(
                {
                    "room": room,
                    "signal": "warm_bedroom_evening",
                    "evidence_level": "C2",
                    "text": (
                        f"В спальне {temp:.1f} °C вечером — заметно теплее типичного комфортного диапазона для засыпания (18–20 °C)."
                    ),
                }
            )
            _suggest_scene("bedroom_presleep", f"Температура в спальне {temp:.1f} °C перед сном")

        if hum is not None and hum < 35.0:
            observations.append(
                {
                    "room": room,
                    "signal": "dry_air",
                    "evidence_level": "C2",
                    "text": f"В комнате «{room}» сухой воздух ({hum:.0f}%).",
                }
            )
            _suggest_scene("humidity_on", f"Низкая влажность ({hum:.0f}%) в комнате «{room}»")

        if local_hour >= 21 and (
            (kelvin is not None and kelvin >= 3500.0)
            or (lux is not None and lux >= 80.0)
            or (light_state == "on" and kelvin is None and lux is None and room == "bedroom")
        ):
            detail = (
                f"холодный свет {kelvin:.0f} K"
                if kelvin is not None and kelvin >= 3500.0
                else (f"яркость {lux:.0f} lx" if lux is not None else "включённый основной свет")
            )
            observations.append(
                {
                    "room": room,
                    "signal": "late_evening_bright_light",
                    "evidence_level": "C2",
                    "text": f"После 21:00 в комнате «{room}» зафиксирован {detail}.",
                }
            )
            _suggest_scene("evening_circadian", f"Вечерний свет ({detail}) в комнате «{room}»")

    eff_outdoor: Mapping[str, Any] | None = outdoor_context
    if eff_outdoor is None and live_db_path is not None:
        eff_outdoor = load_latest_outdoor_weather_ro(live_db_path, target_date=ref_date)

    caveats = [
        "Средовые подсказки Ямира носят наблюдательный характер (C1–C2) и не являются медицинским диагнозом.",
        "Физические сцены Home Assistant никогда не запускаются молча — требуется явное R2-подтверждение владельца.",
    ]
    if eff_outdoor and eff_outdoor.get("available"):
        caveats.append(
            "Погодный контекст имеет точность city_outdoor и не приравнивается к микроклимату внутри помещения."
        )
    if pm25_humidifier_artifact:
        caveats.append(
            "Пик PM2.5 совпал с работой ультразвукового увлажнителя — вероятный оптический артефакт водяного/солевого тумана, не уличное загрязнение."
        )
    if ha_status == "not_configured" and not readings:
        caveats.append(
            "Датчики Home Assistant пока не подключены (ждут запуска 24/7 мини-ПК и YAMIR_HA_ENTITIES_JSON)."
        )
    elif ha_status == "unreachable":
        caveats.append("Home Assistant временно недоступен; показаны последние сохранённые снимки среды, если они есть.")
    elif is_historical_query:
        caveats.append("Запрошена историческая дата: живые датчики не опрашивались, показаны только сохранённые снимки.")

    co2_summary = _summarize_co2_ro(live_db_path, ref_date=ref_date, live_readings=live_readings, merged_readings=readings, tz_offset_minutes=tz_offset_minutes)
    return {
        "target_date": ref_date.isoformat(),
        "generated_at": utc_now_iso(),
        "ha_status": ha_status,
        "poll_errors": poll_errors,
        "rooms": by_room,
        "co2_summary": co2_summary,
        "readings_count": len(readings),
        "humidifier_active": humidifier_active_now,
        "pm25_humidifier_artifact_likely": pm25_humidifier_artifact,
        "outdoor": dict(eff_outdoor) if isinstance(eff_outdoor, Mapping) else {"available": False},
        "observations": observations,
        "suggested_scenes": suggested_scenes,
        "allowed_scenes": sorted(active_allowed_scenes),
        "not_a_diagnosis": True,
        "caveats": caveats,
    }


get_environment_context = evaluate_environment_context


def resolve_ha_scene_entity(
    intent_id: str,
    *,
    script_prefix: str = "home_",
    use_canonical_scripts: bool = True,
) -> str:
    """Resolve an allowlisted intent_id to its canonical `script.home_*` entity_id."""
    clean_intent = str(intent_id or "").strip().lower()
    active_allowed, active_scripts, _ = _active_ha_scenes()
    if clean_intent not in active_allowed:
        raise ValidationError(f"Scene intent is not in ALLOWED_HA_SCENES: {intent_id!r}")
    valid_prefix = validate_ha_script_prefix(script_prefix)
    if use_canonical_scripts and valid_prefix == "home_":
        if CANONICAL_HOME_INTENT_SCRIPTS is _INITIAL_CANONICAL_SCRIPTS:
            return resolve_ha_scene_script(clean_intent)
        entity = active_scripts.get(clean_intent) or f"script.{valid_prefix}{clean_intent}"
        return validate_ha_scene_script_entity(entity, slug=clean_intent)
    return validate_ha_scene_script_entity(f"script.{valid_prefix}{clean_intent}", slug=clean_intent)


def execute_ha_scene(
    *,
    ha_base_url: str,
    ha_token: str | None,
    intent_id: str,
    script_prefix: str = "home_",
    use_canonical_scripts: bool = True,
    opener: Any | None = None,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Execute one strictly allowlisted Home Assistant script after R2 owner confirmation."""
    clean_intent = str(intent_id or "").strip().lower()
    entity_id = resolve_ha_scene_entity(
        clean_intent,
        script_prefix=script_prefix,
        use_canonical_scripts=use_canonical_scripts,
    )

    validated_url = validate_ha_base_url(ha_base_url)
    validated_token = validate_ha_token(ha_token)
    if not validated_token:
        raise ValidationError("HA_TOKEN is not configured; cannot execute Home Assistant scene")

    body = json.dumps({"entity_id": entity_id}, ensure_ascii=False).encode("utf-8")
    req = Request(
        f"{validated_url}/api/services/script/turn_on",
        data=body,
        headers={
            "Authorization": f"Bearer {validated_token}",
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "no-store",
        },
        method="POST",
    )
    http_opener = opener if opener is not None else build_opener(_NoRedirect())
    try:
        with http_opener.open(req, timeout=timeout) as resp:
            status = int(resp.status)
            _read_bounded_response(resp)
    except HTTPError as exc:
        raise RuntimeError(f"Home Assistant rejected scene execution (HTTP {exc.code})") from exc
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        raise RuntimeError(f"Home Assistant unreachable during scene execution ({type(exc).__name__})") from exc

    if not (200 <= status < 300):
        raise RuntimeError(f"Home Assistant returned unexpected HTTP {status}")

    return {
        "executed": True,
        "intent_id": clean_intent,
        "entity_id": entity_id,
        "http_status": status,
        "executed_at": utc_now_iso(),
    }
