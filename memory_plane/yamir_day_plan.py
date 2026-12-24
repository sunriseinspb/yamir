"""Pure stdlib YAMIR Day Plan & Yesterday-Evening Catch-up Engine (Slice Y2.7).

Design invariants:
- Strictly stdlib (0 LLM tokens, zero external dependencies).
- Read-only queries use `mode=ro` + `PRAGMA query_only=ON`; GET never writes to SQLite.
- Writes use atomic `BEGIN IMMEDIATE`, reject symlinks, enforce `0600` permissions, and check
  `detect_text_red_flags` on all user-supplied text.
- Zero-PHI safe reminders: user-armed step reminders dispatch cleanly through Telegram and iOS.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Mapping

from .muse_tracker import _ensure_private_dir
from .types import ValidationError, utc_now_iso
from .yamir_environment import validate_civil_date_str
from .yamir_ingest import _chmod_0600_best_effort
from .yamir_lab_engine import infer_trial_execution_profile, unstarted_radar_ideas
from .yamir_probe import RED_FLAG_GUIDANCE, detect_text_red_flags, validate_safe_health_db_path
from .yamir_research import _ensure_research_schema, log_trial_case

PLAN_STEP_KINDS: frozenset[str] = frozenset({"experiment", "observation", "intake", "custom"})
PLAN_STEP_STATUSES: frozenset[str] = frozenset({"pending", "done", "moved", "dismissed"})
PLAN_REMIND_MODES: frozenset[str] = frozenset({"none", "fixed_time", "delay_min", "calendar_window"})
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_TAG_RE = re.compile(r"<[^>]+>")
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_STEP_ID_RE = re.compile(r"^[A-Za-z0-9:._-]{3,120}$")


def _clean_text(raw: Any, *, max_len: int = 180) -> str:
    if not isinstance(raw, str):
        return ""
    return _CTRL_RE.sub("", _TAG_RE.sub("", raw)).strip()[:max_len]


def _open_ro(live_db_path: Path | str | None) -> sqlite3.Connection | None:
    if live_db_path is None:
        return None
    raw_p = Path(str(live_db_path)).expanduser()
    if raw_p.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved = validate_safe_health_db_path(raw_p)
    if resolved.is_symlink() or not resolved.is_file():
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
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?",
            (name,),
        ).fetchone()
        is not None
    )


def ensure_day_plan_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS yamir_plan_steps (
            step_id TEXT PRIMARY KEY,
            plan_date TEXT NOT NULL,
            title_ru TEXT NOT NULL,
            hint_ru TEXT,
            kind TEXT NOT NULL DEFAULT 'experiment',
            linked_trial_id TEXT,
            linked_item_id TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            remind_mode TEXT NOT NULL DEFAULT 'none',
            remind_at_utc TEXT,
            remind_local_hhmm TEXT,
            remind_fired INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL DEFAULT 'manual',
            created_at_utc TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_yamir_plan_steps_date_status ON yamir_plan_steps(plan_date, status)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_yamir_plan_steps_remind ON yamir_plan_steps(status, remind_at_utc)"
    )


def _format_local_hhmm_from_utc(iso_utc: str | None, tz_offset_minutes: int) -> str | None:
    if not iso_utc:
        return None
    try:
        norm = iso_utc[:-1] + "+00:00" if iso_utc.endswith("Z") else iso_utc
        dt = datetime.fromisoformat(norm)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        loc = dt.astimezone(timezone(timedelta(minutes=int(tz_offset_minutes))))
        return f"{loc.hour:02d}:{loc.minute:02d}"
    except ValueError:
        return None


def _is_evening_trial(question: str, planned_action: str) -> bool:
    low = f"{question} {planned_action}".lower()
    return any(tok in low for tok in ("перед сном", "до сна", "вечер", "спальн", "увлажн"))


def get_yesterday_evening_catchup_ro(
    live_db_path: Path | str | None,
    *,
    ref_date: str | date,
) -> dict[str, Any]:
    """Return unmarked yesterday-evening supplements & evening trials for 1-tap morning catch-up (`mode=ro`)."""
    d_obj = ref_date if isinstance(ref_date, date) else validate_civil_date_str(str(ref_date))
    y_iso = (d_obj - timedelta(days=1)).isoformat()
    conn = _open_ro(live_db_path)
    if conn is None:
        return {"available": False, "yesterday_date": y_iso, "items": []}

    items: list[dict[str, Any]] = []
    try:
        # 1. Evening supplements not yet logged yesterday (excluding missing/empty stock!)
        if _table_exists(conn, "body_interventions"):
            cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(body_interventions)").fetchall()}
            where_app = "AND approval_status IN ('confirmed', 'edited')" if "approval_status" in cols else ""
            inv_clauses: list[str] = []
            if "remaining_units" in cols:
                inv_clauses.append("AND (remaining_units IS NULL OR remaining_units > 0)")
            if "inventory_status" in cols:
                inv_clauses.append("AND COALESCE(inventory_status, 'unknown') NOT IN ('missing', 'empty')")
            where_inv = " ".join(inv_clauses)
            iv_rows = conn.execute(
                f"""
                SELECT item_id, name, schedule, dose_text
                FROM body_interventions
                WHERE status = 'active' {where_app} {where_inv}
                  AND LOWER(COALESCE(schedule, '')) IN ('evening', 'dinner', 'bedtime', 'before_sleep')
                ORDER BY item_id ASC
                """
            ).fetchall()
            logged_y: set[str] = set()
            if _table_exists(conn, "body_intervention_logs"):
                for lr in conn.execute(
                    "SELECT DISTINCT item_id FROM body_intervention_logs WHERE local_date = ?",
                    (y_iso,),
                ).fetchall():
                    logged_y.add(str(lr["item_id"]))
            for iv in iv_rows:
                iid = str(iv["item_id"])
                if iid in logged_y:
                    continue
                items.append(
                    {
                        "kind": "intake",
                        "item_id": iid,
                        "trial_id": None,
                        "title_ru": str(iv["name"] or iid),
                        "subtitle_ru": str(iv["dose_text"] or "Вечерний приём"),
                        "slot": str(iv["schedule"] or "evening"),
                        "target_date": y_iso,
                    }
                )

        # 2. Active evening/bedroom trials not logged yesterday
        if _table_exists(conn, "research_trials"):
            tr_rows = conn.execute(
                """
                SELECT trial_id, question, planned_action
                FROM research_trials
                WHERE status = 'active'
                ORDER BY created_at DESC
                """
            ).fetchall()
            ideas = unstarted_radar_ideas(conn)
            tr_rows = [r for r in tr_rows if r["trial_id"] not in ideas][:6]
            logged_tr: set[str] = set()
            if _table_exists(conn, "research_trial_cases"):
                for cr in conn.execute(
                    "SELECT DISTINCT trial_id FROM research_trial_cases WHERE case_date = ?",
                    (y_iso,),
                ).fetchall():
                    logged_tr.add(str(cr["trial_id"]))
            for tr in tr_rows:
                tid = str(tr["trial_id"])
                if tid in logged_tr:
                    continue
                q = str(tr["question"] or "")
                act = str(tr["planned_action"] or "")
                if not _is_evening_trial(q, act):
                    continue
                items.append(
                    {
                        "kind": "trial",
                        "item_id": None,
                        "trial_id": tid,
                        "title_ru": act or q,
                        "subtitle_ru": "Вечерний эксперимент · отметить за вчера",
                        "slot": "evening",
                        "target_date": y_iso,
                    }
                )
    except sqlite3.Error:
        return {"available": False, "yesterday_date": y_iso, "items": []}
    finally:
        conn.close()

    return {
        "available": bool(items),
        "yesterday_date": y_iso,
        "items": items[:6],
    }


def _plan_hhmm_to_utc(plan_date: str, hhmm: str, tz_offset_minutes: int) -> str | None:
    m = _HHMM_RE.fullmatch(str(hhmm or "").strip())
    if not m:
        return None
    try:
        d_obj = validate_civil_date_str(plan_date)
    except ValidationError:
        return None
    tz = timezone(timedelta(minutes=int(tz_offset_minutes)))
    local_dt = datetime(d_obj.year, d_obj.month, d_obj.day, int(m.group(1)), int(m.group(2)), 0, tzinfo=tz)
    return local_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _build_single_day_plan_ro(
    conn: sqlite3.Connection | None,
    *,
    plan_date: str,
    is_today: bool,
    tz_offset_minutes: int,
) -> dict[str, Any]:
    """Merge deterministic auto-suggested steps with persisted user steps for one date (`mode=ro`)."""
    prefs_armed = False
    prefs_evening_hhmm: str | None = None
    if conn is not None and _table_exists(conn, "yamir_user_prefs"):
        prow = conn.execute(
            "SELECT prefs_json FROM yamir_user_prefs WHERE profile_id = 'owner'"
        ).fetchone()
        if prow is not None and prow["prefs_json"]:
            try:
                pobj = json.loads(str(prow["prefs_json"]))
                if isinstance(pobj, dict):
                    notif = pobj.get("notifications") if isinstance(pobj.get("notifications"), dict) else {}
                    dch = str(notif.get("default_channel") or "push").strip().lower()
                    synth_push = notif.get("day_synthesis_push", True)
                    if dch not in ("none", "off", "silent") and synth_push is not False:
                        prefs_armed = True
                    ev_cand = str(notif.get("evening_reminder_time") or "").strip()
                    if _HHMM_RE.fullmatch(ev_cand):
                        prefs_evening_hhmm = ev_cand
            except ValueError:
                pass

    persisted: dict[str, dict[str, Any]] = {}
    if conn is not None and _table_exists(conn, "yamir_plan_steps"):
        for r in conn.execute(
            """
            SELECT step_id, plan_date, title_ru, hint_ru, kind, linked_trial_id, linked_item_id,
                   status, remind_mode, remind_at_utc, remind_local_hhmm, remind_fired, source,
                   created_at_utc, updated_at_utc
            FROM yamir_plan_steps
            WHERE plan_date = ?
            ORDER BY created_at_utc ASC
            """,
            (plan_date,),
        ).fetchall():
            persisted[str(r["step_id"])] = {
                "step_id": str(r["step_id"]),
                "plan_date": str(r["plan_date"]),
                "title_ru": str(r["title_ru"]),
                "hint_ru": str(r["hint_ru"] or ""),
                "kind": str(r["kind"] or "custom"),
                "linked_trial_id": str(r["linked_trial_id"]) if r["linked_trial_id"] else None,
                "linked_item_id": str(r["linked_item_id"]) if r["linked_item_id"] else None,
                "status": str(r["status"] or "pending"),
                "remind_mode": str(r["remind_mode"] or "none"),
                "remind_at_utc": str(r["remind_at_utc"]) if r["remind_at_utc"] else None,
                "remind_local_hhmm": str(r["remind_local_hhmm"]) if r["remind_local_hhmm"] else _format_local_hhmm_from_utc(r["remind_at_utc"], tz_offset_minutes),
                "remind_fired": bool(r["remind_fired"]),
                "source": str(r["source"] or "manual"),
                "default_delay_min": 60,
                "default_remind_hhmm": None,
            }

    auto_candidates: list[dict[str, Any]] = []
    if conn is not None:
        # 1. Active trials
        if _table_exists(conn, "research_trials"):
            tr_done: set[str] = set()
            if _table_exists(conn, "research_trial_cases"):
                for cr in conn.execute(
                    "SELECT DISTINCT trial_id FROM research_trial_cases WHERE case_date = ? AND execution_status = 'performed'",
                    (plan_date,),
                ).fetchall():
                    tr_done.add(str(cr["trial_id"]))
            tr_rows = conn.execute(
                """
                SELECT trial_id, question, planned_action, primary_outcome_definition
                FROM research_trials
                WHERE status = 'active'
                ORDER BY created_at DESC
                """
            ).fetchall()
            ideas = unstarted_radar_ideas(conn)
            tr_rows = [r for r in tr_rows if r["trial_id"] not in ideas][:4]
            for tr in tr_rows:
                tid = str(tr["trial_id"])
                q = str(tr["question"] or "")
                act = str(tr["planned_action"] or q)
                prof = infer_trial_execution_profile(q, act, str(tr["primary_outcome_definition"] or ""))
                slug = hashlib.sha256(f"trial:{tid}".encode("utf-8")).hexdigest()[:8]
                sid = f"auto-{plan_date}-tr-{slug}"
                is_ev = _is_evening_trial(q, act)
                ev_default_hhmm = prefs_evening_hhmm or ("19:30" if prefs_armed else "21:00")
                arm_trial = bool(is_ev and prefs_armed)
                auto_candidates.append(
                    {
                        "step_id": sid,
                        "plan_date": plan_date,
                        "title_ru": act[:140],
                        "hint_ru": (
                            "Вечерний ритуал"
                            if arm_trial
                            else (
                                "Вечерний ритуал · удобно поставить напоминание на 21:00"
                                if is_ev
                                else f"Гипотеза · таймер {prof['action_delay_min']} мин или в свободное окно"
                            )
                        ),
                        "kind": "experiment",
                        "linked_trial_id": tid,
                        "linked_item_id": None,
                        "status": "done" if tid in tr_done else "pending",
                        "remind_mode": "fixed_time" if arm_trial else "none",
                        "remind_at_utc": _plan_hhmm_to_utc(plan_date, ev_default_hhmm, tz_offset_minutes) if arm_trial else None,
                        "remind_local_hhmm": ev_default_hhmm if arm_trial else None,
                        "remind_fired": False,
                        "source": "auto",
                        "default_delay_min": int(prof["action_delay_min"]),
                        "default_remind_hhmm": ev_default_hhmm if is_ev else None,
                    }
                )

        # 2. Evening home supplements (e.g. Psyllium at dinner / Magnesium in evening)
        if _table_exists(conn, "body_interventions"):
            cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(body_interventions)").fetchall()}
            where_app = "AND approval_status IN ('confirmed', 'edited')" if "approval_status" in cols else ""
            inv_clauses: list[str] = []
            if "remaining_units" in cols:
                inv_clauses.append("AND (remaining_units IS NULL OR remaining_units > 0)")
            if "inventory_status" in cols:
                inv_clauses.append("AND COALESCE(inventory_status, 'unknown') NOT IN ('missing', 'empty')")
            where_inv = " ".join(inv_clauses)
            iv_done: set[str] = set()
            if _table_exists(conn, "body_intervention_logs"):
                for lr in conn.execute(
                    "SELECT DISTINCT item_id FROM body_intervention_logs WHERE local_date = ? AND status = 'taken'",
                    (plan_date,),
                ).fetchall():
                    iv_done.add(str(lr["item_id"]))
            iv_rows = conn.execute(
                f"""
                SELECT item_id, name, schedule, dose_text
                FROM body_interventions
                WHERE status = 'active' {where_app} {where_inv}
                  AND LOWER(COALESCE(schedule, '')) IN ('evening', 'dinner', 'bedtime', 'before_sleep')
                ORDER BY item_id ASC
                LIMIT 3
                """
            ).fetchall()
            for iv in iv_rows:
                iid = str(iv["item_id"])
                name = str(iv["name"] or iid)
                low_name = name.lower()
                is_psyllium = "псиллиум" in low_name or "psyllium" in iid.lower()
                slug = hashlib.sha256(f"intake:{iid}".encode("utf-8")).hexdigest()[:8]
                sid = f"auto-{plan_date}-iv-{slug}"
                iv_hhmm = prefs_evening_hhmm or ("19:30" if (is_psyllium or prefs_armed) else "21:00")
                auto_candidates.append(
                    {
                        "step_id": sid,
                        "plan_date": plan_date,
                        "title_ru": f"Вечером дома: {name[:90]}",
                        "hint_ru": (
                            "С ужином + 300–500 мл воды"
                            if is_psyllium
                            else str(iv["dose_text"] or "Вечерний приём дома")[:120]
                        ),
                        "kind": "intake",
                        "linked_trial_id": None,
                        "linked_item_id": iid,
                        "status": "done" if iid in iv_done else "pending",
                        "remind_mode": "fixed_time" if prefs_armed else "none",
                        "remind_at_utc": _plan_hhmm_to_utc(plan_date, iv_hhmm, tz_offset_minutes) if prefs_armed else None,
                        "remind_local_hhmm": iv_hhmm if prefs_armed else None,
                        "remind_fired": False,
                        "source": "auto",
                        "default_delay_min": 60,
                        "default_remind_hhmm": iv_hhmm,
                    }
                )

        # 3. Quick 1-min PVT observation check on today if not done yet
        if is_today:
            pvt_done = False
            if _table_exists(conn, "cognitive_assessments"):
                pvt_row = conn.execute(
                    "SELECT 1 FROM cognitive_assessments WHERE date = ? AND kind = 'pvt_60s' LIMIT 1",
                    (plan_date,),
                ).fetchone()
                pvt_done = pvt_row is not None
            auto_candidates.append(
                {
                    "step_id": f"auto-{plan_date}-obs-pvt",
                    "plan_date": plan_date,
                    "title_ru": "1-мин сверка реакции (PVT-60s)",
                    "hint_ru": "Ловит скрытый недосып объективнее самоощущения",
                    "kind": "observation",
                    "linked_trial_id": None,
                    "linked_item_id": None,
                    "status": "done" if pvt_done else "pending",
                    "remind_mode": "none",
                    "remind_at_utc": None,
                    "remind_local_hhmm": None,
                    "remind_fired": False,
                    "source": "auto",
                    "default_delay_min": 30,
                    "default_remind_hhmm": "10:00",
                }
            )

    merged: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    dismissed_count = 0

    # Manual / explicitly moved rows first
    for sid, row in persisted.items():
        if row["source"] != "auto":
            seen_ids.add(sid)
            if row["status"] in ("dismissed", "moved"):
                dismissed_count += 1
                continue
            merged.append(row)

    # Auto candidates merged with any persisted overrides
    for cand in auto_candidates:
        sid = cand["step_id"]
        if sid in seen_ids:
            continue
        seen_ids.add(sid)
        ov = persisted.get(sid)
        if ov is not None:
            if ov["status"] in ("dismissed", "moved"):
                dismissed_count += 1
                continue
            eff = dict(cand)
            eff.update(
                {
                    "title_ru": ov["title_ru"] or cand["title_ru"],
                    "hint_ru": ov["hint_ru"] or cand["hint_ru"],
                    "status": ov["status"],
                    "remind_mode": ov["remind_mode"],
                    "remind_at_utc": ov["remind_at_utc"],
                    "remind_local_hhmm": ov["remind_local_hhmm"],
                    "remind_fired": ov["remind_fired"],
                }
            )
            # If underlying trial/intake was logged directly outside the plan card, reflect done!
            if cand["status"] == "done" and eff["status"] == "pending":
                eff["status"] = "done"
            merged.append(eff)
        else:
            # Suggested times have no row for the plan dispatcher until the user saves.
            if cand.get("remind_at_utc"):
                cand["remind_suggested"] = True
            merged.append(cand)

    # Sort: pending (with active reminder first) -> done
    merged.sort(
        key=lambda x: (
            1 if x["status"] == "done" else 0,
            0 if (x.get("remind_at_utc") and x["status"] == "pending") else 1,
            0 if x.get("source") == "manual" else 1,
        )
    )
    completed_cnt = sum(1 for x in merged if x["status"] == "done")
    pending_cnt = sum(1 for x in merged if x["status"] == "pending")
    return {
        "date": plan_date,
        "steps": merged,
        "pending_count": pending_cnt,
        "completed_count": completed_cnt,
        "dismissed_count": dismissed_count,
    }


def get_day_plan_ro(
    live_db_path: Path | str | None,
    *,
    ref_date: str | date,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Return merged Today + Tomorrow observation/experiment action plan strictly in `mode=ro`."""
    d_obj = ref_date if isinstance(ref_date, date) else validate_civil_date_str(str(ref_date))
    today_iso = d_obj.isoformat()
    tomorrow_iso = (d_obj + timedelta(days=1)).isoformat()

    conn = _open_ro(live_db_path)
    try:
        today_plan = _build_single_day_plan_ro(
            conn,
            plan_date=today_iso,
            is_today=True,
            tz_offset_minutes=tz_offset_minutes,
        )
        tomorrow_plan = _build_single_day_plan_ro(
            conn,
            plan_date=tomorrow_iso,
            is_today=False,
            tz_offset_minutes=tz_offset_minutes,
        )
    finally:
        if conn is not None:
            conn.close()

    return {
        "ok": True,
        "today_date": today_iso,
        "tomorrow_date": tomorrow_iso,
        "today": today_plan,
        "tomorrow": tomorrow_plan,
        "not_a_diagnosis": True,
    }


def _compute_remind_utc(
    *,
    plan_date: str,
    remind_mode: str,
    remind_local_hhmm: str | None,
    delay_min: int | None,
    tz_offset_minutes: int,
    now_utc: datetime,
    live_db_path: Path,
) -> tuple[str | None, str | None]:
    if remind_mode == "none":
        return None, None
    tz = timezone(timedelta(minutes=int(tz_offset_minutes)))
    loc_now = now_utc.astimezone(tz)

    if remind_mode == "delay_min":
        eff_delay = int(delay_min) if delay_min is not None else 60
        if not (1 <= eff_delay <= 480):
            raise ValidationError("delay_min must be between 1 and 480")
        fire_dt = now_utc + timedelta(minutes=eff_delay)
        fire_loc = fire_dt.astimezone(tz)
        return (
            fire_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            f"{fire_loc.hour:02d}:{fire_loc.minute:02d}",
        )

    if remind_mode == "fixed_time":
        hhmm = str(remind_local_hhmm or "").strip()
        m = _HHMM_RE.fullmatch(hhmm)
        if not m:
            raise ValidationError("remind_local_hhmm must be HH:MM (24h)")
        hh, mm = int(m.group(1)), int(m.group(2))
        d_obj = validate_civil_date_str(plan_date)
        target_loc = datetime(d_obj.year, d_obj.month, d_obj.day, hh, mm, 0, tzinfo=tz)
        if target_loc <= loc_now and d_obj == loc_now.date():
            # If user sets an already-passed time today, nudge 2 min ahead rather than firing in the past?
            # Actually if within past, schedule for tomorrow or fire right away: let's keep exact date/time if >= now-5m, else +1 day
            if (loc_now - target_loc).total_seconds() > 300:
                target_loc = target_loc + timedelta(days=1)
        return (
            target_loc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            f"{target_loc.hour:02d}:{target_loc.minute:02d}",
        )

    if remind_mode == "calendar_window":
        from .yamir_push_dispatcher import _WORKDAY_END, calendar_blocks_ro

        d_obj = validate_civil_date_str(plan_date)
        coverage, blocks = calendar_blocks_ro(live_db_path, plan_date, loc_now)
        if coverage not in ("synced", "local_only"):
            raise ValidationError("Calendar window unavailable, choose a fixed time or delay")
        sorted_blocks = sorted((int(s), int(e)) for s, e, _ in blocks if int(e) > int(s))
        merged: list[tuple[int, int]] = []
        for s, e in sorted_blocks:
            if merged and s <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))
            else:
                merged.append((s, e))
        midnight = datetime(d_obj.year, d_obj.month, d_obj.day, tzinfo=tz)
        target_loc = midnight + timedelta(hours=10)
        if d_obj == loc_now.date():
            minute = loc_now.hour * 60 + loc_now.minute
            active_end = max((e for s, e in merged if s <= minute < e), default=None)
            if active_end is not None:
                target_loc = midnight + timedelta(minutes=active_end + 5)
            else:
                delay = int(delay_min) if delay_min is not None and 5 <= int(delay_min) <= 180 else 30
                target_loc = loc_now + timedelta(minutes=delay)
        # A delay or the five-minute buffer may itself land inside a later block.
        for start, end in merged:
            if midnight + timedelta(minutes=start) <= target_loc < midnight + timedelta(minutes=end):
                target_loc = midnight + timedelta(minutes=end + 5)
        if target_loc <= loc_now or target_loc >= midnight + timedelta(minutes=_WORKDAY_END):
            raise ValidationError("No calendar window left, choose a fixed time or delay")
        return (
            target_loc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            f"{target_loc.hour:02d}:{target_loc.minute:02d}",
        )

    raise ValidationError(f"Unsupported remind_mode: {remind_mode!r}")


def mutate_plan_step(
    *,
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    tz_offset_minutes: int = 180,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Create, complete, undo, move-to-tomorrow, dismiss, or arm reminder on a day-plan step (`0600`)."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")

    action = str(payload.get("action") or "add").strip().lower()
    if action not in ("add", "done", "undo", "move_tomorrow", "dismiss", "remind"):
        raise ValidationError("action must be one of: add, done, undo, move_tomorrow, dismiss, remind")

    eff_now = now_utc or datetime.now(timezone.utc)
    if eff_now.tzinfo is None:
        eff_now = eff_now.replace(tzinfo=timezone.utc)
    tz = timezone(timedelta(minutes=int(tz_offset_minutes)))
    now_iso = eff_now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    raw_date = payload.get("plan_date") or payload.get("date")
    plan_date = (
        validate_civil_date_str(str(raw_date)).isoformat()
        if raw_date and str(raw_date).strip()
        else eff_now.astimezone(tz).date().isoformat()
    )

    title_ru = _clean_text(payload.get("title_ru") or "", max_len=140)
    hint_ru = _clean_text(payload.get("hint_ru") or "", max_len=160)
    for txt in (title_ru, hint_ru):
        if txt:
            rf = detect_text_red_flags(txt)
            if rf:
                return {
                    "ok": True,
                    "red_flag": True,
                    "red_flags": rf,
                    "red_flag_guidance": RED_FLAG_GUIDANCE,
                    "not_a_diagnosis": True,
                }

    resolved = validate_safe_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)

    kind = str(payload.get("kind") or "custom").strip().lower()
    if kind not in PLAN_STEP_KINDS:
        kind = "custom"
    linked_trial_id = _clean_text(payload.get("linked_trial_id") or "", max_len=80) or None
    linked_item_id = _clean_text(payload.get("linked_item_id") or "", max_len=80) or None

    raw_step_id = str(payload.get("step_id") or "").strip()
    if action == "add":
        if not title_ru:
            raise ValidationError("title_ru is required")
        step_id = raw_step_id if (raw_step_id and _STEP_ID_RE.fullmatch(raw_step_id)) else (
            "plan-" + hashlib.sha256(f"{plan_date}|{title_ru}|{now_iso}".encode("utf-8")).hexdigest()[:12]
        )
        remind_mode = str(payload.get("remind_mode") or "none").strip().lower()
        if remind_mode not in PLAN_REMIND_MODES:
            raise ValidationError(f"Unsupported remind_mode: {remind_mode!r}")
        raw_delay = payload.get("delay_min")
        delay_int = int(raw_delay) if (raw_delay is not None and raw_delay != "" and not isinstance(raw_delay, bool)) else None
        rem_utc, rem_hhmm = _compute_remind_utc(
            plan_date=plan_date,
            remind_mode=remind_mode,
            remind_local_hhmm=payload.get("remind_local_hhmm"),
            delay_min=delay_int,
            tz_offset_minutes=tz_offset_minutes,
            now_utc=eff_now,
            live_db_path=resolved,
        )
        conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
        try:
            ensure_day_plan_schema(conn)
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO yamir_plan_steps (
                    step_id, plan_date, title_ru, hint_ru, kind, linked_trial_id, linked_item_id,
                    status, remind_mode, remind_at_utc, remind_local_hhmm, remind_fired,
                    source, created_at_utc, updated_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, 0, 'manual', ?, ?)
                ON CONFLICT(step_id) DO UPDATE SET
                    title_ru = excluded.title_ru,
                    hint_ru = excluded.hint_ru,
                    remind_mode = excluded.remind_mode,
                    remind_at_utc = excluded.remind_at_utc,
                    remind_local_hhmm = excluded.remind_local_hhmm,
                    remind_fired = 0,
                    updated_at_utc = excluded.updated_at_utc
                """,
                (
                    step_id,
                    plan_date,
                    title_ru,
                    hint_ru,
                    kind,
                    linked_trial_id,
                    linked_item_id,
                    remind_mode,
                    rem_utc,
                    rem_hhmm,
                    now_iso,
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
        _chmod_0600_best_effort(resolved)
        return {
            "ok": True,
            "red_flag": False,
            "action": "add",
            "step_id": step_id,
            "plan_date": plan_date,
            "title_ru": title_ru,
            "status": "pending",
            "remind_mode": remind_mode,
            "remind_at_utc": rem_utc,
            "remind_local_hhmm": rem_hhmm,
            "not_a_diagnosis": True,
        }

    # Mutations on an existing or auto step require step_id
    if not raw_step_id or not _STEP_ID_RE.fullmatch(raw_step_id):
        raise ValidationError("Valid step_id is required")
    step_id = raw_step_id
    source_tag = "auto" if step_id.startswith("auto-") else "manual"

    rem_utc_new: str | None = None
    rem_hhmm_new: str | None = None
    remind_mode_new = "none"
    delay_int: int | None = None
    if action == "remind":
        remind_mode_new = str(payload.get("remind_mode") or "delay_min").strip().lower()
        if remind_mode_new not in PLAN_REMIND_MODES:
            raise ValidationError(f"Unsupported remind_mode: {remind_mode_new!r}")
        raw_delay = payload.get("delay_min")
        delay_int = int(raw_delay) if (raw_delay is not None and raw_delay != "" and not isinstance(raw_delay, bool)) else None

    eff_linked_trial: str | None = linked_trial_id
    eff_linked_item: str | None = linked_item_id
    eff_plan_date = plan_date
    eff_title = title_ru or "Шаг плана дня"
    moved_step_id: str | None = None

    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        ensure_day_plan_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT * FROM yamir_plan_steps WHERE step_id = ?",
            (step_id,),
        ).fetchone()
        if existing is not None:
            eff_plan_date = str(existing["plan_date"])
            eff_title = title_ru or str(existing["title_ru"])
            hint_ru = hint_ru or str(existing["hint_ru"] or "")
            kind = str(existing["kind"] or kind)
            eff_linked_trial = eff_linked_trial or (str(existing["linked_trial_id"]) if existing["linked_trial_id"] else None)
            eff_linked_item = eff_linked_item or (str(existing["linked_item_id"]) if existing["linked_item_id"] else None)
            source_tag = str(existing["source"] or source_tag)

        if action == "remind":
            rem_utc_new, rem_hhmm_new = _compute_remind_utc(
                plan_date=eff_plan_date,
                remind_mode=remind_mode_new,
                remind_local_hhmm=payload.get("remind_local_hhmm"),
                delay_min=delay_int,
                tz_offset_minutes=tz_offset_minutes,
                now_utc=eff_now,
                live_db_path=resolved,
            )

        if action in ("done", "undo", "dismiss"):
            new_st = {"done": "done", "undo": "pending", "dismiss": "dismissed"}[action]
            conn.execute(
                """
                INSERT INTO yamir_plan_steps (
                    step_id, plan_date, title_ru, hint_ru, kind, linked_trial_id, linked_item_id,
                    status, remind_mode, remind_at_utc, remind_local_hhmm, remind_fired,
                    source, created_at_utc, updated_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'none', NULL, NULL, 0, ?, ?, ?)
                ON CONFLICT(step_id) DO UPDATE SET
                    status = excluded.status,
                    remind_at_utc = CASE WHEN excluded.status IN ('done', 'dismissed') THEN NULL ELSE yamir_plan_steps.remind_at_utc END,
                    updated_at_utc = excluded.updated_at_utc
                """,
                (
                    step_id,
                    eff_plan_date,
                    eff_title,
                    hint_ru,
                    kind,
                    eff_linked_trial,
                    eff_linked_item,
                    new_st,
                    source_tag,
                    now_iso,
                    now_iso,
                ),
            )
            final_status = new_st
        elif action == "remind":
            # Match the dispatcher's notification identity (step and UTC minute).
            remind_fired = bool(
                existing and existing["remind_fired"] and rem_utc_new
                and str(existing["remind_at_utc"])[:16] == rem_utc_new[:16]
            )
            conn.execute(
                """
                INSERT INTO yamir_plan_steps (
                    step_id, plan_date, title_ru, hint_ru, kind, linked_trial_id, linked_item_id,
                    status, remind_mode, remind_at_utc, remind_local_hhmm, remind_fired,
                    source, created_at_utc, updated_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, 0, ?, ?, ?)
                ON CONFLICT(step_id) DO UPDATE SET
                    title_ru = COALESCE(NULLIF(excluded.title_ru, ''), yamir_plan_steps.title_ru),
                    remind_mode = excluded.remind_mode,
                    remind_at_utc = excluded.remind_at_utc,
                    remind_local_hhmm = excluded.remind_local_hhmm,
                    remind_fired = ?,
                    updated_at_utc = excluded.updated_at_utc
                """,
                (
                    step_id,
                    eff_plan_date,
                    eff_title,
                    hint_ru,
                    kind,
                    eff_linked_trial,
                    eff_linked_item,
                    remind_mode_new,
                    rem_utc_new,
                    rem_hhmm_new,
                    source_tag,
                    now_iso,
                    now_iso,
                    int(remind_fired),
                ),
            )
            final_status = str(existing["status"]) if existing is not None else "pending"
        else:
            # move_tomorrow
            next_date = (validate_civil_date_str(eff_plan_date) + timedelta(days=1)).isoformat()
            conn.execute(
                """
                INSERT INTO yamir_plan_steps (
                    step_id, plan_date, title_ru, hint_ru, kind, linked_trial_id, linked_item_id,
                    status, remind_mode, remind_at_utc, remind_local_hhmm, remind_fired,
                    source, created_at_utc, updated_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'moved', 'none', NULL, NULL, 0, ?, ?, ?)
                ON CONFLICT(step_id) DO UPDATE SET
                    status = 'moved',
                    remind_at_utc = NULL,
                    updated_at_utc = excluded.updated_at_utc
                """,
                (
                    step_id,
                    eff_plan_date,
                    eff_title,
                    hint_ru,
                    kind,
                    eff_linked_trial,
                    eff_linked_item,
                    source_tag,
                    now_iso,
                    now_iso,
                ),
            )
            moved_step_id = "plan-" + hashlib.sha256(f"{next_date}|{eff_title}|{now_iso}".encode("utf-8")).hexdigest()[:12]
            conn.execute(
                """
                INSERT OR REPLACE INTO yamir_plan_steps (
                    step_id, plan_date, title_ru, hint_ru, kind, linked_trial_id, linked_item_id,
                    status, remind_mode, remind_at_utc, remind_local_hhmm, remind_fired,
                    source, created_at_utc, updated_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 'none', NULL, NULL, 0, 'manual', ?, ?)
                """,
                (
                    moved_step_id,
                    next_date,
                    eff_title,
                    hint_ru,
                    kind,
                    eff_linked_trial,
                    eff_linked_item,
                    now_iso,
                    now_iso,
                ),
            )
            final_status = "moved"

        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)

    # Best-effort sync to linked trial or intake when marking done
    synced_linked = False
    if action == "done" and bool(payload.get("sync_linked", True)):
        if eff_linked_trial:
            try:
                log_trial_case(
                    resolved,
                    trial_id=eff_linked_trial,
                    case_date=eff_plan_date,
                    planned_arm="action",
                    execution_status="performed",
                    outcome_score=None,
                )
                synced_linked = True
            except (ValidationError, sqlite3.Error):
                pass
        if eff_linked_item:
            try:
                from .yamir_me_engine import record_hub_intake_log

                record_hub_intake_log(
                    live_db_path=resolved,
                    payload={
                        "item_id": eff_linked_item,
                        "date": eff_plan_date,
                        "slot": "evening",
                        "status": "taken",
                    },
                    tz_offset_minutes=tz_offset_minutes,
                )
                synced_linked = True
            except (ValidationError, sqlite3.Error, ImportError):
                pass

    return {
        "ok": True,
        "red_flag": False,
        "action": action,
        "step_id": step_id,
        "moved_step_id": moved_step_id,
        "plan_date": eff_plan_date,
        "title_ru": eff_title,
        "status": final_status,
        "remind_mode": remind_mode_new if action == "remind" else "none",
        "remind_at_utc": rem_utc_new if action == "remind" else None,
        **({"remind_fired": remind_fired} if action == "remind" else {}),
        "remind_local_hhmm": rem_hhmm_new if action == "remind" else None,
        "synced_linked": synced_linked,
        "not_a_diagnosis": True,
    }


def find_due_plan_reminders_ro(
    live_db_path: Path,
    now_utc: datetime,
    *,
    tz_offset_minutes: int = 180,
) -> list[dict[str, Any]]:
    """Return user-armed day-plan step reminders that are due now (`mode=ro`, sibling-channel friendly)."""
    conn = _open_ro(live_db_path)
    if conn is None:
        return []
    try:
        if not _table_exists(conn, "yamir_plan_steps"):
            return []
        # Filter before LIMIT so old receipts cannot hide new reminders.
        rows = conn.execute(
            """
            SELECT step_id, plan_date, title_ru, kind, linked_trial_id, linked_item_id,
                   remind_mode, remind_at_utc, remind_local_hhmm, remind_fired
            FROM yamir_plan_steps
            WHERE status = 'pending' AND remind_at_utc IS NOT NULL AND remind_mode != 'none'
              AND julianday(remind_at_utc) <= julianday(?)
              AND (remind_fired = 0 OR julianday(remind_at_utc) >= julianday(?))
            ORDER BY remind_fired, remind_at_utc ASC
            LIMIT 20
            """,
            (now_utc.isoformat(), (now_utc - timedelta(hours=1)).isoformat()),
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()

    due: list[dict[str, Any]] = []
    for r in rows:
        raw_ts = str(r["remind_at_utc"] or "")
        try:
            fire_dt = datetime.fromisoformat(raw_ts[:-1] + "+00:00" if raw_ts.endswith("Z") else raw_ts)
            if fire_dt.tzinfo is None:
                fire_dt = fire_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        elapsed = (now_utc - fire_dt).total_seconds()
        fired = bool(r["remind_fired"])
        if elapsed >= 0 and (not fired or elapsed <= 3600):
            due.append(
                {
                    "step_id": str(r["step_id"]),
                    "plan_date": str(r["plan_date"]),
                    "title_ru": str(r["title_ru"]),
                    "kind": str(r["kind"] or "custom"),
                    "linked_trial_id": str(r["linked_trial_id"]) if r["linked_trial_id"] else None,
                    "linked_item_id": str(r["linked_item_id"]) if r["linked_item_id"] else None,
                    "remind_at_utc": raw_ts,
                    "remind_local_hhmm": str(r["remind_local_hhmm"] or _format_local_hhmm_from_utc(raw_ts, tz_offset_minutes) or ""),
                }
            )
    return due


def mark_plan_reminders_fired_best_effort(live_db_path: Path, step_ids: list[str]) -> None:
    if not step_ids or not live_db_path.is_file():
        return
    now_iso = utc_now_iso()
    conn = sqlite3.connect(str(live_db_path), timeout=5.0, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        for sid in step_ids:
            conn.execute(
                "UPDATE yamir_plan_steps SET remind_fired = 1, updated_at_utc = ? WHERE step_id = ?",
                (now_iso, sid),
            )
        conn.execute("COMMIT")
    except sqlite3.Error:
        try:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
    finally:
        conn.close()
    _chmod_0600_best_effort(live_db_path)
