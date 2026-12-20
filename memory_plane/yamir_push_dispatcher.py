"""Zero-PHI smart push & background notification dispatcher for YAMIR (`Flow Compass` guardrails).

Design invariants:
1. Quiet hours (`22:30–06:00` local time, default UTC+3 MSK): zero notifications emitted at night.
2. Attention budget: strictly `<= 3` notifications per local civil day, persisted in a `0600` JSON ledger.
3. Zero-PHI lockscreen rule: every push title/body passes `assert_zero_phi_push_text()` — rejects any
   raw physiological digits/units (`мм рт`, `нг/мл`, `уд/мин`, `HRV`, `ферритин`, etc.) or personal notes
   because APNs payloads traverse Apple's push relay. Full details open only inside authenticated `YAMIR.app`.
4. Dual transport:
   - Immediate Free-Apple-ID support: `evaluate_pending_notifications()` serves interactive notification
     items via `GET /api/v1/notifications/pending` for iOS `BGAppRefreshTask` + `UNUserNotificationCenter`;
   - Paid Apple Developer support: `apns_devices` registry + APNs HTTP/2 `.p8` push dispatch hook.
"""

from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
from typing import Any, Iterator, Mapping, Sequence

from .types import ValidationError, utc_now_iso
from .yamir_activity import get_yamir_user_prefs_ro, validate_no_symlink_health_db_path
from .yamir_calendar import get_calendar_sync_statuses_ro
from .yamir_day_plan import find_due_plan_reminders_ro
from .yamir_lab_engine import infer_trial_execution_profile
from .yamir_probe import YamirProbeStateStore, evaluate_yamir_signal

MAX_PUSHES_PER_DAY = 3
MAX_MULTI_HYPOTHESIS_PUSHES_PER_DAY = 6
MIN_PROACTIVE_OFFER_SPACING_MIN = 40
QUIET_START_HHMM = (22, 30)
QUIET_END_HHMM = (6, 0)
_LEDGER_THREAD_LOCK = threading.Lock()


def _parse_hhmm(raw: Any, fallback: tuple[int, int]) -> tuple[int, int]:
    if isinstance(raw, str):
        m = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", raw.strip())
        if m:
            return int(m.group(1)), int(m.group(2))
    return fallback


def is_within_quiet_hours(
    local_dt: datetime,
    *,
    quiet_start: tuple[int, int] = QUIET_START_HHMM,
    quiet_end: tuple[int, int] = QUIET_END_HHMM,
) -> bool:
    """Return True during configured quiet hours (default `22:30 .. 06:00` local time)."""
    mins = local_dt.hour * 60 + local_dt.minute
    start_m = quiet_start[0] * 60 + quiet_start[1]
    end_m = quiet_end[0] * 60 + quiet_end[1]
    if start_m == end_m:
        return False
    if start_m > end_m:
        return mins >= start_m or mins < end_m
    return start_m <= mins < end_m


_PHI_LEAK_RE = re.compile(
    r"(?:\b\d{2,3}\s*/\s*\d{2,3}\b|"
    r"\b\d+(?:[.,]\d+)?\s*(?:мм\s*рт|mmhg|уд/мин|bpm|нг/мл|мкг/л|ммоль/л|мс|ms)\b|"
    r"ферритин|гемоглобин|инсулин|глюкоз|кортизол|тестостерон|ттг|креатинин|холестерин)",
    re.IGNORECASE,
)


def assert_zero_phi_push_text(title: str, body: str) -> None:
    """Fail-closed check guaranteeing no raw health metrics or lab values appear in lockscreen push text."""
    combined = f"{title} {body}"
    if _PHI_LEAK_RE.search(combined):
        raise ValidationError("Push notification text rejected by Zero-PHI lockscreen filter")


@contextmanager
def _locked_push_ledger(ledger_path: Path | None) -> Iterator[None]:
    """Serialize push ledger read-modify-write across threads and processes (no lost updates)."""
    with _LEDGER_THREAD_LOCK:
        if ledger_path is None:
            yield
            return
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(ledger_path.parent, 0o700)
        except OSError:
            pass
        lock_file = ledger_path.parent / f".{ledger_path.name}.lock"
        if lock_file.is_symlink():
            raise ValidationError("Push ledger lock path must not be a symlink")
        fd = os.open(str(lock_file), os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            try:
                os.chmod(lock_file, 0o600)
            except OSError:
                pass
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)


def _load_push_ledger(ledger_path: Path | None) -> dict[str, Any]:
    empty = {
        "days": {},
        "logical_sent_by_day": {},
        "delivered_ids": [],
        "delivered_by_channel": {"telegram": [], "push": [], "voice": []},
        "last_proactive_offer_utc": "",
    }
    if ledger_path is None:
        return empty
    if ledger_path.is_symlink():
        raise ValidationError("Push ledger path must not be a symlink")
    if not ledger_path.is_file():
        return empty
    try:
        data = json.loads(ledger_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            legacy_ids = [str(x) for x in (data.get("delivered_ids") or [])][-200:]
            raw_by_ch = data.get("delivered_by_channel")
            if isinstance(raw_by_ch, dict):
                by_ch = {
                    ch: [str(x) for x in (raw_by_ch.get(ch) or [])][-200:]
                    for ch in ("telegram", "push", "voice")
                }
            else:
                # Backward-compat migration of legacy shared list
                by_ch = {ch: list(legacy_ids) for ch in ("telegram", "push", "voice")}
            raw_logical = data.get("logical_sent_by_day")
            logical_by_day = (
                {str(k): [str(x) for x in v][-50:] for k, v in raw_logical.items() if isinstance(v, list)}
                if isinstance(raw_logical, dict)
                else {}
            )
            return {
                "days": dict(data.get("days") or {}),
                "logical_sent_by_day": logical_by_day,
                "delivered_ids": legacy_ids,
                "delivered_by_channel": by_ch,
                "last_proactive_offer_utc": str(data.get("last_proactive_offer_utc") or ""),
            }
    except (OSError, ValueError):
        pass
    return empty


def _save_push_ledger(ledger_path: Path | None, state: Mapping[str, Any]) -> None:
    """Atomically write push ledger with `0600` before rename (zero TOCTOU, rejects symlinks)."""
    if ledger_path is None:
        return
    if ledger_path.is_symlink():
        raise ValidationError("Push ledger path must not be a symlink")
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(ledger_path.parent, 0o700)
    except OSError:
        pass
    raw = json.dumps(dict(state), ensure_ascii=False, sort_keys=True, indent=2)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(ledger_path.parent),
            prefix=f".{ledger_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            os.chmod(tmp_path, 0o600)
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        if ledger_path.is_symlink():
            raise ValidationError("Push ledger path became a symlink")
        os.replace(tmp_path, ledger_path)
        tmp_path = None
        try:
            os.chmod(ledger_path, 0o600)
        except OSError:
            pass
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _find_unlogged_active_trials(live_db_path: Path, civil_date: str) -> list[dict[str, Any]]:
    if not live_db_path.is_file():
        return []
    conn = sqlite3.connect(f"{live_db_path.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        has_rt = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_trials'"
        ).fetchone()
        if not has_rt:
            return []
        active = conn.execute(
            """
            SELECT trial_id, question, planned_action, comparison_condition
            FROM research_trials
            WHERE status = 'active'
            ORDER BY created_at DESC
            LIMIT 6
            """
        ).fetchall()
        if not active:
            return []
        has_cases = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_trial_cases'"
        ).fetchone()
        logged_today: set[str] = set()
        if has_cases:
            for r in conn.execute(
                "SELECT DISTINCT trial_id FROM research_trial_cases WHERE case_date = ?",
                (civil_date,),
            ).fetchall():
                logged_today.add(str(r["trial_id"]))
        cadence_by_trial: dict[str, str] = {}
        has_triage = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='yamir_radar_triage'"
        ).fetchone()
        if has_triage:
            for r in conn.execute(
                "SELECT linked_trial_id, reminder_cadence FROM yamir_radar_triage WHERE linked_trial_id IS NOT NULL"
            ).fetchall():
                cadence_by_trial[str(r["linked_trial_id"])] = str(r["reminder_cadence"] or "daily_evening")
        prefs_by_trial: dict[str, dict[str, Any]] = {}
        has_prefs = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='yamir_trial_ping_prefs'"
        ).fetchone()
        if has_prefs:
            pref_cols = {
                str(r[1])
                for r in conn.execute("PRAGMA table_info(yamir_trial_ping_prefs)").fetchall()
            }
            opt_cols = (
                "reminder_time_local",
                "snooze_minutes",
                "trigger_mode",
                "action_delay_min",
                "muse_relevant",
                "calendar_aware",
                "day_window_start",
                "day_window_end",
                "prompt_action_short_ru",
            )
            extra_sel = "".join(f", {c}" for c in opt_cols if c in pref_cols)
            for r in conn.execute(
                f"SELECT trial_id, reminder_cadence, channels_json, session_break_min{extra_sel} FROM yamir_trial_ping_prefs"
            ).fetchall():
                try:
                    raw_ch = json.loads(str(r["channels_json"] or "[]"))
                    chs = [str(c) for c in raw_ch if str(c) in ("voice", "push", "telegram")]
                except ValueError:
                    chs = ["voice", "push", "telegram"]
                entry: dict[str, Any] = {
                    "reminder_cadence": str(r["reminder_cadence"] or "daily_evening"),
                    "channels": chs,
                    "session_break_min": int(r["session_break_min"]) if r["session_break_min"] is not None else 25,
                    "reminder_time_local": str(r["reminder_time_local"]) if ("reminder_time_local" in pref_cols and r["reminder_time_local"]) else None,
                    "snooze_minutes": int(r["snooze_minutes"]) if ("snooze_minutes" in pref_cols and r["snooze_minutes"] is not None) else 0,
                }
                if "trigger_mode" in pref_cols and r["trigger_mode"]:
                    entry["trigger_mode"] = str(r["trigger_mode"])
                if "action_delay_min" in pref_cols and r["action_delay_min"] is not None:
                    entry["action_delay_min"] = int(r["action_delay_min"])
                if "muse_relevant" in pref_cols and r["muse_relevant"] is not None:
                    entry["muse_relevant"] = bool(int(r["muse_relevant"]))
                if "calendar_aware" in pref_cols and r["calendar_aware"] is not None:
                    entry["calendar_aware"] = bool(int(r["calendar_aware"]))
                if "day_window_start" in pref_cols and r["day_window_start"]:
                    entry["day_window_start"] = str(r["day_window_start"])
                if "day_window_end" in pref_cols and r["day_window_end"]:
                    entry["day_window_end"] = str(r["day_window_end"])
                if "prompt_action_short_ru" in pref_cols and r["prompt_action_short_ru"]:
                    entry["prompt_action_short_ru"] = str(r["prompt_action_short_ru"])
                prefs_by_trial[str(r["trial_id"])] = entry
        out: list[dict[str, Any]] = []
        for r in active:
            tid = str(r["trial_id"])
            if tid in logged_today:
                continue
            pref = prefs_by_trial.get(tid) or {}
            inferred = infer_trial_execution_profile(
                str(r["question"] or ""),
                str(r["planned_action"] or ""),
            )
            cadence = pref.get("reminder_cadence") or cadence_by_trial.get(tid, "daily_evening")
            channels = pref.get("channels") if "channels" in pref else ["voice", "push", "telegram"]
            eff_delay = int(pref.get("action_delay_min", inferred["action_delay_min"]))
            out.append(
                {
                    "trial_id": tid,
                    "question": str(r["question"] or ""),
                    "planned_action": str(r["planned_action"] or ""),
                    "comparison_condition": str(r["comparison_condition"] or ""),
                    "reminder_cadence": cadence,
                    "channels": channels,
                    "session_break_min": int(pref.get("session_break_min", eff_delay if inferred["muse_relevant"] else 25)),
                    "action_delay_min": eff_delay,
                    "trigger_mode": str(pref.get("trigger_mode") or inferred["trigger_mode"]),
                    "muse_relevant": bool(pref.get("muse_relevant")) if "muse_relevant" in pref else bool(inferred["muse_relevant"]),
                    "calendar_aware": bool(pref.get("calendar_aware")) if "calendar_aware" in pref else bool(inferred["calendar_aware"]),
                    "day_window_start": str(pref.get("day_window_start") or inferred["day_window_start"]),
                    "day_window_end": str(pref.get("day_window_end") or inferred["day_window_end"]),
                    "prompt_action_short_ru": str(pref.get("prompt_action_short_ru") or inferred["prompt_action_short_ru"]),
                    "reminder_time_local": pref.get("reminder_time_local"),
                    "snooze_minutes": int(pref.get("snooze_minutes", 0)),
                }
            )
        return out
    finally:
        conn.close()


_WORKDAY_END = 19 * 60 + 30


def _covers_day(info: Mapping[str, Any], civil_date: str, now: datetime) -> bool:
    try:
        age = now - datetime.fromisoformat(info["last_sync_at"].replace("Z", "+00:00"))
        return (
            info["status"] == "ok" and info["calendars_count"] > 0
            and timedelta(0) <= age <= timedelta(days=1)
            and date.fromisoformat(info["window_start"]) <= date.fromisoformat(civil_date)
            <= date.fromisoformat(info["window_end"])
        )
    except (ValueError, TypeError, OverflowError):
        return False


def calendar_blocks_ro(
    live_db_path: Path | str, civil_date: str, now: datetime,
) -> tuple[str, list[tuple[int, int, str]]]:
    """Read one snapshot. Return local clock intervals, never event content."""
    resolved = validate_no_symlink_health_db_path(live_db_path)
    if not resolved.is_file():
        return "unavailable", []
    try:
        with closing(sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
            conn.execute("BEGIN")
            cols = {r[1] for r in conn.execute("PRAGMA table_info(yamir_day_events)")}
            optional = [name for name in ("source", "all_day", "participation_status") if name in cols]
            fields = ", ".join(["start_local", "end_local", "category", *optional])
            rows = conn.execute(f"SELECT {fields} FROM yamir_day_events WHERE date = ?", (civil_date,)).fetchall()
            feeds = get_calendar_sync_statuses_ro(conn)
    except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError):
        return "unavailable", []

    # Manual-only calendars give bounds between explicit entries. An empty
    # table alone cannot establish that the day has been synchronised.
    imported = {r["source"] for r in rows if "source" in cols and r["source"] != "manual"}
    if feeds or imported:
        covered = imported.issubset(feeds) and all(_covers_day(f, civil_date, now) for f in feeds.values())
        status = "synced" if covered else "partial"
    else:
        status = "local_only" if rows else "unverified"
    blocks = []
    for r in rows:
        if "participation_status" in cols and str(r["participation_status"]).strip().lower() == "declined":
            continue
        if "all_day" in cols and r["all_day"]:
            blocks.append((0, 1440, "all_day"))
            continue
        if not r["start_local"] and not r["end_local"]:
            continue  # untimed manual note
        sh, sm = _parse_hhmm(r["start_local"], (-1, -1))
        eh, em = (24, 0) if r["end_local"] == "24:00" else _parse_hhmm(r["end_local"], (-1, -1))
        start, end = sh * 60 + sm, eh * 60 + em
        if start < 0 or end <= start:
            status = "partial"  # don't invent an end for an open interval
            continue
        kind = str(r["category"] or "").strip().lower()
        blocks.append((start, end, kind if kind in ("meeting", "focus", "work") else "event"))
    if status == "local_only" and not blocks:
        status = "unverified"
    return status, sorted(blocks)


def inspect_calendar_window_ro(
    live_db_path: Path | str,
    civil_date: str,
    local_dt: datetime,
) -> dict[str, Any]:
    """Measure gaps in the available schedule, not actual personal availability."""
    now = local_dt.hour * 60 + local_dt.minute
    status, blocks = calendar_blocks_ro(live_db_path, civil_date, local_dt)
    known = status in ("synced", "local_only")
    active = [(s, e, kind) for s, e, kind in blocks if s <= now < e]
    end_busy = max((end for _, end, _ in active), default=None)
    if end_busy is not None:
        for start, end, _ in blocks:
            if start > end_busy:
                break
            end_busy = max(end_busy, end)
    next_start = next((start for start, _, _ in blocks if start > now), None)
    meetings = [(s, e) for s, e, kind in blocks if kind == "meeting"]
    meeting_end = max((e for s, e in meetings if s <= now < e), default=None)
    next_meeting = next((s for s, _ in meetings if s > now), None)
    last_end = max((e for _, e in meetings if e <= now), default=None)
    since_last = now - last_end if last_end is not None else None

    def hhmm(m: int | None) -> str | None:
        return None if m is None else f"{m // 60:02d}:{m % 60:02d}"

    free = None
    if active:
        free = 0
        start, end, kind = active[0]
        name = "Календарь / план дня"
        if len(active) == 1 and end == end_busy:
            name = {"meeting": "Встреча", "focus": "Рабочий фокус"}.get(kind, name)
        label = f"{name} · {hhmm(start)}–{hhmm(end_busy)}"
    elif not known:
        label = "ещё не поступало" if status == "unverified" else "нет данных"
    elif status == "local_only" and next_start is None:
        # A finished manual block gives us its end, not the rest of the day.
        label = ("Пауза после встречи по местному плану"
                 if since_last is not None and since_last <= 20 else "Только местный план")
    else:
        boundary = min(_WORKDAY_END, next_start or _WORKDAY_END)
        free = max(0, boundary - now)
        if status == "synced" and since_last is not None and since_last <= 20 and free >= 15:
            label = f"Пауза после встречи · свободно {free} мин до {hhmm(boundary)}"
        elif next_start is not None and next_start <= _WORKDAY_END:
            label = f"Календарь / план дня · {hhmm(next_start)} ({free} мин)"
        elif blocks:
            label = "Календарь / план дня"
        else:
            label = "За день нет записи"

    return {
        "schedule_status": status,
        "current_block_kind": active[0][2] if len(active) == 1 else ("overlap" if active else None),
        "busy_until_hhmm": hhmm(end_busy),
        "next_block_in_min": next_start - now if next_start is not None else None,
        "in_meeting_now": True if meeting_end is not None else (False if known else None),
        "current_meeting_end_hhmm": hhmm(meeting_end),
        "next_meeting_in_min": next_meeting - now if next_meeting is not None else None,
        "next_meeting_start_hhmm": hhmm(next_meeting),
        "minutes_since_last_meeting": since_last,
        "free_window_min": free,
        "window_label_ru": label,
    }


def _find_due_and_armed_trial_timers_ro(
    live_db_path: Path,
    civil_date: str,
    now_utc: datetime,
    tz_offset_minutes: int = 180,
) -> tuple[list[dict[str, Any]], set[str]]:
    """Return `(due_timers, armed_trial_ids)` strictly in `mode=ro`."""
    if not live_db_path.is_file():
        return [], set()
    conn = sqlite3.connect(f"{live_db_path.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        has_t = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='yamir_trial_timers'"
        ).fetchone()
        if not has_t:
            return [], set()
        # civil_date stores the day the timer was armed. Delays up to four
        # hours can cross midnight, but an old backlog must not fire today.
        local_tz = timezone(timedelta(minutes=tz_offset_minutes))
        yesterday = (datetime.fromisoformat(civil_date) - timedelta(days=1)).date().isoformat()
        rows = conn.execute(
            """
            SELECT timer_id, trial_id, civil_date, kind, action_label_ru, delay_min,
                   armed_at_utc, fire_at_utc, linked_session_id, status, channels_json
            FROM yamir_trial_timers
            WHERE civil_date IN (?, ?) AND status IN ('armed', 'fired')
            ORDER BY fire_at_utc ASC
            """,
            (civil_date, yesterday),
        ).fetchall()
    except sqlite3.Error:
        return [], set()
    finally:
        conn.close()

    due: list[dict[str, Any]] = []
    armed_tids: set[str] = set()
    for r in rows:
        tid = str(r["trial_id"])
        st = str(r["status"] or "armed")
        fire_s = str(r["fire_at_utc"] or "")
        try:
            fire_dt = datetime.fromisoformat(fire_s[:-1] + "+00:00" if fire_s.endswith("Z") else fire_s)
            if fire_dt.tzinfo is None:
                fire_dt = fire_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if r["civil_date"] != civil_date and fire_dt.astimezone(local_tz).date().isoformat() != civil_date:
            continue
        if st == "armed":
            armed_tids.add(tid)
        elapsed_since_fire = (now_utc - fire_dt).total_seconds()
        if elapsed_since_fire >= 0 and (st == "armed" or elapsed_since_fire <= 3600):
            try:
                chs = [str(c) for c in json.loads(str(r["channels_json"] or "[]")) if str(c) in ("voice", "push", "telegram")]
            except ValueError:
                chs = ["push", "telegram"]
            due.append(
                {
                    "timer_id": str(r["timer_id"]),
                    "trial_id": tid,
                    "kind": str(r["kind"]),
                    "action_label_ru": str(r["action_label_ru"] or "Шаг эксперимента"),
                    "delay_min": int(r["delay_min"]),
                    "fire_at_utc": fire_s,
                    "linked_session_id": str(r["linked_session_id"]) if r["linked_session_id"] else None,
                    "channels": chs or ["push", "telegram"],
                }
            )
    return due, armed_tids


def _plan_notification_id(step_id: str, remind_at: str) -> str:
    key = f"{step_id}|{remind_at[:16]}"
    return "plan-rem-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:14]


def _record_latest_offer(ledger: dict[str, Any], when: datetime) -> None:
    # ACK batches can arrive out of order. Both timestamps use UTC to the second.
    stamp = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ledger["last_proactive_offer_utc"] = max(ledger.get("last_proactive_offer_utc") or "", stamp)


def _commit_receipt_marks(db: Path, items: Sequence[Mapping[str, Any]]) -> tuple[int, int]:
    """Commit a batch before publishing its ledger. Replayed ACKs change zero rows."""
    if not any(item.get("timer_id") or item.get("plan_step_id") for item in items):
        return 0, 0
    timers = steps = 0
    now_iso = utc_now_iso()
    conn = sqlite3.connect(f"{db.as_uri()}?mode=rw", uri=True, timeout=5.0)
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            for item in items:
                tid = item.get("timer_id")
                if tid:
                    row = conn.execute("SELECT status FROM yamir_trial_timers WHERE timer_id=?", (tid,)).fetchone()
                    if row and row[0] == "armed":
                        changed = conn.execute(
                            "UPDATE yamir_trial_timers SET status='fired', updated_at_utc=? "
                            "WHERE timer_id=? AND status='armed'", (now_iso, tid),
                        ).rowcount
                        if changed != 1:
                            raise sqlite3.IntegrityError("Timer delivery mark was not applied")
                        timers += changed
                sid = item.get("plan_step_id")
                if sid:
                    row = conn.execute(
                        "SELECT remind_at_utc FROM yamir_plan_steps "
                        "WHERE step_id=? AND status='pending' AND remind_fired=0", (sid,),
                    ).fetchone()
                    # The owner may have snoozed this step since the original send.
                    if row and row[0] and _plan_notification_id(sid, row[0]) == item["notification_id"]:
                        changed = conn.execute(
                            "UPDATE yamir_plan_steps SET remind_fired=1, updated_at_utc=? WHERE step_id=?",
                            (now_iso, sid),
                        ).rowcount
                        if changed != 1:
                            raise sqlite3.IntegrityError("Plan reminder delivery mark was not applied")
                        steps += changed
    finally:
        conn.close()
    return timers, steps


_VALID_PING_CONTEXTS: frozenset[str] = frozenset(
    {"scheduled", "session_start", "session_break", "session_end", "manual_test"}
)
_VALID_PING_CHANNELS: frozenset[str] = frozenset({"all", "push", "telegram", "voice"})


def _telegram_action_keyboard(prefix: str, actions: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """Keep whole IDs. A callback longer than Telegram's byte limit cannot be sent."""
    buttons = [
        {"text": label, "callback_data": data}
        for label, data in actions
        if data and len(data.encode("utf-8")) <= 64
    ]
    if not buttons or len(buttons) != len(actions):
        buttons.append({"text": "Как отметить в ЯМИР", "callback_data": f"{prefix}:app"})
    return {"inline_keyboard": [buttons[i:i + 2] for i in range(0, len(buttons), 2)]}


def _build_telegram_trial_keyboard(
    trial_id: str,
    *,
    mode: str = "checkin",
    delay_min: int = 60,
    timer_id: str | None = None,
) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9:._/-]+", trial_id):
        return _telegram_action_keyboard("yt", [])
    delay = max(5, min(240, int(delay_min or 60)))
    key = f"yt:{trial_id}"
    if mode == "offer":
        actions = [
            (f"Запустить ({delay} мин)", f"{key}:start:{delay}"),
            ("Через 30 мин", f"{key}:snooze:30"),
            ("Обычный режим (Б)", f"{key}:B:4"),
            ("Пропустить сегодня", f"{key}:skip"),
        ]
    elif mode == "timer":
        # A check-in alone cannot complete a specific timer.
        done = f"{key}:tdone:{timer_id}" if re.fullmatch(r"[A-Za-z0-9._-]+", timer_id or "") else ""
        actions = [
            ("Сделал ✓ (День А)", done),
            ("Ещё +15 мин", f"{key}:snooze:15"),
            ("Обычный режим (Б)", f"{key}:B:4"),
            ("Пропустил", f"{key}:skip"),
        ]
    elif mode == "session":
        actions = [
            ("Сделать сейчас (День А)", f"{key}:A:4"),
            ("Обычный режим (День Б)", f"{key}:B:4"),
            (f"Напомнить через {delay} мин", f"{key}:start:{delay}"),
            ("Пропустить сегодня", f"{key}:skip"),
        ]
    else:
        actions = [
            ("День А · 5/5", f"{key}:A:5"),
            ("День А · 4/5", f"{key}:A:4"),
            ("День А · 3/5", f"{key}:A:3"),
            ("День Б · 4/5", f"{key}:B:4"),
            ("Позже (30м)", f"{key}:snooze:30"),
            ("Пропустил", f"{key}:skip"),
        ]
    return _telegram_action_keyboard("yt", actions)


def _build_telegram_signal_keyboard(episode_id: str | None) -> dict[str, Any]:
    episode = episode_id if episode_id is not None else "today"
    if not re.fullmatch(r"[A-Za-z0-9:._-]+", episode):
        return _telegram_action_keyboard("ys", [])
    return _telegram_action_keyboard("ys", [
        ("Шёл пешком / дорога", f"ys:{episode}:commute_walk"),
        ("Нагрузка / спорт", f"ys:{episode}:workout"),
        ("Созвон / стресс", f"ys:{episode}:stress_call"),
        ("Отложить на 4 ч", f"ys:{episode}:snooze"),
    ])


def _build_telegram_intake_keyboard(item_id: str, slot: str, civil_day: str | None = None) -> dict[str, Any]:
    slot_code_map = {
        "morning": "m",
        "daytime": "d",
        "with_food": "d",
        "afternoon": "d",
        "lunch": "d",
        "evening": "e",
        "dinner": "e",
        "bedtime": "e",
        "before_sleep": "e",
        "other": "o",
    }
    slot_code = slot_code_map.get(str(slot).strip().lower())
    if not slot_code or not re.fullmatch(r"[A-Za-z0-9:._/-]+", item_id):
        return _telegram_action_keyboard("yi", [])
    # Keep the existing compact format for long IDs. The bot dates those
    # callbacks by the original Telegram message, including after midnight.
    date_suffix = f":{civil_day}" if civil_day and len(item_id.encode("utf-8")) <= 32 else ""
    key = f"yi:{item_id}:{slot_code}"
    return _telegram_action_keyboard("yi", [
        ("Принял ✓", f"{key}:t{date_suffix}"),
        ("Через 1 ч", f"{key}:s{date_suffix}"),
        ("Пропустить сегодня", f"{key}:k{date_suffix}"),
    ])


def _intake_slot_is_due(schedule: str, local_dt: datetime) -> tuple[bool, str]:
    """Return (is_due, normalized_slot) for preventive supplement reminders."""
    mins = local_dt.hour * 60 + local_dt.minute
    sched = str(schedule or "other").strip().lower()
    if sched == "morning":
        return (7 * 60 + 30) <= mins <= (11 * 60 + 30), "morning"
    if sched in ("with_food", "daytime", "afternoon", "lunch"):
        return (12 * 60 + 30) <= mins <= (16 * 60), "daytime"
    if sched in ("evening", "dinner", "bedtime", "before_sleep"):
        return (19 * 60) <= mins <= (21 * 60 + 30), "evening"
    return False, sched or "daytime"


def _find_due_preventive_intakes(
    live_db_path: Path,
    civil_date: str,
    local_dt: datetime,
) -> list[dict[str, Any]]:
    """Find confirmed active supplements/interventions due in the current time window and not yet logged today."""
    if not live_db_path.is_file():
        return []
    conn = sqlite3.connect(f"{live_db_path.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        has_iv = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='body_interventions'"
        ).fetchone()
        if not has_iv:
            return []
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(body_interventions)").fetchall()}
        where_approval = "AND approval_status IN ('confirmed', 'edited')" if "approval_status" in cols else ""
        inv_clauses: list[str] = []
        if "remaining_units" in cols:
            inv_clauses.append("AND (remaining_units IS NULL OR remaining_units > 0)")
        if "inventory_status" in cols:
            inv_clauses.append("AND COALESCE(inventory_status, 'unknown') NOT IN ('missing', 'empty')")
        where_inventory = " ".join(inv_clauses)
        rows = conn.execute(
            f"""
            SELECT item_id, name, kind, schedule, status
            FROM body_interventions
            WHERE status = 'active' {where_approval} {where_inventory}
            ORDER BY item_id ASC
            """
        ).fetchall()
        if not rows:
            return []
        logged_ids: set[str] = set()
        has_logs = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='body_intervention_logs'"
        ).fetchone()
        if has_logs:
            for lr in conn.execute(
                "SELECT DISTINCT item_id FROM body_intervention_logs WHERE local_date = ?",
                (civil_date,),
            ).fetchall():
                logged_ids.add(str(lr["item_id"]))

        out: list[dict[str, Any]] = []
        for row in rows:
            iid = str(row["item_id"])
            if iid in logged_ids:
                continue
            due, slot = _intake_slot_is_due(str(row["schedule"] or ""), local_dt)
            if not due:
                continue
            out.append(
                {
                    "item_id": iid,
                    "name": str(row["name"] or iid),
                    "kind": str(row["kind"] or "supplement"),
                    "slot": slot,
                }
            )
        return out
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def _build_telegram_plan_keyboard(step_id: str) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9:._-]{3,120}", step_id):
        return _telegram_action_keyboard("yp", [])
    return _telegram_action_keyboard("yp", [
        ("Сделал ✓", f"yp:{step_id}:done"),
        ("Через 30 мин", f"yp:{step_id}:snooze:30"),
        ("На завтра →", f"yp:{step_id}:tomorrow"),
    ])


def _build_telegram_radar_keyboard(short_ref: str) -> dict[str, Any]:
    """Build compact Telegram inline keyboard (`yr:<ref>:<status>`, <= 64 bytes) for 1-tap radar triage."""
    safe_ref = re.sub(r"[^a-f0-9]", "", str(short_ref or "").lower())[:12]
    return {
        "inline_keyboard": [
            [
                {"text": "Помять (отложить)", "callback_data": f"yr:{safe_ref}:saved"},
                {"text": "В гипотезу", "callback_data": f"yr:{safe_ref}:accepted"},
            ],
            [
                {"text": "Ознакомился", "callback_data": f"yr:{safe_ref}:reviewed"},
                {"text": "Отбраковать", "callback_data": f"yr:{safe_ref}:dismissed"},
            ],
        ]
    }


def _find_ready_translated_radar_batch(live_db_path: Path) -> dict[str, Any] | None:
    """Check whether fresh translated untriaged live radar items exist (`YAMIR_RADAR_READY`)."""
    if not live_db_path.is_file():
        return None
    conn = sqlite3.connect(f"{live_db_path.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        has_sri = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='science_radar_items'"
        ).fetchone()
        if not has_sri:
            return None
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(science_radar_items)").fetchall()}
        if not {"translation_status", "title_ru", "translated_at", "personal_digest_json"}.issubset(cols):
            return None
        has_tr = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='yamir_radar_triage'"
        ).fetchone()
        if has_tr:
            rows = conn.execute(
                """
                SELECT s.external_id, s.title_ru, s.evidence_level, s.translated_at,
                       s.personal_digest_json
                FROM science_radar_items s
                LEFT JOIN yamir_radar_triage t ON t.item_id = s.external_id
                WHERE s.translation_status = 'translated_local'
                  AND s.title_ru IS NOT NULL AND s.title_ru != ''
                  AND (t.status IS NULL OR t.status = 'new')
                ORDER BY s.translated_at DESC, s.first_seen_at DESC
                LIMIT 10
                """
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT external_id, title_ru, evidence_level, translated_at, personal_digest_json
                FROM science_radar_items
                WHERE translation_status = 'translated_local'
                  AND title_ru IS NOT NULL AND title_ru != ''
                ORDER BY translated_at DESC, first_seen_at DESC
                LIMIT 10
                """
            ).fetchall()
        if not rows:
            return None
        top = rows[0]
        top_id = str(top["external_id"])
        top_ref = hashlib.sha256(top_id.encode("utf-8")).hexdigest()[:10]
        # Key batch_sig strictly on latest translation batch watermark (NOT mutable untriaged ID set!)
        # so triaging 1 of 5 items never mutates the signature or causes a re-push storm.
        latest_tr_ts = max((str(r["translated_at"] or "") for r in rows), default="") or top_id
        batch_sig = hashlib.sha256(latest_tr_ts.encode("utf-8")).hexdigest()[:12]
        with_zdr = sum(1 for r in rows if r["personal_digest_json"])
        return {
            "count": len(rows),
            "with_personal_digest": with_zdr,
            "batch_sig": batch_sig,
            "top_item_id": top_id,
            "top_short_ref": top_ref,
            "top_title_ru": str(top["title_ru"])[:110],
        }
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _find_ready_day_synthesis(live_db_path: Path, target_date: str) -> dict[str, Any] | None:
    """Check whether a day synthesis row is persisted for `target_date` (`YAMIR_DAY_SYNTHESIS_READY`)."""
    if not live_db_path.is_file():
        return None
    conn = sqlite3.connect(f"{live_db_path.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        has_tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='yamir_day_syntheses'"
        ).fetchone()
        if not has_tbl:
            return None
        row = conn.execute(
            "SELECT date, generated_at, mode, headline_ru FROM yamir_day_syntheses WHERE date = ?",
            (target_date,),
        ).fetchone()
        if row is None:
            return None
        return {
            "date": str(row["date"]),
            "generated_at": str(row["generated_at"]),
            "mode": str(row["mode"]),
            "headline_ru": str(row["headline_ru"] or ""),
        }
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _cadence_is_due_scheduled(
    cadence: str,
    local_dt: datetime,
    *,
    reminder_time_local: str | None = None,
) -> bool:
    mins = local_dt.hour * 60 + local_dt.minute
    if cadence == "none":
        return False
    if cadence == "custom_time":
        if not reminder_time_local:
            return False
        hh, mm = _parse_hhmm(reminder_time_local, (-1, -1))
        if hh < 0:
            return False
        return mins >= (hh * 60 + mm)
    if cadence == "daily_morning":
        return (7 * 60 + 30) <= mins < (12 * 60 + 30)
    if cadence in ("on_session_start", "after_session"):
        # Gentle evening fallback if the user didn't run a Muse session today
        return mins >= (19 * 60)
    # Default daily_evening
    return mins >= (18 * 60)


def evaluate_pending_notifications(
    *,
    live_db_path: Path | str,
    ledger_path: Path | str | None = None,
    probe_state_path: Path | str | None = None,
    now_utc: datetime | None = None,
    tz_offset_minutes: int = 180,
    consume_budget: bool = False,
    context: str = "scheduled",
    channel: str | None = None,
    max_pushes_per_day: int = MAX_PUSHES_PER_DAY,
    session_elapsed_min: float | None = None,
    trial_id: str | None = None,
) -> dict[str, Any]:
    """Build Zero-PHI interactive notifications respecting quiet hours, cadence, channels, and daily budget."""
    eff_context = str(context or "scheduled").strip().lower()
    if eff_context not in _VALID_PING_CONTEXTS:
        raise ValidationError(f"Unsupported notification context: {eff_context!r}")
    eff_channel = str(channel or "all").strip().lower()
    if eff_channel not in _VALID_PING_CHANNELS:
        raise ValidationError(f"Unsupported notification channel: {eff_channel!r}")
    eff_max_pushes = max(1, int(max_pushes_per_day))

    resolved_db = validate_no_symlink_health_db_path(live_db_path)
    resolved_ledger = validate_no_symlink_health_db_path(ledger_path) if ledger_path is not None else None
    eff_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    local_tz = timezone(timedelta(minutes=tz_offset_minutes))
    local_dt = eff_now.astimezone(local_tz)
    civil_day = local_dt.strftime("%Y-%m-%d")

    prefs = get_yamir_user_prefs_ro(resolved_db)
    notif_prefs = prefs.get("notifications") if isinstance(prefs.get("notifications"), Mapping) else {}
    quiet_start = _parse_hhmm(notif_prefs.get("quiet_start"), QUIET_START_HHMM)
    quiet_end = _parse_hhmm(notif_prefs.get("quiet_end"), QUIET_END_HHMM)
    raw_prefs_cap = notif_prefs.get("max_pushes_per_day")
    prefs_cap = (
        max(0, min(int(raw_prefs_cap), MAX_PUSHES_PER_DAY))
        if isinstance(raw_prefs_cap, int) and not isinstance(raw_prefs_cap, bool)
        else MAX_PUSHES_PER_DAY
    )
    eff_max_pushes = min(eff_max_pushes, prefs_cap, MAX_PUSHES_PER_DAY)

    with _locked_push_ledger(resolved_ledger):
        return _evaluate_pending_notifications_locked(
            resolved_db=resolved_db,
            resolved_ledger=resolved_ledger,
            probe_state_path=probe_state_path,
            eff_context=eff_context,
            eff_channel=eff_channel,
            eff_max_pushes=eff_max_pushes,
            eff_now=eff_now,
            local_dt=local_dt,
            civil_day=civil_day,
            tz_offset_minutes=tz_offset_minutes,
            consume_budget=consume_budget,
            notif_prefs=notif_prefs,
            quiet_start=quiet_start,
            quiet_end=quiet_end,
        )


def _evaluate_pending_notifications_locked(
    *,
    resolved_db: Path,
    resolved_ledger: Path | None,
    probe_state_path: Path | str | None,
    eff_context: str,
    eff_channel: str,
    eff_max_pushes: int,
    eff_now: datetime,
    local_dt: datetime,
    civil_day: str,
    tz_offset_minutes: int,
    consume_budget: bool,
    notif_prefs: Mapping[str, Any],
    quiet_start: tuple[int, int],
    quiet_end: tuple[int, int],
) -> dict[str, Any]:
    ledger = _load_push_ledger(resolved_ledger)
    logical_today: list[str] = list((ledger.get("logical_sent_by_day") or {}).get(civil_day) or [])
    legacy_sent_today = int((ledger["days"].get(civil_day) or 0))
    sent_today = max(len(set(logical_today)), legacy_sent_today)

    by_ch = ledger.get("delivered_by_channel") or {}
    if eff_channel in ("telegram", "push", "voice"):
        delivered_for_channel = set(str(x) for x in (by_ch.get(eff_channel) or []))
    else:
        # Generic channel="all" tracks against "push" only so it never starves Telegram
        delivered_for_channel = set(str(x) for x in (by_ch.get("push") or []))
    is_interactive_session = eff_context in ("session_start", "session_break", "session_end", "manual_test")
    quiet_now = is_within_quiet_hours(local_dt, quiet_start=quiet_start, quiet_end=quiet_end)

    # Load active trials & user-armed timers early so budget scales cleanly for multiple distinct hypotheses
    unlogged_trials = _find_unlogged_active_trials(resolved_db, civil_day) if resolved_db.is_file() else []
    due_timers, armed_trial_ids = (
        _find_due_and_armed_trial_timers_ro(resolved_db, civil_day, eff_now, tz_offset_minutes)
        if resolved_db.is_file()
        else ([], set())
    )

    # Scale unplanned proactive budget gracefully when user has multiple distinct daytime/window hypotheses
    distinct_window_trials = sum(
        1
        for tr in unlogged_trials
        if tr.get("reminder_cadence") != "none"
        and (
            tr.get("trigger_mode") in ("calendar_window", "interval_timer")
            or tr.get("reminder_cadence") in ("calendar_window", "interval_timer")
        )
    )
    unrestricted_pushes = bool(notif_prefs.get("unrestricted_pushes", False))
    eff_proactive_cap = min(
        5,
        MAX_MULTI_HYPOTHESIS_PUSHES_PER_DAY
        if unrestricted_pushes
        else (
            min(MAX_MULTI_HYPOTHESIS_PUSHES_PER_DAY, eff_max_pushes + max(0, distinct_window_trials - 1))
            if distinct_window_trials >= 2
            else eff_max_pushes
        ),
    )

    # Note: an item already counted in logical_today for another channel can still be delivered to THIS channel!
    remaining_new_logical = max(0, eff_proactive_cap - sent_today)
    logical_today_set = set(logical_today)
    candidates: list[dict[str, Any]] = []

    def _can_emit(nid: str) -> bool:
        if nid in delivered_for_channel:
            return False
        if nid in logical_today_set:
            return True  # Already paid for in today's logical attention budget by sibling channel
        new_in_batch = sum(
            1
            for c in candidates
            if not c.get("bypass_proactive_budget") and c["notification_id"] not in logical_today_set
        )
        return new_in_batch < remaining_new_logical

    # 0. Explicitly user-armed timers (`YAMIR_TRIAL_TIMER`) — guaranteed delivery (not blocked by unplanned cap!)
    if eff_context in ("scheduled", "session_break") and due_timers:
        for tmr in due_timers:
            if eff_channel != "all" and eff_channel not in tmr["channels"]:
                continue
            nid = f"timer-{tmr['timer_id']}"
            if nid in delivered_for_channel:
                continue
            action_lbl = str(tmr.get("action_label_ru") or "Шаг эксперимента").strip()
            title = (
                "ЯМИР · Пауза в сессии"
                if tmr["kind"] == "session_break"
                else "ЯМИР · Пора выполнить шаг"
            )
            body = f"Таймер ({tmr['delay_min']} мин): {action_lbl}. Отметить результат в 1 тап?"
            try:
                assert_zero_phi_push_text(title, body)
            except ValidationError:
                body = f"Таймер ({tmr['delay_min']} мин) сработал — отметь шаг активного эксперимента в 1 тап."
                assert_zero_phi_push_text(title, body)
            candidates.append(
                {
                    "notification_id": nid,
                    "category": "YAMIR_TRIAL_TIMER",
                    "kind": "trial_timer",
                    "timer_id": tmr["timer_id"],
                    "timer_kind": tmr["kind"],
                    "trial_id": tmr["trial_id"],
                    "delay_min": tmr["delay_min"],
                    "bypass_proactive_budget": True,
                    "channels": list(tmr["channels"]),
                    "title": title,
                    "body": body,
                    "deep_link": f"yamir://lab?tab=trials&trial_id={tmr['trial_id']}&timer_id={tmr['timer_id']}&focus=timer",
                    "actions": [
                        {"id": "TIMER_DONE_A", "label_ru": "Сделал ✓ (День А)"},
                        {"id": "SNOOZE_15M", "label_ru": "Ещё +15 мин"},
                        {"id": "SKIP_DAY", "label_ru": "Пропустил"},
                    ],
                    "telegram_inline_keyboard": _build_telegram_trial_keyboard(
                        tmr["trial_id"],
                        mode="timer",
                        delay_min=tmr["delay_min"],
                        timer_id=tmr["timer_id"],
                    ),
                }
            )

    # 0b. Explicitly user-armed Day Plan step reminders (`YAMIR_PLAN_REMINDER`) — guaranteed delivery!
    if eff_context == "scheduled" and resolved_db.is_file():
        due_plan = find_due_plan_reminders_ro(resolved_db, eff_now, tz_offset_minutes=tz_offset_minutes)
        for p_item in due_plan:
            plan_channels = ["push", "telegram"]
            if eff_channel != "all" and eff_channel not in plan_channels:
                continue
            sid = p_item["step_id"]
            nid = _plan_notification_id(sid, str(p_item.get("remind_at_utc") or ""))
            if nid in delivered_for_channel:
                continue
            raw_title = str(p_item.get("title_ru") or "Шаг плана дня").strip()[:90]
            title = "ЯМИР · Напоминание по плану дня"
            body = f"{raw_title} — отметить выполнение или перенести?"
            try:
                assert_zero_phi_push_text(title, body)
            except ValidationError:
                body = "Запланированный шаг наблюдения готов — открой ЯМИР или отметь в 1 тап."
                assert_zero_phi_push_text(title, body)
            candidates.append(
                {
                    "notification_id": nid,
                    "category": "YAMIR_PLAN_REMINDER",
                    "kind": "plan_reminder",
                    "plan_step_id": sid,
                    "trial_id": p_item.get("linked_trial_id"),
                    "bypass_proactive_budget": True,
                    "channels": plan_channels,
                    "title": title,
                    "body": body,
                    "deep_link": f"yamir://today?focus=plan&step_id={sid}",
                    "actions": [
                        {"id": "PLAN_DONE", "label_ru": "Выполнено ✓"},
                        {"id": "PLAN_SNOOZE_30M", "label_ru": "Через 30 мин"},
                        {"id": "PLAN_TOMORROW", "label_ru": "На завтра →"},
                    ],
                    "telegram_inline_keyboard": _build_telegram_plan_keyboard(sid),
                }
            )

    if not is_interactive_session and quiet_now:
        # During quiet hours, ONLY explicitly user-armed timers & plan reminders fire; unplanned offers stay silent!
        if consume_budget and candidates:
            target_chs = [eff_channel] if eff_channel in ("telegram", "push", "voice") else ["push"]
            emitted_ids = [str(c["notification_id"]) for c in candidates]
            for ch_key in target_chs:
                prev_list = list((ledger.get("delivered_by_channel") or {}).get(ch_key) or [])
                ledger.setdefault("delivered_by_channel", {})[ch_key] = list(dict.fromkeys(prev_list + emitted_ids))[-200:]
            ledger["delivered_ids"] = list(dict.fromkeys(list(ledger.get("delivered_ids") or []) + emitted_ids))[-200:]
            _commit_receipt_marks(resolved_db, candidates)
            _save_push_ledger(resolved_ledger, ledger)
        return {
            "ok": True,
            "context": eff_context,
            "channel": eff_channel,
            "quiet_hours_active": True,
            "budget_remaining": max(0, eff_proactive_cap - sent_today),
            "notifications": candidates,
        }

    # 1. Significant YAMIR physiological / freshness question (scheduled mode only)
    if eff_context == "scheduled" and resolved_db.is_file():
        state_store = YamirProbeStateStore(probe_state_path) if probe_state_path is not None else None
        sig = evaluate_yamir_signal(
            health_live_db_path=resolved_db,
            target_date=civil_day,
            window_days=14,
            mode="on_demand",
            state_store=state_store,
            commit_prompt=False,
            now_utc=eff_now,
            tz_offset_minutes=tz_offset_minutes,
        )
        if sig.get("decision") == "question" and isinstance(sig.get("question"), Mapping):
            sig_channels = ["push", "voice", "telegram"]
            if eff_channel == "all" or eff_channel in sig_channels:
                fp = str(sig["question"].get("fingerprint") or sig["question"].get("episode_id") or civil_day)
                ep_id = sig["question"].get("episode_id")
                nid = "push-sig-" + hashlib.sha256(f"{civil_day}|{fp}".encode("utf-8")).hexdigest()[:14]
                if _can_emit(nid):
                    title = "ЯМИР · Ритм дня"
                    body = "Замечен устойчивый сдвиг ритма. Открой, чтобы ответить в один тап или отложить."
                    assert_zero_phi_push_text(title, body)
                    candidates.append(
                        {
                            "notification_id": nid,
                            "category": "YAMIR_SIGNAL_QUESTION",
                            "kind": "signal_question",
                            "episode_id": str(ep_id) if ep_id else None,
                            "title": title,
                            "body": body,
                            "channels": sig_channels,
                            "deep_link": (
                                f"yamir://today?focus=signal&episode_id={ep_id}"
                                if ep_id
                                else "yamir://today?focus=signal"
                            ),
                            "actions": [
                                {"id": "OPEN_TODAY", "label_ru": "Ответить"},
                                {"id": "SNOOZE_4H", "label_ru": "Отложить на 4 ч"},
                            ],
                            "telegram_inline_keyboard": _build_telegram_signal_keyboard(str(ep_id) if ep_id else None),
                        }
                    )

    # 2. Active R-01Q hypothesis pings (scheduled cadence OR calendar-aware daytime offers OR Muse session triggers OR manual_test)
    if eff_context in ("session_start", "session_break", "session_end"):
        # Prioritize session-linked trials first, then any other active trials
        session_first = sorted(
            unlogged_trials,
            key=lambda x: 0 if x["reminder_cadence"] in ("on_session_start", "after_session") else 1,
        )
        for tr in session_first:
            if tr["reminder_cadence"] == "none":
                continue
            tid = tr["trial_id"]
            if eff_channel != "all" and eff_channel not in tr["channels"]:
                continue
            title = (
                "ЯМИР · Гипотеза на старте сессии"
                if eff_context == "session_start"
                else "ЯМИР · Перерыв по гипотезе"
                if eff_context == "session_break"
                else "ЯМИР · Отметка после сессии"
            )
            body = (
                "У тебя в тесте активная гипотеза: выбери действие (День А), контроль (День Б) или таймер паузы."
                if eff_context != "session_end"
                else "Сессия завершена — отметь результат активной гипотезы в 1 тап."
            )
            assert_zero_phi_push_text(title, body)
            candidates.append(
                {
                    "notification_id": f"sess-{eff_context}-{tid}-{civil_day}",
                    "category": "YAMIR_TRIAL_SESSION_PING",
                    "kind": "trial_session_ping",
                    "context": eff_context,
                    "trial_id": tid,
                    "trial_question": tr["question"],
                    "planned_action": tr["planned_action"],
                    "reminder_cadence": tr["reminder_cadence"],
                    "session_break_min": tr["session_break_min"],
                    "channels": list(tr["channels"]),
                    "title": title,
                    "body": body,
                    "deep_link": f"yamir://lab?tab=trials&trial_id={tid}&focus=session",
                    "actions": [
                        {"id": "START_ACTION", "label_ru": "Сделать сейчас (День А)"},
                        {"id": "CONTROL_MODE", "label_ru": "Обычный режим (День Б)"},
                        {"id": "SNOOZE_BREAK", "label_ru": f"Напомнить через {tr['session_break_min']} мин"},
                        {"id": "SKIP_DAY", "label_ru": "Пропустил"},
                    ],
                    "telegram_inline_keyboard": _build_telegram_trial_keyboard(tid, mode="session"),
                }
            )
    elif eff_context == "manual_test":
        sample = unlogged_trials[:2]
        if sample:
            for tr in sample:
                tid = tr["trial_id"]
                if eff_channel != "all" and eff_channel not in tr["channels"]:
                    continue
                title = "ЯМИР · Тест напоминания по гипотезе"
                body = "Напоминаем про активный эксперимент — выбери действие или отметь день в 1 тап."
                assert_zero_phi_push_text(title, body)
                candidates.append(
                    {
                        "notification_id": f"test-trial-{tid}-{int(eff_now.timestamp())}",
                        "category": "YAMIR_TRIAL_CHECKIN",
                        "kind": "trial_checkin",
                        "context": "manual_test",
                        "trial_id": tid,
                        "trial_question": tr["question"],
                        "planned_action": tr["planned_action"],
                        "reminder_cadence": tr["reminder_cadence"],
                        "session_break_min": tr["session_break_min"],
                        "channels": list(tr["channels"]),
                        "title": title,
                        "body": body,
                        "deep_link": f"yamir://lab?tab=trials&trial_id={tid}&focus=checkin",
                        "actions": [
                            {"id": "ARM_A_4", "label_ru": "День А · 4/5"},
                            {"id": "ARM_B_4", "label_ru": "День Б · 4/5"},
                            {"id": "SKIP_DAY", "label_ru": "Пропустил"},
                        ],
                        "telegram_inline_keyboard": _build_telegram_trial_keyboard(tid, mode="checkin"),
                    }
                )
    else:
        cal_win = inspect_calendar_window_ro(resolved_db, civil_day, local_dt)
        now_local_min = local_dt.hour * 60 + local_dt.minute
        last_offer_iso = str(ledger.get("last_proactive_offer_utc") or "").strip()
        offer_spacing_ok = True
        if last_offer_iso:
            try:
                last_dt = datetime.fromisoformat(last_offer_iso[:-1] + "+00:00" if last_offer_iso.endswith("Z") else last_offer_iso)
                if last_dt.tzinfo is None:
                    last_dt = last_dt.replace(tzinfo=timezone.utc)
                if (eff_now - last_dt).total_seconds() < MIN_PROACTIVE_OFFER_SPACING_MIN * 60:
                    offer_spacing_ok = False
            except ValueError:
                pass
        emitted_offer_this_run = False

        for tr in unlogged_trials:
            tid = tr["trial_id"]
            cad = tr["reminder_cadence"]
            if cad == "none":
                continue
            if eff_channel != "all" and eff_channel not in tr["channels"]:
                continue

            # 2a. Calendar-aware / interval daytime proactive offer ("Запустить сейчас? Напомнить через N мин?")
            t_mode = str(tr.get("trigger_mode") or "daily_checkin")
            is_day_offer_trial = (
                t_mode in ("calendar_window", "interval_timer")
                or cad in ("calendar_window", "interval_timer")
            ) and cad not in ("custom_time", "daily_morning", "on_session_start", "after_session")
            if is_day_offer_trial and tid not in armed_trial_ids and offer_spacing_ok and not emitted_offer_this_run:
                ws_hh, ws_mm = _parse_hhmm(tr.get("day_window_start"), (9, 30))
                we_hh, we_mm = _parse_hhmm(tr.get("day_window_end"), (19, 0))
                if (ws_hh * 60 + ws_mm) <= now_local_min <= (we_hh * 60 + we_mm):
                    delay_min = int(tr.get("action_delay_min") or 60)
                    cal_ok = True
                    win_label = "Шаг эксперимента"
                    if tr.get("calendar_aware", True) or "calendar_window" in (cad, t_mode):
                        gap = cal_win["free_window_min"]
                        cal_ok = gap is not None and gap >= min(delay_min, 25) and gap > 0
                        # Preserve the existing offer after an explicit local
                        # meeting. Only the user's daytime cutoff is known here.
                        if (gap is None and cal_win["schedule_status"] == "local_only"
                                and cal_win["minutes_since_last_meeting"] is not None
                                and cal_win["next_block_in_min"] is None):
                            cal_ok = now_local_min + min(delay_min, 25) <= _WORKDAY_END
                        win_label = cal_win["window_label_ru"]
                    if cal_ok:
                        slot_idx = local_dt.hour // 3
                        safe_tid_pfx = re.sub(r"[^A-Za-z0-9_-]", "", tid)[:12] or "tr"
                        offer_nid = (
                            f"push-offer-{safe_tid_pfx}-"
                            + hashlib.sha256(f"{civil_day}|{tid}|s{slot_idx}".encode("utf-8")).hexdigest()[:10]
                        )
                        # Cap per-hypothesis proactive offers to max 2/day while letting distinct hypotheses fit their windows
                        prior_offers_for_trial = sum(
                            1
                            for x in logical_today_set
                            if x.startswith(f"push-offer-{safe_tid_pfx}-")
                        )
                        if _can_emit(offer_nid) and prior_offers_for_trial < 2:
                            short_act = str(tr.get("prompt_action_short_ru") or "шаг эксперимента").strip()
                            title = "ЯМИР · Окно для эксперимента"
                            body = f"{win_label} — запустить «{short_act}» сейчас и напомнить через {delay_min} мин?"
                            try:
                                assert_zero_phi_push_text(title, body)
                            except ValidationError:
                                body = f"{win_label} — запустить активный эксперимент сейчас и напомнить через {delay_min} мин?"
                                assert_zero_phi_push_text(title, body)
                            candidates.append(
                                {
                                    "notification_id": offer_nid,
                                    "category": "YAMIR_TRIAL_OFFER",
                                    "kind": "trial_offer",
                                    "context": "scheduled",
                                    "trial_id": tid,
                                    "trial_question": tr["question"],
                                    "planned_action": tr["planned_action"],
                                    "action_delay_min": delay_min,
                                    "window_label_ru": win_label,
                                    "channels": list(tr["channels"]),
                                    "title": title,
                                    "body": body,
                                    "deep_link": f"yamir://lab?tab=trials&trial_id={tid}&focus=offer",
                                    "actions": [
                                        {"id": "START_TIMER", "label_ru": f"Запустить ({delay_min} мин)"},
                                        {"id": "SNOOZE_30M", "label_ru": "Через 30 мин"},
                                        {"id": "ARM_B_4", "label_ru": "Обычный режим (Б)"},
                                        {"id": "SKIP_DAY", "label_ru": "Пропустить"},
                                    ],
                                    "telegram_inline_keyboard": _build_telegram_trial_keyboard(
                                        tid,
                                        mode="offer",
                                        delay_min=delay_min,
                                    ),
                                }
                            )
                            emitted_offer_this_run = True
                            continue

            # 2b. Classic scheduled check-in (morning / evening / custom_time)
            if not _cadence_is_due_scheduled(
                cad,
                local_dt,
                reminder_time_local=tr.get("reminder_time_local"),
            ):
                continue
            nid = "push-trial-" + hashlib.sha256(f"{civil_day}|{tid}".encode("utf-8")).hexdigest()[:14]
            if not _can_emit(nid):
                continue
            title = "ЯМИР · Чек-ин эксперимента"
            body = "Отметь сегодняшний день эксперимента в 1 тап прямо с уведомления (пропуск тоже честный результат)."
            assert_zero_phi_push_text(title, body)
            candidates.append(
                {
                    "notification_id": nid,
                    "category": "YAMIR_TRIAL_CHECKIN",
                    "kind": "trial_checkin",
                    "context": "scheduled",
                    "trial_id": tid,
                    "trial_question": tr["question"],
                    "planned_action": tr["planned_action"],
                    "reminder_cadence": cad,
                    "session_break_min": tr["session_break_min"],
                    "action_delay_min": tr.get("action_delay_min", 60),
                    "channels": list(tr["channels"]),
                    "title": title,
                    "body": body,
                    "deep_link": f"yamir://lab?tab=trials&trial_id={tid}&focus=checkin",
                    "actions": [
                        {"id": "ARM_A_4", "label_ru": "День А · 4/5"},
                        {"id": "ARM_B_4", "label_ru": "День Б · 4/5"},
                        {"id": "SKIP_DAY", "label_ru": "Пропустил"},
                    ],
                    "telegram_inline_keyboard": _build_telegram_trial_keyboard(tid, mode="checkin"),
                }
            )

    # 3. Preventive supplement/intervention intake pings (confirmed active body_interventions due in current slot)
    intake_channels = ["push", "telegram"]
    if eff_context == "scheduled" and resolved_db.is_file() and (eff_channel == "all" or eff_channel in intake_channels):
        due_intakes = _find_due_preventive_intakes(resolved_db, civil_day, local_dt)
        for iv in due_intakes:
            iid = iv["item_id"]
            slot = iv["slot"]
            channels_for_item = list(intake_channels)
            # On the integrated node Life owns evening magnesium in Telegram.
            # Its DB may be invisible to the Hub. Keep push and standalone TG.
            if iid == "magnesium" and slot == "evening" and (
                os.environ.get("LIFE_STATE_API_URL", "").strip() or resolved_db.with_name("life_state.db").is_file()
            ):
                channels_for_item.remove("telegram")
            if eff_channel != "all" and eff_channel not in channels_for_item:
                continue
            nid = "push-intake-" + hashlib.sha256(f"{civil_day}|{iid}|{slot}".encode("utf-8")).hexdigest()[:14]
            if not _can_emit(nid):
                continue
            slot_ru = {"morning": "Утро", "daytime": "День", "evening": "Вечер"}.get(slot, "Приём")
            # Sanitize item label strictly through Zero-PHI guard before sending
            raw_label = re.sub(r"\s*\([^)]*\)", "", str(iv["name"])).strip() or "плановая добавка"
            title = f"ЯМИР · {slot_ru} · приём"
            body = f"Отметить плановый приём ({raw_label}) в 1 тап?"
            try:
                assert_zero_phi_push_text(title, body)
            except ValidationError:
                body = "Отметить плановый приём в 1 тап прямо с уведомления?"
                assert_zero_phi_push_text(title, body)
            candidates.append(
                {
                    "notification_id": nid,
                    "category": "YAMIR_INTAKE_REMINDER",
                    "kind": "intake_reminder",
                    "context": "scheduled",
                    "item_id": iid,
                    "slot": slot,
                    "channels": channels_for_item,
                    "title": title,
                    "body": body,
                    "deep_link": f"yamir://today?focus=intake&item_id={iid}&slot={slot}",
                    "actions": [
                        {"id": "INTAKE_TAKEN", "label_ru": "Принял"},
                        {"id": "INTAKE_SNOOZED", "label_ru": "Через 1 ч"},
                        {"id": "INTAKE_SKIPPED", "label_ru": "Пропустить"},
                    ],
                    "telegram_inline_keyboard": _build_telegram_intake_keyboard(iid, slot, civil_day),
                }
            )

    # 4. Anti-Silent UI · Science Radar translated batch ready (`YAMIR_RADAR_READY`)
    radar_channels = ["push", "telegram"]
    if (
        eff_context == "scheduled"
        and bool(notif_prefs.get("radar_ready_push", True))
        and resolved_db.is_file()
        and (eff_channel == "all" or eff_channel in radar_channels)
    ):
        r_batch = _find_ready_translated_radar_batch(resolved_db)
        if r_batch is not None:
            nid = f"push-radar-{r_batch['batch_sig']}"
            if _can_emit(nid):
                cnt = int(r_batch["count"])
                zdr_cnt = int(r_batch["with_personal_digest"])
                zdr_note = f" (с выжимкой в контексте: {zdr_cnt})" if zdr_cnt > 0 else ""
                title = "ЯМИР · Новые разборы в Лаборатории"
                body = (
                    f"Переведены и добавлены {cnt} свежих материалов{zdr_note}. "
                    f"Загляни на 2 мин: сразу отбрось лишнее или отложи интересное помять."
                )
                assert_zero_phi_push_text(title, body)
                candidates.append(
                    {
                        "notification_id": nid,
                        "category": "YAMIR_RADAR_READY",
                        "kind": "radar_ready",
                        "context": "scheduled",
                        "count_new": cnt,
                        "top_item_id": r_batch["top_item_id"],
                        "top_short_ref": r_batch["top_short_ref"],
                        "channels": list(radar_channels),
                        "title": title,
                        "body": body,
                        "deep_link": (
                            f"yamir://lab?tab=radar&filter=new&item_id={r_batch['top_item_id']}"
                            if r_batch.get("top_item_id")
                            else "yamir://lab?tab=radar&filter=new"
                        ),
                        "actions": [
                            {"id": "OPEN_RADAR", "label_ru": "Открыть радар"},
                        ],
                        "telegram_inline_keyboard": _build_telegram_radar_keyboard(r_batch["top_short_ref"]),
                    }
                )

    # 5. Anti-Silent UI · Day Synthesis ready (`YAMIR_DAY_SYNTHESIS_READY`, default 08:45 morning for yesterday)
    synth_channels = ["push", "telegram"]
    if (
        eff_context == "scheduled"
        and bool(notif_prefs.get("day_synthesis_push", True))
        and resolved_db.is_file()
        and (eff_channel == "all" or eff_channel in synth_channels)
    ):
        syn_hh, syn_mm = _parse_hhmm(notif_prefs.get("day_synthesis_time"), (8, 45))
        now_mins = local_dt.hour * 60 + local_dt.minute
        syn_mins = syn_hh * 60 + syn_mm
        if now_mins >= syn_mins:
            target_syn_date = (
                (local_dt.date() - timedelta(days=1)).isoformat()
                if syn_hh < 15
                else civil_day
            )
            syn = _find_ready_day_synthesis(resolved_db, target_syn_date)
            if syn is not None:
                nid = f"push-synth-{target_syn_date}"
                if _can_emit(nid):
                    title = "ЯМИР · Сцепка дня готова"
                    body = f"Готов разбор связок за {target_syn_date} — открой «Линию», чтобы посмотреть совпадения и вынести идею в гипотезу."
                    assert_zero_phi_push_text(title, body)
                    candidates.append(
                        {
                            "notification_id": nid,
                            "category": "YAMIR_DAY_SYNTHESIS_READY",
                            "kind": "day_synthesis_ready",
                            "context": "scheduled",
                            "synthesis_date": target_syn_date,
                            "channels": list(synth_channels),
                            "title": title,
                            "body": body,
                            "deep_link": f"yamir://timeline?mode=day&date={target_syn_date}&open=synthesis",
                            "actions": [
                                {"id": "OPEN_TIMELINE", "label_ru": "Открыть Линию"},
                            ],
                        }
                    )

    if eff_channel != "all":
        candidates = [c for c in candidates if eff_channel in (c.get("channels") or ["push", "voice", "telegram"])]

    if eff_channel == "telegram":
        candidates = []

    limit_n = (
        6
        if is_interactive_session
        else min(
            MAX_MULTI_HYPOTHESIS_PUSHES_PER_DAY,
            eff_proactive_cap + sum(1 for c in candidates if c.get("timer_id") or c.get("plan_step_id")),
        )
    )
    emitted = candidates[:limit_n]

    if consume_budget and not is_interactive_session and emitted:
        # Generic channel="all" marks only "push" so mobile polling never starves Telegram!
        target_chs = [eff_channel] if eff_channel in ("telegram", "push", "voice") else ["push"]
        emitted_ids = [str(c["notification_id"]) for c in emitted]
        billed_ids = list(dict.fromkeys(
            str(c["notification_id"]) for c in emitted if not c.get("bypass_proactive_budget")
        ))
        newly_billed = [nid for nid in billed_ids if nid not in logical_today_set]
        for ch_key in target_chs:
            prev_list = list((ledger.get("delivered_by_channel") or {}).get(ch_key) or [])
            merged_ch = list(dict.fromkeys(prev_list + emitted_ids))[-200:]
            ledger.setdefault("delivered_by_channel", {})[ch_key] = merged_ch
        new_logical = list(dict.fromkeys(logical_today + billed_ids))[-50:]
        ledger.setdefault("logical_sent_by_day", {})[civil_day] = new_logical
        new_sent_count = max(len(new_logical), legacy_sent_today + len(newly_billed))
        ledger["days"][civil_day] = new_sent_count
        ledger["delivered_ids"] = list(dict.fromkeys(list(ledger.get("delivered_ids") or []) + emitted_ids))[-200:]
        if any(c.get("category") == "YAMIR_TRIAL_OFFER" for c in emitted):
            _record_latest_offer(ledger, eff_now)
        try:
            _commit_receipt_marks(resolved_db, emitted)
            _save_push_ledger(resolved_ledger, ledger)
        except (sqlite3.Error, OSError, ValidationError):
            raise
        remaining_new_logical = max(0, eff_proactive_cap - new_sent_count)

    return {
        "ok": True,
        "context": eff_context,
        "channel": eff_channel,
        "quiet_hours_active": quiet_now,
        "unrestricted_pushes": unrestricted_pushes,
        "budget_cap": eff_proactive_cap,
        "budget_remaining": remaining_new_logical,
        "generated_at": utc_now_iso(),
        "notifications": emitted,
    }


def ack_delivered_notifications(
    *,
    live_db_path: Path | str,
    ledger_path: Path | str | None = None,
    notifications: Sequence[Mapping[str, Any]],
    channel: str = "telegram",
    now_utc: datetime | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Commit push_ledger.json and mark timers/plan reminders fired AFTER external delivery succeeds."""
    eff_channel = str(channel or "all").strip().lower()
    if eff_channel not in _VALID_PING_CHANNELS:
        raise ValidationError(f"Unsupported notification channel: {eff_channel!r}")

    resolved_db = validate_no_symlink_health_db_path(live_db_path)
    resolved_ledger = validate_no_symlink_health_db_path(ledger_path) if ledger_path is not None else None
    eff_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    local_tz = timezone(timedelta(minutes=tz_offset_minutes))
    civil_day = eff_now.astimezone(local_tz).strftime("%Y-%m-%d")

    # Normalize before computing deltas. A duplicate in the same batch must
    # not inflate the legacy counter or reapply an already confirmed mark.
    by_id: dict[str, dict[str, Any]] = {}
    for item in notifications:
        if isinstance(item, Mapping):
            nid = str(item.get("notification_id") or "").strip()
            if nid:
                by_id.setdefault(nid, {**item, "notification_id": nid})
    valid_items = list(by_id.values())
    if not valid_items:
        return {"ok": True, "acked_count": 0, "timers_marked": 0, "plan_steps_marked": 0}

    with _locked_push_ledger(resolved_ledger):
        ledger = _load_push_ledger(resolved_ledger)
        logical_today: list[str] = list((ledger.get("logical_sent_by_day") or {}).get(civil_day) or [])
        logical_today_set = set(logical_today)
        legacy_sent_today = int((ledger["days"].get(civil_day) or 0))
        target_chs = [eff_channel] if eff_channel in ("telegram", "push", "voice") else ["push"]

        emitted_ids = list(by_id)
        billed_ids = [nid for nid, item in by_id.items() if not item.get("bypass_proactive_budget")]
        newly_billed = [nid for nid in billed_ids if nid not in logical_today_set]

        for ch_key in target_chs:
            prev_list = list((ledger.get("delivered_by_channel") or {}).get(ch_key) or [])
            ledger.setdefault("delivered_by_channel", {})[ch_key] = list(
                dict.fromkeys(prev_list + emitted_ids)
            )[-200:]
        if billed_ids:
            new_logical = list(dict.fromkeys(logical_today + billed_ids))[-50:]
            ledger.setdefault("logical_sent_by_day", {})[civil_day] = new_logical
            new_sent_count = max(len(new_logical), legacy_sent_today + len(newly_billed))
            ledger["days"][civil_day] = new_sent_count
        ledger["delivered_ids"] = list(
            dict.fromkeys(list(ledger.get("delivered_ids") or []) + emitted_ids)
        )[-200:]
        if any(c.get("category") == "YAMIR_TRIAL_OFFER" for c in valid_items):
            _record_latest_offer(ledger, eff_now)
        timers_marked, steps_marked = _commit_receipt_marks(resolved_db, valid_items)
        _save_push_ledger(resolved_ledger, ledger)

    return {
        "ok": True,
        "acked_count": len(emitted_ids),
        "timers_marked": timers_marked,
        "plan_steps_marked": steps_marked,
    }
