"""Idempotent pull queue (`yamir_compute_jobs`) with lease-epoch fencing & deletion propagation."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib, json, os, re, sqlite3, uuid
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from .types import ValidationError, utc_now_iso
from .yamir_probe import validate_safe_health_db_path
from .yamir_runtime_config import _is_protected_from_proposal

ALLOWED_JOB_KINDS: frozenset[str] = frozenset({"radar_translate_pico", "sleep_multimodal_embed", "n1_tabpfn_sensitivity", "lab_scan_vlm_fallback"})
ALLOWED_JOB_STATUSES: frozenset[str] = frozenset({"queued", "leased", "succeeded", "failed_retryable", "dead_letter", "cancelled_input_deleted"})
ALLOWED_INPUT_REF_TABLES: frozenset[str] = frozenset({"research_literature", "sensor_sessions", "research_trials", "lab_results", "lab_drafts"})
DEFAULT_LEASE_TTL_SEC = 180
FORBIDDEN_ANTI_NOCEBO_KEYS: frozenset[str] = frozenset({"readiness_score", "fatigue_pct", "recovery_score", "bad_day_warning"})

_UTC_FMT = "%Y-%m-%dT%H:%M:%S.%fZ"
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_OWNER_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{1,63}$")
_REF_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,127}$")
_CAND_ID_COLS = ("citation_id", "session_id", "trial_id", "result_id", "draft_id", "id")
_CAND_HASH_COLS = ("input_sha256", "content_sha256")
_KINDS_SQL = ",".join(f"'{k}'" for k in sorted(ALLOWED_JOB_KINDS))
_STATUS_SQL = ",".join(f"'{s}'" for s in sorted(ALLOWED_JOB_STATUSES))
_SCHEMA_SQL = (
    f"CREATE TABLE IF NOT EXISTS yamir_compute_jobs ("
    f"job_id TEXT PRIMARY KEY, dedup_key TEXT NOT NULL UNIQUE, job_kind TEXT NOT NULL CHECK (job_kind IN ({_KINDS_SQL})), "
    f"priority INTEGER NOT NULL DEFAULT 50, status TEXT NOT NULL CHECK (status IN ({_STATUS_SQL})), "
    "lease_owner TEXT, lease_epoch INTEGER NOT NULL DEFAULT 0, lease_expires_at TEXT, attempt_count INTEGER NOT NULL DEFAULT 0, "
    "max_attempts INTEGER NOT NULL DEFAULT 3, next_retry_at TEXT, input_ref_table TEXT NOT NULL, input_ref_id TEXT NOT NULL, "
    "input_sha256 TEXT NOT NULL, result_json TEXT, provenance_json TEXT, error_code TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS idx_ycj_status_prio ON yamir_compute_jobs (status, priority, next_retry_at, created_at)",
    "CREATE TABLE IF NOT EXISTS yamir_compute_proposals ("
    "proposal_id TEXT PRIMARY KEY, job_id TEXT NOT NULL UNIQUE, job_kind TEXT NOT NULL, input_ref_table TEXT NOT NULL, "
    "input_ref_id TEXT NOT NULL, input_sha256 TEXT NOT NULL, origin TEXT NOT NULL CHECK (origin = 'system_proposal'), "
    "approval_status TEXT NOT NULL CHECK (approval_status IN ('pending_review','confirmed','edited','rejected')), "
    "result_json TEXT NOT NULL, provenance_json TEXT NOT NULL, not_a_diagnosis INTEGER NOT NULL CHECK (not_a_diagnosis = 1), "
    "created_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
)


def _req_int(value: Any, name: str, *, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not (lo <= value <= hi):
        raise ValidationError(f"{name} must be an integer in [{lo}, {hi}]")
    return value


def _req_sha256(value: Any) -> str:
    if not isinstance(value, str) or not _HEX64_RE.fullmatch(value):
        raise ValidationError("input_sha256 must be a 64-character hex string")
    return value.lower()


def _parse_utc(now_utc: datetime | str | None) -> datetime:
    if isinstance(now_utc, datetime):
        if now_utc.tzinfo is None or now_utc.utcoffset() is None:
            raise ValidationError("now_utc must be timezone-aware")
        return now_utc.astimezone(timezone.utc)
    if now_utc is not None and not isinstance(now_utc, str):
        raise ValidationError("now_utc must be datetime, ISO string, or None")
    raw = utc_now_iso() if now_utc is None else now_utc.strip()
    dt = datetime.fromisoformat(f"{raw[:-1]}+00:00" if raw.endswith(("Z", "z")) else raw)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValidationError("now_utc must include timezone offset")
    return dt.astimezone(timezone.utc)


def _fmt_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(_UTC_FMT)


def _assert_no_anti_nocebo(obj: Any) -> None:
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            if isinstance(k, str) and k.strip().lower() in FORBIDDEN_ANTI_NOCEBO_KEYS:
                raise ValidationError(f"Forbidden anti-nocebo key: {k!r}")
            _assert_no_anti_nocebo(v)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _assert_no_anti_nocebo(item)


def _resolve_db_path(db_path: Path | str) -> Path:
    for p in (raw := Path(db_path), Path(f"{raw}-wal"), Path(f"{raw}-shm")):
        if p.is_symlink():
            raise ValidationError(f"Refusing symlink SQLite path: {p}")
    resolved = validate_safe_health_db_path(raw)
    for p in (resolved, Path(f"{resolved}-wal"), Path(f"{resolved}-shm")):
        if p.is_symlink():
            raise ValidationError(f"Refusing symlink SQLite path: {p}")
    return resolved


def _open_rw(db_path: Path | str) -> sqlite3.Connection:
    resolved = _resolve_db_path(db_path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    existed = resolved.exists()
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    try:
        if not existed:
            try: os.chmod(resolved, 0o600)
            except OSError: pass
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn
    except Exception:
        conn.close(); raise


def _open_ro(db_path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{_resolve_db_path(db_path).as_uri()}?mode=ro", uri=True, timeout=3.0)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        return conn
    except Exception:
        conn.close(); raise


def _run_tx(db_path: Path | str, fn: Callable[[sqlite3.Connection], tuple[Any, bool]]) -> Any:
    conn = _open_rw(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        result, rollback = fn(conn)
        conn.execute("ROLLBACK" if rollback else "COMMIT")
        return result
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _is_active_lease(row: sqlite3.Row | None, owner: str, epoch: int, now_iso: str) -> bool:
    return (row is not None and row["status"] == "leased" and row["lease_owner"] == owner
            and int(row["lease_epoch"]) == epoch and bool(row["lease_expires_at"]) and str(row["lease_expires_at"]) > now_iso)


def init_compute_queue_schema(conn_or_path: sqlite3.Connection | Path | str) -> None:
    """Create `yamir_compute_jobs`, its index, and `yamir_compute_proposals` idempotently."""
    if isinstance(conn_or_path, sqlite3.Connection):
        for ddl in _SCHEMA_SQL: conn_or_path.execute(ddl)
    else:
        _run_tx(conn_or_path, lambda c: ([c.execute(d) for d in _SCHEMA_SQL], False))


def compute_dedup_key(job_kind: str, input_sha256: str, model_id: str, model_version: str, schema_version: str = "1") -> str:
    """Compute deterministic SHA-256 deduplication key for a compute job."""
    if job_kind not in ALLOWED_JOB_KINDS:
        raise ValidationError(f"Unsupported job_kind: {job_kind!r}")
    parts = (job_kind, _req_sha256(input_sha256), model_id, model_version, schema_version)
    if any(not isinstance(v, str) or not v.strip() or "|" in v for v in parts[2:]):
        raise ValidationError("model_id, model_version, and schema_version must be non-empty without '|'")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def enqueue_compute_job(
    db_path: Path | str, *, job_kind: str, input_ref_table: str, input_ref_id: str, input_sha256: str,
    model_id: str, model_version: str, schema_version: str = "1", priority: int = 50,
    max_attempts: int = 3, now_utc: datetime | str | None = None,
) -> dict[str, Any]:
    """Idempotently enqueue a compute job keyed by `dedup_key`."""
    if input_ref_table not in ALLOWED_INPUT_REF_TABLES:
        raise ValidationError(f"Disallowed input_ref_table: {input_ref_table!r}")
    if not isinstance(input_ref_id, str) or not _REF_ID_RE.fullmatch(input_ref_id):
        raise ValidationError(f"Invalid input_ref_id: {input_ref_id!r}")
    prio, max_att = _req_int(priority, "priority", lo=0, hi=1000), _req_int(max_attempts, "max_attempts", lo=1, hi=20)
    sha, now_iso, job_id = _req_sha256(input_sha256), _fmt_utc(_parse_utc(now_utc)), f"ycj_{uuid.uuid4().hex}"
    dedup_key = compute_dedup_key(job_kind, sha, model_id, model_version, schema_version)

    def _op(conn: sqlite3.Connection) -> tuple[dict[str, Any], bool]:
        cur = conn.execute(
            "INSERT OR IGNORE INTO yamir_compute_jobs (job_id, dedup_key, job_kind, priority, status, lease_owner, lease_epoch, "
            "lease_expires_at, attempt_count, max_attempts, next_retry_at, input_ref_table, input_ref_id, input_sha256, "
            "created_at, updated_at) VALUES (?,?,?,?,'queued',NULL,0,NULL,0,?,NULL,?,?,?,?,?)",
            (job_id, dedup_key, job_kind, prio, max_att, input_ref_table, input_ref_id, sha, now_iso, now_iso),
        )
        row = conn.execute("SELECT * FROM yamir_compute_jobs WHERE dedup_key=?", (dedup_key,)).fetchone()
        assert row is not None
        return {**dict(row), "created": cur.rowcount == 1, "deduplicated": cur.rowcount != 1, "not_a_diagnosis": True}, False

    return _run_tx(db_path, _op)


def _reclaim_in_tx(conn: sqlite3.Connection, now_iso: str) -> dict[str, int]:
    rows = conn.execute("SELECT job_id, attempt_count, max_attempts FROM yamir_compute_jobs WHERE status='leased' AND lease_expires_at IS NOT NULL AND lease_expires_at <= ?", (now_iso,)).fetchall()
    requeued = dead = 0
    for r in rows:
        exhausted = int(r["attempt_count"]) >= int(r["max_attempts"])
        conn.execute(
            "UPDATE yamir_compute_jobs SET status=?, lease_owner=NULL, lease_expires_at=NULL, lease_epoch=lease_epoch+1, error_code=?, updated_at=? WHERE job_id=?",
            ("dead_letter" if exhausted else "queued", "lease_expired_max_attempts" if exhausted else None, now_iso, r["job_id"]),
        )
        dead += int(exhausted); requeued += int(not exhausted)
    return {"reclaimed_count": len(rows), "requeued_count": requeued, "dead_lettered_count": dead}


def reclaim_expired_leases(db_path: Path | str, *, now_utc: datetime | str | None = None) -> dict[str, Any]:
    """Reclaim expired leased jobs atomically; advance `lease_epoch` and dead-letter exhausted jobs."""
    now_iso = _fmt_utc(_parse_utc(now_utc))
    return _run_tx(db_path, lambda c: ({**_reclaim_in_tx(c, now_iso), "not_a_diagnosis": True}, False))


def lease_next_job(
    db_path: Path | str, *, lease_owner: str, job_kinds: Sequence[str] | None = None,
    lease_ttl_sec: int = DEFAULT_LEASE_TTL_SEC, now_utc: datetime | str | None = None,
) -> dict[str, Any] | None:
    """Atomically reclaim expired leases and lease the next highest-priority eligible job."""
    if not isinstance(lease_owner, str) or not _OWNER_RE.fullmatch(lease_owner):
        raise ValidationError(f"Invalid lease_owner: {lease_owner!r}")
    ttl = _req_int(lease_ttl_sec, "lease_ttl_sec", lo=10, hi=3600)
    kinds = None if job_kinds is None else tuple(job_kinds)
    if kinds is not None and (not kinds or any(k not in ALLOWED_JOB_KINDS for k in kinds)):
        raise ValidationError("job_kinds must be a non-empty subset of ALLOWED_JOB_KINDS")
    now_dt = _parse_utc(now_utc)
    now_iso, exp_iso = _fmt_utc(now_dt), _fmt_utc(now_dt + timedelta(seconds=ttl))

    def _op(conn: sqlite3.Connection) -> tuple[dict[str, Any] | None, bool]:
        _reclaim_in_tx(conn, now_iso)
        k_sql = f" AND job_kind IN ({','.join('?' for _ in kinds)})" if kinds else ""
        row = conn.execute(
            f"SELECT * FROM yamir_compute_jobs WHERE (status='queued' OR (status='failed_retryable' AND (next_retry_at IS NULL OR next_retry_at <= ?))){k_sql} "
            "ORDER BY priority ASC, created_at ASC, job_id ASC LIMIT 1", [now_iso] + (list(kinds) if kinds else []),
        ).fetchone()
        if row is None:
            return None, False
        conn.execute(
            "UPDATE yamir_compute_jobs SET status='leased', lease_owner=?, lease_epoch=lease_epoch+1, lease_expires_at=?, attempt_count=attempt_count+1, updated_at=? WHERE job_id=?",
            (lease_owner, exp_iso, now_iso, row["job_id"]),
        )
        upd = conn.execute("SELECT * FROM yamir_compute_jobs WHERE job_id=?", (row["job_id"],)).fetchone()
        assert upd is not None
        return {**dict(upd), "not_a_diagnosis": True}, False

    return _run_tx(db_path, _op)


def heartbeat_job(
    db_path: Path | str, *, job_id: str, lease_owner: str, lease_epoch: int,
    extend_sec: int = DEFAULT_LEASE_TTL_SEC, now_utc: datetime | str | None = None,
) -> dict[str, Any]:
    """Extend an active lease only if `(lease_owner, lease_epoch)` matches and lease is unexpired."""
    epoch, ext = _req_int(lease_epoch, "lease_epoch", lo=1, hi=1_000_000), _req_int(extend_sec, "extend_sec", lo=10, hi=3600)
    now_dt = _parse_utc(now_utc)
    now_iso, exp_iso = _fmt_utc(now_dt), _fmt_utc(now_dt + timedelta(seconds=ext))

    def _op(conn: sqlite3.Connection) -> tuple[dict[str, Any], bool]:
        if not _is_active_lease(conn.execute("SELECT * FROM yamir_compute_jobs WHERE job_id=?", (job_id,)).fetchone(), lease_owner, epoch, now_iso):
            return {"accepted": False, "reason": "stale_lease_epoch", "not_a_diagnosis": True}, True
        conn.execute("UPDATE yamir_compute_jobs SET lease_expires_at=?, updated_at=? WHERE job_id=?", (exp_iso, now_iso, job_id))
        return {"accepted": True, "job_id": job_id, "lease_expires_at": exp_iso, "not_a_diagnosis": True}, False

    return _run_tx(db_path, _op)


def _verify_source_exists(conn: sqlite3.Connection, ref_table: str, ref_id: str, expected_sha256: str) -> bool:
    if ref_table not in ALLOWED_INPUT_REF_TABLES:
        return False
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (ref_table,)).fetchone() is None:
        return False
    cols = {str(r[1]) for r in conn.execute(f"PRAGMA table_info({ref_table})").fetchall()}
    id_col = next((c for c in _CAND_ID_COLS if c in cols), None)
    if id_col is None:
        return False
    hash_col = next((c for c in _CAND_HASH_COLS if c in cols), None)
    src = conn.execute(f"SELECT {id_col}{f', {hash_col}' if hash_col else ''} FROM {ref_table} WHERE {id_col}=? LIMIT 1", (ref_id,)).fetchone()
    return src is not None and (not hash_col or str(src[hash_col] or "").lower() == expected_sha256.lower())


def complete_job(
    db_path: Path | str, *, job_id: str, lease_owner: str, lease_epoch: int, result_payload: Mapping[str, Any],
    provenance: Mapping[str, Any], source_verifier: Callable[[sqlite3.Connection, str, str, str], bool] | None = None,
    target_existing_row: sqlite3.Row | Mapping[str, Any] | None = None, now_utc: datetime | str | None = None,
) -> dict[str, Any]:
    """Commit job output as `system_proposal/pending_review` with fencing, deletion & owner guards."""
    epoch = _req_int(lease_epoch, "lease_epoch", lo=1, hi=1_000_000)
    if not isinstance(result_payload, Mapping) or not isinstance(provenance, Mapping):
        raise ValidationError("result_payload and provenance must be mappings")
    _assert_no_anti_nocebo(result_payload)
    _assert_no_anti_nocebo(provenance)
    try:
        stored_res = json.dumps({**dict(result_payload), "not_a_diagnosis": True}, ensure_ascii=False, sort_keys=True, allow_nan=False)
        stored_prov = json.dumps(dict(provenance), ensure_ascii=False, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"Non-RFC-8259 JSON payload: {exc}") from exc
    now_iso = _fmt_utc(_parse_utc(now_utc))

    def _op(conn: sqlite3.Connection) -> tuple[dict[str, Any], bool]:
        row = conn.execute("SELECT * FROM yamir_compute_jobs WHERE job_id=?", (job_id,)).fetchone()
        if not _is_active_lease(row, lease_owner, epoch, now_iso):
            return {"accepted": False, "reason": "stale_lease_epoch", "not_a_diagnosis": True}, True
        assert row is not None
        ok = (source_verifier(conn, row["input_ref_table"], row["input_ref_id"], row["input_sha256"]) is True
              if source_verifier is not None else _verify_source_exists(conn, row["input_ref_table"], row["input_ref_id"], row["input_sha256"]))
        if not ok:
            conn.execute("UPDATE yamir_compute_jobs SET status='cancelled_input_deleted', lease_owner=NULL, lease_expires_at=NULL, result_json=NULL, error_code='source_deleted_or_changed', updated_at=? WHERE job_id=?", (now_iso, job_id))
            return {"accepted": False, "status": "cancelled_input_deleted", "reason": "input_deleted_or_changed", "not_a_diagnosis": True}, False
        if _is_protected_from_proposal(target_existing_row, "system_proposal"):
            return {"accepted": False, "status": "protected_owner_fact", "reason": "owner_fact_protected", "not_a_diagnosis": True}, True
        proposal_id = f"ycp_{uuid.uuid4().hex}"
        conn.execute(
            "INSERT INTO yamir_compute_proposals (proposal_id, job_id, job_kind, input_ref_table, input_ref_id, input_sha256, origin, approval_status, result_json, provenance_json, not_a_diagnosis, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,'system_proposal','pending_review',?,?,1,?,?)",
            (proposal_id, job_id, row["job_kind"], row["input_ref_table"], row["input_ref_id"], row["input_sha256"], stored_res, stored_prov, now_iso, now_iso),
        )
        conn.execute("UPDATE yamir_compute_jobs SET status='succeeded', lease_owner=NULL, lease_expires_at=NULL, result_json=?, provenance_json=?, error_code=NULL, updated_at=? WHERE job_id=?", (stored_res, stored_prov, now_iso, job_id))
        return {"accepted": True, "status": "succeeded", "proposal_id": proposal_id, "not_a_diagnosis": True}, False

    return _run_tx(db_path, _op)


def fail_job(
    db_path: Path | str, *, job_id: str, lease_owner: str, lease_epoch: int,
    error_code: str, retry_delay_sec: int = 60, now_utc: datetime | str | None = None,
) -> dict[str, Any]:
    """Record a retryable failure or dead-letter an exhausted job with strict lease fencing."""
    epoch, delay = _req_int(lease_epoch, "lease_epoch", lo=1, hi=1_000_000), _req_int(retry_delay_sec, "retry_delay_sec", lo=0, hi=86400)
    err = re.sub(r"[\x00-\x1f\x7f]+", " ", str(error_code or "worker_error")).strip()[:64] or "worker_error"
    now_dt = _parse_utc(now_utc)
    now_iso = _fmt_utc(now_dt)

    def _op(conn: sqlite3.Connection) -> tuple[dict[str, Any], bool]:
        row = conn.execute("SELECT * FROM yamir_compute_jobs WHERE job_id=?", (job_id,)).fetchone()
        if not _is_active_lease(row, lease_owner, epoch, now_iso):
            return {"accepted": False, "reason": "stale_lease_epoch", "not_a_diagnosis": True}, True
        assert row is not None
        exhausted = int(row["attempt_count"]) >= int(row["max_attempts"])
        new_status, next_retry = ("dead_letter", None) if exhausted else ("failed_retryable", _fmt_utc(now_dt + timedelta(seconds=delay)))
        conn.execute("UPDATE yamir_compute_jobs SET status=?, lease_owner=NULL, lease_expires_at=NULL, lease_epoch=lease_epoch+1, next_retry_at=?, error_code=?, updated_at=? WHERE job_id=?", (new_status, next_retry, err, now_iso, job_id))
        return {"accepted": True, "job_id": job_id, "status": new_status, "attempt_count": int(row["attempt_count"]), "next_retry_at": next_retry, "not_a_diagnosis": True}, False

    return _run_tx(db_path, _op)


def get_queue_stats_ro(db_path: Path | str) -> dict[str, Any]:
    """Read-only queue summary using `mode=ro` + `PRAGMA query_only=ON`."""
    counts = {s: 0 for s in sorted(ALLOWED_JOB_STATUSES)}
    conn = _open_ro(db_path)
    try:
        for r in conn.execute("SELECT status, COUNT(*) AS cnt FROM yamir_compute_jobs GROUP BY status").fetchall():
            if (st := str(r["status"])) in counts: counts[st] = int(r["cnt"])
        return {**counts, "total_jobs": sum(counts.values()), "not_a_diagnosis": True}
    finally:
        conn.close()
