"""Pure stdlib YAMIR Activity Pulse (`yamir_activity_log`) & Owner Preferences (`yamir_user_prefs`).

Design & security invariants (YAMIR 2.0, Slice Y2.1):
- Zero third-party dependencies, 0 LLM tokens.
- Read-only helpers strictly open SQLite with `mode=ro` + `PRAGMA query_only=ON`.
- Write helpers use atomic `BEGIN IMMEDIATE` transactions, reject symlinks, validate safe DB roots,
  and enforce `0600` permissions.
- Anti-Silent UI contract: every background cycle (`radar_fetch`, `radar_translate`,
  `radar_deep_digest`, `day_synthesis`, `outdoor_weather`, `withings_sync`, `ha_env`,
  `calendar_sync`) records a concise, Zero-PHI operational pulse entry so the user always knows
  whether background updates actually ran.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import re
import sqlite3
from pathlib import Path
from typing import Any, Mapping, Sequence

from .muse_tracker import _ensure_private_dir
from .types import ValidationError, utc_now_iso
from .yamir_ingest import _chmod_0600_best_effort
from .yamir_probe import (
    ALLOWED_CONTEXT_TAGS,
    detect_text_red_flags,
    validate_safe_health_db_path,
)
from .yamir_runtime_config import get_yamir_host_profile
try:
    from .yamir_units import LAB_UNIT_SYSTEMS, UNIT_SYSTEMS
except ImportError:  # pragma: no cover
    UNIT_SYSTEMS = frozenset({"metric", "imperial"})
    LAB_UNIT_SYSTEMS = frozenset({"si", "conventional"})

ACTIVITY_EVENT_KINDS: frozenset[str] = frozenset(
    {
        "radar_fetch",
        "radar_translate",
        "radar_deep_digest",
        "day_synthesis",
        "outdoor_weather",
        "withings_sync",
        "ha_env",
        "calendar_sync",
    }
)
ACTIVITY_STATUSES: frozenset[str] = frozenset({"ok", "partial", "skipped", "error"})
FOCUS_WIDGET_MODES: frozenset[str] = frozenset(
    {"body_scale", "recovery_steps", "custom", "sleep", "steps", "hrv", "rhr", "resting_hr", "home_env"}
)
FOCUS_METRIC_KEYS: frozenset[str] = frozenset(
    {"weight", "sleep", "steps", "resting_hr", "hrv", "blood_pressure", "home_env"}
)
UI_THEMES: frozenset[str] = frozenset({"light", "dark"})
UI_INKS: frozenset[str] = frozenset({"mist", "polar", "ice", "lily", "amethyst", "graphite"})
UI_ACCENTS: frozenset[str] = frozenset({"cobalt", "iris", "clay"})
DEFAULT_NOTIF_CHANNELS: frozenset[str] = frozenset({"push", "telegram", "voice"})
QUICK_TAG_GROUPS: frozenset[str] = frozenset({"work", "body", "state", "custom"})

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_CUSTOM_TAG_RE = re.compile(r"^custom:[a-z0-9_-]{2,24}$")
_SAFE_DEEP_LINK_RE = re.compile(r"^yamir://[a-z0-9/_?=&.-]{1,120}$")

DEFAULT_QUICK_TAGS: tuple[dict[str, str], ...] = (
    {"key": "work_task", "label_ru": "Рабочая задача", "group": "work"},
    {"key": "focus", "label_ru": "Фокус", "group": "work"},
    {"key": "meeting", "label_ru": "Встреча", "group": "work"},
    {"key": "call", "label_ru": "Созвон", "group": "work"},
    {"key": "interruption", "label_ru": "Кто-то пришёл", "group": "work"},
    {"key": "break", "label_ru": "Перерыв", "group": "work"},
    {"key": "coffee", "label_ru": "Кофе", "group": "body"},
    {"key": "meal", "label_ru": "Еда", "group": "body"},
    {"key": "walk", "label_ru": "Прогулка", "group": "body"},
    {"key": "fatigue", "label_ru": "Усталость", "group": "state"},
    {"key": "tension", "label_ru": "Напряжённость", "group": "state"},
)

EVENT_KIND_TO_TAB: dict[str, str] = {
    "radar_fetch": "lab",
    "radar_translate": "lab",
    "radar_deep_digest": "lab",
    "day_synthesis": "timeline",
    "outdoor_weather": "today",
    "withings_sync": "today",
    "ha_env": "today",
    "calendar_sync": "me",
}


def default_yamir_user_prefs() -> dict[str, Any]:
    """Return canonical default preferences for YAMIR 2.0 (owner-approved 2026-12-13)."""
    prof = get_yamir_host_profile()
    return {
        "locale": "ru",
        "city_ru": prof.default_city_ru,
        "lat": float(prof.default_lat),
        "lon": float(prof.default_lon),
        "unit_system": "metric",
        "lab_unit_system": "si",
        "today_focus_widget": "body_scale",
        "today_focus_key": "weight",
        "today_focus_metrics": ["weight", "sleep", "steps", "resting_hr"],
        "today_short_metrics": ["resting_hr", "steps", "home_env"],
        "quick_tags": [dict(t) for t in DEFAULT_QUICK_TAGS],
        "favorite_tag_keys": ["focus", "coffee", "walk", "fatigue", "meeting", "break"],
        "ui_look": {
            "theme": "light",
            "ink": "mist",
            "sign": 0,
            "accent": "cobalt",
        },
        "doctor_questions": [],
        "goals": {
            "target_weight_kg": 78.0,
            "target_wake_local": "07:30",
            "target_bedtime_local": "23:30",
        },
        "notifications": {
            "radar_ready_push": True,
            "day_synthesis_push": True,
            "day_synthesis_time": "08:45",
            "evening_reminder_time": "19:30",
            "radar_auto_zdr_enabled": True,
            "radar_auto_zdr_cap_per_run": 5,
            "default_channel": "push",
            "quiet_start": "22:30",
            "quiet_end": "06:00",
            "max_pushes_per_day": 3,
            "unrestricted_pushes": False,
        },
        "updated_at": None,
    }


_HTML_TAG_RE = re.compile(r"<[^>]+>")
_BIDI_RE = re.compile(r"[\u202a-\u202e\u2066-\u2069]")
MAX_ACK_EVENT_IDS = 100


def validate_no_symlink_health_db_path(live_db_path: Path | str) -> Path:
    """Validate safe health DB path AND strictly reject symlinks before any read/write/chmod."""
    raw = Path(str(live_db_path)).expanduser()
    if raw.is_symlink():
        raise ValidationError("Health DB path must not be a symlink")
    resolved = validate_safe_health_db_path(raw)
    if resolved.is_symlink():
        raise ValidationError("Health DB path must not be a symlink")
    return resolved


def _clean_text(raw: Any, *, max_len: int = 240) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = _HTML_TAG_RE.sub("", raw)
    cleaned = _BIDI_RE.sub("", cleaned)
    return _CTRL_RE.sub("", cleaned).strip()[:max_len]


def _safe_finite_float(raw: Any) -> float | None:
    if isinstance(raw, bool) or raw is None or raw == "":
        return None
    try:
        v = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) else None


def _open_ro(live_db_path: Path | str | None) -> sqlite3.Connection | None:
    if live_db_path is None:
        return None
    resolved = validate_no_symlink_health_db_path(live_db_path)
    if not resolved.is_file():
        return None
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
    except Exception:
        conn.close()
        raise
    return conn


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (name,),
        ).fetchone()
        is not None
    )


def ensure_activity_and_prefs_schema(conn: sqlite3.Connection) -> None:
    """Create `yamir_activity_log` and `yamir_user_prefs` tables idempotently."""
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS yamir_activity_log (
            event_id TEXT PRIMARY KEY,
            event_kind TEXT NOT NULL,
            status TEXT NOT NULL,
            title_ru TEXT NOT NULL,
            detail_ru TEXT,
            count_new INTEGER NOT NULL DEFAULT 0,
            deep_link TEXT,
            acknowledged_at TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_yal_created ON yamir_activity_log(created_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_yal_kind_ack ON yamir_activity_log(event_kind, acknowledged_at, created_at DESC)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS yamir_user_prefs (
            profile_id TEXT PRIMARY KEY,
            prefs_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )


def log_yamir_activity(
    live_db_path: Path | str,
    *,
    event_kind: str,
    status: str,
    title_ru: str,
    detail_ru: str | None = None,
    count_new: int = 0,
    deep_link: str | None = None,
    event_id: str | None = None,
    created_at: str | None = None,
) -> dict[str, Any]:
    """Persist one Zero-PHI operational pulse event into `yamir_activity_log`."""
    kind = str(event_kind or "").strip().lower()
    if kind not in ACTIVITY_EVENT_KINDS:
        raise ValidationError(f"Unsupported activity event_kind: {kind!r}")
    st = str(status or "ok").strip().lower()
    if st not in ACTIVITY_STATUSES:
        raise ValidationError(f"Unsupported activity status: {st!r}")
    clean_title = _clean_text(title_ru, max_len=200)
    if not clean_title:
        raise ValidationError("title_ru is required for yamir_activity_log")
    clean_detail = _clean_text(detail_ru or "", max_len=300) or None

    clean_link: str | None = None
    if deep_link is not None and str(deep_link).strip():
        cand = str(deep_link).strip()
        if not _SAFE_DEEP_LINK_RE.fullmatch(cand):
            raise ValidationError(f"Invalid deep_link format: {cand!r}")
        clean_link = cand

    cnt = max(0, int(count_new or 0))
    now_iso = str(created_at).strip() if created_at and str(created_at).strip() else utc_now_iso()
    eid = ""
    if event_id and str(event_id).strip():
        eid = re.sub(r"[^A-Za-z0-9:._-]", "", str(event_id).strip())[:64]
    if not eid:
        eid = "act-" + hashlib.sha256(f"{kind}|{st}|{clean_title}|{now_iso}".encode("utf-8")).hexdigest()[:16]

    resolved = validate_no_symlink_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    try:
        ensure_activity_and_prefs_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT OR REPLACE INTO yamir_activity_log (
                event_id, event_kind, status, title_ru, detail_ru,
                count_new, deep_link, acknowledged_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?)
            """,
            (eid, kind, st, clean_title, clean_detail, cnt, clean_link, now_iso),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved)
        conn.close()
    _chmod_0600_best_effort(resolved)

    return {
        "ok": True,
        "event_id": eid,
        "event_kind": kind,
        "status": st,
        "title_ru": clean_title,
        "detail_ru": clean_detail,
        "count_new": cnt,
        "deep_link": clean_link,
        "created_at": now_iso,
    }


def _query_recent_activity_rows(
    conn: sqlite3.Connection,
    *,
    since_iso: str,
    limit: int = 25,
    event_kinds: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    lim = max(1, min(int(limit), 100))
    params: list[Any] = [since_iso]
    kind_clause = ""
    if event_kinds:
        clean_kinds = [str(k).strip().lower() for k in event_kinds if str(k).strip().lower() in ACTIVITY_EVENT_KINDS]
        if not clean_kinds:
            return []
        placeholders = ",".join("?" for _ in clean_kinds)
        kind_clause = f" AND event_kind IN ({placeholders})"
        params.extend(clean_kinds)
    params.append(lim)

    rows = conn.execute(
        f"""
        SELECT event_id, event_kind, status, title_ru, detail_ru,
               count_new, deep_link, acknowledged_at, created_at
        FROM yamir_activity_log
        WHERE created_at >= ?{kind_clause}
        ORDER BY created_at DESC
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [
        {
            "event_id": str(r["event_id"]),
            "event_kind": str(r["event_kind"]),
            "tab": EVENT_KIND_TO_TAB.get(str(r["event_kind"]), "today"),
            "status": str(r["status"]),
            "title_ru": str(r["title_ru"]),
            "detail_ru": str(r["detail_ru"]) if r["detail_ru"] else None,
            "count_new": int(r["count_new"] or 0),
            "deep_link": str(r["deep_link"]) if r["deep_link"] else None,
            "acknowledged": r["acknowledged_at"] is not None,
            "acknowledged_at": str(r["acknowledged_at"]) if r["acknowledged_at"] else None,
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]


def list_recent_activity_ro(
    live_db_path: Path | str | None,
    *,
    hours: int = 72,
    limit: int = 25,
    event_kinds: Sequence[str] | None = None,
    now_utc: datetime | None = None,
) -> list[dict[str, Any]]:
    """Read recent YAMIR operational pulse events strictly in `mode=ro`."""
    conn = _open_ro(live_db_path)
    if conn is None:
        return []
    try:
        if not _table_exists(conn, "yamir_activity_log"):
            return []
        eff_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        since_iso = (eff_now - timedelta(hours=max(1, min(int(hours), 720)))).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return _query_recent_activity_rows(conn, since_iso=since_iso, limit=limit, event_kinds=event_kinds)
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def get_activity_pulse_summary_ro(
    live_db_path: Path | str | None,
    *,
    hours: int = 72,
    limit: int = 12,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Assemble Anti-Silent UI pulse summary for Today, Lab, and Timeline."""
    events: list[dict[str, Any]] = []
    unack_by_tab: dict[str, int] = {"today": 0, "timeline": 0, "lab": 0, "me": 0}
    unack_total = 0
    latest_by_kind: dict[str, dict[str, Any]] = {}
    important_kinds = ("radar_translate", "radar_deep_digest", "day_synthesis", "radar_fetch")

    # Dedicated indexed query for unacknowledged important updates so hourly env/weather events never evict tab badges
    top_unack: dict[str, Any] | None = None
    eff_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    since_iso = (eff_now - timedelta(hours=max(1, min(int(hours), 720)))).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    conn = _open_ro(live_db_path)
    if conn is not None:
        try:
            if _table_exists(conn, "yamir_activity_log"):
                events = _query_recent_activity_rows(conn, since_iso=since_iso, limit=limit)
                for ev in events:
                    kind = ev["event_kind"]
                    if kind not in latest_by_kind:
                        latest_by_kind[kind] = ev

                ph = ",".join("?" for _ in important_kinds)
                rows = conn.execute(
                    f"""
                    SELECT event_kind, COUNT(*) AS cnt
                    FROM yamir_activity_log
                    WHERE acknowledged_at IS NULL
                      AND created_at >= ?
                      AND event_kind IN ({ph})
                    GROUP BY event_kind
                    """,
                    [since_iso, *important_kinds],
                ).fetchall()
                for r in rows:
                    k = str(r["event_kind"])
                    c = int(r["cnt"] or 0)
                    unack_total += c
                    tab = EVENT_KIND_TO_TAB.get(k, "today")
                    if tab in unack_by_tab:
                        unack_by_tab[tab] += c
                top_row = conn.execute(
                    f"""
                    SELECT title_ru, deep_link
                    FROM yamir_activity_log
                    WHERE acknowledged_at IS NULL
                      AND created_at >= ?
                      AND event_kind IN ({ph})
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    [since_iso, *important_kinds],
                ).fetchone()
                if top_row is not None:
                    top_unack = {
                        "title_ru": str(top_row["title_ru"] or ""),
                        "deep_link": str(top_row["deep_link"]) if top_row["deep_link"] else None,
                    }
        except sqlite3.Error:
            pass
        finally:
            conn.close()

    headline_ru: str | None = None
    highlight_link: str | None = None
    if top_unack is not None:
        headline_ru = top_unack["title_ru"]
        highlight_link = top_unack["deep_link"]
    elif events:
        headline_ru = events[0]["title_ru"]
        highlight_link = events[0]["deep_link"]

    return {
        "has_updates": unack_total > 0,
        "unacknowledged_total": unack_total,
        "unacknowledged_by_tab": unack_by_tab,
        "headline_ru": headline_ru,
        "highlight_deep_link": highlight_link,
        "latest_by_kind": latest_by_kind,
        "recent_events": events,
    }


def acknowledge_activity(
    live_db_path: Path | str,
    *,
    event_ids: Sequence[str] | None = None,
    event_kinds: Sequence[str] | None = None,
    tab: str | None = None,
) -> dict[str, Any]:
    """Mark activity pulse events as seen/acknowledged so tab badges clear cleanly."""
    resolved = validate_no_symlink_health_db_path(live_db_path)
    if not resolved.is_file():
        return {"ok": True, "acknowledged_count": 0}

    now_iso = utc_now_iso()
    target_kinds: set[str] = set()
    if event_kinds is not None:
        if not isinstance(event_kinds, (list, tuple)):
            raise ValidationError("event_kinds must be a list of strings")
        for k in event_kinds[:32]:
            ks = str(k or "").strip().lower()
            if ks in ACTIVITY_EVENT_KINDS:
                target_kinds.add(ks)
    if tab is not None:
        if not isinstance(tab, str):
            raise ValidationError("tab must be a string")
        t_low = tab.strip().lower()
        if t_low in ("today", "timeline", "lab", "me"):
            for k, mapped_tab in EVENT_KIND_TO_TAB.items():
                if mapped_tab == t_low:
                    target_kinds.add(k)

    clean_ids: list[str] = []
    if event_ids is not None:
        if not isinstance(event_ids, (list, tuple)):
            raise ValidationError("event_ids must be a list of strings")
        if len(event_ids) > MAX_ACK_EVENT_IDS:
            raise ValidationError(f"At most {MAX_ACK_EVENT_IDS} event_ids per acknowledge call")
        clean_ids = [
            str(eid).strip()[:64]
            for eid in event_ids
            if isinstance(eid, str) and str(eid).strip()
        ]
    if not clean_ids and not target_kinds:
        raise ValidationError("Provide event_ids, event_kinds, or tab to acknowledge")

    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    updated = 0
    try:
        ensure_activity_and_prefs_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        if clean_ids:
            ph = ",".join("?" for _ in clean_ids)
            cur = conn.execute(
                f"UPDATE yamir_activity_log SET acknowledged_at = ? WHERE acknowledged_at IS NULL AND event_id IN ({ph})",
                [now_iso, *clean_ids],
            )
            updated += int(cur.rowcount or 0)
        if target_kinds:
            sorted_k = sorted(target_kinds)
            ph = ",".join("?" for _ in sorted_k)
            cur = conn.execute(
                f"UPDATE yamir_activity_log SET acknowledged_at = ? WHERE acknowledged_at IS NULL AND event_kind IN ({ph})",
                [now_iso, *sorted_k],
            )
            updated += int(cur.rowcount or 0)
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved)
        conn.close()
    _chmod_0600_best_effort(resolved)
    return {"ok": True, "acknowledged_count": updated, "acknowledged_at": now_iso}


def _validate_and_merge_prefs(base: dict[str, Any], patch: Mapping[str, Any]) -> dict[str, Any]:
    out = json.loads(json.dumps(base, ensure_ascii=False))

    if "locale" in patch and patch["locale"] is not None:
        if not isinstance(patch["locale"], str) or patch["locale"].strip().lower() not in ("ru", "en"):
            raise ValidationError("locale must be 'ru' or 'en'")
        out["locale"] = patch["locale"].strip().lower()

    if "city_ru" in patch and patch["city_ru"] is not None:
        city = _clean_text(patch["city_ru"], max_len=60)
        if not city:
            raise ValidationError("city_ru must be a non-empty string")
        if detect_text_red_flags(city):
            raise ValidationError("city_ru contains disallowed text")
        out["city_ru"] = city

    if "lat" in patch and patch["lat"] is not None:
        lat = _safe_finite_float(patch["lat"])
        if lat is None or not (-66.0 <= lat <= 66.0):
            raise ValidationError("lat must be between -66 and 66")
        out["lat"] = round(lat, 4)

    if "lon" in patch and patch["lon"] is not None:
        lon = _safe_finite_float(patch["lon"])
        if lon is None or not (-180.0 <= lon <= 180.0):
            raise ValidationError("lon must be between -180 and 180")
        out["lon"] = round(lon, 4)

    if "unit_system" in patch and patch["unit_system"] is not None:
        if not isinstance(patch["unit_system"], str) or patch["unit_system"].strip().lower() not in UNIT_SYSTEMS:
            raise ValidationError(f"unit_system must be one of {sorted(UNIT_SYSTEMS)}")
        out["unit_system"] = patch["unit_system"].strip().lower()

    if "lab_unit_system" in patch and patch["lab_unit_system"] is not None:
        if not isinstance(patch["lab_unit_system"], str) or patch["lab_unit_system"].strip().lower() not in LAB_UNIT_SYSTEMS:
            raise ValidationError(f"lab_unit_system must be one of {sorted(LAB_UNIT_SYSTEMS)}")
        out["lab_unit_system"] = patch["lab_unit_system"].strip().lower()

    if "today_focus_widget" in patch and patch["today_focus_widget"] is not None:
        mode = str(patch["today_focus_widget"]).strip().lower()
        if mode not in FOCUS_WIDGET_MODES:
            raise ValidationError(f"today_focus_widget must be one of {sorted(FOCUS_WIDGET_MODES)}")
        out["today_focus_widget"] = mode
        _widget_to_key = {
            "body_scale": "weight",
            "sleep": "sleep",
            "steps": "steps",
            "hrv": "hrv",
            "rhr": "resting_hr",
            "resting_hr": "resting_hr",
            "home_env": "home_env",
        }
        if mode in _widget_to_key and "today_focus_key" not in patch:
            out["today_focus_key"] = _widget_to_key[mode]

    if "today_focus_key" in patch and patch["today_focus_key"] is not None:
        fkey = str(patch["today_focus_key"]).strip().lower()
        if fkey == "rhr":
            fkey = "resting_hr"
        if fkey == "temp":
            fkey = "home_env"
        if fkey not in FOCUS_METRIC_KEYS:
            raise ValidationError(f"today_focus_key must be one of {sorted(FOCUS_METRIC_KEYS)}")
        out["today_focus_key"] = fkey

    if "today_short_metrics" in patch and patch["today_short_metrics"] is not None:
        raw_short = patch["today_short_metrics"]
        if not isinstance(raw_short, list) or len(raw_short) > 3:
            raise ValidationError("today_short_metrics must be a list of up to 3 keys")
        seen_s: list[str] = []
        for item in raw_short:
            k = str(item or "").strip().lower()
            if k == "rhr":
                k = "resting_hr"
            if k == "temp":
                k = "home_env"
            if k not in FOCUS_METRIC_KEYS:
                raise ValidationError(f"Unsupported short metric key: {k!r}")
            if k not in seen_s:
                seen_s.append(k)
        out["today_short_metrics"] = seen_s

    if "today_focus_metrics" in patch and patch["today_focus_metrics"] is not None:
        raw_m = patch["today_focus_metrics"]
        if not isinstance(raw_m, list) or not raw_m or len(raw_m) > 6:
            raise ValidationError("today_focus_metrics must be a non-empty list of up to 6 keys")
        seen_m: list[str] = []
        for item in raw_m:
            k = str(item or "").strip().lower()
            if k not in FOCUS_METRIC_KEYS:
                raise ValidationError(f"Unsupported focus metric key: {k!r}")
            if k not in seen_m:
                seen_m.append(k)
        out["today_focus_metrics"] = seen_m

    if "quick_tags" in patch and patch["quick_tags"] is not None:
        raw_tags = patch["quick_tags"]
        if not isinstance(raw_tags, list) or not raw_tags or len(raw_tags) > 20:
            raise ValidationError("quick_tags must be a non-empty list of up to 20 tags")
        normalized_tags: list[dict[str, str]] = []
        seen_keys: set[str] = set()
        custom_count = 0
        for entry in raw_tags:
            if not isinstance(entry, Mapping):
                raise ValidationError("Each quick_tag must be an object with key and label_ru")
            tkey = str(entry.get("key") or "").strip().lower()
            label = _clean_text(entry.get("label_ru") or "", max_len=36)
            grp = str(entry.get("group") or "custom").strip().lower()
            if grp not in QUICK_TAG_GROUPS:
                grp = "custom"
            if not label:
                raise ValidationError(f"quick_tag {tkey!r} requires non-empty label_ru")
            if detect_text_red_flags(label):
                raise ValidationError("quick_tag label_ru rejected by safety guard")
            if tkey in ALLOWED_CONTEXT_TAGS:
                pass
            elif _CUSTOM_TAG_RE.fullmatch(tkey):
                custom_count += 1
                if custom_count > 8:
                    raise ValidationError("At most 8 custom quick_tags are allowed")
            else:
                raise ValidationError(f"Invalid quick_tag key: {tkey!r}")
            if tkey not in seen_keys:
                seen_keys.add(tkey)
                normalized_tags.append({"key": tkey, "label_ru": label, "group": grp})
        out["quick_tags"] = normalized_tags

    if "favorite_tag_keys" in patch and patch["favorite_tag_keys"] is not None:
        raw_fav = patch["favorite_tag_keys"]
        if not isinstance(raw_fav, list) or not (3 <= len(raw_fav) <= 6):
            raise ValidationError("favorite_tag_keys must contain between 3 and 6 tag keys")
        valid_tag_pool = set(ALLOWED_CONTEXT_TAGS) | {
            str(t.get("key") or "").strip().lower() for t in (out.get("quick_tags") or []) if isinstance(t, Mapping)
        }
        seen_fav: list[str] = []
        for item in raw_fav:
            fk = str(item or "").strip().lower()
            if fk not in valid_tag_pool and not _CUSTOM_TAG_RE.fullmatch(fk):
                raise ValidationError(f"Unsupported favorite tag key: {fk!r}")
            if fk not in seen_fav:
                seen_fav.append(fk)
        if len(seen_fav) < 3:
            raise ValidationError("favorite_tag_keys must contain at least 3 distinct keys")
        out["favorite_tag_keys"] = seen_fav[:6]

    if "ui_look" in patch and patch["ui_look"] is not None:
        l_patch = patch["ui_look"]
        if not isinstance(l_patch, Mapping):
            raise ValidationError("ui_look must be a JSON object")
        look = dict(out.get("ui_look") or {"theme": "light", "ink": "mist", "sign": 0, "accent": "cobalt"})
        if "theme" in l_patch and l_patch["theme"] is not None:
            th = str(l_patch["theme"]).strip().lower()
            if th not in UI_THEMES:
                raise ValidationError("ui_look.theme must be light or dark")
            look["theme"] = th
        if "ink" in l_patch and l_patch["ink"] is not None:
            ink = str(l_patch["ink"]).strip().lower()
            if ink not in UI_INKS:
                raise ValidationError(f"ui_look.ink must be one of {sorted(UI_INKS)}")
            look["ink"] = ink
            look["theme"] = "dark" if ink in ("polar", "amethyst", "graphite") else "light"
        if "sign" in l_patch and l_patch["sign"] is not None:
            if isinstance(l_patch["sign"], bool):
                raise ValidationError("ui_look.sign must be integer 0..3")
            try:
                sgn = int(l_patch["sign"])
            except (TypeError, ValueError) as exc:
                raise ValidationError("ui_look.sign must be integer 0..3") from exc
            if not (0 <= sgn <= 3):
                raise ValidationError("ui_look.sign must be between 0 and 3")
            look["sign"] = sgn
        if "accent" in l_patch and l_patch["accent"] is not None:
            acc = str(l_patch["accent"]).strip().lower()
            if acc not in UI_ACCENTS:
                raise ValidationError(f"ui_look.accent must be one of {sorted(UI_ACCENTS)}")
            look["accent"] = acc
        out["ui_look"] = look

    if "doctor_questions" in patch and patch["doctor_questions"] is not None:
        raw_dq = patch["doctor_questions"]
        if not isinstance(raw_dq, list) or len(raw_dq) > 12:
            raise ValidationError("doctor_questions must be a list of up to 12 items")
        clean_dq: list[str] = []
        for item in raw_dq:
            txt = _clean_text(item, max_len=180)
            if not txt:
                continue
            if detect_text_red_flags(txt):
                raise ValidationError("doctor_questions contains disallowed text")
            if txt not in clean_dq:
                clean_dq.append(txt)
        out["doctor_questions"] = clean_dq

    if "goals" in patch and patch["goals"] is not None:
        g_patch = patch["goals"]
        if not isinstance(g_patch, Mapping):
            raise ValidationError("goals must be a JSON object")
        goals = dict(out.get("goals") or {})
        if "target_weight_kg" in g_patch:
            if g_patch["target_weight_kg"] is None or g_patch["target_weight_kg"] == "":
                goals["target_weight_kg"] = None
            else:
                tw = _safe_finite_float(g_patch["target_weight_kg"])
                if tw is None or not (30.0 <= tw <= 250.0):
                    raise ValidationError("target_weight_kg must be between 30 and 250")
                goals["target_weight_kg"] = round(tw, 1)
        for tfield in ("target_wake_local", "target_bedtime_local"):
            if tfield in g_patch and g_patch[tfield] is not None:
                hhmm = str(g_patch[tfield]).strip()
                if not _HHMM_RE.fullmatch(hhmm):
                    raise ValidationError(f"{tfield} must be HH:MM")
                goals[tfield] = hhmm
        out["goals"] = goals

    if "notifications" in patch and patch["notifications"] is not None:
        n_patch = patch["notifications"]
        if not isinstance(n_patch, Mapping):
            raise ValidationError("notifications must be a JSON object")
        notifs = dict(out.get("notifications") or {})
        for bkey in ("radar_ready_push", "day_synthesis_push", "radar_auto_zdr_enabled", "unrestricted_pushes"):
            if bkey in n_patch and n_patch[bkey] is not None:
                if not isinstance(n_patch[bkey], bool):
                    raise ValidationError(f"{bkey} must be a boolean")
                notifs[bkey] = n_patch[bkey]
        for tkey in ("day_synthesis_time", "evening_reminder_time", "quiet_start", "quiet_end"):
            if tkey in n_patch and n_patch[tkey] is not None:
                hhmm = str(n_patch[tkey]).strip()
                if not _HHMM_RE.fullmatch(hhmm):
                    raise ValidationError(f"{tkey} must be HH:MM")
                notifs[tkey] = hhmm
        if "default_channel" in n_patch and n_patch["default_channel"] is not None:
            dch = str(n_patch["default_channel"]).strip().lower()
            if dch == "ios":
                dch = "push"
            if dch not in DEFAULT_NOTIF_CHANNELS:
                raise ValidationError(f"default_channel must be one of {sorted(DEFAULT_NOTIF_CHANNELS)}")
            notifs["default_channel"] = dch
        if "max_pushes_per_day" in n_patch and n_patch["max_pushes_per_day"] is not None:
            if isinstance(n_patch["max_pushes_per_day"], bool):
                raise ValidationError("max_pushes_per_day must be integer 0..3")
            try:
                mp = int(n_patch["max_pushes_per_day"])
            except (TypeError, ValueError) as exc:
                raise ValidationError("max_pushes_per_day must be integer 0..3") from exc
            if not (0 <= mp <= 3):
                raise ValidationError("max_pushes_per_day must be between 0 and 3 (Flow Compass attention cap)")
            notifs["max_pushes_per_day"] = mp
        if "radar_auto_zdr_cap_per_run" in n_patch and n_patch["radar_auto_zdr_cap_per_run"] is not None:
            if isinstance(n_patch["radar_auto_zdr_cap_per_run"], bool):
                raise ValidationError("radar_auto_zdr_cap_per_run must be integer 0..10")
            try:
                cap = int(n_patch["radar_auto_zdr_cap_per_run"])
            except (TypeError, ValueError) as exc:
                raise ValidationError("radar_auto_zdr_cap_per_run must be integer 0..10") from exc
            if not (0 <= cap <= 10):
                raise ValidationError("radar_auto_zdr_cap_per_run must be between 0 and 10")
            notifs["radar_auto_zdr_cap_per_run"] = cap
        out["notifications"] = notifs

    return out


def get_yamir_user_prefs_ro(live_db_path: Path | str | None) -> dict[str, Any]:
    """Load persisted YAMIR owner preferences strictly in `mode=ro` with safe defaults."""
    base = default_yamir_user_prefs()
    conn = _open_ro(live_db_path)
    if conn is None:
        return base
    try:
        if not _table_exists(conn, "yamir_user_prefs"):
            return base
        row = conn.execute(
            "SELECT prefs_json, updated_at FROM yamir_user_prefs WHERE profile_id = 'owner'"
        ).fetchone()
        if row is None:
            return base
        stored = json.loads(str(row["prefs_json"] or "{}"))
        if not isinstance(stored, dict):
            return base
        merged = _validate_and_merge_prefs(base, stored)
        merged["updated_at"] = str(row["updated_at"]) if row["updated_at"] else None
        return merged
    except (sqlite3.Error, ValueError, ValidationError):
        return base
    finally:
        conn.close()


def update_yamir_user_prefs(
    live_db_path: Path | str,
    patch: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate and atomically persist updated owner preferences to `yamir_user_prefs`."""
    if not isinstance(patch, Mapping):
        raise ValidationError("Preferences payload must be a JSON object")
    # Appending a question must read and write under the same lock. A prior
    # GET followed by replacing the array loses concurrent edits.
    append_question = None
    if "append_doctor_question" in patch:
        raw = patch["append_doctor_question"]
        if (len(patch) != 1 or not isinstance(raw, str) or not raw.strip()
                or _clean_text(raw, max_len=180) != raw.strip()):
            raise ValidationError("Expected one question of up to 180 characters")
        append_question = raw.strip()
    # Pre-validate patch against defaults before taking DB write lock
    _validate_and_merge_prefs(default_yamir_user_prefs(), patch)

    resolved = validate_no_symlink_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)
    now_iso = utc_now_iso()
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    merged: dict[str, Any]
    try:
        ensure_activity_and_prefs_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        base = default_yamir_user_prefs()
        row = conn.execute(
            "SELECT prefs_json FROM yamir_user_prefs WHERE profile_id = 'owner'"
        ).fetchone()
        current = base
        if row is not None:
            try:
                stored = json.loads(str(row["prefs_json"]))
                if not isinstance(stored, dict):
                    raise ValidationError("Invalid preferences")
                current = _validate_and_merge_prefs(base, stored)
            except (ValueError, ValidationError) as exc:
                raise ValidationError("Stored preferences could not be read") from exc
        if append_question is not None:
            questions = list(current["doctor_questions"])
            if append_question not in questions:
                questions.append(append_question)
            patch = {"doctor_questions": questions}
        merged = _validate_and_merge_prefs(current, patch)
        merged["updated_at"] = now_iso
        serialized = json.dumps(merged, ensure_ascii=False, sort_keys=True)
        conn.execute(
            """
            INSERT INTO yamir_user_prefs (profile_id, prefs_json, updated_at)
            VALUES ('owner', ?, ?)
            ON CONFLICT(profile_id) DO UPDATE SET
                prefs_json = excluded.prefs_json,
                updated_at = excluded.updated_at
            """,
            (serialized, now_iso),
        )
        saved = conn.execute("SELECT prefs_json FROM yamir_user_prefs WHERE profile_id='owner'").fetchone()
        if saved is None or saved[0] != serialized:
            raise ValidationError("Preferences were not saved")
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved)
        conn.close()
    _chmod_0600_best_effort(resolved)
    return {"ok": True, "prefs": merged, "not_a_diagnosis": True}


def get_explicit_prefs_locale_ro(live_db_path: Path | str | None) -> str | None:
    """Return explicitly saved `locale` (`'ru'` | `'en'`) from `yamir_user_prefs` or `None` if unset."""
    conn = _open_ro(live_db_path)
    if conn is None:
        return None
    try:
        if not _table_exists(conn, "yamir_user_prefs"):
            return None
        row = conn.execute("SELECT prefs_json FROM yamir_user_prefs WHERE profile_id = 'owner'").fetchone()
        stored = json.loads(str(row["prefs_json"] or "{}")) if row is not None else {}
        loc = stored.get("locale") if isinstance(stored, dict) else None
        return loc.strip().lower() if isinstance(loc, str) and loc.strip().lower() in ("ru", "en") else None
    except (sqlite3.Error, ValueError, ValidationError):
        return None
    finally:
        conn.close()


def get_registered_custom_tag_keys_ro(live_db_path: Path | str | None) -> frozenset[str]:
    """Return custom tag keys (`custom:<slug>`) currently registered in `yamir_user_prefs`."""
    prefs = get_yamir_user_prefs_ro(live_db_path)
    keys = {
        str(t.get("key") or "").strip().lower()
        for t in (prefs.get("quick_tags") or [])
        if isinstance(t, Mapping) and _CUSTOM_TAG_RE.fullmatch(str(t.get("key") or "").strip().lower())
    }
    return frozenset(keys)
