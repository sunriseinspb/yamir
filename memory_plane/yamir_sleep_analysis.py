"""Multi-signal deterministic overnight sleep analyzer for YAMIR (Fitbit stages + HR + Muse EEG).

Combines all objective sensor streams for a recovery day without blindly trusting a single
wrist-actigraphy `minutesAsleep` total:
1. Fitbit full sleep session architecture (`health_sleep_sessions`: bedtime/wake, stages,
   `minutes_awake` / WASO, sleep efficiency, major awakenings >= 25 min, split-night blocks:
   primary consolidated sleep vs post-break fragmented tail).
2. Fitbit intraday heart-rate cross-check (`health_hr_minutes`: night baseline HR, hidden
   HR arousals >= baseline + 18 bpm occurring inside Fitbit-scored sleep stages).
3. Muse S Athena overnight EEG + IMU epochs (`sensor_sessions` + `sensor_session_epochs`:
   live vs dropped epochs, BLE drop detection with exact timestamp & battery %, EEG stage
   classification via Delta/Chi/ENG, epoch-by-epoch agreement overlay against Fitbit stages).

Strictly read-only, zero-LLM, C1-C2 observational framing (not a medical diagnosis).
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
import json
import math
import sqlite3
from statistics import median
from typing import Any, Mapping


MAJOR_AWAKENING_MIN = 25.0
SPLIT_NIGHT_BREAK_MIN = 30.0
HR_AROUSAL_DELTA_BPM = 18.0
HR_AROUSAL_FLOOR_BPM = 76.0
_SLEEP_STAGE_TYPES = frozenset({"LIGHT", "DEEP", "REM", "ASLEEP"})
_AWAKE_STAGE_TYPES = frozenset({"AWAKE", "WAKE"})
_MULTIMODAL_KEYS = (
    "eog_corr_af7_af8", "spindle_burst_rate", "emg_high_ratio",
    "resp_rr_cv", "ppg_pwa_drop_ratio", "delta_hbo2_cort",
)


def _import_biosignal_dsp() -> Any | None:
    try:
        from yamir_core.biosignal_dsp import score_sleep_epoch_multimodal
    except ImportError:
        from pathlib import Path
        import sys
        core_pkg = Path(__file__).resolve().parent.parent / "packages" / "yamir-core"
        if core_pkg.is_dir() and str(core_pkg) not in sys.path:
            sys.path.insert(0, str(core_pkg))
        try:
            from yamir_core.biosignal_dsp import score_sleep_epoch_multimodal
        except ImportError:
            return None
    return score_sleep_epoch_multimodal


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _safe_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    if isinstance(val, str):
        try:
            f = float(val.strip())
            return f if math.isfinite(f) else None
        except ValueError:
            return None
    return None


def _parse_iso(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _fmt_hm_ru(minutes: float | None) -> str:
    if minutes is None or not math.isfinite(minutes):
        return "—"
    total = max(0, int(round(minutes)))
    h = total // 60
    m = total % 60
    if h <= 0:
        return f"{m} мин"
    if m == 0:
        return f"{h} ч"
    return f"{h} ч {m} мин"


def _classify_muse_epoch(mj: Mapping[str, Any]) -> str | None:
    """Classify a live 30s Muse overnight epoch into `deep_n3` | `light_rem` | `wake`."""
    wins = _safe_float(mj.get("windows"))
    if wins is None or wins <= 0:
        return None
    delta = _safe_float(mj.get("delta_raw_pct"))
    chi = _safe_float(mj.get("aperiodic_chi_mean"))
    eng = _safe_float(mj.get("engagement_mean"))
    if delta is None and chi is None and eng is None:
        return None
    # Validated directly on MS-03 overnight sleep epochs (21:08-00:02):
    # - Wake/audio listening: delta ~22-28%, chi ~0.65-0.90, eng ~1.1-1.3
    # - Light/REM: delta ~30-40%, chi ~1.05-1.35, eng ~0.45-0.65
    # - Deep N3 slow-wave sleep: delta ~50-73%, chi ~1.50-1.90, eng ~0.27-0.38
    if (eng is not None and eng >= 0.85) or (chi is not None and chi < 1.00 and (delta is None or delta < 35.0)):
        return "wake"
    if (
        delta is not None
        and delta >= 45.0
        and (chi is None or chi >= 1.40)
        and (eng is None or eng <= 0.45)
    ):
        return "deep_n3"
    return "light_rem"


def _normalize_stage_type(raw: Any) -> str:
    stype = str(raw or "").strip().upper()
    if stype in _AWAKE_STAGE_TYPES:
        return "AWAKE"
    return stype


def _format_utc_iso(dt: datetime) -> str:
    dt_utc = dt.astimezone(timezone.utc)
    if dt_utc.microsecond == 0:
        return dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    return dt_utc.isoformat().replace("+00:00", "Z")


def _shift_local_str(raw: str, delta: timedelta) -> str:
    text = raw.strip()
    if not text or delta.total_seconds() == 0.0:
        return raw
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%H:%M", "%H:%M:%S"):
        try:
            dt = datetime.strptime(text, fmt)
            return (dt + delta).strftime(fmt)
        except ValueError:
            continue
    iso_text = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(iso_text)
        out = (dt + delta).isoformat()
        if text.endswith("Z") and out.endswith("+00:00"):
            return out[:-6] + "Z"
        return out
    except ValueError:
        return raw


def _canonicalize_fitbit_stages(stages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop invalid stages, sort & clip overlaps for timed stages, and merge adjacent same-type spans."""
    if not stages:
        return []

    valid: list[dict[str, Any]] = []
    all_timed = True
    for sg in stages:
        if not isinstance(sg, Mapping):
            continue
        dur = _safe_float(sg.get("duration_min"))
        s1 = _parse_iso(sg.get("start_utc"))
        s2 = _parse_iso(sg.get("end_utc"))
        if s1 is not None and s2 is not None and s2 <= s1:
            continue
        if dur is not None and dur <= 0.0:
            continue
        if dur is None:
            if s1 is not None and s2 is not None:
                dur = (s2 - s1).total_seconds() / 60.0
            else:
                continue
        if s1 is None or s2 is None:
            all_timed = False
        valid.append(
            {
                "type": _normalize_stage_type(sg.get("type")),
                "start_local": str(sg.get("start_local") or ""),
                "end_local": str(sg.get("end_local") or ""),
                "start_utc": str(sg.get("start_utc") or ""),
                "end_utc": str(sg.get("end_utc") or ""),
                "duration_min": float(dur),
                "_s1": s1,
                "_s2": s2,
            }
        )

    if not valid:
        return []

    if all_timed:
        valid.sort(key=lambda it: (it["_s1"], it["_s2"]))
        clipped: list[dict[str, Any]] = []
        cursor: datetime | None = None
        for it in valid:
            s1: datetime = it["_s1"]
            s2: datetime = it["_s2"]
            if cursor is not None and s1 < cursor:
                left = cursor
                if left >= s2:
                    continue
                delta = left - s1
                it = {
                    **it,
                    "_s1": left,
                    "start_utc": _format_utc_iso(left),
                    "start_local": _shift_local_str(it["start_local"], delta),
                    "duration_min": (s2 - left).total_seconds() / 60.0,
                }
            clipped.append(it)
            cursor = it["_s2"]
        valid = clipped

    merged: list[dict[str, Any]] = []
    for it in valid:
        if merged:
            prev = merged[-1]
            same_type = prev["type"] == it["type"]
            prev_e = prev["_s2"]
            cur_s = it["_s1"]
            contiguous = (
                (prev_e is not None and cur_s is not None and prev_e == cur_s)
                or (prev_e is None and cur_s is None)
            )
            if same_type and contiguous:
                prev["duration_min"] += it["duration_min"]
                prev["end_local"] = it["end_local"] or prev["end_local"]
                prev["end_utc"] = it["end_utc"] or prev["end_utc"]
                prev["_s2"] = it["_s2"]
                continue
        merged.append(it)

    return [
        {
            "type": it["type"],
            "start_local": it["start_local"],
            "end_local": it["end_local"],
            "start_utc": it["start_utc"],
            "end_utc": it["end_utc"],
            "duration_min": it["duration_min"],
        }
        for it in merged
    ]


def _segment_fitbit_stages(
    stages: list[dict[str, Any]],
) -> dict[str, Any]:
    """Segment Fitbit stages around major continuous AWAKE blocks (>= 25 min),
    distinguishing initial onset latency, mid-night breaks, trailing awake in bed,
    biphasic sleep halves, and short post-break morning tails.
    """
    stages = _canonicalize_fitbit_stages(stages)
    major_awakenings: list[dict[str, Any]] = []
    # Identify indices of first and last real sleep stage
    sleep_indices = [
        i for i, sg in enumerate(stages)
        if sg["type"] in _SLEEP_STAGE_TYPES and (_safe_float(sg.get("duration_min")) or 0.0) > 0.0
    ]
    first_sleep_idx = sleep_indices[0] if sleep_indices else None
    last_sleep_idx = sleep_indices[-1] if sleep_indices else None

    first_sleep_start_local: str | None = None
    last_sleep_end_local: str | None = None
    last_sleep_end_utc: str | None = None
    onset_awake_min = 0.0
    trailing_awake_min = 0.0
    trailing_awake_window: dict[str, Any] | None = None

    if first_sleep_idx is not None and last_sleep_idx is not None:
        first_sleep_start_local = str(stages[first_sleep_idx].get("start_local") or "") or None
        last_sleep_end_local = str(stages[last_sleep_idx].get("end_local") or "") or None
        last_sleep_end_utc = str(stages[last_sleep_idx].get("end_utc") or "") or None
        for sg in stages[:first_sleep_idx]:
            if sg["type"] in _AWAKE_STAGE_TYPES:
                onset_awake_min += _safe_float(sg.get("duration_min")) or 0.0
        trail_start_loc: str | None = None
        trail_end_loc: str | None = None
        trail_start_utc: str | None = None
        trail_end_utc: str | None = None
        for sg in stages[last_sleep_idx + 1 :]:
            if sg["type"] in _AWAKE_STAGE_TYPES:
                d_val = _safe_float(sg.get("duration_min")) or 0.0
                if d_val > 0.0:
                    trailing_awake_min += d_val
                    if trail_start_loc is None:
                        trail_start_loc = str(sg.get("start_local") or "")
                        trail_start_utc = str(sg.get("start_utc") or "")
                    trail_end_loc = str(sg.get("end_local") or "")
                    trail_end_utc = str(sg.get("end_utc") or "")
        if trailing_awake_min > 0.0 and trail_start_loc and trail_end_loc:
            trailing_awake_window = {
                "start_local": trail_start_loc,
                "end_local": trail_end_loc,
                "start_utc": trail_start_utc or "",
                "end_utc": trail_end_utc or "",
                "duration_min": round(trailing_awake_min, 1),
            }

    # Split into sleep blocks separated by AWAKE blocks >= SPLIT_NIGHT_BREAK_MIN
    blocks: list[dict[str, Any]] = []
    mid_night_awakenings: list[dict[str, Any]] = []
    cur_asleep = 0.0
    cur_awake = 0.0
    pending_internal_awake = 0.0
    cur_deep = 0.0
    cur_rem = 0.0
    cur_light = 0.0
    cur_start: str | None = None
    cur_end: str | None = None
    cur_start_utc: str | None = None
    cur_end_utc: str | None = None

    def _flush_block() -> None:
        nonlocal cur_asleep, cur_awake, pending_internal_awake, cur_deep, cur_rem, cur_light
        nonlocal cur_start, cur_end, cur_start_utc, cur_end_utc
        if cur_asleep > 0.0 and cur_start and cur_end:
            blocks.append(
                {
                    "start_local": cur_start,
                    "end_local": cur_end,
                    "start_utc": cur_start_utc,
                    "end_utc": cur_end_utc,
                    "asleep_min": round(cur_asleep, 1),
                    "internal_awake_min": round(cur_awake, 1),
                    "deep_min": round(cur_deep, 1),
                    "rem_min": round(cur_rem, 1),
                    "light_min": round(cur_light, 1),
                }
            )
        cur_asleep = 0.0
        cur_awake = 0.0
        pending_internal_awake = 0.0
        cur_deep = 0.0
        cur_rem = 0.0
        cur_light = 0.0
        cur_start = None
        cur_end = None
        cur_start_utc = None
        cur_end_utc = None

    for idx, sg in enumerate(stages):
        stype = _normalize_stage_type(sg.get("type"))
        dur = _safe_float(sg.get("duration_min")) or 0.0
        if dur <= 0.0:
            continue
        s_loc = str(sg.get("start_local") or "")
        e_loc = str(sg.get("end_local") or "")
        s_utc = str(sg.get("start_utc") or "")
        e_utc = str(sg.get("end_utc") or "")

        if stype in _AWAKE_STAGE_TYPES:
            is_mid_night = (
                first_sleep_idx is not None
                and last_sleep_idx is not None
                and first_sleep_idx < idx < last_sleep_idx
            )
            if dur >= MAJOR_AWAKENING_MIN:
                aw_item = {
                    "start_local": s_loc,
                    "end_local": e_loc,
                    "start_utc": s_utc,
                    "end_utc": e_utc,
                    "duration_min": round(dur, 1),
                    "position": "mid_night" if is_mid_night else ("trailing" if last_sleep_idx is not None and idx > last_sleep_idx else "onset"),
                }
                major_awakenings.append(aw_item)
                if is_mid_night:
                    mid_night_awakenings.append(aw_item)
            if is_mid_night and dur >= SPLIT_NIGHT_BREAK_MIN and cur_asleep > 0.0:
                _flush_block()
            elif is_mid_night and cur_asleep > 0.0:
                pending_internal_awake += dur
            continue

        if stype not in _SLEEP_STAGE_TYPES:
            continue

        # Sleep stage (LIGHT / DEEP / REM / ASLEEP)
        if cur_start is None:
            cur_start = s_loc
            cur_start_utc = s_utc
        elif pending_internal_awake > 0.0:
            cur_awake += pending_internal_awake
            pending_internal_awake = 0.0
        cur_end = e_loc
        cur_end_utc = e_utc
        cur_asleep += dur
        if stype == "DEEP":
            cur_deep += dur
        elif stype == "REM":
            cur_rem += dur
        else:
            cur_light += dur

    _flush_block()

    if not blocks:
        return {
            "blocks": [],
            "major_awakenings": major_awakenings,
            "mid_night_awakenings": mid_night_awakenings,
            "main_block": None,
            "pre_break_min": 0.0,
            "post_break_tail_min": 0.0,
            "post_break_tail_blocks": [],
            "biphasic": False,
            "longest_awakening_min": max((a["duration_min"] for a in major_awakenings), default=0.0),
            "longest_mid_night_awakening_min": max((a["duration_min"] for a in mid_night_awakenings), default=0.0),
            "first_sleep_start_local": first_sleep_start_local,
            "last_sleep_end_local": last_sleep_end_local,
            "last_sleep_end_utc": last_sleep_end_utc,
            "onset_awake_min": round(onset_awake_min, 1),
            "trailing_awake_min": round(trailing_awake_min, 1),
            "trailing_awake_window": trailing_awake_window,
        }

    # Main consolidated sleep block = longest sleep block (typically the primary uninterrupted core)
    main_idx = max(range(len(blocks)), key=lambda i: blocks[i]["asleep_min"])
    main_block = blocks[main_idx]
    tail_blocks = [b for i, b in enumerate(blocks) if i > main_idx]
    pre_blocks = [b for i, b in enumerate(blocks) if i < main_idx]
    tail_min = round(sum(b["asleep_min"] for b in tail_blocks), 1)
    pre_min = round(sum(b["asleep_min"] for b in pre_blocks), 1)
    longest_awake = max((a["duration_min"] for a in major_awakenings), default=0.0)
    longest_mid_awake = max((a["duration_min"] for a in mid_night_awakenings), default=0.0)

    # Biphasic night: >= 2 substantial blocks where the second-largest block is >= 120 min
    sorted_block_mins = sorted((b["asleep_min"] for b in blocks), reverse=True)
    is_biphasic = len(blocks) >= 2 and sorted_block_mins[1] >= 120.0

    return {
        "blocks": blocks,
        "major_awakenings": major_awakenings,
        "mid_night_awakenings": mid_night_awakenings,
        "main_block": main_block,
        "pre_break_min": pre_min,
        "post_break_tail_min": tail_min,
        "post_break_tail_blocks": tail_blocks,
        "biphasic": is_biphasic,
        "longest_awakening_min": round(longest_awake, 1),
        "longest_mid_night_awakening_min": round(longest_mid_awake, 1),
        "first_sleep_start_local": first_sleep_start_local,
        "last_sleep_end_local": last_sleep_end_local,
        "last_sleep_end_utc": last_sleep_end_utc,
        "onset_awake_min": round(onset_awake_min, 1),
        "trailing_awake_min": round(trailing_awake_min, 1),
        "trailing_awake_window": trailing_awake_window,
    }


def _build_stage_index(stages: list[dict[str, Any]]) -> tuple[list[datetime], list[datetime], list[str]]:
    """Build a canonical sorted half-open interval index for O(log N) stage lookup."""
    canonical = _canonicalize_fitbit_stages(stages)
    intervals: list[tuple[datetime, datetime, str]] = []
    for sg in canonical:
        s1 = _parse_iso(sg.get("start_utc"))
        s2 = _parse_iso(sg.get("end_utc"))
        if s1 is not None and s2 is not None and s2 > s1:
            intervals.append((s1, s2, sg["type"]))
    intervals.sort(key=lambda item: (item[0], item[1]))
    starts: list[datetime] = []
    ends: list[datetime] = []
    types: list[str] = []
    cursor: datetime | None = None
    for s1, s2, stype in intervals:
        if cursor is not None and s1 < cursor:
            s1 = cursor
            if s1 >= s2:
                continue
        starts.append(s1)
        ends.append(s2)
        types.append(stype)
        cursor = s2
    return starts, ends, types


def _lookup_stage_at(
    index: tuple[list[datetime], list[datetime], list[str]],
    ts_utc: datetime,
) -> str | None:
    """Lookup normalized Fitbit stage type at `ts_utc` on half-open interval [start, end)."""
    starts, ends, types = index
    if not starts:
        return None
    if ts_utc.tzinfo is None:
        ts_utc = ts_utc.replace(tzinfo=timezone.utc)
    else:
        ts_utc = ts_utc.astimezone(timezone.utc)
    pos = bisect_right(starts, ts_utc) - 1
    if pos >= 0 and starts[pos] <= ts_utc < ends[pos]:
        return types[pos]
    return None


def _find_fitbit_stage_at(stages: list[dict[str, Any]], ts_utc: datetime) -> str | None:
    return _lookup_stage_at(_build_stage_index(stages), ts_utc)


def _analyze_hr_during_sleep(
    conn: sqlite3.Connection,
    *,
    start_utc: datetime,
    end_utc: datetime,
    stages: list[dict[str, Any]],
    tz_offset_minutes: int,
    last_sleep_end_utc: datetime | None = None,
) -> dict[str, Any]:
    if not _table_exists(conn, "health_hr_minutes"):
        return {"available": False, "hidden_arousals": [], "pre_wake_arousals": []}
    s_iso = start_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    e_iso = end_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = conn.execute(
        """
        SELECT minute_iso, bpm
        FROM health_hr_minutes
        WHERE minute_iso >= ? AND minute_iso <= ? AND bpm >= 25 AND bpm <= 240
        ORDER BY minute_iso ASC
        """,
        (s_iso, e_iso),
    ).fetchall()
    if len(rows) < 20:
        return {"available": False, "hidden_arousals": [], "pre_wake_arousals": []}

    local_tz = timezone(timedelta(minutes=tz_offset_minutes))
    bpms = [float(r["bpm"]) for r in rows]
    baseline = round(float(median(bpms)), 1)
    threshold = round(max(HR_AROUSAL_FLOOR_BPM, baseline + HR_AROUSAL_DELTA_BPM), 1)
    wake_ref_utc = last_sleep_end_utc or end_utc
    pre_wake_start_utc = wake_ref_utc - timedelta(minutes=60)

    hidden_arousals: list[dict[str, Any]] = []
    stage_index = _build_stage_index(stages) if stages else ([], [], [])
    # Merge adjacent arousal minutes within 3 min into distinct arousal events
    cur_ev: dict[str, Any] | None = None
    last_dt: datetime | None = None
    for r in rows:
        dt = _parse_iso(r["minute_iso"])
        bpm = float(r["bpm"])
        if dt is None or bpm < threshold:
            continue
        stage = _lookup_stage_at(stage_index, dt) if stages else None
        if stage in _AWAKE_STAGE_TYPES:
            continue
        in_pre_wake = pre_wake_start_utc <= dt <= wake_ref_utc
        if cur_ev is not None and last_dt is not None and (dt - last_dt).total_seconds() <= 180.0:
            cur_ev["peak_bpm"] = max(cur_ev["peak_bpm"], round(bpm, 1))
            cur_ev["minutes"] += 1
            cur_ev["end_local"] = dt.astimezone(local_tz).strftime("%H:%M")
            cur_ev["in_pre_wake_hour"] = bool(cur_ev["in_pre_wake_hour"] or in_pre_wake)
        else:
            if cur_ev is not None:
                hidden_arousals.append(cur_ev)
            cur_ev = {
                "time_local": dt.astimezone(local_tz).strftime("%H:%M"),
                "end_local": dt.astimezone(local_tz).strftime("%H:%M"),
                "peak_bpm": round(bpm, 1),
                "minutes": 1,
                "fitbit_stage": stage or "SLEEP",
                "in_pre_wake_hour": in_pre_wake,
            }
        last_dt = dt
    if cur_ev is not None:
        hidden_arousals.append(cur_ev)

    pre_wake_arousals = [a for a in hidden_arousals if a.get("in_pre_wake_hour")]

    return {
        "available": True,
        "samples_count": len(rows),
        "baseline_bpm": baseline,
        "min_bpm": round(min(bpms), 1),
        "peak_bpm": round(max(bpms), 1),
        "arousal_threshold_bpm": threshold,
        "hidden_arousals": hidden_arousals[:12],
        "pre_wake_arousals": pre_wake_arousals[:8],
    }


def _epoch_spans(epochs: list[dict[str, Any]], start: datetime, end: datetime):
    """The iOS timestamp ends a flush. Each DSP hop accounts for 0.5 s, at most 30 s per flush."""
    by_end: dict[datetime, tuple[float, dict[str, Any]]] = {}
    for ep in epochs:
        ts = _parse_iso(ep.get("ts_utc"))
        windows = _safe_float(ep.get("windows"))
        if ts is None or ts <= start or ts > end or not windows or windows <= 0:
            continue
        if ts not in by_end or windows > by_end[ts][0]:
            by_end[ts] = windows, ep
    # A later flush may reach further back than an earlier one. Sweep by
    # left edge so nested intervals cannot turn covered time into a gap.
    intervals = [(max(start, ts - timedelta(seconds=min(30, windows / 2))), ts, ep)
                 for ts, (windows, ep) in by_end.items()]
    spans = []
    cursor = start
    for left, ts, ep in sorted(intervals, key=lambda span: (span[0], span[1])):
        left = max(cursor, left)
        if left < ts:
            spans.append((left, ts, ep))
            cursor = ts
    return spans


def _coverage(spans, start: datetime, end: datetime) -> dict[str, Any]:
    """Union inside a half-open reference interval, including both uncovered edges."""
    cursor = start
    gaps = []
    for a, b, _ in spans:
        if b <= start or a >= end:
            continue
        if a > cursor:
            gaps.append((a - cursor).total_seconds())
        cursor = min(end, max(cursor, b))
    if cursor < end:
        gaps.append((end - cursor).total_seconds())
    duration = (end - start).total_seconds()
    covered = max(0.0, duration - sum(gaps))
    return {"covered_seconds": round(covered, 3),
            "coverage_pct": round(100 * covered / duration, 2) if duration > 0 else None,
            "gap_count": len(gaps), "gap_seconds": round(sum(gaps), 3),
            "longest_gap_seconds": round(max(gaps, default=0), 3),
            "trailing_gap_seconds": round((end - cursor).total_seconds(), 3)}


def _analyze_muse_overnight_ro(
    conn: sqlite3.Connection,
    *,
    target_date: str,
    fitbit_start_utc: datetime | None,
    fitbit_end_utc: datetime | None,
    fitbit_stages: list[dict[str, Any]],
    tz_offset_minutes: int,
    tail_blocks: list[dict[str, Any]],
) -> dict[str, Any]:
    if not _table_exists(conn, "sensor_sessions"):
        return {"available": False}
    ref_d = date.fromisoformat(target_date)
    prev_d = (ref_d - timedelta(days=1)).isoformat()
    local_tz = timezone(timedelta(minutes=tz_offset_minutes))
    # Recovery night window: [prev_d 18:00 local, target_date 12:00 local]
    win_start_utc = datetime(ref_d.year, ref_d.month, ref_d.day, 0, 0, tzinfo=local_tz) - timedelta(hours=6)
    win_end_utc = datetime(ref_d.year, ref_d.month, ref_d.day, 12, 0, tzinfo=local_tz)
    win_start_utc = win_start_utc.astimezone(timezone.utc)
    win_end_utc = win_end_utc.astimezone(timezone.utc)

    rows = conn.execute(
        """
        SELECT session_id, date, device_name, template_id, started_at, ended_at,
               duration_seconds, clean_pct, recording_status, summary_json
        FROM sensor_sessions
        WHERE date IN (?, ?)
          AND device_family = 'muse_athena'
          AND template_id IN ('overnight_sleep', 'sleep')
          AND duration_seconds >= 300
        ORDER BY duration_seconds DESC, session_id
        """,
        (prev_d, target_date),
    ).fetchall()

    chosen: sqlite3.Row | None = None
    has_reference = bool(fitbit_start_utc and fitbit_end_utc and fitbit_end_utc > fitbit_start_utc)
    ref_start = fitbit_start_utc if has_reference else win_start_utc
    ref_end = fitbit_end_utc if has_reference else win_end_utc
    best = None
    epochs_available = _table_exists(conn, "sensor_session_epochs")
    for r in rows:
        st = _parse_iso(r["started_at"])
        en = _parse_iso(r["ended_at"])
        if st is None or en is None or en <= st or en <= win_start_utc or st >= win_end_utc:
            continue
        epochs = []
        if epochs_available:
            for row in conn.execute(
                "SELECT ts_utc, metrics_json FROM sensor_session_epochs WHERE session_id = ? ORDER BY epoch_idx",
                (r["session_id"],),
            ):
                try:
                    metrics = json.loads(row["metrics_json"])
                except (ValueError, TypeError):
                    metrics = {}
                epochs.append({**(metrics if isinstance(metrics, dict) else {}), "ts_utc": row["ts_utc"]})
        candidate = _epoch_spans(epochs, st, en)
        coverage = _coverage(candidate, ref_start, ref_end)
        rank = (coverage["covered_seconds"], bool(candidate), (min(en, ref_end) - max(st, ref_start)).total_seconds())
        if best is None or rank > best:
            best = rank
            chosen = r
            spans, epochs_rows, ref_coverage = candidate, epochs, coverage
    if chosen is None:
        return {"available": False}

    sid = str(chosen["session_id"])
    st_dt = _parse_iso(chosen["started_at"])
    en_dt = _parse_iso(chosen["ended_at"])
    try:
        summary = json.loads(chosen["summary_json"] or "{}")
    except (TypeError, ValueError):
        summary = {}

    total_epochs = len(epochs_rows)
    session_coverage = _coverage(spans, st_dt, en_dt) if total_epochs else None
    live_epochs = len(spans)
    empty_epochs = sum((_safe_float(ep.get("windows")) or 0) <= 0 for ep in epochs_rows)
    eeg_counts = {"deep_n3": 0, "light_rem": 0, "wake": 0}
    mm_scorer = _import_biosignal_dsp()
    mm_counts = {"wake": 0.0, "n1_n2_light": 0.0, "rem": 0.0, "n3_deep": 0.0, "uncertain_light_rem": 0.0}
    mm_epochs = 0
    mm_entropies: list[float] = []
    last_live_dt: datetime | None = None
    first_live_dt: datetime | None = None
    bat_start: float | None = _safe_float(summary.get("battery_start_pct"))
    bat_last_live: float | None = _safe_float(summary.get("battery_end_pct"))

    # Epoch-by-epoch overlay against Fitbit stages
    stage_index = _build_stage_index(fitbit_stages) if (has_reference and fitbit_stages) else ([], [], [])
    overlap_total = 0
    overlap_sleep_agree = 0
    overlap_muse_deep = 0
    overlap_fitbit_deep = 0
    overlap_deep_both = 0

    for left, et, mj in spans:
        first_live_dt = first_live_dt or left
        last_live_dt = et
        weight = (et - left).total_seconds() / 30
        ep_weight = weight
        b_ep = _safe_float(mj.get("battery_pct"))
        if b_ep is not None:
            if bat_start is None:
                bat_start = b_ep
            bat_last_live = b_ep
        cls = _classify_muse_epoch(mj)
        if cls is None:
            continue
        eeg_counts[cls] += weight
        has_mm_cue = any(
            _safe_float(mj.get(k)) is not None and (k != "delta_hbo2_cort" or mj.get("fnirs_cortical_valid") is True)
            for k in _MULTIMODAL_KEYS
        )
        if mm_scorer is not None and has_mm_cue:
            ms = mm_scorer(mj)
            mm_epochs += 1
            mm_counts[ms["stage_label"]] += ep_weight
            mm_entropies.append(float(ms["normalized_entropy"]))
        if has_reference and fitbit_stages:
            a, b = max(left, ref_start), min(et, ref_end)
            if b <= a:
                continue
            weight = (b - a).total_seconds() / 30
            fb_stage = _lookup_stage_at(stage_index, a + (b - a) / 2)
            if fb_stage is not None and (fb_stage in _SLEEP_STAGE_TYPES or fb_stage in _AWAKE_STAGE_TYPES):
                overlap_total += weight
                muse_asleep = cls != "wake"
                fb_asleep = fb_stage in _SLEEP_STAGE_TYPES
                if muse_asleep == fb_asleep:
                    overlap_sleep_agree += weight
                if cls == "deep_n3":
                    overlap_muse_deep += weight
                if fb_stage == "DEEP":
                    overlap_fitbit_deep += weight
                if cls == "deep_n3" and fb_stage == "DEEP":
                    overlap_deep_both += weight

    # Each epoch represents 30 seconds (0.5 min)
    has_epochs = total_epochs > 0
    summary_only = not has_epochs
    summary_duration_min = round(float(chosen["duration_seconds"] or 0.0) / 60.0, 1)
    live_min = round(session_coverage["covered_seconds"] / 60, 2) if session_coverage else 0
    empty_min = round(empty_epochs * 0.5, 1)
    muse_deep_min = round(eeg_counts["deep_n3"] * 0.5, 1)
    muse_light_rem_min = round(eeg_counts["light_rem"] * 0.5, 1)
    muse_wake_min = round(eeg_counts["wake"] * 0.5, 1)
    muse_asleep_min = round(muse_deep_min + muse_light_rem_min, 1)

    dropped_mid_night = bool(session_coverage and session_coverage["trailing_gap_seconds"] >= 180)
    night = ref_coverage if has_reference and has_epochs else None
    tail_seconds = 0.0
    for block in tail_blocks:
        a, b = _parse_iso(block.get("start_utc")), _parse_iso(block.get("end_utc"))
        if a and b and b > a:
            tail_seconds += _coverage(spans, a, b)["covered_seconds"]

    agreement_pct = (
        round((overlap_sleep_agree / overlap_total) * 100.0, 1)
        if overlap_total >= 10
        else None
    )

    real_drain_pct_per_hr: float | None = None
    if bat_start is not None and bat_last_live is not None and live_min >= 15.0:
        real_drain_pct_per_hr = round(max(0.0, bat_start - bat_last_live) / (live_min / 60.0), 1)

    return {
        "available": True,
        "session_id": sid,
        "device_name": str(chosen["device_name"] or "Muse S Athena"),
        "preset": str(summary.get("muse_preset") or "p1035"),
        "has_epochs": has_epochs,
        "summary_only": summary_only,
        "summary_duration_min": summary_duration_min,
        "start_local": (first_live_dt or st_dt).astimezone(local_tz).strftime("%H:%M") if (first_live_dt or st_dt) else None,
        "last_live_local": last_live_dt.astimezone(local_tz).strftime("%H:%M") if last_live_dt else None,
        "session_end_local": en_dt.astimezone(local_tz).strftime("%H:%M") if en_dt else None,
        "live_minutes": live_min,
        "empty_minutes": empty_min,
        "total_epochs": total_epochs,
        "live_epochs": live_epochs,
        "dropped_mid_night": dropped_mid_night,
        "battery_start_pct": round(bat_start, 0) if bat_start is not None else None,
        "battery_last_live_pct": round(bat_last_live, 0) if bat_last_live is not None else None,
        "real_drain_pct_per_hr": real_drain_pct_per_hr,
        "clean_pct": _safe_float(chosen["clean_pct"]) if live_epochs or summary_only else None,
        "session_coverage": session_coverage,
        "night_coverage": night,
        "tail_covered_seconds": tail_seconds,
        "recording_scope": ("summary_only" if summary_only else "no_signal" if not spans
                            else "full_window" if night and not night["gap_count"] else "fragment"),
        "eeg_asleep_min": muse_asleep_min,
        "eeg_deep_n3_min": muse_deep_min,
        "eeg_light_rem_min": muse_light_rem_min,
        "eeg_wake_min": muse_wake_min,
        "coverage_of_night_pct": night["coverage_pct"] if night else None,
        "overlap_minutes": round(overlap_total * 0.5, 1),
        "fitbit_agreement_pct": agreement_pct,
        "overlap_muse_deep_min": round(overlap_muse_deep * 0.5, 1),
        "overlap_fitbit_deep_min": round(overlap_fitbit_deep * 0.5, 1),
        "dominant_posture": summary.get("dominant_posture"),
        "posture_turns_count": summary.get("posture_turns_count"),
        "last_live_utc": last_live_dt.strftime("%Y-%m-%dT%H:%M:%SZ") if last_live_dt else None,
        "eeg_stage_probs_summary": {
            "available": mm_epochs > 0,
            "multimodal_epochs": mm_epochs,
            "wake_min": round(mm_counts["wake"] * 0.5, 1) if mm_epochs else None,
            "n1_n2_light_min": round(mm_counts["n1_n2_light"] * 0.5, 1) if mm_epochs else None,
            "rem_min": round(mm_counts["rem"] * 0.5, 1) if mm_epochs else None,
            "n3_deep_min": round(mm_counts["n3_deep"] * 0.5, 1) if mm_epochs else None,
            "uncertain_light_rem_min": round(mm_counts["uncertain_light_rem"] * 0.5, 1) if mm_epochs else None,
            "mean_entropy": round(sum(mm_entropies) / len(mm_entropies), 4) if mm_entropies else None,
            "not_a_diagnosis": True,
        },
    }


def analyze_night_sleep_ro(
    conn: sqlite3.Connection,
    target_date: str,
    *,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Build a multi-signal honest sleep analysis for `target_date` (Fitbit + HR + Muse EEG)."""
    fb_row: sqlite3.Row | None = None
    if _table_exists(conn, "health_sleep_sessions"):
        # Legacy days have no explicit selection. Only constrain the source
        # for which the importer committed a main session with the daily total.
        current = ""
        if _table_exists(conn, "health_sleep_main"):
            current = """AND NOT EXISTS (
                SELECT 1 FROM health_sleep_main m
                WHERE m.source_id = s.source_id AND m.date = s.date AND m.dedup_key <> s.dedup_key
            )"""
        fb_row = conn.execute(
            f"""
            SELECT *
            FROM health_sleep_sessions s
            WHERE date = ? {current}
            ORDER BY is_main_sleep DESC, minutes_asleep DESC
            LIMIT 1
            """,
            (target_date,),
        ).fetchone()

    stages: list[dict[str, Any]] = []
    fb_start_utc: datetime | None = None
    fb_end_utc: datetime | None = None
    fb_last_sleep_end_utc: datetime | None = None
    fitbit_block: dict[str, Any] = {"available": False}

    if fb_row is not None:
        try:
            stages = json.loads(fb_row["stages_json"] or "[]")
            if not isinstance(stages, list):
                stages = []
        except (TypeError, ValueError):
            stages = []
        fb_start_utc = _parse_iso(fb_row["start_utc"])
        fb_end_utc = _parse_iso(fb_row["end_utc"])
        seg = _segment_fitbit_stages(stages)
        fb_last_sleep_end_utc = _parse_iso(seg.get("last_sleep_end_utc"))
        main_b = seg["main_block"]
        main_min = main_b["asleep_min"] if main_b else float(fb_row["minutes_asleep"])
        tail_min = float(seg["post_break_tail_min"])
        fitbit_block = {
            "available": True,
            "source_id": str(fb_row["source_id"]),
            "device_name": str(fb_row["device_name"]),
            "start_local": str(fb_row["start_local"])[-5:],
            "end_local": str(fb_row["end_local"])[-5:],
            "start_local_full": str(fb_row["start_local"]),
            "end_local_full": str(fb_row["end_local"]),
            "first_sleep_start_local": seg.get("first_sleep_start_local"),
            "last_sleep_end_local": seg.get("last_sleep_end_local"),
            "onset_awake_min": seg.get("onset_awake_min", 0.0),
            "trailing_awake_min": seg.get("trailing_awake_min", 0.0),
            "trailing_awake_window": seg.get("trailing_awake_window"),
            "minutes_in_period": round(float(fb_row["minutes_in_period"]), 1),
            "minutes_asleep": round(float(fb_row["minutes_asleep"]), 1),
            "minutes_awake": round(float(fb_row["minutes_awake"]), 1),
            "efficiency_pct": _safe_float(fb_row["efficiency_pct"]),
            "deep_minutes": _safe_float(fb_row["deep_minutes"]),
            "rem_minutes": _safe_float(fb_row["rem_minutes"]),
            "light_minutes": _safe_float(fb_row["light_minutes"]),
            "awake_minutes": _safe_float(fb_row["awake_minutes"]),
            "main_consolidated_min": round(main_min, 1),
            "main_window_local": f"{main_b['start_local']}–{main_b['end_local']}" if main_b else None,
            "post_break_tail_min": round(tail_min, 1),
            "post_break_tail_blocks": seg["post_break_tail_blocks"],
            "biphasic": bool(seg["biphasic"]),
            "blocks": seg["blocks"],
            "major_awakenings": seg["major_awakenings"],
            "mid_night_awakenings": seg["mid_night_awakenings"],
            "longest_awakening_min": seg["longest_awakening_min"],
            "longest_mid_night_awakening_min": seg["longest_mid_night_awakening_min"],
            "blocks_count": len(seg["blocks"]),
        }

    hr_info: dict[str, Any] = {"available": False, "hidden_arousals": [], "pre_wake_arousals": []}
    if fb_start_utc and fb_end_utc:
        hr_info = _analyze_hr_during_sleep(
            conn,
            start_utc=fb_start_utc,
            end_utc=fb_end_utc,
            stages=stages,
            tz_offset_minutes=tz_offset_minutes,
            last_sleep_end_utc=fb_last_sleep_end_utc,
        )

    muse_info = _analyze_muse_overnight_ro(
        conn,
        target_date=target_date,
        fitbit_start_utc=fb_start_utc,
        fitbit_end_utc=fb_end_utc,
        fitbit_stages=stages,
        tz_offset_minutes=tz_offset_minutes,
        tail_blocks=fitbit_block.get("post_break_tail_blocks", []),
    )

    if not fitbit_block["available"] and not muse_info["available"]:
        return {
            "available": False,
            "date": target_date,
            "quality_status": "missing",
            "short_summary_ru": None,
            "caveats_ru": [],
            "fitbit": fitbit_block,
            "hr_crosscheck": hr_info,
            "muse_eeg": muse_info,
        }

    # Check if Muse EEG actually covered the post-break tail
    tail_verified_by_eeg = False
    if (
        fitbit_block["available"]
        and fitbit_block["post_break_tail_blocks"]
        and muse_info.get("available")
        and muse_info.get("has_epochs")
    ):
        tail_verified_by_eeg = muse_info["tail_covered_seconds"] >= 600

    caveats_ru: list[str] = []
    quality_status = "solid"
    short_summary_ru = ""

    if fitbit_block["available"]:
        m_asleep = float(fitbit_block["minutes_asleep"])
        m_awake = float(fitbit_block["minutes_awake"])
        m_main = float(fitbit_block["main_consolidated_min"])
        m_tail = float(fitbit_block["post_break_tail_min"])
        eff = fitbit_block["efficiency_pct"]
        mid_aw = fitbit_block["mid_night_awakenings"]
        longest_mid_aw = float(fitbit_block["longest_mid_night_awakening_min"])
        longest_aw = float(fitbit_block["longest_awakening_min"])
        trailing_aw = float(fitbit_block.get("trailing_awake_min") or 0.0)
        first_start = fitbit_block.get("first_sleep_start_local") or fitbit_block["start_local"]
        last_end = fitbit_block.get("last_sleep_end_local") or fitbit_block["end_local"]
        hr_arousals = hr_info.get("hidden_arousals") or []
        pre_wake_arousals = hr_info.get("pre_wake_arousals") or []
        is_biphasic = bool(fitbit_block.get("biphasic"))

        if is_biphasic and longest_mid_aw >= SPLIT_NIGHT_BREAK_MIN:
            quality_status = "split_night"
            b1, b2 = fitbit_block["blocks"][0], fitbit_block["blocks"][1]
            brk = mid_aw[0]
            wake_tail_txt = f" · подъём ~{last_end}" if trailing_aw >= 30.0 else ""
            short_summary_ru = (
                f"Двухфазный сон: {_fmt_hm_ru(b1['asleep_min'])} + {_fmt_hm_ru(b2['asleep_min'])} · "
                f"разрыв {_fmt_hm_ru(brk['duration_min'])} ({brk['start_local']}–{brk['end_local']}){wake_tail_txt}"
            )
            caveats_ru.append(
                f"Ночь распалась на два больших блока ({b1['start_local']}–{b1['end_local']} и "
                f"{b2['start_local']}–{b2['end_local']}) с бодрствованием {_fmt_hm_ru(brk['duration_min'])} между ними."
            )
        elif m_tail >= 15.0 and longest_mid_aw >= SPLIT_NIGHT_BREAK_MIN:
            quality_status = "split_night"
            first_break = mid_aw[0]
            short_summary_ru = (
                f"Осн. сон {_fmt_hm_ru(m_main)} + добор {_fmt_hm_ru(m_tail)} · "
                f"разрыв {_fmt_hm_ru(first_break['duration_min'])} ({first_break['start_local']}–{first_break['end_local']})"
            )
            if not tail_verified_by_eeg:
                caveats_ru.append(
                    f"Утренний добор (+{_fmt_hm_ru(m_tail)}) оценен только по запястью Fitbit без ЭЭГ: "
                    "при спокойном лежании в кровати часы часто завышают поверхностный сон."
                )
        elif (
            m_awake >= 60.0
            or longest_aw >= MAJOR_AWAKENING_MIN
            or (eff is not None and eff < 83.0)
            or len(hr_arousals) >= 5
            or len(pre_wake_arousals) >= 3
        ):
            quality_status = "fragmented"
            eff_part = f" · эфф. {eff:.0f}%" if eff is not None else ""
            if mid_aw:
                aw_part = f"разрыв {_fmt_hm_ru(mid_aw[0]['duration_min'])} ({mid_aw[0]['start_local']}–{mid_aw[0]['end_local']})"
                short_summary_ru = f"{first_start}–{last_end} · {aw_part}{eff_part}"
            elif len(pre_wake_arousals) >= 3:
                short_summary_ru = (
                    f"{first_start}–{last_end} · {len(hr_arousals)} всплесков ЧСС (кластер перед подъёмом)"
                )
            elif trailing_aw >= 25.0:
                short_summary_ru = (
                    f"{first_start}–{last_end} · подъём ~{last_end}, {_fmt_hm_ru(trailing_aw)} в кровати{eff_part}"
                )
            else:
                short_summary_ru = f"{fitbit_block['start_local']}–{fitbit_block['end_local']} · бодрствование {_fmt_hm_ru(m_awake)}{eff_part}"
        elif m_asleep < 360.0:
            quality_status = "short"
            eff_part = f" · эфф. {eff:.0f}%" if eff is not None else ""
            short_summary_ru = f"{first_start}–{last_end} · короткий сон{eff_part}"
        else:
            quality_status = "solid"
            eff_part = f" · эфф. {eff:.0f}%" if eff is not None else ""
            short_summary_ru = f"{first_start}–{last_end} · цельный сон{eff_part}"

        if trailing_aw >= 30.0:
            caveats_ru.append(
                f"Последний сон закончился в ~{last_end}, далее зафиксировано {_fmt_hm_ru(trailing_aw)} "
                f"бодрствования в кровати до {fitbit_block['end_local']}."
            )

        if len(pre_wake_arousals) >= 3:
            pw_peaks = ", ".join(
                f"{a['time_local']} ({a['peak_bpm']:.0f} уд/м)"
                for a in pre_wake_arousals[:4]
            )
            caveats_ru.append(
                f"В последний час перед подъёмом (~{last_end}) отмечен кластер из {len(pre_wake_arousals)} "
                f"всплесков ЧСС внутри сна Fitbit ({pw_peaks}) — финальный отрезок мог быть поверхностным или полусонным."
            )
        elif len(hr_arousals) >= 2:
            peaks = ", ".join(
                f"{a['time_local']} ({a['peak_bpm']:.0f} уд/м)"
                for a in hr_arousals[:4]
            )
            caveats_ru.append(
                f"Внутри сна Fitbit видны всплески ЧСС (≥{hr_info['arousal_threshold_bpm']:.0f} уд/м): {peaks}."
            )
    else:
        quality_status = "muse_only"
        if muse_info.get("summary_only"):
            short_summary_ru = (
                f"Итог Muse App: {_fmt_hm_ru(muse_info.get('summary_duration_min'))} "
                f"({muse_info.get('start_local') or '?'}–{muse_info.get('session_end_local') or '?'})"
            )
        else:
            short_summary_ru = (
                f"Фрагмент ЭЭГ Muse, оценка сна на этом участке — {_fmt_hm_ru(muse_info['eeg_asleep_min'])} "
                f"({muse_info.get('start_local') or '?'}–{muse_info.get('last_live_local') or '?'})"
            )

    if muse_info.get("available"):
        if muse_info.get("summary_only"):
            caveats_ru.append(
                f"Импорт итога из {muse_info.get('device_name') or 'Muse App'} "
                f"({muse_info.get('start_local') or '?'}–{muse_info.get('session_end_local') or '?'}): "
                "поэпохальный поток ЭЭГ в этой записи отсутствует, поэтому сверка стадий с Fitbit невозможна."
            )
        elif muse_info.get("recording_scope") != "full_window":
            pct = muse_info["coverage_of_night_pct"]
            caveats_ru.append(
                "ЭЭГ доступна только на отдельных участках. "
                + (f"Покрытие окна Fitbit {pct:.1f}%." if pct is not None else "Границы ночи неизвестны.")
                if muse_info["live_epochs"] else "В записи нет пригодных окон ЭЭГ."
            )
        if muse_info.get("fitbit_agreement_pct") is not None:
            caveats_ru.append(
                f"На общем участке ({_fmt_hm_ru(muse_info['overlap_minutes'])}) ЭЭГ Muse и Fitbit совпали на "
                f"{muse_info['fitbit_agreement_pct']:.0f}% (глубокий N3: Muse {_fmt_hm_ru(muse_info['overlap_muse_deep_min'])} vs Fitbit {_fmt_hm_ru(muse_info['overlap_fitbit_deep_min'])})."
            )

    return {
        "available": True,
        "date": target_date,
        "quality_status": quality_status,
        "short_summary_ru": short_summary_ru,
        "tail_verified_by_eeg": tail_verified_by_eeg,
        "caveats_ru": caveats_ru,
        "fitbit": fitbit_block,
        "hr_crosscheck": hr_info,
        "muse_eeg": muse_info,
        "evidence_level": "C2",
    }


def format_sleep_context_for_synthesis(sleep_analysis: Mapping[str, Any] | None) -> dict[str, Any]:
    """Produce canonical concise Russian text + LLM compact context from `analyze_night_sleep_ro`."""
    if not isinstance(sleep_analysis, Mapping) or not sleep_analysis.get("available"):
        return {
            "available": False,
            "is_impaired": False,
            "impairment_reason_ru": None,
            "headline_fragment_ru": None,
            "phys_bullets_ru": [],
            "morning_closure_ru": None,
            "llm_compact": None,
        }

    q_status = str(sleep_analysis.get("quality_status") or "missing")
    fb = sleep_analysis.get("fitbit") if isinstance(sleep_analysis.get("fitbit"), Mapping) else {}
    hr = sleep_analysis.get("hr_crosscheck") if isinstance(sleep_analysis.get("hr_crosscheck"), Mapping) else {}
    muse = sleep_analysis.get("muse_eeg") if isinstance(sleep_analysis.get("muse_eeg"), Mapping) else {}
    caveats = list(sleep_analysis.get("caveats_ru") or [])

    phys_bullets: list[str] = []
    headline_frag: str | None = None
    morning_closure: str | None = None
    is_impaired = False
    impairment_reason: str | None = None

    if fb.get("available"):
        m_asleep = float(fb.get("minutes_asleep") or 0.0)
        m_awake = float(fb.get("minutes_awake") or 0.0)
        m_main = float(fb.get("main_consolidated_min") or m_asleep)
        m_tail = float(fb.get("post_break_tail_min") or 0.0)
        eff = _safe_float(fb.get("efficiency_pct"))
        is_biphasic = bool(fb.get("biphasic"))
        mid_aw = fb.get("mid_night_awakenings") if isinstance(fb.get("mid_night_awakenings"), list) else []
        trailing_aw = float(fb.get("trailing_awake_min") or 0.0)
        first_start = str(fb.get("first_sleep_start_local") or fb.get("start_local") or "?")
        last_end = str(fb.get("last_sleep_end_local") or fb.get("end_local") or "?")
        deep_m = _safe_float(fb.get("deep_minutes"))
        rem_m = _safe_float(fb.get("rem_minutes"))
        light_m = _safe_float(fb.get("light_minutes"))
        hr_arousals = hr.get("hidden_arousals") if isinstance(hr.get("hidden_arousals"), list) else []
        pre_wake = hr.get("pre_wake_arousals") if isinstance(hr.get("pre_wake_arousals"), list) else []

        eff_str = f", эфф. {eff:.0f}%" if eff is not None else ""
        if q_status == "split_night" and is_biphasic:
            blocks = fb.get("blocks") or []
            b1_txt = _fmt_hm_ru(blocks[0]["asleep_min"]) if len(blocks) >= 1 else _fmt_hm_ru(m_main)
            b2_txt = _fmt_hm_ru(blocks[1]["asleep_min"]) if len(blocks) >= 2 else ""
            brk_txt = (
                f"разрыв {_fmt_hm_ru(mid_aw[0]['duration_min'])} ({mid_aw[0]['start_local']}–{mid_aw[0]['end_local']})"
                if mid_aw
                else f"бодрствование {_fmt_hm_ru(m_awake)}"
            )
            headline_frag = f"двухфазный сон {b1_txt} + {b2_txt} ({brk_txt}{eff_str})"
            phys_bullets.append(
                f"Сон (двухфазный, {first_start}–{last_end}): {b1_txt} + {b2_txt} (суммарно {_fmt_hm_ru(m_asleep)}), "
                f"{brk_txt}, всего бодрствования {_fmt_hm_ru(m_awake)}{eff_str}"
            )
            morning_closure = f"двухфазный сон {b1_txt} + {b2_txt} ({brk_txt}{eff_str})"
            is_impaired = True
            impairment_reason = f"двухфазный сон с разрывом ({brk_txt}{eff_str})"
        elif q_status == "split_night":
            brk_txt = (
                f"разрыв {_fmt_hm_ru(mid_aw[0]['duration_min'])} ({mid_aw[0]['start_local']}–{mid_aw[0]['end_local']})"
                if mid_aw
                else f"бодрствование {_fmt_hm_ru(m_awake)}"
            )
            headline_frag = f"осн. сон {_fmt_hm_ru(m_main)} (+{_fmt_hm_ru(m_tail)} добор, {brk_txt})"
            tail_note = "" if sleep_analysis.get("tail_verified_by_eeg") else " без ЭЭГ"
            phys_bullets.append(
                f"Сон: основной цельный {_fmt_hm_ru(m_main)} ({fb.get('main_window_local') or first_start}), "
                f"{brk_txt}, утренний добор +{_fmt_hm_ru(m_tail)}{tail_note} (сумма Fitbit {_fmt_hm_ru(m_asleep)}{eff_str})"
            )
            morning_closure = f"осн. сон {_fmt_hm_ru(m_main)} + добор {_fmt_hm_ru(m_tail)} ({brk_txt}{eff_str})"
            is_impaired = True
            impairment_reason = f"разорванный сон ({_fmt_hm_ru(m_main)} осн., {brk_txt}{eff_str})"
        elif q_status == "fragmented":
            reason_bits: list[str] = []
            if mid_aw:
                reason_bits.append(f"разрыв {_fmt_hm_ru(mid_aw[0]['duration_min'])} ({mid_aw[0]['start_local']}–{mid_aw[0]['end_local']})")
            if trailing_aw >= 25.0:
                reason_bits.append(f"подъём ~{last_end}, {_fmt_hm_ru(trailing_aw)} в кровати")
            if len(pre_wake) >= 3:
                reason_bits.append(f"{len(hr_arousals)} всплесков ЧСС (кластер перед подъёмом)")
            elif len(hr_arousals) >= 5:
                reason_bits.append(f"{len(hr_arousals)} всплесков ЧСС внутри сна")
            if not reason_bits:
                reason_bits.append(f"бодрствование {_fmt_hm_ru(m_awake)}")
            r_txt = ", ".join(reason_bits[:2])
            headline_frag = f"фрагментированный сон {_fmt_hm_ru(m_asleep)} ({r_txt}{eff_str})"
            phys_bullets.append(
                f"Сон (фрагментированный, {first_start}–{last_end}): {_fmt_hm_ru(m_asleep)} сна, "
                f"бодрствование {_fmt_hm_ru(m_awake)} ({r_txt}{eff_str})"
            )
            morning_closure = f"фрагментированный сон {_fmt_hm_ru(m_asleep)} ({r_txt}{eff_str})"
            is_impaired = True
            impairment_reason = f"фрагментированный сон ({r_txt}{eff_str})"
        elif q_status == "short":
            headline_frag = f"короткий сон {_fmt_hm_ru(m_asleep)} ({first_start}–{last_end}{eff_str})"
            phys_bullets.append(f"Сон (короткий, {first_start}–{last_end}): {_fmt_hm_ru(m_asleep)}{eff_str}")
            morning_closure = f"короткий сон {_fmt_hm_ru(m_asleep)}{eff_str}"
            is_impaired = True
            impairment_reason = f"короткий сон {_fmt_hm_ru(m_asleep)}"
        else:
            headline_frag = f"цельный сон {_fmt_hm_ru(m_asleep)} ({first_start}–{last_end}{eff_str})"
            phys_bullets.append(f"Сон (цельный, {first_start}–{last_end}): {_fmt_hm_ru(m_asleep)}{eff_str}")
            morning_closure = f"цельный сон {_fmt_hm_ru(m_asleep)}{eff_str}"
            if m_asleep < 420.0:
                is_impaired = True
                impairment_reason = f"сон {_fmt_hm_ru(m_asleep)} (< 7 ч)"

        stage_bits: list[str] = []
        if deep_m is not None:
            stage_bits.append(f"глубокий {_fmt_hm_ru(deep_m)}")
        if rem_m is not None:
            stage_bits.append(f"REM {_fmt_hm_ru(rem_m)}")
        if light_m is not None:
            stage_bits.append(f"лёгкий {_fmt_hm_ru(light_m)}")
        if stage_bits:
            phys_bullets.append("Фазы сна Fitbit: " + ", ".join(stage_bits))

        if len(pre_wake) >= 3:
            pw_t = ", ".join(f"{a['time_local']} ({a['peak_bpm']:.0f})" for a in pre_wake[:4])
            phys_bullets.append(
                f"Ночной пульс (база {hr.get('baseline_bpm', '?')} уд/м): кластер {len(pre_wake)} всплесков перед подъёмом ({pw_t})"
            )
        elif len(hr_arousals) >= 2:
            ar_t = ", ".join(f"{a['time_local']} ({a['peak_bpm']:.0f})" for a in hr_arousals[:4])
            phys_bullets.append(
                f"Ночной пульс (база {hr.get('baseline_bpm', '?')} уд/м): {len(hr_arousals)} всплесков внутри сна ({ar_t})"
            )

    if muse.get("available"):
        if muse.get("summary_only"):
            phys_bullets.append(
                f"ЭЭГ Muse App (итог без эпох): {muse.get('start_local') or '?'}–{muse.get('session_end_local') or '?'} "
                f"({_fmt_hm_ru(muse.get('summary_duration_min'))})"
            )
        else:
            muse_line = (
                f"Участки ЭЭГ Muse {muse.get('start_local') or '?'}–{muse.get('last_live_local') or '?'} "
                f"({_fmt_hm_ru(muse.get('live_minutes'))}, N3 {_fmt_hm_ru(muse.get('eeg_deep_n3_min'))})"
            )
            if muse.get("fitbit_agreement_pct") is not None:
                muse_line += f", совпадение с Fitbit {muse['fitbit_agreement_pct']:.0f}%"
            if muse.get("recording_scope") != "full_window":
                muse_line += ", покрытие ночи неполное или неизвестно"
            phys_bullets.append(muse_line)
            if headline_frag is None:
                headline_frag = f"Участок ЭЭГ Muse {_fmt_hm_ru(muse.get('live_minutes'))}"
            if morning_closure is None:
                morning_closure = f"Участок ЭЭГ Muse {_fmt_hm_ru(muse.get('live_minutes'))}"

    llm_compact: dict[str, Any] = {
        "date": sleep_analysis.get("date"),
        "quality_status": q_status,
        "short_summary_ru": sleep_analysis.get("short_summary_ru"),
        "tail_verified_by_eeg": bool(sleep_analysis.get("tail_verified_by_eeg")),
        "caveats_ru": caveats[:4],
    }
    if fb.get("available"):
        llm_compact["fitbit"] = {
            "window_in_bed": f"{fb.get('start_local')}–{fb.get('end_local')}",
            "actual_sleep_window": f"{fb.get('first_sleep_start_local') or fb.get('start_local')}–{fb.get('last_sleep_end_local') or fb.get('end_local')}",
            "minutes_asleep_total": fb.get("minutes_asleep"),
            "main_consolidated_min": fb.get("main_consolidated_min"),
            "post_break_tail_min": fb.get("post_break_tail_min"),
            "biphasic": bool(fb.get("biphasic")),
            "minutes_awake_waso": fb.get("minutes_awake"),
            "trailing_awake_min": fb.get("trailing_awake_min"),
            "efficiency_pct": fb.get("efficiency_pct"),
            "deep_min": fb.get("deep_minutes"),
            "rem_min": fb.get("rem_minutes"),
            "light_min": fb.get("light_minutes"),
            "mid_night_awakenings": [
                {"window": f"{a['start_local']}–{a['end_local']}", "min": a["duration_min"]}
                for a in (fb.get("mid_night_awakenings") or [])
            ],
        }
    if hr.get("available"):
        llm_compact["hr_crosscheck"] = {
            "baseline_bpm": hr.get("baseline_bpm"),
            "hidden_arousals_count": len(hr.get("hidden_arousals") or []),
            "pre_wake_arousals_count": len(hr.get("pre_wake_arousals") or []),
            "arousal_times": [
                f"{a['time_local']}({a['peak_bpm']:.0f}bpm/{a['fitbit_stage']})"
                for a in (hr.get("hidden_arousals") or [])[:6]
            ],
        }
    if muse.get("available"):
        llm_compact["muse_eeg"] = {
            "has_epochs": bool(muse.get("has_epochs")),
            "summary_only": bool(muse.get("summary_only")),
            "recording_scope": muse.get("recording_scope"),
            "coverage_of_night_pct": muse.get("coverage_of_night_pct"),
            "gap_seconds": (muse.get("night_coverage") or {}).get("gap_seconds"),
            "live_window": f"{muse.get('start_local')}–{muse.get('last_live_local')}" if muse.get("has_epochs") else None,
            "live_minutes": muse.get("live_minutes") if muse.get("has_epochs") else None,
            "eeg_deep_n3_min": muse.get("eeg_deep_n3_min") if muse.get("has_epochs") else None,
            "dropped_mid_night": bool(muse.get("dropped_mid_night")),
            "battery_start_pct": muse.get("battery_start_pct"),
            "battery_last_live_pct": muse.get("battery_last_live_pct"),
            "fitbit_agreement_pct": muse.get("fitbit_agreement_pct"),
        }

    return {
        "available": True,
        "is_impaired": is_impaired,
        "impairment_reason_ru": impairment_reason,
        "headline_fragment_ru": headline_frag,
        "phys_bullets_ru": phys_bullets,
        "morning_closure_ru": morning_closure,
        "llm_compact": llm_compact,
    }
