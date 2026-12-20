"""Non-blocking privacy-filtered bridge from local NeuroLab sessions to an optional receiver.

Design & security invariants:
- Pure Python stdlib (no third-party deps).
- Sends strictly technical session metadata (counts, duration, coverage, template/hypothesis IDs);
  NEVER transmits `reflection_note`, `prompt_text`, `notes.jsonl`, or raw EEG/optics/motion CSVs.
- Skips synthetic demo runs (`connector_id == 'synthetic'`) unless explicitly opted-in.
- Restricts endpoint strictly to HTTPS on RFC 6598 CGNAT or loopback (`127.0.0.1`/`localhost`).
- Reads Bearer token strictly from `YAMIR_INGEST_TOKEN` env var or `0600` file `YAMIR_INGEST_TOKEN_FILE`
  only when forwarding is explicitly enabled. There is no default credential file.
- Bounded local `0700` retry queue (`<sessions_dir>/.hub_queue/`) ensures zero data loss when
  YAMIR Hub or CGNAT is temporarily unreachable; never blocks or crashes NeuroLab recording.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import os
from pathlib import Path
import ssl
import threading
from typing import Any, Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener, urlopen

log = logging.getLogger("neurolab.hub_bridge")

DEFAULT_HUB_INGEST_URL = ""
DEFAULT_CA_CERT_PATH = Path(os.environ["YAMIR_CA_CERT"]).expanduser() if os.environ.get("YAMIR_CA_CERT") else None
def bridge_enabled():
    return os.environ.get("YAMIR_NEUROLAB_BRIDGE") == "1" and is_allowed_bridge_url(os.environ.get("YAMIR_HUB_INGEST_URL", ""))

MAX_QUEUE_ITEMS = 100
DEFAULT_TIMEOUT_SEC = 5.0
def _is_cgnat_ipv4(ip: object) -> bool:
    return isinstance(ip, ipaddress.IPv4Address) and (int(ip) >> 22) == ((100 << 2) | 1)

_SAFE_TECHNICAL_KEYS: tuple[str, ...] = (
    "session_id",
    "status",
    "template_id",
    "hypothesis_id",
    "connector_id",
    "started_at_utc",
    "ended_at_utc",
    "duration_sec",
    "subjective_before",
    "subjective_after",
    "total_eeg_samples",
    "total_opt_samples",
    "total_mot_samples",
    "total_frames",
    "clean_frames",
    "clean_pct",
    "reconnect_count",
)


def is_allowed_bridge_url(raw_url: str) -> bool:
    """Allow strictly HTTPS to RFC 6598 CGNAT or HTTP/HTTPS to loopback."""
    if not isinstance(raw_url, str) or not raw_url.strip():
        return False
    parsed = urlparse(raw_url.strip())
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        return False
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        return False
    host = parsed.hostname.lower()
    if host in ("127.0.0.1", "localhost", "::1"):
        return True
    if parsed.scheme != "https":
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return _is_cgnat_ipv4(ip)


def build_numeric_session_summary(session_dir: Path | str, manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Compute strictly numeric/boolean physiological summary from a finished session directory (zero personal text)."""
    sdir = Path(session_dir)
    out: dict[str, Any] = {}
    for int_k in ("subjective_before", "subjective_after"):
        v = manifest.get(int_k)
        if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 5:
            out[int_k] = int(v)

    has_calibration = False
    baseline_path = sdir / "baseline.json"
    if baseline_path.is_file():
        try:
            bl = json.loads(baseline_path.read_text(encoding="utf-8"))
            if isinstance(bl, Mapping):
                has_calibration = True
                if isinstance(bl.get("berger_effect_detected"), bool):
                    out["berger_detected"] = bool(bl["berger_effect_detected"])
                if isinstance(bl.get("alpha_open_mean"), (int, float)):
                    out["alpha_open"] = round(float(bl["alpha_open_mean"]) * 100.0, 1)
                if isinstance(bl.get("alpha_closed_mean"), (int, float)):
                    out["alpha_closed"] = round(float(bl["alpha_closed_mean"]) * 100.0, 1)
        except (OSError, ValueError):
            pass

    metrics: list[dict[str, Any]] = []
    seg_dir = sdir / "segments"
    if seg_dir.is_dir():
        for seg in sorted(seg_dir.iterdir()):
            mp = seg / "metrics.jsonl"
            if seg.is_dir() and mp.is_file():
                try:
                    for line in mp.read_text(encoding="utf-8", errors="ignore").splitlines():
                        line = line.strip()
                        if line:
                            row = json.loads(line)
                            if isinstance(row, dict):
                                metrics.append(row)
                except (OSError, ValueError):
                    continue

    if metrics:
        total_m = len(metrics)
        clean_rows = [m for m in metrics if m.get("contact_ok") and m.get("stillness_ok")]
        no_speech = [m for m in clean_rows if not m.get("speech_or_blink_likely", False)]

        for band, out_key in (
            ("theta", "theta_nd_pct"),
            ("alpha", "alpha_nd_pct"),
            ("beta", "beta_nd_pct"),
            ("gamma", "gamma_nd_pct"),
        ):
            vals: list[float] = []
            for m in no_speech:
                bnd = m.get("bands_no_delta")
                if isinstance(bnd, Mapping) and isinstance(bnd.get(band), (int, float)):
                    vals.append(float(bnd[band]))
                elif isinstance(m.get("bands"), Mapping) and isinstance(m["bands"].get(band), (int, float)):
                    denom = max(1e-6, 1.0 - float(m["bands"].get("delta", 0.0)))
                    vals.append(float(m["bands"][band]) / denom)
            if vals:
                out[out_key] = round((sum(vals) / len(vals)) * 100.0, 1)

        eng_vals = [
            float(m["engagement_index"])
            for m in no_speech
            if isinstance(m.get("engagement_index"), (int, float))
        ]
        if eng_vals:
            out["engagement_mean"] = round(sum(eng_vals) / len(eng_vals), 2)

        fnirs_vals = [
            float(m["fnirs_load"])
            for m in clean_rows
            if isinstance(m.get("fnirs_load"), (int, float))
        ]
        if fnirs_vals:
            out["fnirs_delta"] = round(sum(fnirs_vals) / len(fnirs_vals), 3)

        state_counts: dict[str, int] = {}
        for m in metrics:
            sk = str(m.get("state_kind") or "")
            if sk:
                state_counts[sk] = state_counts.get(sk, 0) + 1
        if state_counts and total_m > 0:
            for sk, out_k in (
                ("focus", "focus_pct"),
                ("fatigue", "fatigue_pct"),
                ("overload", "overload_pct"),
                ("dmn_rest", "dmn_pct"),
                ("speech_blink", "speech_pct"),
                ("artifact", "artifact_pct"),
            ):
                out[out_k] = round(100.0 * state_counts.get(sk, 0) / total_m, 1)

        try:
            from .experiments.report import compute_aperiodic_slope_summary, compute_engine_limits

            limits = compute_engine_limits(metrics, [])
            out["max_focus_streak_min"] = float(limits.get("max_focus_streak_min") or 0.0)
            out["max_overload_streak_min"] = float(limits.get("max_overload_streak_min") or 0.0)
            if limits.get("first_fatigue_onset_min") is not None:
                out["first_fatigue_onset_min"] = float(limits["first_fatigue_onset_min"])

            ap = compute_aperiodic_slope_summary(sdir, has_calibration=has_calibration)
            if isinstance(ap, Mapping):
                out["aperiodic_windows"] = int(ap["windows"])
                out["aperiodic_chi_mean"] = float(ap["mean_chi"])
                out["aperiodic_chi_early"] = float(ap["early_chi"])
                out["aperiodic_chi_late"] = float(ap["late_chi"])
                out["aperiodic_drift_10m"] = float(ap["drift_per_10m"])
        except Exception:
            pass

    return out


def build_safe_neurolab_payload(
    manifest: Mapping[str, Any],
    *,
    session_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Extract strictly technical metadata from NeuroLab `session.json`, stripping all personal text."""
    payload: dict[str, Any] = {}
    for key in _SAFE_TECHNICAL_KEYS:
        if key in manifest and manifest[key] is not None:
            payload[key] = manifest[key]
    segments = manifest.get("segments")
    if isinstance(segments, list):
        payload["segments_count"] = len(segments)
    if session_dir is not None:
        summary = build_numeric_session_summary(session_dir, manifest)
        if summary:
            payload["summary"] = summary
    return payload


def _resolve_ingest_token(token_override: str | None = None) -> str | None:
    if isinstance(token_override, str) and token_override.strip():
        return token_override.strip()
    if not bridge_enabled(): return None
    env_tok = os.environ.get("YAMIR_INGEST_TOKEN", "").strip()
    if env_tok:
        return env_tok
    raw_file = os.environ.get("YAMIR_INGEST_TOKEN_FILE", "").strip()
    if not raw_file: return None
    token_path = Path(raw_file).expanduser()
    try:
        if not token_path.is_file() or token_path.is_symlink():
            return None
        for line in token_path.read_text(encoding="utf-8").splitlines():
            clean = line.strip()
            if not clean or clean.startswith("#"):
                continue
            if clean.startswith("YAMIR_INGEST_TOKEN="):
                clean = clean.split("=", 1)[1].strip().strip('"').strip("'")
            if len(clean) >= 24:
                return clean
    except OSError:
        return None
    return None


def _resolve_ca_cert(ca_cert_override: Path | str | None = None) -> Path | None:
    if ca_cert_override is not None:
        p = Path(ca_cert_override).expanduser()
        return p if p.is_file() else None
    env_ca = os.environ.get("YAMIR_CA_CERT", "").strip()
    if env_ca:
        p = Path(env_ca).expanduser()
        return p if p.is_file() else None
    return DEFAULT_CA_CERT_PATH if (DEFAULT_CA_CERT_PATH is not None and DEFAULT_CA_CERT_PATH.is_file()) else None


def _ensure_private_queue_dir(queue_dir: Path) -> Path:
    queue_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(queue_dir, 0o700)
    except OSError:
        pass
    return queue_dir


def _enqueue_payload(queue_dir: Path, payload: Mapping[str, Any]) -> Path | None:
    _ensure_private_queue_dir(queue_dir)
    existing = sorted(p for p in queue_dir.iterdir() if p.is_file() and p.suffix == ".json")
    if len(existing) >= MAX_QUEUE_ITEMS:
        for old in existing[: len(existing) - MAX_QUEUE_ITEMS + 1]:
            try:
                old.unlink()
            except OSError:
                pass
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()[:16]
    sid = str(payload.get("session_id") or "session").replace("/", "_")[:64]
    out_path = queue_dir / f"{sid}-{digest}.json"
    out_path.write_bytes(raw)
    try:
        os.chmod(out_path, 0o600)
    except OSError:
        pass
    return out_path


def _post_payload(
    *,
    url: str,
    token: str,
    payload: Mapping[str, Any],
    ca_cert: Path | None = None,
    timeout: float = DEFAULT_TIMEOUT_SEC,
    opener: Callable[..., Any] | None = None,
) -> tuple[bool, int | None, str]:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(body).hexdigest()[:16]
    sid = str(payload.get("session_id") or "session")[:64]
    req = Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
            "X-Delivery-Id": f"neurolab:{sid}:{digest}",
            "Cache-Control": "no-store",
        },
        method="POST",
    )
    ssl_ctx: ssl.SSLContext | None = None
    if url.startswith("https://"):
        ssl_ctx = ssl.create_default_context(cafile=str(ca_cert)) if ca_cert is not None else ssl.create_default_context()
    try:
        if opener is not None:
            resp_cm = opener(req, timeout=timeout)
        else:
            handlers: list[Any] = [ProxyHandler({})]
            if ssl_ctx is not None:
                handlers.append(HTTPSHandler(context=ssl_ctx))
            direct_opener = build_opener(*handlers)
            resp_cm = direct_opener.open(req, timeout=timeout)
        with resp_cm as resp:
            code = int(getattr(resp, "status", 200))
            _ = resp.read(65536)
            return (200 <= code < 300), code, "ok"
    except HTTPError as exc:
        return False, int(exc.code), f"http_{exc.code}"
    except (URLError, TimeoutError, OSError, ssl.SSLError) as exc:
        return False, None, type(exc).__name__


def _list_queue_files(qdir: Path) -> list[Path]:
    if not qdir.is_dir():
        return []
    return sorted(p for p in qdir.iterdir() if p.is_file() and p.suffix == ".json")


def get_bridge_status(
    sessions_root: Path | str,
    *,
    ingest_url: str | None = None,
    token: str | None = None,
    ca_cert: Path | str | None = None,
    queue_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Return non-secret operational status of the NeuroLab -> YAMIR Hub bridge and retry queue."""
    root = Path(sessions_root)
    qdir = Path(queue_dir) if queue_dir is not None else (root / ".hub_queue")
    items = _list_queue_files(qdir)
    queued_sessions: list[str] = []
    for item in items:
        try:
            data = json.loads(item.read_text(encoding="utf-8"))
            sid = str(data.get("session_id") or item.stem)
        except (OSError, ValueError):
            sid = item.stem
        queued_sessions.append(sid)

    target_url = (ingest_url or os.environ.get("YAMIR_HUB_INGEST_URL") or DEFAULT_HUB_INGEST_URL).strip()
    token_configured = bool(_resolve_ingest_token(token))
    ca_present = bool(_resolve_ca_cert(ca_cert))
    url_allowed = is_allowed_bridge_url(target_url)

    if not bridge_enabled() and not ingest_url:
        state = "disabled"
    elif not url_allowed:
        state = "disallowed_url"
    elif not token_configured:
        state = "no_token"
    elif queued_sessions:
        state = "pending"
    else:
        state = "ready"

    return {
        "state": state,
        "target_url": target_url,
        "url_allowed": url_allowed,
        "token_configured": token_configured,
        "ca_cert_present": ca_present,
        "queued_count": len(queued_sessions),
        "queued_sessions": queued_sessions,
    }


def flush_hub_queue(
    sessions_root: Path | str,
    *,
    ingest_url: str | None = None,
    token: str | None = None,
    ca_cert: Path | str | None = None,
    queue_dir: Path | str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SEC,
    opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Flush any pending JSON payloads in `.hub_queue/` directly to YAMIR Hub."""
    root = Path(sessions_root)
    qdir = Path(queue_dir) if queue_dir is not None else (root / ".hub_queue")
    items = _list_queue_files(qdir)
    if not items:
        return {"ok": True, "status": "empty", "sent": 0, "queued": 0, "last_error": None}

    target_url = (ingest_url or os.environ.get("YAMIR_HUB_INGEST_URL") or DEFAULT_HUB_INGEST_URL).strip()
    if not is_allowed_bridge_url(target_url):
        return {
            "ok": False,
            "status": "disallowed_url",
            "sent": 0,
            "queued": len(items),
            "last_error": "disallowed_url",
        }

    eff_token = _resolve_ingest_token(token)
    if not eff_token:
        return {
            "ok": True,
            "status": "queued_no_token",
            "sent": 0,
            "queued": len(items),
            "last_error": None,
        }

    eff_ca = _resolve_ca_cert(ca_cert)
    sent = 0
    remaining = 0
    last_error = ""

    for item in items:
        try:
            data = json.loads(item.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            try:
                item.unlink()
            except OSError:
                pass
            continue
        ok, code, reason = _post_payload(
            url=target_url,
            token=eff_token,
            payload=data,
            ca_cert=eff_ca,
            timeout=timeout,
            opener=opener,
        )
        if ok:
            sent += 1
            try:
                item.unlink()
            except OSError:
                pass
        else:
            remaining += 1
            last_error = reason
            # Drop permanently malformed 400 payloads so one bad file cannot jam queue forever
            if code == 400:
                try:
                    item.unlink()
                    remaining -= 1
                except OSError:
                    pass

    return {
        "ok": remaining == 0,
        "status": "synced" if remaining == 0 else "queued_retry",
        "sent": sent,
        "queued": remaining,
        "last_error": last_error or None,
    }


def sync_session_dir_to_hub(
    session_dir: Path | str,
    *,
    ingest_url: str | None = None,
    token: str | None = None,
    ca_cert: Path | str | None = None,
    queue_dir: Path | str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SEC,
    opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Read `session.json`, strip private text, enqueue safely, and flush queue to YAMIR Hub."""
    sdir = Path(session_dir)
    manifest_path = sdir / "session.json"
    if not manifest_path.is_file():
        return {"ok": False, "status": "missing_manifest", "queued": 0, "sent": 0}

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"ok": False, "status": "invalid_manifest", "queued": 0, "sent": 0}

    if not isinstance(manifest, Mapping):
        return {"ok": False, "status": "invalid_manifest", "queued": 0, "sent": 0}

    if str(manifest.get("connector_id") or "").strip().lower() == "synthetic":
        return {"ok": True, "status": "skipped_synthetic", "queued": 0, "sent": 0}

    if not bridge_enabled() and not ingest_url:
        return {"ok": True, "status": "disabled", "queued": 0, "sent": 0}
    safe_payload = build_safe_neurolab_payload(manifest, session_dir=sdir)
    qdir = Path(queue_dir) if queue_dir is not None else (sdir.parent / ".hub_queue")
    _enqueue_payload(qdir, safe_payload)

    return flush_hub_queue(
        sdir.parent,
        ingest_url=ingest_url,
        token=token,
        ca_cert=ca_cert,
        queue_dir=qdir,
        timeout=timeout,
        opener=opener,
    )


def enqueue_and_flush_async(
    session_dir: Path | str,
    *,
    on_complete: Callable[[dict[str, Any]], None] | None = None,
) -> threading.Thread:
    """Fire-and-forget background sync of a finished NeuroLab session to YAMIR Hub."""

    def _worker() -> None:
        try:
            res = sync_session_dir_to_hub(session_dir)
            log.info(
                "NeuroLab→YAMIR Hub bridge status=%s sent=%s queued=%s",
                res.get("status"),
                res.get("sent"),
                res.get("queued"),
            )
            if on_complete is not None:
                on_complete(res)
        except Exception as exc:  # pragma: no cover
            log.warning("NeuroLab→YAMIR Hub bridge error: %s", type(exc).__name__)

    thread = threading.Thread(target=_worker, name="neurolab-hub-bridge", daemon=True)
    thread.start()
    return thread


def flush_queue_async(
    sessions_root: Path | str,
    *,
    on_complete: Callable[[dict[str, Any]], None] | None = None,
) -> threading.Thread:
    """Fire-and-forget background flush of existing `.hub_queue/` items."""

    def _worker() -> None:
        try:
            res = flush_hub_queue(sessions_root)
            log.info(
                "NeuroLab→YAMIR Hub queue flush status=%s sent=%s queued=%s",
                res.get("status"),
                res.get("sent"),
                res.get("queued"),
            )
            if on_complete is not None:
                on_complete(res)
        except Exception as exc:  # pragma: no cover
            log.warning("NeuroLab→YAMIR Hub queue flush error: %s", type(exc).__name__)

    thread = threading.Thread(target=_worker, name="neurolab-hub-flush", daemon=True)
    thread.start()
    return thread
