#!/usr/bin/env python3
"""Pure stdlib HTTP + SSE server for `yamir-hub.service` (loopback 127.0.0.1:8792 behind local TLS proxy).

Security invariants:
- Binds strictly to loopback (`127.0.0.1` / `localhost` / `::1`) by default; intended strictly
  behind a local TLS reverse proxy (`yamir-caddy.service`) or private mesh endpoint.
- Static PWA files served exclusively from an immutable explicit route allowlist with
  pre-resolve symlink rejection (zero path traversal).
- Strict Content-Security-Policy (`script-src 'self'`, `style-src 'self'`, `form-action 'self'`,
  `object-src 'none'`, `frame-ancestors 'none'`).
- Strict static `Host` allowlist (blocks DNS rebinding; never trusts `X-Forwarded-Host`),
  exact `application/json` MIME check, `Sec-Fetch-Site` + `Origin`/`Referer` same-origin CSRF
  enforcement (exact host:port, rejects missing Origin+Referer+Sec-Fetch-Site), duplicate header
  rejection, RFC 9112 framing checks, and 64 KiB POST cap.
- Separate bounded concurrency gates for normal HTTP (`16`) and SSE (`/api/v1/stream`, max `8`, 300s cap).
- Content-free logs (route path without query string + status code only — never health data).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import socket
import sqlite3
import stat
import sys
import threading
import time
from typing import Any, Callable, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlparse, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from memory_plane.types import INVENTORY_STATUSES, MemoryPlaneError, ValidationError
from memory_plane.yamir_activity import (
    acknowledge_activity,
    get_activity_pulse_summary_ro,
    get_explicit_prefs_locale_ro,
    get_yamir_user_prefs_ro,
    update_yamir_user_prefs,
)
from memory_plane.yamir_audio_library import (
    get_audio_protocols_payload,
    read_yamir_audio_slice,
)
from memory_plane.yamir_body import (
    get_questionnaire_receipt_ro,
    reconcile_body_intervention,
    record_questionnaire_receipt,
    replenish_body_intervention_stock,
    rollback_body_bridge_snapshot,
    snapshot_body_interventions_ro,
)
from memory_plane.yamir_cognitive import (
    get_cognitive_studio_payload_ro,
    record_cognitive_warmup_session,
)
from memory_plane.yamir_compute_queue import (
    complete_job,
    enqueue_compute_job,
    fail_job,
    get_queue_stats_ro,
    heartbeat_job,
    init_compute_queue_schema,
    lease_next_job,
)
from memory_plane.yamir_day_plan import get_day_plan_ro, mutate_plan_step
from memory_plane.yamir_day_synthesis import promote_synthesis_draft_to_trial
from memory_plane.yamir_hub_api import (
    get_hub_health,
    get_lab_payload,
    get_me_payload,
    get_reconciliation_payload,
    get_timeline_payload,
    get_today_payload,
    record_hub_observation,
)
from memory_plane.yamir_ingest import (
    ingest_cognitive_assessment_payload,
    ingest_health_auto_export_payload,
    ingest_sensor_session_epochs_payload,
    ingest_sensor_session_payload,
    ingest_shortcut_payload,
    register_apns_device,
    upsert_sensor_session_markers,
)
from memory_plane.yamir_lab_engine import (
    arm_trial_timer,
    create_hub_trial,
    list_active_trial_timers_ro,
    list_sensor_sessions_ro,
    record_day_event,
    record_radar_triage,
    record_trial_checkin,
    stop_hub_trial,
    update_trial_ping_prefs,
    update_trial_timer_status,
)
from memory_plane.yamir_library_search import search_unified_science_contour
from memory_plane.yamir_me_engine import (
    commit_confirmed_labs,
    extract_lab_draft,
    get_supplement_guide_payload_ro,
    record_hub_intake_log,
    record_hub_intervention,
)
from memory_plane.yamir_muse_debrief import (
    build_muse_session_debrief_ro,
    generate_deep_day_analysis,
    generate_deep_muse_debrief,
    get_cached_deep_analysis_ro,
    link_sensor_session_trial,
)
from memory_plane.yamir_i18n import _EXACT_EN, _tr_str, localize_api_payload, resolve_yamir_locale
from memory_plane.yamir_probe import validate_safe_health_db_path
from memory_plane.yamir_push_dispatcher import (
    ack_delivered_notifications,
    evaluate_pending_notifications,
    inspect_calendar_window_ro,
)
from memory_plane.yamir_radar_translator import (
    DEFAULT_OLLAMA_MODEL,
    auto_generate_personal_digests_for_batch,
    generate_personal_radar_digest,
    list_untranslated_radar_items_ro,
    save_radar_translations,
)
from memory_plane.yamir_runtime_config import (
    _validate_positive_int_opt,
    companion_exc_types,
    get_yamir_host_profile,
    read_strict_token_file,
)
ALLOWED_TTS_MODES = frozenset({"client_native"})
handle_yamir_sphere_voice_turn = None
from memory_plane.yamir_withings_local import read_body_scale_snapshot_ro

LOGGER = logging.getLogger("yamir_hub_server")

DEFAULT_LIVE_DB = ROOT / ".runtime" / "pilot" / "health_live.db"
DEFAULT_STATE_PATH = ROOT / ".runtime" / "pilot" / "yamir_probe_state.json"
DEFAULT_PUSH_LEDGER_PATH = ROOT / ".runtime" / "pilot" / "yamir_push_ledger.json"
DEFAULT_WEB_DIR = ROOT / "web" / "yamir_hub"
DEFAULT_MAC_NEUROLAB_URL = get_yamir_host_profile().default_neurolab_url
DEFAULT_MAC_NEUROLAB_FALLBACK_URL = "http://127.0.0.1:8797"

_BASE_ALLOWED_HOSTS: frozenset[str] = frozenset({"127.0.0.1:8792", "localhost:8792", "[::1]:8792"})


def _build_default_allowed_hosts() -> frozenset[str]:
    return _BASE_ALLOWED_HOSTS | frozenset(h.lower() for h in get_yamir_host_profile().extra_allowed_http_hosts)


DEFAULT_ALLOWED_HOSTS: frozenset[str] = _build_default_allowed_hosts()

MAX_POST_BODY_BYTES = 64 * 1024  # 64 KiB cap for standard R1 JSON actions
MAX_RADAR_TRANSLATIONS_BODY_BYTES = 256 * 1024  # 256 KiB cap for batch Russian radar translations
MAX_SENSOR_SESSION_BODY_BYTES = 4 * 1024 * 1024  # 4 MiB cap for overnight sensor sessions with 30s epoch arrays
MAX_VOICE_TURN_BODY_BYTES = 4 * 1024 * 1024  # 4 MiB cap strictly for /api/v1/voice/turn (base64 WAV)
MAX_LAB_UPLOAD_BODY_BYTES = 16 * 1024 * 1024  # 16 MiB cap strictly for /api/v1/actions/labs/vlm-extract
MAX_CONCURRENT_HTTP = 16
MAX_CONCURRENT_SSE = 8
REQUEST_SOCKET_TIMEOUT_SEC = 25.0
SSE_HEARTBEAT_SEC = 20.0
SSE_MAX_LIFETIME_SEC = 300.0
MAC_PROXY_TIMEOUT_SEC = 2.5
MAC_PROXY_SLOW_TIMEOUT_SEC = 20.0
_MAC_PROXY_SLOW_ROUTES: frozenset[str] = frozenset({"session/start", "reconnect", "bridge/flush"})

_MAC_PROXY_GET_ALLOWLIST: frozenset[str] = frozenset({"state"})
_MAC_PROXY_POST_ALLOWLIST: frozenset[str] = frozenset(
    {
        "session/start",
        "session/stop",
        "calibration/start",
        "calibration/skip",
        "calibration/reuse-today",
        "tag",
        "stimulus/start",
        "stimulus/stop",
        "guide",
        "reconnect",
        "synthetic/mode",
        "bridge/flush",
    }
)

_DEC_RE = re.compile(r"^[0-9]{1,10}$")
_HEX_RE = re.compile(r"^[0-9A-Fa-f]{1,10}$")
_SINGLETON_HEADERS: frozenset[str] = frozenset(
    {"host", "origin", "referer", "content-type", "content-length", "sec-fetch-site", "authorization"}
)

STRICT_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "media-src 'self' blob:; "
    "connect-src 'self'; "
    "font-src 'self'; "
    "manifest-src 'self'; "
    "worker-src 'self'; "
    "form-action 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'"
)

# Immutable allowlist: route -> (relative filename under web_dir, content_type, cache_control)
STATIC_ALLOWLIST: dict[str, tuple[str, str, str]] = {
    "/": ("index.html", "text/html; charset=utf-8", "no-cache"),
    "/index.html": ("index.html", "text/html; charset=utf-8", "no-cache"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json; charset=utf-8", "no-cache"),
    "/sw.js": ("sw.js", "application/javascript; charset=utf-8", "no-cache"),
    "/static/styles.css": ("styles.css", "text/css; charset=utf-8", "no-cache"),
    "/static/atlas-component.css": ("atlas-component.css", "text/css; charset=utf-8", "no-cache"),
    "/static/i18n.js": ("i18n.js", "application/javascript; charset=utf-8", "no-cache"),
    "/static/audio-protocols.js": ("audio-protocols.js", "application/javascript; charset=utf-8", "no-cache"),
    "/static/atlas-data.js": ("atlas-data.js", "application/javascript; charset=utf-8", "no-cache"),
    "/static/atlas-lab-labels.js": ("atlas-lab-labels.js", "application/javascript; charset=utf-8", "no-cache"),
    "/static/atlas-plates.js": ("atlas-plates.js", "application/javascript; charset=utf-8", "no-cache"),
    "/static/atlas-copy.js": ("atlas-copy.js", "application/javascript; charset=utf-8", "no-cache"),
    "/static/atlas-component.js": ("atlas-component.js", "application/javascript; charset=utf-8", "no-cache"),
    "/static/atlas-body.png": ("atlas-body.png", "image/png", "public, max-age=86400"),
    "/static/atlas-body-female.png": ("atlas-body-female.png", "image/png", "public, max-age=86400"),
    "/static/atlas-brain.png": ("atlas-brain.png", "image/png", "public, max-age=86400"),
    "/static/app.js": ("app.js", "application/javascript; charset=utf-8", "no-cache"),
    "/static/living-sphere.js": ("living-sphere.js", "application/javascript; charset=utf-8", "no-cache"),
    "/static/icon.svg": ("icon.svg", "image/svg+xml; charset=utf-8", "public, max-age=86400"),
}
STATIC_ROUTES = STATIC_ALLOWLIST


class _RefreshBus:
    """Thread-safe content-free refresh event bus for SSE clients."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._seq = 0

    def notify(self) -> None:
        with self._cond:
            self._seq += 1
            self._cond.notify_all()

    def current_seq(self) -> int:
        with self._cond:
            return self._seq

    def wait_for_change(self, last_seq: int, timeout: float) -> tuple[bool, int]:
        with self._cond:
            if self._seq != last_seq:
                return True, self._seq
            self._cond.wait(timeout=timeout)
            return (self._seq != last_seq), self._seq


def _db_mtime_token(live_db_path: Path) -> tuple[int, int]:
    """Read `(mtime_ns, wal_mtime_ns)` cleanly without opening DB."""
    m1 = 0
    m2 = 0
    try:
        m1 = live_db_path.stat().st_mtime_ns
    except OSError:
        pass
    try:
        m2 = Path(f"{live_db_path}-wal").stat().st_mtime_ns
    except OSError:
        pass
    return (m1, m2)


def _reject_nonfinite_json(token: str) -> Any:
    raise ValueError(f"Non-finite JSON constant not allowed: {token!r}")


def _normalize_headers(
    headers: Mapping[str, str] | Sequence[tuple[str, str]],
) -> tuple[dict[str, str] | None, str | None]:
    """Lower-case headers and fail-closed on duplicate security-critical singleton headers."""
    items = list(headers.items()) if isinstance(headers, Mapping) else list(headers)
    out: dict[str, str] = {}
    for raw_k, raw_v in items:
        k = str(raw_k).strip().lower()
        v = str(raw_v).strip()
        if k in _SINGLETON_HEADERS and k in out:
            return None, f"duplicate_header:{k}"
        out[k] = v
    return out, None


def is_host_allowed(
    headers: Mapping[str, str],
    allowed_hosts: frozenset[str] = DEFAULT_ALLOWED_HOSTS,
) -> bool:
    """Fail-closed static Host check (blocks DNS rebinding; never trusts X-Forwarded-Host)."""
    host = headers.get("host", "").strip().lower()
    if not host:
        return True  # In-process unit calls without Host header; real HTTP/1.1 always sends Host
    eff_hosts = _build_default_allowed_hosts() if allowed_hosts is DEFAULT_ALLOWED_HOSTS else allowed_hosts
    return host in eff_hosts


def is_same_origin_post_allowed(
    headers: Mapping[str, str] | Sequence[tuple[str, str]],
    *,
    allowed_hosts: frozenset[str] = DEFAULT_ALLOWED_HOSTS,
) -> bool:
    """Enforce exact `application/json`, static Host allowlist, Sec-Fetch-Site, and exact Origin/Referer."""
    low, dup_err = _normalize_headers(headers)
    if dup_err is not None or low is None:
        return False
    eff_hosts = _build_default_allowed_hosts() if allowed_hosts is DEFAULT_ALLOWED_HOSTS else allowed_hosts

    # Never trust X-Forwarded-Host; validate Host strictly against immutable allowlist
    host = low.get("host", "").lower()
    if host and host not in eff_hosts:
        return False

    # Exact MIME type match (rejects e.g. application/json-evil)
    raw_ctype = low.get("content-type", "")
    mime = raw_ctype.split(";", 1)[0].strip().lower()
    if mime != "application/json":
        return False

    # Enforce Sec-Fetch-Site if sent by browser
    sec_fetch = low.get("sec-fetch-site", "").lower()
    if sec_fetch and sec_fetch != "same-origin":
        return False

    origin = low.get("origin", "")
    referer = low.get("referer", "")

    # Require explicit browser same-origin proof: Origin, Referer, or Sec-Fetch-Site: same-origin
    if not origin and not referer and sec_fetch != "same-origin":
        return False

    for hdr_val in (origin, referer):
        if not hdr_val:
            continue
        parsed = urlparse(hdr_val)
        if parsed.scheme not in ("https", "http") or not parsed.netloc:
            return False
        if parsed.username or parsed.password:
            return False
        if parsed.netloc.lower() not in eff_hosts or parsed.netloc.lower() != host:
            return False

    return True


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _resolve_hub_api_token(api_token: str | None = None, api_token_file: Path | str | None = None) -> str | None:
    if isinstance(api_token, str) and api_token.strip():
        return api_token.strip()
    if env_tok := os.environ.get("YAMIR_INGEST_TOKEN", "").strip():
        return env_tok
    if eff_file := (api_token_file or os.environ.get("YAMIR_INGEST_TOKEN_FILE", "").strip()):
        try:
            return read_strict_token_file(eff_file, env_key="YAMIR_INGEST_TOKEN", min_length=16)
        except (ValidationError, OSError):
            return None
    return None


def is_bearer_token_valid(norm_headers: Mapping[str, str], expected_token: str | None) -> bool:
    """Constant-time Bearer check for native iOS `YAMIR.app` requests."""
    if not expected_token:
        return False
    auth = norm_headers.get("authorization", "").strip()
    if not auth.startswith("Bearer "):
        return False
    provided = auth[len("Bearer ") :].strip()
    if not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected_token.encode("utf-8"))


def is_allowed_mac_neurolab_base_url(raw_url: str) -> bool:
    """SSRF lock: Mac SensorLab proxy target must be loopback or profile-enabled RFC 6598 mesh IPv4 with no path/params/query."""
    if not isinstance(raw_url, str) or any(ord(c) < 32 or ord(c) >= 127 or c == "\\" for c in raw_url) or not (clean := raw_url.strip()) or " " in clean:
        return False
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or "@" in parsed.netloc:
        return False
    if parsed.username or parsed.password or parsed.params or parsed.query or parsed.fragment or parsed.path not in ("", "/"):
        return False
    try:
        port = parsed.port
    except ValueError:
        return False
    if port is not None and not (1 <= port <= 65535):
        return False
    host = parsed.hostname.lower()
    if host in ("127.0.0.1", "localhost", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return bool(
        isinstance(ip, ipaddress.IPv4Address)
        and get_yamir_host_profile().allow_cgnat_neurolab_proxy
        and (int(ip) >> 22) == ((100 << 2) | 1)
    )


class _InProcessLifeBridgeOpener:
    """Adapter wrapping an in-process app.handle_request callable as a urllib opener."""

    class _Response:
        def __init__(self, status: int, body: bytes, headers: Mapping[str, Any] | None = None) -> None:
            self.status = int(status)
            self._buf = io.BytesIO(body)
            self.headers = dict(headers or {})

        def read(self, n: int = -1) -> bytes:
            return self._buf.read(n)

        def __enter__(self) -> "_InProcessLifeBridgeOpener._Response":
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

    def __init__(self, request_fn: Callable[..., Any]) -> None:
        self._request_fn = request_fn

    def open(self, req: Request, timeout: float = 10.0) -> "_InProcessLifeBridgeOpener._Response":  # noqa: ARG002
        parts = urlsplit(req.full_url)
        path_q = parts.path + (f"?{parts.query}" if parts.query else "")
        hdrs = {str(k): str(v) for k, v in req.header_items()}
        if not any(k.lower() == "host" for k in hdrs) and parts.netloc:
            hdrs["Host"] = parts.netloc
        data = req.data if isinstance(req.data, (bytes, bytearray)) else b""
        res = self._request_fn(req.get_method(), path_q, hdrs, bytes(data))
        if len(res) == 4:
            status, _ct, raw_bytes, resp_headers = res
            body = raw_bytes if isinstance(raw_bytes, bytes) else b""
        else:
            status, obj, resp_headers = res
            body = b"" if obj is None else json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if int(status) >= 400:
            raise HTTPError(req.full_url, int(status), f"HTTP {status}", resp_headers or {}, io.BytesIO(body))
        return self._Response(int(status), body, resp_headers)


class YamirHubApp:
    """Transport-agnostic HTTP dispatcher for `yamir-hub.service`."""

    def __init__(
        self,
        *,
        live_db_path: Path | str,
        state_path: Path | str | None = None,
        push_ledger_path: Path | str | None = DEFAULT_PUSH_LEDGER_PATH,
        web_dir: Path | str = DEFAULT_WEB_DIR,
        audio_dir: Path | str | None = None,
        tz_offset_minutes: int = 180,
        allowed_hosts: frozenset[str] = DEFAULT_ALLOWED_HOSTS,
        api_token: str | None = None,
        api_token_file: Path | str | None = None,
        mac_neurolab_url: str | None = None,
        stt_fn: Callable[[bytes], str] | None = None,
        tts_fn: Callable[[str, str], bytes | None] | None = None,
        mac_proxy_opener: Callable[..., Any] | None = None,
        life_state_api_url: str | None = None,
        life_state_api_token: str | None = None,
        life_state_api_token_file: Path | str | None = None,
        life_state_opener: Any | None = None,
        life_state_client: Any | None = None,
        life_state_app: Any | None = None,
        life_state_request_fn: Callable[..., Any] | None = None,
        zdr_client: Any | None = None,
        zdr_llm_fn: Callable[[str, str], str] | None = None,
    ) -> None:
        prof = get_yamir_host_profile()
        self.live_db_path = validate_safe_health_db_path(live_db_path)
        self.state_path = validate_safe_health_db_path(state_path) if state_path is not None else None
        eff_ledger = (self.live_db_path.parent / "yamir_push_ledger.json") if (push_ledger_path is DEFAULT_PUSH_LEDGER_PATH and self.live_db_path != DEFAULT_LIVE_DB.resolve(strict=False)) else push_ledger_path
        self.push_ledger_path = validate_safe_health_db_path(eff_ledger) if eff_ledger is not None else None
        self.web_dir = Path(web_dir).resolve()
        self.audio_dir: Path | str | None = audio_dir
        self.tz_offset_minutes = int(tz_offset_minutes)
        eff_hosts = _build_default_allowed_hosts() if allowed_hosts is DEFAULT_ALLOWED_HOSTS else allowed_hosts
        self.allowed_hosts: frozenset[str] = frozenset(h.lower() for h in eff_hosts)
        self.api_token = _resolve_hub_api_token(api_token=api_token, api_token_file=api_token_file)
        raw_mac_url = (
            mac_neurolab_url
            or os.environ.get("YAMIR_MAC_NEUROLAB_URL")
            or prof.default_neurolab_url
        ).strip().rstrip("/")
        if not is_allowed_mac_neurolab_base_url(raw_mac_url):
            raise ValidationError(f"Disallowed Mac NeuroLab URL: {raw_mac_url!r}")
        self.mac_neurolab_url = raw_mac_url
        raw_fallback = (
            os.environ.get("YAMIR_MAC_NEUROLAB_FALLBACK_URL")
            or (DEFAULT_MAC_NEUROLAB_FALLBACK_URL if raw_mac_url != DEFAULT_MAC_NEUROLAB_FALLBACK_URL else "")
        ).strip().rstrip("/")
        if raw_fallback and not is_allowed_mac_neurolab_base_url(raw_fallback):
            raise ValidationError(f"Disallowed Mac NeuroLab fallback URL: {raw_fallback!r}")
        self.mac_neurolab_fallback_url = raw_fallback if raw_fallback != raw_mac_url else ""
        self.stt_fn = stt_fn
        self.tts_fn = tts_fn
        self.mac_proxy_opener = mac_proxy_opener
        self.life_state_client: Any | None = life_state_client
        if self.life_state_client is None and prof.companion_client_factory is not None:
            inproc_ls_fn = life_state_request_fn or (life_state_app.handle_request if life_state_app is not None else None)
            raw_ls_url = (life_state_api_url or os.environ.get("LIFE_STATE_API_URL") or ("http://127.0.0.1:8791" if inproc_ls_fn is not None else "")).strip()
            if raw_ls_url:
                raw_ls_tok = (life_state_api_token or os.environ.get("LIFE_STATE_API_TOKEN") or "").strip()
                if not raw_ls_tok:
                    tok_f = life_state_api_token_file or os.environ.get("LIFE_STATE_API_TOKEN_FILE")
                    if tok_f:
                        try:
                            raw_ls_tok = read_strict_token_file(tok_f)
                        except ValidationError:
                            raw_ls_tok = ""
                ls_opener = life_state_opener if life_state_opener is not None else (
                    _InProcessLifeBridgeOpener(inproc_ls_fn) if inproc_ls_fn is not None else None
                )
                if raw_ls_tok:
                    self.life_state_client = prof.companion_client_factory(
                        raw_ls_url,
                        raw_ls_tok,
                        opener=ls_opener,
                    )
        self.zdr_llm_fn = zdr_llm_fn
        self.zdr_client = zdr_client
        if self.zdr_client is None and self.zdr_llm_fn is None and prof.zdr_client_factory is not None:
            zdr_uds = os.environ.get("YAMIR_ZDR_PROXY_UDS", "").strip()
            zdr_url = os.environ.get("YAMIR_ZDR_PROXY_URL", "").strip()
            zdr_tok_file = os.environ.get("YAMIR_ZDR_PROXY_TOKEN_FILE", "").strip()
            zdr_model = os.environ.get("YAMIR_ZDR_DIGEST_MODEL", "").strip() or "anthropic/claude-haiku-4.5"
            if (zdr_uds or zdr_url) and zdr_tok_file:
                try:
                    tok = read_strict_token_file(zdr_tok_file)
                    self.zdr_client = prof.zdr_client_factory(
                        session_token=tok,
                        uds_path=zdr_uds or None,
                        proxy_url=None if zdr_uds else zdr_url,
                        model=zdr_model,
                    )
                except Exception:
                    self.zdr_client = None
        self.refresh_bus = _RefreshBus()

    def _fetch_companion_bundle_best_effort(self, target_date: str | None) -> dict[str, Any] | None:
        if self.life_state_client is None:
            return None
        try:
            return self.life_state_client.get_today_bundle(target_date=target_date)
        except Exception:
            return None

    def _build_life_context(self, target_date: str | None) -> tuple[dict[str, Any], dict[str, Any] | None]:
        if self.life_state_client is None:
            return {"available": False}, None
        try:
            bundle = self.life_state_client.get_today_bundle(target_date=target_date)
        except Exception:
            return {"available": False}, None
        raw_routines = bundle.get("routines")
        if isinstance(raw_routines, dict):
            due_r = list(raw_routines.get("due_today") or [])
            done_r = list(raw_routines.get("completed_today") or [])
            all_r = due_r + done_r
        else:
            due_r = list(bundle.get("due_routines") or [])
            all_r = list(raw_routines or [])
            done_r = [r for r in all_r if r.get("completion_status") == "done"]
        nutr = bundle.get("nutrition") if isinstance(bundle.get("nutrition"), dict) else {}
        shop_due = list(bundle.get("shopping_due") or [])
        bio_due = [s for s in shop_due if s.get("bucket") == "biohacking"]
        recon_sum = bundle.get("reconciliation_summary") if isinstance(bundle.get("reconciliation_summary"), dict) else None
        ctx = {
            "available": True,
            "date": bundle.get("date"),
            "revision": bundle.get("revision"),
            "routines_due_count": len(due_r),
            "routines_total_count": len(all_r),
            "routines_done_count": len(done_r),
            "routines_due": due_r[:8],
            "nutrition_daily_log": nutr.get("daily_log"),
            "gerd_buffer_due": nutr.get("gerd_buffer_due"),
            "shopping_due_count": len(shop_due),
            "shopping_biohacking_due": bio_due[:8],
            "upcoming_dates_count": len(bundle.get("upcoming_dates") or []),
            "finance_windows_due_count": len(bundle.get("finance_windows_due") or []),
        }
        return ctx, recon_sum

    def _sync_biohacking_shopping_best_effort(
        self,
        *,
        item_id: str,
        title: str,
        linked_inventory_id: str | None = None,
        origin: str = "user_fact",
        source_ref: str | None = None,
        notes: str | None = None,
        purchase_needed: bool = True,
    ) -> dict[str, Any] | None:
        if self.life_state_client is None:
            return None
        eff_linked = linked_inventory_id or f"yamir:{item_id}"
        try:
            if purchase_needed:
                res = self.life_state_client.apply_tap(
                    "upsert_shopping_item",
                    {
                        "bucket": "biohacking",
                        "title": title,
                        "status": "wanted",
                        "priority": 2,
                        "purchase_needed": True,
                        "linked_inventory_id": eff_linked,
                        "origin": origin if origin in ("user_fact", "system_proposal") else "user_fact",
                        "approval_status": "confirmed",
                        "source_ref": source_ref,
                        "notes": notes,
                    },
                )
                return res.get("shopping_item") if isinstance(res, dict) else None
            sec = self.life_state_client.get_section("shopping")
            items = sec.get("items") if isinstance(sec, dict) else None
            if not isinstance(items, list):
                return None
            norm_title = title.strip().lower()
            cleared: dict[str, Any] | None = None
            for it in items:
                if not isinstance(it, dict):
                    continue
                if it.get("status") not in ("wanted", "selected"):
                    continue
                it_linked = it.get("linked_inventory_id")
                it_notes = it.get("notes")
                it_bucket = it.get("bucket")
                it_title = str(it.get("title") or "").strip().lower()
                if (
                    it_linked == eff_linked
                    or it_notes == eff_linked
                    or (it_bucket == "biohacking" and norm_title and it_title == norm_title)
                ):
                    res = self.life_state_client.apply_tap(
                        "reconcile_item",
                        {
                            "entity_type": "shopping",
                            "item_id": str(it["id"]),
                            "decision": "edit",
                            "updates": {
                                "status": "bought",
                                "selected": False,
                                "inventory_status": "in_stock",
                                "bucket": str(it_bucket or "biohacking"),
                                "title": str(it.get("title") or title),
                            },
                            "skip_yamir_replenish": True,
                        },
                    )
                    if isinstance(res, dict):
                        rec_obj = res.get("reconcile")
                        cand_item = rec_obj.get("item") if isinstance(rec_obj, dict) else None
                        if not isinstance(cand_item, dict):
                            cand_item = res.get("item")
                        if isinstance(cand_item, dict):
                            cleared = cand_item
            return cleared
        except Exception:
            return None

    def _authorize_post(self, headers: Mapping[str, str] | Sequence[tuple[str, str]], norm_hdrs: Mapping[str, str]) -> tuple[bool, int, str]:
        """Allow either authenticated mobile Bearer token (+ JSON MIME) or strict browser same-origin CSRF."""
        if "authorization" in norm_hdrs:
            if not is_bearer_token_valid(norm_hdrs, self.api_token):
                return False, 401, "invalid_bearer_token"
            mime = norm_hdrs.get("content-type", "").split(";", 1)[0].strip().lower()
            if mime != "application/json":
                return False, 403, "csrf_or_content_type_rejected"
            return True, 200, "ok"
        if not is_same_origin_post_allowed(headers, allowed_hosts=self.allowed_hosts):
            return False, 403, "csrf_or_content_type_rejected"
        return True, 200, "ok"

    def _authorize_compute_route(self, verb: str, norm_hdrs: Mapping[str, str]) -> tuple[bool, int, str]:
        """Fail-closed Bearer-only authentication for compute queue endpoints."""
        if not self.api_token:
            return False, 401, "compute_api_token_required"
        if not is_bearer_token_valid(norm_hdrs, self.api_token):
            return False, 401, "invalid_bearer_token"
        if verb == "POST":
            mime = norm_hdrs.get("content-type", "").split(";", 1)[0].strip().lower()
            if mime != "application/json":
                return False, 403, "csrf_or_content_type_rejected"
        return True, 200, "ok"

    def _proxy_mac_sensorlab(self, verb: str, subpath: str, body: bytes = b"") -> tuple[int, dict[str, Any]]:
        allow = _MAC_PROXY_GET_ALLOWLIST if verb == "GET" else _MAC_PROXY_POST_ALLOWLIST
        if subpath not in allow:
            return 404, {"ok": False, "error": "disallowed_sensorlab_proxy_route"}
        hdrs: dict[str, str] = {"Accept": "application/json", "Cache-Control": "no-store"}
        if self.api_token:
            hdrs["Authorization"] = f"Bearer {self.api_token}"
        data_bytes: bytes | None = None
        if verb == "POST":
            hdrs["Content-Type"] = "application/json; charset=utf-8"
            data_bytes = body if body else b"{}"

        is_slow = subpath in _MAC_PROXY_SLOW_ROUTES
        tunnel_timeout = MAC_PROXY_SLOW_TIMEOUT_SEC if is_slow else 2.5
        primary_timeout = MAC_PROXY_SLOW_TIMEOUT_SEC if is_slow else MAC_PROXY_TIMEOUT_SEC
        candidates: list[tuple[str, str, float]] = []
        if self.mac_proxy_opener is None and self.mac_neurolab_fallback_url:
            candidates.append((self.mac_neurolab_fallback_url, "ssh_reverse_tunnel", tunnel_timeout))
        candidates.append((self.mac_neurolab_url, get_yamir_host_profile().neurolab_route_label, primary_timeout))

        last_exc: Exception | None = None
        for base_url, route_lbl, timeout_sec in candidates:
            target = f"{base_url}/api/{subpath}"
            req = Request(target, data=data_bytes, headers=hdrs, method=verb)
            try:
                if self.mac_proxy_opener is not None:
                    resp_cm = self.mac_proxy_opener(req, timeout=timeout_sec)
                else:
                    opener = build_opener(ProxyHandler({}), _NoRedirectHandler())
                    resp_cm = opener.open(req, timeout=timeout_sec)
                with resp_cm as resp:
                    code = int(getattr(resp, "status", 200))
                    raw = resp.read(256 * 1024)
                    parsed = json.loads(raw.decode("utf-8"))
                    if isinstance(parsed, dict):
                        parsed.setdefault("mac_offline", False)
                        parsed.setdefault("mac_bridge_route", route_lbl)
                        return code, parsed
                    return code, {"ok": True, "mac_offline": False, "data": parsed}
            except HTTPError as exc:
                try:
                    err_doc = json.loads(exc.read(16384).decode("utf-8"))
                except Exception:
                    err_doc = {"ok": False, "error": f"mac_http_{exc.code}"}
                if not isinstance(err_doc, dict):
                    err_doc = {"ok": False, "error": f"mac_http_{exc.code}"}
                err_doc.setdefault("mac_offline", False)
                err_doc.setdefault("mac_http_status", int(exc.code))
                return int(exc.code), err_doc
            except (URLError, TimeoutError, OSError, ValueError) as exc:
                last_exc = exc
                continue

        return 200, {
            "ok": False,
            "mac_offline": True,
            "error": "mac_neurolab_unreachable",
            "reason": type(last_exc).__name__ if last_exc is not None else "unreachable",
        }

    def handle_request(
        self,
        method: str,
        raw_path: str,
        headers: Mapping[str, str] | Sequence[tuple[str, str]],
        body: bytes = b"",
    ) -> tuple[int, str, bytes, dict[str, str]]:
        """Dispatch one HTTP request and return `(status, content_type, body_bytes, extra_headers)`."""
        verb = method.upper()
        parsed = urlparse(raw_path)
        route = parsed.path or "/"
        qs = parse_qs(parsed.query, keep_blank_values=False)

        def _json(status: int, payload: Mapping[str, Any]) -> tuple[int, str, bytes, dict[str, str]]:
            raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")
            return (
                status,
                "application/json; charset=utf-8",
                raw,
                {"Cache-Control": "no-store"},
            )

        norm_hdrs, dup_err = _normalize_headers(headers)
        if dup_err is not None or norm_hdrs is None:
            return _json(400, {"ok": False, "error": "duplicate_security_header"})
        if not is_host_allowed(norm_hdrs, self.allowed_hosts):
            return _json(403, {"ok": False, "error": "disallowed_host"})
        if verb == "GET" and "authorization" in norm_hdrs and not is_bearer_token_valid(norm_hdrs, self.api_token):
            return _json(401, {"ok": False, "error": "invalid_bearer_token"})

        prof = get_yamir_host_profile()
        leg_pfx = prof.legacy_widget_prefix
        plan_get_routes = {"/api/v1/widget/companion-plan"} | ({f"/api/v1/widget/{leg_pfx}-plan"} if leg_pfx else set())
        home_get_routes = {"/api/v1/widget/companion-home"} | ({f"/api/v1/widget/{leg_pfx}-home"} if leg_pfx else set())
        plan_toggle_routes = {"/api/v1/widget/companion-plan/toggle"} | ({f"/api/v1/widget/{leg_pfx}-plan/toggle"} if leg_pfx else set())
        home_scene_routes = {"/api/v1/widget/companion-home/scene"} | ({f"/api/v1/widget/{leg_pfx}-home/scene"} if leg_pfx else set())
        conflict_excs, bridge_excs = companion_exc_types()

        eff_locale = "ru"
        if verb in ("GET", "POST") and route.startswith("/api/v1/") and not route.startswith("/api/v1/compute/jobs/"):
            raw_langs = parse_qs(parsed.query, keep_blank_values=True).get("lang")
            if raw_langs is not None and (len(raw_langs) != 1 or not raw_langs[0].strip()):
                return _json(400, {"ok": False, "error": "Invalid or duplicate 'lang' query parameter"})
            try:
                prefs_loc = get_explicit_prefs_locale_ro(self.live_db_path) if route != "/api/v1/health" else None
                eff_locale = resolve_yamir_locale(
                    query_lang=raw_langs[0] if raw_langs else None,
                    accept_language=norm_hdrs.get("accept-language"),
                    prefs_locale=prefs_loc,
                )
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})

        if verb == "GET" and route in STATIC_ALLOWLIST:
            fname, ctype, cache_ctrl = STATIC_ALLOWLIST[route]
            raw_file = self.web_dir / fname
            if raw_file.is_symlink():
                return _json(404, {"ok": False, "error": "static_asset_missing"})
            file_path = raw_file.resolve()
            if file_path.parent != self.web_dir or not file_path.is_file():
                return _json(404, {"ok": False, "error": "static_asset_missing"})
            try:
                content = file_path.read_bytes()
            except OSError:
                return _json(500, {"ok": False, "error": "static_read_error"})
            extra = {"Cache-Control": cache_ctrl}
            if ctype.startswith("text/html"):
                extra["Content-Security-Policy"] = STRICT_CSP
            if route == "/sw.js":
                extra["Service-Worker-Allowed"] = "/"
            return 200, ctype, content, extra

        if verb == "GET" and route == "/api/v1/health":
            try:
                return _json(200, get_hub_health(self.live_db_path))
            except (ValidationError, sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        if verb == "GET" and route == "/api/v1/widget/body-scale":
            try:
                local_today = (
                    datetime.now(timezone.utc) + timedelta(minutes=int(self.tz_offset_minutes))
                ).date().isoformat()
                prefs = get_yamir_user_prefs_ro(self.live_db_path)
                goals = prefs.get("goals") if isinstance(prefs.get("goals"), Mapping) else {}
                snap = read_body_scale_snapshot_ro(
                    self.live_db_path,
                    target_date=local_today,
                    target_weight_kg=goals.get("target_weight_kg"),
                    tz_offset_minutes=self.tz_offset_minutes,
                )
                return _json(200, localize_api_payload({"ok": True, **snap}, eff_locale))
            except (ValidationError, sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        if verb == "GET" and route == "/api/v1/activity":
            hours_raw = (qs.get("hours") or ["72"])[0]
            limit_raw = (qs.get("limit") or ["20"])[0]
            try:
                hours_int = int(hours_raw)
                limit_int = int(limit_raw)
            except ValueError:
                return _json(400, {"ok": False, "error": "hours and limit must be integers"})
            try:
                pulse = get_activity_pulse_summary_ro(
                    self.live_db_path,
                    hours=hours_int,
                    limit=limit_int,
                )
                return _json(200, localize_api_payload({"ok": True, "not_a_diagnosis": True, **pulse}, eff_locale))
            except (ValidationError, sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        if verb == "GET" and route == "/api/v1/prefs":
            try:
                prefs = get_yamir_user_prefs_ro(self.live_db_path)
                return _json(200, localize_api_payload({"ok": True, "prefs": prefs, "not_a_diagnosis": True}, eff_locale))
            except (ValidationError, sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        if verb == "GET" and route in plan_get_routes:
            if self.life_state_client is None:
                return _json(503, {"ok": False, "error": "life_state_not_configured"})
            try:
                local_today = (
                    datetime.now(timezone.utc) + timedelta(minutes=int(self.tz_offset_minutes))
                ).date().isoformat()
                bundle = self.life_state_client.get_today_bundle(target_date=local_today)
                raw_r = bundle.get("routines") if isinstance(bundle.get("routines"), Mapping) else {}
                due_r = list(raw_r.get("due_today") or [])
                done_r = list(raw_r.get("completed_today") or [])
                open_c = list(bundle.get("commitments_open") or [])

                domain_badges = {
                    "care": "Уход",
                    "nutrition": "Питание",
                    "health": "Здоровье",
                    "medicine": "Аптечка",
                    "home": "Дом",
                    "wardrobe": "Быт",
                }
                items: list[dict[str, Any]] = []
                seen_ids: set[tuple[str, str]] = set()
                # Open due routines first (primary first), then open commitments, then completed routines
                due_sorted = sorted(due_r, key=lambda x: (0 if x.get("due_primary") else 1, str(x.get("slot") or "")))
                for r in due_sorted[:8]:
                    rid = str(r.get("routine_id") or r.get("id") or "").strip()
                    title = str(r.get("title") or "").strip()
                    if not rid or not title or ("routine", rid) in seen_ids:
                        continue
                    seen_ids.add(("routine", rid))
                    dom = str(r.get("domain") or "").strip().lower()
                    items.append(
                        {
                            "id": rid,
                            "kind": "routine",
                            "title": title[:72],
                            "badge": domain_badges.get(dom, "Приём"),
                            "done": False,
                        }
                    )
                for c in open_c[:6]:
                    cid = str(c.get("id") or "").strip()
                    title = str(c.get("title") or "").strip()
                    if not cid or not title or ("commitment", cid) in seen_ids:
                        continue
                    seen_ids.add(("commitment", cid))
                    items.append(
                        {
                            "id": cid,
                            "kind": "commitment",
                            "title": title[:72],
                            "badge": "Дело",
                            "done": False,
                        }
                    )
                for r in done_r[:4]:
                    rid = str(r.get("routine_id") or r.get("id") or "").strip()
                    title = str(r.get("title") or "").strip()
                    if not rid or not title or ("routine", rid) in seen_ids:
                        continue
                    seen_ids.add(("routine", rid))
                    dom = str(r.get("domain") or "").strip().lower()
                    items.append(
                        {
                            "id": rid,
                            "kind": "routine",
                            "title": title[:72],
                            "badge": domain_badges.get(dom, "Приём"),
                            "done": True,
                        }
                    )
                done_cnt = len(done_r)
                total_cnt = len(due_r) + len(done_r) + len(open_c)
                return _json(
                    200,
                    localize_api_payload(
                        {
                            "ok": True,
                            "date": str(bundle.get("date") or local_today),
                            "done_count": done_cnt,
                            "total_count": total_cnt,
                            "items": items[:10],
                        },
                        eff_locale,
                    ),
                )
            except Exception:
                return _json(503, {"ok": False, "error": "life_state_unavailable"})

        if verb == "GET" and route in home_get_routes:
            try:
                today = get_today_payload(
                    live_db_path=self.live_db_path,
                    state_path=self.state_path,
                    tz_offset_minutes=self.tz_offset_minutes,
                    locale=eff_locale,
                )
                env_block = today.get("environment") if isinstance(today.get("environment"), Mapping) else {}
                rooms = env_block.get("rooms") if isinstance(env_block.get("rooms"), Mapping) else {}
                bits: list[str] = []
                for rdata in rooms.values():
                    if not isinstance(rdata, Mapping):
                        continue
                    t_raw = rdata.get("temperature") or rdata.get("temperature_c")
                    h_raw = rdata.get("humidity") or rdata.get("humidity_pct")
                    t_num = t_raw.get("value_num") if isinstance(t_raw, Mapping) else t_raw
                    h_num = h_raw.get("value_num") if isinstance(h_raw, Mapping) else h_raw
                    if isinstance(t_num, (int, float)) and not bits:
                        bits.append(f"{float(t_num):.1f} °C")
                    if isinstance(h_num, (int, float)) and len(bits) < 2:
                        bits.append(f"{int(round(float(h_num)))}%")
                    if len(bits) >= 2:
                        break
                climate_line = " · ".join(bits) if bits else "Дом · Home Assistant"
                return _json(200, localize_api_payload({"ok": True, "climate_line_ru": climate_line}, eff_locale))
            except (ValidationError, sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        if verb == "GET" and route == "/api/v1/today":
            date_param = (qs.get("date") or [None])[0]
            try:
                payload = get_today_payload(
                    live_db_path=self.live_db_path,
                    target_date=date_param,
                    state_path=self.state_path,
                    tz_offset_minutes=self.tz_offset_minutes,
                    locale=eff_locale,
                )
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})
            life_ctx, life_recon_sum = self._build_life_context(payload.get("target_date"))
            payload["neurolab_enabled"] = getattr(self, "neurolab_enabled", False)
            payload["life_context"] = life_ctx
            if life_recon_sum is not None:
                payload["reconciliation_summary"] = life_recon_sum
            return _json(200, payload)

        if verb == "GET" and route == "/api/v1/timeline":
            from_param = (qs.get("from") or [None])[0]
            to_param = (qs.get("to") or [None])[0]
            date_param = (qs.get("date") or [None])[0]
            days_raw = (qs.get("days") or [None])[0]
            days_int: int | None = None
            if days_raw is not None:
                try:
                    days_int = int(days_raw)
                except ValueError:
                    return _json(400, {"ok": False, "error": "days must be an integer"})
            try:
                payload = get_timeline_payload(
                    live_db_path=self.live_db_path,
                    from_date=from_param,
                    to_date=to_param,
                    days=days_int,
                    focus_date=date_param,
                    tz_offset_minutes=self.tz_offset_minutes,
                    locale=eff_locale,
                )
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})
            ds = payload.get("day_synthesis")
            if isinstance(ds, dict) and ds.get("deep_analysis") is None:
                cached_day_deep = get_cached_deep_analysis_ro(self.live_db_path, f"day:{payload['focus_date']}")
                if cached_day_deep is not None:
                    ds["deep_analysis"] = cached_day_deep
            payload["zdr_llm_available"] = bool(self.zdr_client is not None or self.zdr_llm_fn is not None)
            bridge_ok = bool(self.life_state_client is not None)
            payload["companion_bridge_available"] = bridge_ok
            if leg_pfx:
                payload[f"{leg_pfx}_bridge_available"] = bridge_ok
            return _json(200, payload)

        if verb == "GET" and route == "/api/v1/lab/search":
            q_param = str((qs.get("q") or [""])[0]).strip()
            limit_raw = (qs.get("limit") or ["10"])[0]
            kinds_raw = [k.strip() for k in qs.get("kind", []) if k and k.strip()]
            try:
                limit_int = int(limit_raw)
            except ValueError:
                return _json(400, {"ok": False, "error": "limit must be an integer"})
            try:
                res = search_unified_science_contour(
                    q_param,
                    live_db_path=self.live_db_path,
                    source_kinds=kinds_raw or None,
                    limit=max(1, min(limit_int, 25)),
                )
                if eff_locale == "en":
                    cyr_re = re.compile(r"[А-Яа-яЁё]")
                    cleaned_hits = []
                    for hit in res.get("hits") or []:
                        hc = dict(hit)
                        if hc.get("source_db") == "yamir_library":
                            raw_t = str(hc.get("title") or "")
                            if " / " in raw_t:
                                en_parts = [p.strip() for p in raw_t.split(" / ") if p.strip() and not cyr_re.search(p)]
                                if en_parts:
                                    hc["title"] = " · ".join(en_parts)
                            raw_s = str(hc.get("snippet_excerpt") or "")
                            if raw_s and cyr_re.search(raw_s):
                                en_sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", raw_s.strip()) if s.strip() and not cyr_re.search(s)]
                                if en_sents:
                                    hc["snippet_excerpt"] = " ".join(en_sents)
                        cleaned_hits.append(hc)
                    res["hits"] = cleaned_hits
                loc_disc = localize_api_payload({"disclaimer": res.get("disclaimer", "")}, eff_locale)
                res["disclaimer"] = loc_disc.get("disclaimer", res.get("disclaimer", ""))
                res["locale"] = eff_locale
                return _json(200, res)
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        if verb == "GET" and route in ("/api/v1/lab", "/api/v1/preview/lab"):
            limit_raw = (qs.get("limit") or ["40"])[0]
            date_param = (qs.get("date") or [None])[0]
            try:
                limit_int = int(limit_raw)
            except ValueError:
                return _json(400, {"ok": False, "error": "limit must be an integer"})
            try:
                payload = get_lab_payload(
                    live_db_path=self.live_db_path,
                    target_date=date_param,
                    limit=limit_int,
                    tz_offset_minutes=self.tz_offset_minutes,
                    locale=eff_locale,
                )
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})
            return _json(200, localize_api_payload(payload, eff_locale))

        if verb == "GET" and route == "/api/v1/lab/audio-protocols":
            return _json(200, localize_api_payload(get_audio_protocols_payload(self.audio_dir), eff_locale))

        if verb == "GET" and route.startswith("/api/v1/audio/"):
            track_id = unquote(route[len("/api/v1/audio/") :]).strip()
            return read_yamir_audio_slice(
                track_id,
                range_header=norm_hdrs.get("range", ""),
                audio_dir=self.audio_dir,
            )

        if verb == "GET" and route == "/api/v1/lab/cognitive-studio":
            date_param = (qs.get("date") or [None])[0]
            limit_raw = (qs.get("limit") or ["20"])[0]
            try:
                limit_int = int(limit_raw)
            except ValueError:
                return _json(400, {"ok": False, "error": "limit must be an integer"})
            try:
                payload = localize_api_payload(get_cognitive_studio_payload_ro(
                    self.live_db_path,
                    target_date=date_param,
                    tz_offset_minutes=self.tz_offset_minutes,
                    history_limit=limit_int,
                ), eff_locale)
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})
            return _json(200, localize_api_payload(payload, eff_locale))

        if verb == "GET" and route == "/api/v1/me/supplement-guide":
            date_param = (qs.get("date") or [None])[0]
            try:
                payload = localize_api_payload(get_supplement_guide_payload_ro(
                    live_db_path=self.live_db_path,
                    target_date=date_param,
                    tz_offset_minutes=self.tz_offset_minutes,
                ), eff_locale)
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})
            return _json(200, localize_api_payload(payload, eff_locale))

        if verb == "GET" and route == "/api/v1/lab/radar/untranslated":
            raw_host = norm_hdrs.get("host", "").strip().lower()
            parsed_host = (urlparse(f"http://{raw_host}").hostname or "") if raw_host else ""
            is_loopback_host = parsed_host in ("127.0.0.1", "localhost", "::1")
            if not is_loopback_host and not is_bearer_token_valid(norm_hdrs, self.api_token):
                return _json(401, {"ok": False, "error": "bearer_token_required"})
            limit_raw = (qs.get("limit") or ["12"])[0]
            try:
                limit_int = int(limit_raw)
            except ValueError:
                return _json(400, {"ok": False, "error": "limit must be an integer"})
            try:
                items = list_untranslated_radar_items_ro(self.live_db_path, limit=limit_int)
                return _json(200, {"ok": True, "count": len(items), "items": items, "not_a_diagnosis": True})
            except (ValidationError, sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        if verb == "GET" and route in ("/api/v1/me", "/api/v1/preview/me"):
            date_param = (qs.get("date") or [None])[0]
            try:
                payload = get_me_payload(
                    live_db_path=self.live_db_path,
                    target_date=date_param,
                    tz_offset_minutes=self.tz_offset_minutes,
                    locale=eff_locale,
                )
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})
            life_ctx, _ = self._build_life_context(payload.get("target_date"))
            payload["neurolab_enabled"] = getattr(self, "neurolab_enabled", False)
            payload["life_context"] = life_ctx
            return _json(200, payload)

        if verb == "GET" and route == "/api/v1/questionnaire":
            if self.life_state_client is not None:
                try:
                    q_payload = self.life_state_client.get_section("questionnaire")
                    return _json(200, localize_api_payload({"ok": True, **q_payload}, eff_locale))
                except ValidationError as exc:
                    return _json(400, {"ok": False, "error": str(exc)})
                except Exception:
                    pass
            try:
                q_doc = prof.questionnaire_default_fn() if prof.questionnaire_default_fn is not None else {
                    "version": 1, "title": "Опросник быта и ритма", "cadence_rationale": "",
                    "is_configured": False, "questions": [], "answers": {}, "rhythm_profile": {},
                }
                return _json(200, localize_api_payload({"ok": True, "section": "questionnaire", **q_doc}, eff_locale))
            except Exception:
                return _json(500, {"ok": False, "error": "internal_error"})

        if verb == "GET" and route == "/api/v1/reconciliation":
            sphere_param = (qs.get("sphere") or [None])[0]
            approval_param = (qs.get("approval_status") or [None])[0]
            origin_param = (qs.get("origin") or [None])[0]
            date_param = (qs.get("date") or [None])[0]
            life_recon: dict[str, Any] | None = None
            if self.life_state_client is not None:
                try:
                    life_recon = self.life_state_client.get_reconciliation(
                        sphere=sphere_param,
                        approval_status=approval_param,
                        origin=origin_param,
                        target_date=date_param,
                    )
                except ValidationError as exc:
                    return _json(400, {"ok": False, "error": str(exc)})
                except Exception:
                    life_recon = None
            try:
                payload = get_reconciliation_payload(
                    live_db_path=self.live_db_path,
                    sphere=sphere_param,
                    approval_status=approval_param,
                    origin=origin_param,
                    target_date=date_param,
                    tz_offset_minutes=self.tz_offset_minutes,
                    life_reconciliation=life_recon,
                )
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})
            return _json(200, localize_api_payload(payload, eff_locale))

        if verb == "GET" and route == "/api/v1/voice/status":
            return _json(
                200,
                {
                    "ok": True,
                    "default_voice": "yamir",
                    "silero_speaker": "eugene",
                    "supported_tts_modes": sorted(ALLOWED_TTS_MODES),
                    "wyoming_stt_port": 10300,
                    "wyoming_tts_port": 10200,
                    "not_a_diagnosis": True,
                },
            )

        if verb == "GET" and route == "/api/v1/sensors/sessions":
            limit_raw = (qs.get("limit") or ["30"])[0]
            try:
                limit_int = int(limit_raw)
            except ValueError:
                return _json(400, {"ok": False, "error": "limit must be an integer"})
            try:
                return _json(200, localize_api_payload(list_sensor_sessions_ro(self.live_db_path, limit=limit_int), eff_locale))
            except (ValidationError, sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        if verb == "GET" and route == "/api/v1/sensors/sessions/debrief":
            sid_param = (qs.get("session_id") or ["latest"])[0]
            try:
                deb = build_muse_session_debrief_ro(
                    self.live_db_path,
                    session_id=sid_param,
                    tz_offset_minutes=self.tz_offset_minutes,
                )
                deb["zdr_llm_available"] = bool(self.zdr_client is not None or self.zdr_llm_fn is not None)
                bridge_ok = bool(self.life_state_client is not None)
                deb["companion_bridge_available"] = bridge_ok
                if leg_pfx:
                    deb[f"{leg_pfx}_bridge_available"] = bridge_ok
                return _json(200, localize_api_payload(deb, eff_locale))
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        if verb == "GET" and route == "/api/v1/plan":
            try:
                loc_tz = timezone(timedelta(minutes=self.tz_offset_minutes))
                loc_now = datetime.now(timezone.utc).astimezone(loc_tz)
                date_param = (qs.get("date") or [loc_now.date().isoformat()])[0]
                plan_res = get_day_plan_ro(
                    self.live_db_path,
                    ref_date=date_param,
                    tz_offset_minutes=self.tz_offset_minutes,
                )
                plan_res["calendar_window"] = inspect_calendar_window_ro(
                    self.live_db_path,
                    plan_res["today_date"],
                    loc_now,
                )
                return _json(200, localize_api_payload(plan_res, eff_locale))
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        if verb == "GET" and route == "/api/v1/trials/timers":
            try:
                loc_tz = timezone(timedelta(minutes=self.tz_offset_minutes))
                loc_now = datetime.now(timezone.utc).astimezone(loc_tz)
                date_param = (qs.get("date") or [loc_now.date().isoformat()])[0]
                timers_res = list_active_trial_timers_ro(
                    self.live_db_path,
                    civil_date=date_param,
                    tz_offset_minutes=self.tz_offset_minutes,
                )
                timers_res["calendar_window"] = inspect_calendar_window_ro(
                    self.live_db_path,
                    timers_res["date"],
                    loc_now,
                )
                return _json(200, localize_api_payload(timers_res, eff_locale))
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        if verb == "GET" and route == "/api/v1/notifications/pending":
            consume = (qs.get("consume") or ["0"])[0] in ("1", "true", "yes")
            ctx = (qs.get("context") or ["scheduled"])[0]
            ch = (qs.get("channel") or ["all"])[0]
            raw_max = (qs.get("max_pushes") or [None])[0]
            max_pushes = 3
            if raw_max is not None:
                try:
                    max_pushes = max(1, min(int(raw_max), 8))
                except ValueError:
                    return _json(400, {"ok": False, "error": "max_pushes must be an integer"})
            try:
                raw_notifs = evaluate_pending_notifications(live_db_path=self.live_db_path, ledger_path=self.push_ledger_path, probe_state_path=self.state_path, tz_offset_minutes=self.tz_offset_minutes, consume_budget=consume, context=ctx, channel=ch, max_pushes_per_day=max_pushes)
                return _json(200, _localize_pending_notifications(raw_notifs, eff_locale))
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        if verb == "POST" and route == "/api/v1/notifications/ack":
            ok_auth, auth_code, auth_err = self._authorize_post(headers, norm_hdrs)
            if not ok_auth:
                return _json(auth_code, {"ok": False, "error": auth_err})
            if len(body) > MAX_POST_BODY_BYTES:
                return _json(413, {"ok": False, "error": "payload_too_large"})
            try:
                decoded = json.loads(body.decode("utf-8"), parse_constant=_reject_nonfinite_json) if body else {}
            except (UnicodeDecodeError, ValueError, RecursionError):
                return _json(400, {"ok": False, "error": "invalid_json"})
            if not isinstance(decoded, dict):
                return _json(400, {"ok": False, "error": "payload_must_be_object"})
            raw_notifs = decoded.get("notifications")
            if not isinstance(raw_notifs, list):
                return _json(400, {"ok": False, "error": "notifications_must_be_list"})
            ack_ch = str(decoded.get("channel") or "telegram")
            ack_now_dt: datetime | None = None
            raw_now = decoded.get("now_utc")
            if raw_now is not None:
                if not isinstance(raw_now, str) or not raw_now.strip():
                    return _json(400, {"ok": False, "error": "invalid_now_utc"})
                try:
                    iso_s = raw_now.strip()
                    if iso_s.endswith("Z"):
                        iso_s = iso_s[:-1] + "+00:00"
                    ack_now_dt = datetime.fromisoformat(iso_s)
                    if ack_now_dt.tzinfo is None:
                        ack_now_dt = ack_now_dt.replace(tzinfo=timezone.utc)
                except ValueError:
                    return _json(400, {"ok": False, "error": "invalid_now_utc"})
            try:
                ack_res = ack_delivered_notifications(
                    live_db_path=self.live_db_path,
                    ledger_path=self.push_ledger_path,
                    notifications=[n for n in raw_notifs if isinstance(n, Mapping)],
                    channel=ack_ch,
                    now_utc=ack_now_dt,
                    tz_offset_minutes=self.tz_offset_minutes,
                )
                return _json(200, ack_res)
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        if route.startswith("/api/v1/sensorlab/mac/") and not getattr(self, "neurolab_enabled", False):
            return _json(403, {"ok": False, "error": "neurolab_disabled"})
        if verb == "GET" and route.startswith("/api/v1/sensorlab/mac/"):
            subpath = route[len("/api/v1/sensorlab/mac/") :].strip("/")
            code, proxied = self._proxy_mac_sensorlab("GET", subpath)
            return _json(code, proxied)

        if verb == "POST" and route.startswith("/api/v1/sensorlab/mac/"):
            ok_auth, auth_code, auth_err = self._authorize_post(headers, norm_hdrs)
            if not ok_auth:
                return _json(auth_code, {"ok": False, "error": auth_err})
            if len(body) > MAX_POST_BODY_BYTES:
                return _json(413, {"ok": False, "error": "payload_too_large"})
            if body:
                try:
                    json.loads(body.decode("utf-8"), parse_constant=_reject_nonfinite_json)
                except (UnicodeDecodeError, ValueError, RecursionError):
                    return _json(400, {"ok": False, "error": "invalid_json"})
            subpath = route[len("/api/v1/sensorlab/mac/") :].strip("/")
            code, proxied = self._proxy_mac_sensorlab("POST", subpath, body=body)
            return _json(code, proxied)

        if verb == "POST" and route in (
            "/api/v1/actions/observe",
            "/api/v1/actions/activity-ack",
            "/api/v1/actions/prefs",
            "/api/v1/actions/radar-triage",
            "/api/v1/actions/radar-personal-digest",
            "/api/v1/actions/day-deep-analysis",
            "/api/v1/actions/muse-deep-debrief",
            "/api/v1/actions/sensor-session-link",
            "/api/v1/actions/synthesis-to-hypothesis",
            "/api/v1/lab/radar/translations",
            "/api/v1/actions/trial-create",
            "/api/v1/actions/trial-checkin",
            "/api/v1/actions/trial-stop",
            "/api/v1/actions/trial-ping-prefs",
            "/api/v1/actions/trial-timer",
            "/api/v1/actions/plan-step",
            "/api/v1/actions/day-event",
            "/api/v1/actions/labs/vlm-extract",
            "/api/v1/actions/labs/commit",
            "/api/v1/actions/interventions",
            "/api/v1/actions/intake-log",
            "/api/v1/actions/reconcile",
            "/api/v1/actions/bridge-rollback",
            "/api/v1/actions/questionnaire",
            "/api/v1/actions/stock-replenish",
            "/api/v1/actions/assessments",
            "/api/v1/actions/cognitive-warmup",
            "/api/v1/actions/sensor-session",
            "/api/v1/actions/sensor-session-epochs",
            "/api/v1/actions/sensor-session-markers",
            "/api/v1/actions/shortcut-sync",
            "/api/v1/actions/apple-health",
            "/api/v1/devices/apns-register",
            "/api/v1/voice/turn",
            *plan_toggle_routes,
            *home_scene_routes,
        ):
            ok_auth, auth_code, auth_err = self._authorize_post(headers, norm_hdrs)
            if not ok_auth:
                return _json(auth_code, {"ok": False, "error": auth_err})
            if route in ("/api/v1/actions/labs/vlm-extract", "/api/v1/actions/apple-health"):
                max_body = MAX_LAB_UPLOAD_BODY_BYTES
            elif route == "/api/v1/voice/turn":
                max_body = MAX_VOICE_TURN_BODY_BYTES
            elif route in ("/api/v1/actions/sensor-session", "/api/v1/actions/sensor-session-epochs"):
                max_body = MAX_SENSOR_SESSION_BODY_BYTES
            elif route == "/api/v1/lab/radar/translations":
                max_body = MAX_RADAR_TRANSLATIONS_BODY_BYTES
            else:
                max_body = MAX_POST_BODY_BYTES
            if len(body) > max_body:
                return _json(413, {"ok": False, "error": "payload_too_large"})
            try:
                decoded = json.loads(body.decode("utf-8"), parse_constant=_reject_nonfinite_json)
            except (UnicodeDecodeError, ValueError, RecursionError):
                return _json(400, {"ok": False, "error": "invalid_json"})
            mutates_db = route not in (
                "/api/v1/actions/labs/vlm-extract",
                "/api/v1/voice/turn",
                *plan_toggle_routes,
                *home_scene_routes,
            )
            try:
                if route == "/api/v1/actions/observe":
                    result = record_hub_observation(
                        live_db_path=self.live_db_path,
                        payload=decoded,
                        state_path=self.state_path,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                elif route == "/api/v1/actions/activity-ack":
                    if not isinstance(decoded, Mapping):
                        raise ValidationError("Request payload must be a JSON object")
                    result = acknowledge_activity(
                        self.live_db_path,
                        event_ids=decoded.get("event_ids"),
                        event_kinds=decoded.get("event_kinds"),
                        tab=decoded.get("tab"),
                    )
                elif route == "/api/v1/actions/prefs":
                    result = update_yamir_user_prefs(
                        self.live_db_path,
                        decoded,
                    )
                elif route == "/api/v1/actions/radar-triage":
                    result = record_radar_triage(
                        live_db_path=self.live_db_path,
                        payload=decoded,
                    )
                elif route == "/api/v1/lab/radar/translations":
                    if not isinstance(decoded, Mapping):
                        raise ValidationError("Request payload must be a JSON object")
                    tr_items = decoded.get("translations")
                    tr_model = str(decoded.get("translator_model") or DEFAULT_OLLAMA_MODEL).strip() or DEFAULT_OLLAMA_MODEL
                    result = save_radar_translations(
                        self.live_db_path,
                        tr_items,
                        translator_model=tr_model,
                    )
                    if result.get("updated_ids"):
                        if self.zdr_llm_fn is not None:
                            result["auto_personal_digests"] = auto_generate_personal_digests_for_batch(
                                self.live_db_path,
                                result["updated_ids"],
                                llm_fn=self.zdr_llm_fn,
                            )
                        else:
                            # Defer live network Cloud-ZDR calls to `yamir-radar-zdr-digest.service`
                            # so HTTP POST returns in <50ms without holding HTTP slots or tripping Caddy timeouts.
                            result["auto_personal_digests"] = {
                                "ok": True,
                                "deferred_to_worker": True,
                                "queued_count": len(result["updated_ids"]),
                            }
                elif route == "/api/v1/actions/radar-personal-digest":
                    if not isinstance(decoded, Mapping):
                        raise ValidationError("Request payload must be a JSON object")
                    item_id = str(decoded.get("item_id") or "").strip()
                    raw_force = decoded.get("force", False)
                    if not isinstance(raw_force, bool):
                        raise ValidationError("force must be a boolean")
                    if not item_id:
                        raise ValidationError("item_id is required")
                    try:
                        result = generate_personal_radar_digest(
                            self.live_db_path,
                            item_id=item_id,
                            llm_fn=self.zdr_llm_fn,
                            secret_proxy_client=self.zdr_client,
                            force=raw_force,
                        )
                    except ValidationError as exc:
                        if "not configured" in str(exc).lower():
                            return _json(503, {"ok": False, "error": "zdr_digest_not_configured"})
                        raise
                    except MemoryPlaneError:
                        return _json(503, {"ok": False, "error": "zdr_digest_upstream_unavailable"})
                elif route == "/api/v1/actions/day-deep-analysis":
                    if not isinstance(decoded, Mapping):
                        raise ValidationError("Request payload must be a JSON object")
                    raw_d = str(decoded.get("date") or "").strip()
                    if not raw_d:
                        loc_tz = timezone(timedelta(minutes=self.tz_offset_minutes))
                        raw_d = datetime.now(timezone.utc).astimezone(loc_tz).date().isoformat()
                    raw_force = decoded.get("force", False)
                    if not isinstance(raw_force, bool):
                        raise ValidationError("force must be a boolean")
                    comp_b = self._fetch_companion_bundle_best_effort(raw_d)
                    try:
                        result = generate_deep_day_analysis(
                            self.live_db_path,
                            target_date=raw_d,
                            llm_fn=self.zdr_llm_fn,
                            secret_proxy_client=self.zdr_client,
                            companion_bundle=comp_b,
                            tz_offset_minutes=self.tz_offset_minutes,
                            force=raw_force,
                        )
                    except ValidationError as exc:
                        if "not configured" in str(exc).lower():
                            return _json(503, {"ok": False, "error": "zdr_llm_not_configured"})
                        raise
                    except MemoryPlaneError:
                        return _json(503, {"ok": False, "error": "zdr_llm_upstream_unavailable"})
                elif route == "/api/v1/actions/muse-deep-debrief":
                    if not isinstance(decoded, Mapping):
                        raise ValidationError("Request payload must be a JSON object")
                    sid = str(decoded.get("session_id") or "latest").strip() or "latest"
                    raw_force = decoded.get("force", False)
                    if not isinstance(raw_force, bool):
                        raise ValidationError("force must be a boolean")
                    base_deb = build_muse_session_debrief_ro(
                        self.live_db_path,
                        session_id=sid,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                    sess_d = str(((base_deb.get("session") or {}) if isinstance(base_deb, Mapping) else {}).get("date") or "") or None
                    comp_b = self._fetch_companion_bundle_best_effort(sess_d)
                    try:
                        result = generate_deep_muse_debrief(
                            self.live_db_path,
                            session_id=sid,
                            llm_fn=self.zdr_llm_fn,
                            secret_proxy_client=self.zdr_client,
                            companion_bundle=comp_b,
                            tz_offset_minutes=self.tz_offset_minutes,
                            force=raw_force,
                        )
                    except ValidationError as exc:
                        if "not configured" in str(exc).lower():
                            return _json(503, {"ok": False, "error": "zdr_llm_not_configured"})
                        raise
                    except MemoryPlaneError:
                        return _json(503, {"ok": False, "error": "zdr_llm_upstream_unavailable"})
                elif route == "/api/v1/actions/sensor-session-link":
                    result = link_sensor_session_trial(
                        self.live_db_path,
                        payload=decoded,
                    )
                elif route == "/api/v1/actions/synthesis-to-hypothesis":
                    result = promote_synthesis_draft_to_trial(
                        live_db_path=self.live_db_path,
                        payload=decoded,
                    )
                elif route == "/api/v1/actions/trial-create":
                    result = create_hub_trial(
                        live_db_path=self.live_db_path,
                        payload=decoded,
                    )
                elif route == "/api/v1/actions/trial-checkin":
                    result = record_trial_checkin(
                        live_db_path=self.live_db_path,
                        payload=decoded,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                elif route == "/api/v1/actions/trial-stop":
                    result = stop_hub_trial(
                        live_db_path=self.live_db_path,
                        payload=decoded,
                    )
                elif route == "/api/v1/actions/trial-ping-prefs":
                    result = update_trial_ping_prefs(
                        live_db_path=self.live_db_path,
                        payload=decoded,
                    )
                elif route == "/api/v1/actions/trial-timer":
                    if not isinstance(decoded, Mapping):
                        raise ValidationError("Request payload must be a JSON object")
                    t_act = str(decoded.get("action") or "arm").strip().lower()
                    if t_act == "arm":
                        result = arm_trial_timer(
                            live_db_path=self.live_db_path,
                            payload=decoded,
                            tz_offset_minutes=self.tz_offset_minutes,
                        )
                    elif t_act in ("cancel", "complete"):
                        result = update_trial_timer_status(
                            live_db_path=self.live_db_path,
                            payload=decoded,
                        )
                    else:
                        raise ValidationError("action must be one of: arm, cancel, complete")
                elif route == "/api/v1/actions/plan-step":
                    result = mutate_plan_step(
                        live_db_path=self.live_db_path,
                        payload=decoded,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                elif route == "/api/v1/actions/day-event":
                    result = record_day_event(
                        live_db_path=self.live_db_path,
                        payload=decoded,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                elif route == "/api/v1/actions/labs/vlm-extract":
                    result = extract_lab_draft(payload=decoded)
                elif route == "/api/v1/actions/labs/commit":
                    result = commit_confirmed_labs(
                        live_db_path=self.live_db_path,
                        payload=decoded,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                elif route == "/api/v1/actions/assessments":
                    result = ingest_cognitive_assessment_payload(
                        self.live_db_path,
                        decoded,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                elif route == "/api/v1/actions/cognitive-warmup":
                    result = record_cognitive_warmup_session(
                        self.live_db_path,
                        decoded,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                elif route == "/api/v1/actions/sensor-session":
                    result = ingest_sensor_session_payload(
                        self.live_db_path,
                        decoded,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                elif route == "/api/v1/actions/sensor-session-epochs":
                    result = ingest_sensor_session_epochs_payload(
                        self.live_db_path,
                        decoded,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                elif route == "/api/v1/actions/sensor-session-markers":
                    result = upsert_sensor_session_markers(
                        self.live_db_path,
                        decoded,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                elif route == "/api/v1/actions/shortcut-sync":
                    result = ingest_shortcut_payload(
                        self.live_db_path,
                        decoded,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                elif route == "/api/v1/actions/apple-health":
                    result = ingest_health_auto_export_payload(
                        self.live_db_path,
                        decoded,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                elif route == "/api/v1/devices/apns-register":
                    result = register_apns_device(
                        self.live_db_path,
                        decoded,
                    )
                elif route == "/api/v1/voice/turn":
                    if handle_yamir_sphere_voice_turn is None:
                        return _json(503, {"ok": False, "error": "voice_bridge_not_configured"})
                    result = handle_yamir_sphere_voice_turn(
                        live_db_path=self.live_db_path,
                        payload=decoded,
                        state_path=self.state_path,
                        tz_offset_minutes=self.tz_offset_minutes,
                        stt_fn=self.stt_fn,
                        tts_fn=self.tts_fn,
                    )
                    if result.get("action_taken") in ("observation_logged", "trial_checkin_logged"):
                        mutates_db = True
                elif route == "/api/v1/actions/intake-log":
                    result = record_hub_intake_log(
                        live_db_path=self.live_db_path,
                        payload=decoded,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                    if (
                        not (isinstance(decoded, Mapping) and bool(decoded.get("skip_life_shopping_sync")))
                        and result.get("reorder_needed")
                        and not result.get("red_flag")
                    ):
                        synced_shop = self._sync_biohacking_shopping_best_effort(
                            item_id=str(result["item_id"]),
                            title=str(result.get("name") or result["item_id"]),
                            linked_inventory_id=result.get("linked_inventory_id"),
                            source_ref="yamir:low_stock_reorder",
                        )
                        if synced_shop is not None:
                            result["shopping_item"] = synced_shop
                elif route == "/api/v1/actions/questionnaire":
                    if not isinstance(decoded, Mapping):
                        raise ValidationError("Request payload must be a JSON object")
                    raw_ans = (
                        decoded.get("answers")
                        if "answers" in decoded
                        else {k: v for k, v in decoded.items() if k not in ("idempotency_key", "expected_version")}
                    )
                    if raw_ans is not None and not isinstance(raw_ans, Mapping):
                        raise ValidationError("answers must be a JSON object")

                    idem_hdr = norm_hdrs.get("idempotency-key")
                    eff_idem = (
                        decoded.get("idempotency_key")
                        if "idempotency_key" in decoded
                        else (idem_hdr.strip() if isinstance(idem_hdr, str) and idem_hdr.strip() else None)
                    )
                    if eff_idem is not None:
                        if not isinstance(eff_idem, str) or not eff_idem.strip() or len(eff_idem.strip()) > 128:
                            raise ValidationError("idempotency_key must be a 1..128 char string")
                        eff_idem = eff_idem.strip()
                    raw_exp = decoded.get("expected_version")
                    if raw_exp is not None:
                        if isinstance(raw_exp, bool) or not isinstance(raw_exp, int) or raw_exp < 1:
                            raise ValidationError("expected_version must be an integer >= 1")

                    ans_dict = dict(raw_ans or {})
                    canonical_req = json.dumps(
                        {"action": "questionnaire", "answers": ans_dict, "expected_version": raw_exp},
                        ensure_ascii=False,
                        sort_keys=True,
                        allow_nan=False,
                    )
                    req_digest = hashlib.sha256(canonical_req.encode("utf-8")).hexdigest()

                    if eff_idem is not None:
                        prev_q = get_questionnaire_receipt_ro(self.live_db_path, eff_idem)
                        if prev_q is not None:
                            if prev_q["request_sha256"] != req_digest:
                                return _json(409, {"ok": False, "error": "idempotency_key_conflict"})
                            cached_q = json.loads(prev_q["response_json"])
                            cached_q["replayed"] = True
                            return _json(200, cached_q)

                    configured_ans: Mapping[str, Any] | None = None
                    if self.life_state_client is not None:
                        try:
                            q_cur = self.life_state_client.get_section("questionnaire")
                        except bridge_excs as exc:
                            return _json(503, {"ok": False, "error": "life_state_bridge_unreachable", "detail": str(exc)})
                        cur_rev = q_cur.get("revision")
                        if raw_exp is not None and cur_rev != raw_exp:
                            return _json(
                                409,
                                {
                                    "ok": False,
                                    "error": "conflict",
                                    "detail": f"expected_version {raw_exp} != current {cur_rev}",
                                    "current_version": cur_rev,
                                },
                            )
                        if q_cur.get("is_configured") and isinstance(q_cur.get("answers"), Mapping):
                            configured_ans = q_cur["answers"]

                    if prof.questionnaire_prepare_fn is not None:
                        val_ans, yamir_acts, rhythm_prof = prof.questionnaire_prepare_fn(ans_dict, configured_ans)
                    else:
                        val_ans = {**(dict(configured_ans) if configured_ans else {}), **ans_dict}
                        yamir_acts, rhythm_prof = [], {}

                    y_ids = [str(a.get("item_id") or "") for a in yamir_acts if a.get("item_id")]
                    pre_q_snap = snapshot_body_interventions_ro(self.live_db_path, y_ids)

                    applied_yamir: list[dict[str, Any]] = []
                    applied_yamir_results: list[tuple[dict[str, Any], dict[str, Any]]] = []
                    skipped_yamir: list[str] = []
                    try:
                        for y_act in yamir_acts:
                            y_id = str(y_act.get("item_id") or "")
                            y_dec = str(y_act.get("decision") or "confirm")
                            try:
                                y_res = reconcile_body_intervention(
                                    self.live_db_path,
                                    item_id=y_id,
                                    decision=y_dec,
                                    updates=y_act.get("updates") or {},
                                    review_notes=y_act.get("review_notes"),
                                    tz_offset_minutes=self.tz_offset_minutes,
                                )
                                applied_yamir.append(
                                    {
                                        "item_id": y_id,
                                        "decision": y_dec,
                                        "approval_status": y_res.get("approval_status"),
                                    }
                                )
                                applied_yamir_results.append((y_act, y_res))
                            except ValidationError as exc:
                                if "Body intervention not found:" in str(exc):
                                    skipped_yamir.append(y_id)
                                    continue
                                raise
                    except Exception:
                        if applied_yamir and pre_q_snap is not None:
                            try:
                                rollback_body_bridge_snapshot(self.live_db_path, snapshot=pre_q_snap)
                            except Exception:
                                pass
                        raise

                    ls_q_res: dict[str, Any] = {}
                    if self.life_state_client is not None:
                        try:
                            ls_tap = self.life_state_client.apply_tap(
                                "apply_questionnaire",
                                {"answers": ans_dict, "skip_yamir_bridge": True},
                                expected_version=raw_exp,
                                idempotency_key=eff_idem,
                            )
                        except conflict_excs as exc:
                            if applied_yamir and pre_q_snap is not None:
                                try:
                                    rollback_body_bridge_snapshot(self.live_db_path, snapshot=pre_q_snap)
                                except Exception:
                                    pass
                            return _json(
                                409,
                                {
                                    "ok": False,
                                    "error": "idempotency_key_conflict" if "idempotency_key" in str(exc) else "conflict",
                                    "detail": str(exc),
                                    "current_version": getattr(exc, "current_version", None),
                                },
                            )
                        except bridge_excs as exc:
                            if applied_yamir and pre_q_snap is not None:
                                try:
                                    rollback_body_bridge_snapshot(self.live_db_path, snapshot=pre_q_snap)
                                except Exception:
                                    pass
                            return _json(503, {"ok": False, "error": "life_state_bridge_unreachable", "detail": str(exc)})
                        except ValidationError:
                            if applied_yamir and pre_q_snap is not None:
                                try:
                                    rollback_body_bridge_snapshot(self.live_db_path, snapshot=pre_q_snap)
                                except Exception:
                                    pass
                            raise
                        except Exception:
                            if applied_yamir and pre_q_snap is not None:
                                try:
                                    rollback_body_bridge_snapshot(self.live_db_path, snapshot=pre_q_snap)
                                except Exception:
                                    pass
                            raise

                        ls_q_res = dict(ls_tap.get("questionnaire") or {})
                        if ls_tap.get("replayed"):
                            if applied_yamir and pre_q_snap is not None:
                                try:
                                    rollback_body_bridge_snapshot(self.live_db_path, snapshot=pre_q_snap)
                                except Exception:
                                    pass
                            return _json(200, {"ok": True, "replayed": True, "questionnaire": ls_q_res})
                    else:
                        ls_q_res = {
                            "is_configured": True,
                            "answers": val_ans,
                            "rhythm_profile": rhythm_prof,
                            "applied_life_count": 0,
                        }

                    if self.life_state_client is not None:
                        for y_act, y_res in applied_yamir_results:
                            y_id = str(y_act.get("item_id") or "")
                            y_dec = str(y_act.get("decision") or "confirm")
                            if not y_res.get("red_flag") and y_dec in ("confirm", "edit") and (
                                bool(y_act.get("add_to_shopping")) or bool(y_res.get("reorder_needed"))
                            ):
                                self._sync_biohacking_shopping_best_effort(
                                    item_id=str(y_res["item_id"]),
                                    title=str(y_res.get("name") or y_id),
                                    linked_inventory_id=y_res.get("linked_inventory_id"),
                                    origin=str(y_res.get("origin") or "system_proposal"),
                                    source_ref=y_res.get("source_ref"),
                                )

                    ls_q_res["applied_yamir_count"] = len(applied_yamir)
                    ls_q_res["applied_yamir_items"] = applied_yamir
                    ls_q_res["skipped_yamir_ids"] = skipped_yamir
                    result = {"ok": True, "replayed": False, "questionnaire": ls_q_res}
                    if eff_idem is not None:
                        record_questionnaire_receipt(
                            self.live_db_path,
                            receipt_id=eff_idem,
                            request_sha256=req_digest,
                            response_json=json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False),
                        )
                elif route == "/api/v1/actions/reconcile":
                    if not isinstance(decoded, Mapping):
                        raise ValidationError("Request payload must be a JSON object")
                    t_store = str(decoded.get("target_store") or "yamir").strip().lower()
                    if t_store == "life_state":
                        if self.life_state_client is None:
                            return _json(503, {"ok": False, "error": "life_state_bridge_unconfigured"})
                        mutates_db = False
                        try:
                            idem_hdr = norm_hdrs.get("idempotency-key")
                            eff_idem = (
                                decoded.get("idempotency_key")
                                if "idempotency_key" in decoded
                                else (idem_hdr.strip() if isinstance(idem_hdr, str) and idem_hdr.strip() else None)
                            )
                            ls_res = self.life_state_client.apply_tap(
                                "reconcile_item",
                                dict(decoded),
                                expected_version=decoded.get("expected_version"),
                                idempotency_key=eff_idem,
                            )
                            result = {"ok": True, "target_store": "life_state", **ls_res}
                        except conflict_excs as exc:
                            return _json(
                                409,
                                {
                                    "ok": False,
                                    "error": "conflict",
                                    "detail": str(exc),
                                    "current_version": getattr(exc, "current_version", None),
                                },
                            )
                        except bridge_excs as exc:
                            return _json(503, {"ok": False, "error": "life_state_bridge_unreachable", "detail": str(exc)})
                    elif t_store == "yamir":
                        raw_et = decoded.get("entity_type")
                        if raw_et is not None:
                            if not isinstance(raw_et, str):
                                raise ValidationError(f"Unsupported entity_type for yamir: {raw_et!r}")
                            norm_et = raw_et.strip().lower()
                            if norm_et and norm_et != "body_intervention":
                                raise ValidationError(
                                    f"entity_type {raw_et!r} is incompatible with target_store='yamir' (expected 'body_intervention')"
                                )
                        raw_id = decoded.get("item_id")
                        if not isinstance(raw_id, str) or not raw_id.strip():
                            raise ValidationError("item_id is required")
                        decision = str(decoded.get("decision") or decoded.get("action") or "").strip().lower()
                        if "updates" in decoded and decoded["updates"] is not None and not isinstance(decoded["updates"], Mapping):
                            raise ValidationError("updates must be a JSON object")
                        raw_add_shop = decoded.get("add_to_shopping") if "add_to_shopping" in decoded else None
                        if raw_add_shop is not None and not isinstance(raw_add_shop, bool):
                            raise ValidationError("add_to_shopping must be a boolean")
                        upd = dict(decoded.get("updates")) if isinstance(decoded.get("updates"), Mapping) else {
                            k: v for k, v in decoded.items()
                            if k in (
                                "name", "title", "kind", "schedule", "slot", "status", "prescriber",
                                "started_date", "ended_date", "note", "dose_text", "timing_rule",
                                "spacing_notes", "remaining_units", "units_per_dose",
                                "reorder_threshold_days", "linked_inventory_id", "inventory_status",
                                "frequency_days",
                            )
                        }
                        for top_k in ("inventory_status", "frequency_days"):
                            top_present = top_k in decoded and decoded.get(top_k) is not None
                            upd_present = top_k in upd and upd.get(top_k) is not None
                            if top_k == "frequency_days":
                                top_val = _validate_positive_int_opt(decoded.get(top_k), "frequency_days") if top_present else None
                                upd_val = _validate_positive_int_opt(upd.get(top_k), "frequency_days") if upd_present else None
                                if top_present and upd_present and top_val != upd_val:
                                    raise ValidationError(
                                        f"Conflicting frequency_days in payload ({top_val!r}) and updates ({upd_val!r})"
                                    )
                            else:
                                if top_present:
                                    top_raw = decoded.get(top_k)
                                    if not isinstance(top_raw, str) or top_raw.strip().lower() not in INVENTORY_STATUSES:
                                        raise ValidationError(
                                            f"Invalid inventory_status: {top_raw!r} (allowed: {INVENTORY_STATUSES})"
                                        )
                                    top_val = top_raw.strip().lower()
                                else:
                                    top_val = None
                                if upd_present:
                                    upd_raw = upd.get(top_k)
                                    if not isinstance(upd_raw, str) or upd_raw.strip().lower() not in INVENTORY_STATUSES:
                                        raise ValidationError(
                                            f"Invalid inventory_status: {upd_raw!r} (allowed: {INVENTORY_STATUSES})"
                                        )
                                    upd_val = upd_raw.strip().lower()
                                else:
                                    upd_val = None
                                if top_present and upd_present and top_val != upd_val:
                                    raise ValidationError(
                                        f"Conflicting inventory_status in payload ({top_val!r}) and updates ({upd_val!r})"
                                    )
                            if top_present and not upd_present:
                                upd[top_k] = decoded.get(top_k)
                        result = reconcile_body_intervention(
                            self.live_db_path,
                            item_id=raw_id.strip(),
                            decision=decision,
                            updates=upd,
                            review_notes=decoded.get("review_notes") if "review_notes" in decoded else decoded.get("note"),
                            tz_offset_minutes=self.tz_offset_minutes,
                        )
                        if result.get("red_flag"):
                            mutates_db = False
                        elif decision in ("confirm", "edit"):
                            inv_st = str(upd.get("inventory_status") or "").strip().lower()
                            if (
                                inv_st == "in_stock"
                                and "remaining_units" not in upd
                                and bool(result.get("reorder_needed"))
                                and raw_add_shop is not True
                            ):
                                upd_dose = float(result.get("units_per_dose") or 1.0)
                                thr = int(result.get("reorder_threshold_days") or 7)
                                restored_units = max(30.0, round(upd_dose * max(30, thr * 3), 3))
                                rep = replenish_body_intervention_stock(
                                    self.live_db_path,
                                    item_id=str(result["item_id"]),
                                    new_remaining_units=restored_units,
                                )
                                result["remaining_units"] = rep.get("remaining_units")
                                result["days_remaining"] = rep.get("days_remaining")
                                result["reorder_needed"] = rep.get("reorder_needed")
                            if raw_add_shop is False:
                                need_buy = False
                            elif raw_add_shop is True:
                                need_buy = True
                            else:
                                need_buy = bool(result.get("reorder_needed")) or inv_st in ("low", "empty", "missing")
                            if not bool(decoded.get("skip_life_shopping_sync")):
                                if need_buy:
                                    synced_shop = self._sync_biohacking_shopping_best_effort(
                                        item_id=str(result["item_id"]),
                                        title=str(result.get("name") or raw_id.strip()),
                                        linked_inventory_id=result.get("linked_inventory_id"),
                                        origin=str(result.get("origin") or "user_fact"),
                                        source_ref=result.get("source_ref"),
                                        purchase_needed=True,
                                    )
                                    if synced_shop is not None:
                                        result["shopping_item"] = synced_shop
                                elif inv_st == "in_stock" or ("remaining_units" in upd and not bool(result.get("reorder_needed"))):
                                    synced_shop = self._sync_biohacking_shopping_best_effort(
                                        item_id=str(result["item_id"]),
                                        title=str(result.get("name") or raw_id.strip()),
                                        linked_inventory_id=result.get("linked_inventory_id"),
                                        origin=str(result.get("origin") or "user_fact"),
                                        source_ref=result.get("source_ref"),
                                        purchase_needed=False,
                                    )
                                    if synced_shop is not None:
                                        result["shopping_item"] = synced_shop
                    else:
                        raise ValidationError(f"Unsupported target_store: {t_store!r}")
                elif route == "/api/v1/actions/bridge-rollback":
                    if not isinstance(decoded, Mapping):
                        raise ValidationError("Request payload must be a JSON object")
                    result = rollback_body_bridge_snapshot(self.live_db_path, snapshot=decoded)
                elif route == "/api/v1/actions/stock-replenish":
                    if not isinstance(decoded, Mapping):
                        raise ValidationError("Request payload must be a JSON object")
                    result = replenish_body_intervention_stock(
                        self.live_db_path,
                        item_id=decoded.get("item_id"),
                        linked_inventory_id=decoded.get("linked_inventory_id"),
                        units_delta=decoded.get("units_delta"),
                        new_remaining_units=decoded.get("new_remaining_units"),
                        receipt_id=decoded.get("receipt_id"),
                    )
                elif route in plan_toggle_routes:
                    if not isinstance(decoded, Mapping):
                        raise ValidationError("Request payload must be a JSON object")
                    if self.life_state_client is None:
                        return _json(503, {"ok": False, "error": "life_state_not_configured"})
                    kind = str(decoded.get("kind") or "").strip().lower()
                    item_id = str(decoded.get("item_id") or "").strip()
                    done = bool(decoded.get("done", True))
                    if kind not in ("routine", "commitment") or not item_id or len(item_id) > 128:
                        raise ValidationError("Invalid widget plan toggle kind or item_id")
                    try:
                        if kind == "routine":
                            res = self.life_state_client.apply_tap(
                                "complete_routine",
                                {"routine_id": item_id, "status": "done" if done else "skipped"},
                            )
                        else:
                            res = self.life_state_client.apply_tap(
                                "reconcile_item",
                                {
                                    "entity_type": "commitment",
                                    "item_id": item_id,
                                    "decision": "edit",
                                    "updates": {"status": "done" if done else "open"},
                                },
                            )
                    except bridge_excs as exc:
                        return _json(503, {"ok": False, "error": "life_state_unavailable", "detail": str(exc)})
                    result = {"ok": True, "kind": kind, "item_id": item_id, "done": done, "result": res}
                elif route in home_scene_routes:
                    if not isinstance(decoded, Mapping):
                        raise ValidationError("Request payload must be a JSON object")
                    if self.life_state_client is None:
                        return _json(503, {"ok": False, "error": "life_state_not_configured"})
                    intent_id = str(decoded.get("intent_id") or "").strip().lower()
                    try:
                        res = self.life_state_client.execute_home_scene(intent_id, source="ios_widget")
                    except bridge_excs as exc:
                        return _json(503, {"ok": False, "error": "home_scene_unavailable", "detail": str(exc)})
                    result = {"ok": True, "intent_id": intent_id, "result": res}
                else:
                    result = record_hub_intervention(
                        live_db_path=self.live_db_path,
                        payload=decoded,
                        tz_offset_minutes=self.tz_offset_minutes,
                    )
                    if isinstance(decoded, Mapping) and (
                        bool(decoded.get("add_to_shopping")) or bool(result.get("reorder_needed"))
                    ) and not result.get("red_flag"):
                        synced_shop = self._sync_biohacking_shopping_best_effort(
                            item_id=str(result["item_id"]),
                            title=str(result.get("name") or decoded.get("name") or result["item_id"]),
                            linked_inventory_id=result.get("linked_inventory_id"),
                            origin=str(result.get("origin") or "user_fact"),
                            source_ref=result.get("source_ref"),
                        )
                        if synced_shop is not None:
                            result["shopping_item"] = synced_shop
            except conflict_excs as exc:
                return _json(
                    409,
                    {
                        "ok": False,
                        "error": "conflict",
                        "detail": str(exc),
                        "current_version": getattr(exc, "current_version", None),
                    },
                )
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})
            if mutates_db:
                self.refresh_bus.notify()
            return _json(200, localize_api_payload(result, eff_locale) if isinstance(result, dict) else result)

        if verb == "GET" and route == "/api/v1/compute/jobs/stats":
            ok_auth, auth_code, auth_err = self._authorize_compute_route("GET", norm_hdrs)
            if not ok_auth:
                return _json(auth_code, {"ok": False, "error": auth_err})
            try:
                stats = get_queue_stats_ro(self.live_db_path)
                return _json(200, {"ok": True, "available": True, **stats})
            except sqlite3.OperationalError as exc:
                msg = str(exc).lower()
                if "no such table" in msg or "unable to open database file" in msg:
                    return _json(
                        200,
                        {
                            "ok": True,
                            "available": False,
                            "queued": 0,
                            "leased": 0,
                            "succeeded": 0,
                            "failed_retryable": 0,
                            "dead_letter": 0,
                            "cancelled_input_deleted": 0,
                            "total_jobs": 0,
                            "not_a_diagnosis": True,
                        },
                    )
                return _json(500, {"ok": False, "error": "internal_error"})
            except (ValidationError, sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        if verb == "POST" and route in (
            "/api/v1/compute/jobs/enqueue",
            "/api/v1/compute/jobs/lease",
            "/api/v1/compute/jobs/heartbeat",
            "/api/v1/compute/jobs/complete",
            "/api/v1/compute/jobs/fail",
        ):
            ok_auth, auth_code, auth_err = self._authorize_compute_route("POST", norm_hdrs)
            if not ok_auth:
                return _json(auth_code, {"ok": False, "error": auth_err})
            max_body = (
                MAX_RADAR_TRANSLATIONS_BODY_BYTES
                if route == "/api/v1/compute/jobs/complete"
                else MAX_POST_BODY_BYTES
            )
            if len(body) > max_body:
                return _json(413, {"ok": False, "error": "payload_too_large"})
            try:
                decoded = json.loads(body.decode("utf-8"), parse_constant=_reject_nonfinite_json)
            except (UnicodeDecodeError, ValueError, RecursionError):
                return _json(400, {"ok": False, "error": "invalid_json"})
            if not isinstance(decoded, Mapping):
                return _json(400, {"ok": False, "error": "payload_must_be_object"})
            try:
                if route == "/api/v1/compute/jobs/enqueue":
                    enq_kw: dict[str, Any] = {
                        "job_kind": decoded.get("job_kind"),
                        "input_ref_table": decoded.get("input_ref_table"),
                        "input_ref_id": decoded.get("input_ref_id"),
                        "input_sha256": decoded.get("input_sha256"),
                        "model_id": decoded.get("model_id"),
                        "model_version": decoded.get("model_version"),
                    }
                    if "schema_version" in decoded and decoded["schema_version"] is not None:
                        enq_kw["schema_version"] = decoded["schema_version"]
                    if "priority" in decoded and decoded["priority"] is not None:
                        enq_kw["priority"] = decoded["priority"]
                    if "max_attempts" in decoded and decoded["max_attempts"] is not None:
                        enq_kw["max_attempts"] = decoded["max_attempts"]
                    init_compute_queue_schema(self.live_db_path)
                    res = enqueue_compute_job(self.live_db_path, **enq_kw)
                    if res.get("created"):
                        self.refresh_bus.notify()
                    return _json(200, {"ok": True, **res})
                if route == "/api/v1/compute/jobs/lease":
                    raw_kinds = decoded.get("job_kinds")
                    if raw_kinds is not None:
                        if not isinstance(raw_kinds, list) or not all(isinstance(k, str) for k in raw_kinds):
                            raise ValidationError("job_kinds must be a list of strings or null")
                    lease_kw: dict[str, Any] = {
                        "lease_owner": decoded.get("lease_owner"),
                        "job_kinds": raw_kinds,
                    }
                    if "lease_ttl_sec" in decoded and decoded["lease_ttl_sec"] is not None:
                        lease_kw["lease_ttl_sec"] = decoded["lease_ttl_sec"]
                    init_compute_queue_schema(self.live_db_path)
                    job = lease_next_job(self.live_db_path, **lease_kw)
                    if job is not None:
                        self.refresh_bus.notify()
                    return _json(200, {"ok": True, "job": job, "not_a_diagnosis": True})
                raw_job_id = decoded.get("job_id")
                if not isinstance(raw_job_id, str) or not raw_job_id.strip() or len(raw_job_id.strip()) > 128:
                    raise ValidationError("job_id must be a non-empty string <= 128 chars")
                clean_job_id = raw_job_id.strip()
                raw_owner = decoded.get("lease_owner")
                if not isinstance(raw_owner, str) or not raw_owner.strip() or len(raw_owner.strip()) > 64:
                    raise ValidationError("lease_owner must be a non-empty string <= 64 chars")
                clean_owner = raw_owner.strip()
                if route == "/api/v1/compute/jobs/heartbeat":
                    hb_kw: dict[str, Any] = {
                        "job_id": clean_job_id,
                        "lease_owner": clean_owner,
                        "lease_epoch": decoded.get("lease_epoch"),
                    }
                    if "extend_sec" in decoded and decoded["extend_sec"] is not None:
                        hb_kw["extend_sec"] = decoded["extend_sec"]
                    init_compute_queue_schema(self.live_db_path)
                    res = heartbeat_job(self.live_db_path, **hb_kw)
                    return _json(200 if res.get("accepted") else 409, {"ok": bool(res.get("accepted")), **res})
                if route == "/api/v1/compute/jobs/complete":
                    res_payload = decoded.get("result_payload")
                    if not isinstance(res_payload, Mapping):
                        raise ValidationError("result_payload must be a JSON object")
                    prov_payload = decoded.get("provenance", {})
                    if prov_payload is None:
                        prov_payload = {}
                    if not isinstance(prov_payload, Mapping):
                        raise ValidationError("provenance must be a JSON object")
                    init_compute_queue_schema(self.live_db_path)
                    res = complete_job(
                        self.live_db_path,
                        job_id=clean_job_id,
                        lease_owner=clean_owner,
                        lease_epoch=decoded.get("lease_epoch"),
                        result_payload=res_payload,
                        provenance=prov_payload,
                    )
                    if res.get("accepted") or res.get("status") == "cancelled_input_deleted":
                        self.refresh_bus.notify()
                    return _json(200 if res.get("accepted") else 409, {"ok": bool(res.get("accepted")), **res})
                # /api/v1/compute/jobs/fail
                fail_kw: dict[str, Any] = {
                    "job_id": clean_job_id,
                    "lease_owner": clean_owner,
                    "lease_epoch": decoded.get("lease_epoch"),
                    "error_code": decoded.get("error_code") or "worker_error",
                }
                if "retry_delay_sec" in decoded and decoded["retry_delay_sec"] is not None:
                    fail_kw["retry_delay_sec"] = decoded["retry_delay_sec"]
                init_compute_queue_schema(self.live_db_path)
                res = fail_job(self.live_db_path, **fail_kw)
                if res.get("accepted"):
                    self.refresh_bus.notify()
                return _json(200 if res.get("accepted") else 409, {"ok": bool(res.get("accepted")), **res})
            except ValidationError as exc:
                return _json(400, {"ok": False, "error": str(exc)})
            except (sqlite3.Error, OSError):
                return _json(500, {"ok": False, "error": "internal_error"})

        return _json(404, {"ok": False, "error": "not_found"})


def create_hub_server(
    *,
    container_demo: bool = False,
    enable_neurolab: bool = False,
    host: str = "127.0.0.1",
    port: int = 8792,
    live_db_path: Path | str = DEFAULT_LIVE_DB,
    state_path: Path | str | None = DEFAULT_STATE_PATH,
    push_ledger_path: Path | str | None = DEFAULT_PUSH_LEDGER_PATH,
    web_dir: Path | str = DEFAULT_WEB_DIR,
    audio_dir: Path | str | None = None,
    tz_offset_minutes: int = 180,
    api_token: str | None = None,
    api_token_file: Path | str | None = None,
    mac_neurolab_url: str | None = None,
    life_state_api_url: str | None = None,
    life_state_api_token: str | None = None,
    life_state_api_token_file: Path | str | None = None,
    life_state_opener: Any | None = None,
    life_state_client: Any | None = None,
    zdr_client: Any | None = None,
    zdr_llm_fn: Callable[[str, str], str] | None = None,
) -> ThreadingHTTPServer:
    clean_host = host.strip()
    if clean_host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("Only loopback hosts are supported")
    if container_demo:
        demo = Path(live_db_path).resolve()
        if demo.name != "demo.db" or not demo.parent.name.startswith("yamir-demo-") or demo.parent.parent != Path("/tmp").resolve():
            raise ValueError("Container requires a disposable demo")
        clean_host = "0.0.0.0"

    app = YamirHubApp(
        live_db_path=live_db_path,
        state_path=state_path,
        push_ledger_path=push_ledger_path,
        web_dir=web_dir,
        audio_dir=audio_dir,
        tz_offset_minutes=tz_offset_minutes,
        api_token=api_token,
        api_token_file=api_token_file,
        mac_neurolab_url=mac_neurolab_url,
        life_state_api_url=life_state_api_url,
        life_state_api_token=life_state_api_token,
        life_state_api_token_file=life_state_api_token_file,
        life_state_opener=life_state_opener,
        life_state_client=life_state_client,
        zdr_client=zdr_client,
        zdr_llm_fn=zdr_llm_fn,
    )
    app.neurolab_enabled = enable_neurolab and not container_demo
    http_gate = threading.BoundedSemaphore(MAX_CONCURRENT_HTTP)
    sse_gate = threading.BoundedSemaphore(MAX_CONCURRENT_SSE)

    class YamirHubHandler(BaseHTTPRequestHandler):
        server_version = "YamirHub/1.0"
        protocol_version = "HTTP/1.1"
        timeout = REQUEST_SOCKET_TIMEOUT_SEC

        def setup(self) -> None:
            super().setup()
            self.connection.settimeout(REQUEST_SOCKET_TIMEOUT_SEC)

        def log_message(self, format: str, *args: Any) -> None:
            raw_path = getattr(self, "path", "-") or "-"
            code = args[1] if len(args) >= 2 else "-"
            LOGGER.info("http %s %s", str(raw_path).split("?", 1)[0], str(code))

        def _headers_list(self) -> list[tuple[str, str]]:
            return [(k, v) for k, v in self.headers.items()]

        def _write_response(
            self,
            status: int,
            content_type: str,
            body: bytes,
            extra_headers: Mapping[str, str],
            *,
            head_only: bool = False,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Connection", "close")
            for k, v in extra_headers.items():
                self.send_header(k, v)
            self.end_headers()
            if not head_only and body:
                self.wfile.write(body)

        def _read_chunked_body(self, max_bytes: int) -> tuple[int | None, bytes]:
            chunks: list[bytes] = []
            total = 0
            while True:
                size_line = self.rfile.readline(128)
                if not size_line or not size_line.endswith(b"\n"):
                    return 400, b""
                token = size_line.split(b";", 1)[0].strip()
                try:
                    token_str = token.decode("ascii")
                except UnicodeDecodeError:
                    return 400, b""
                if not _HEX_RE.fullmatch(token_str):
                    return 400, b""
                chunk_size = int(token_str, 16)
                if chunk_size == 0:
                    for _ in range(32):
                        tr = self.rfile.readline(256)
                        if not tr or tr in (b"\r\n", b"\n"):
                            break
                        if not tr.endswith(b"\n"):
                            return 400, b""
                    return None, b"".join(chunks)
                if total + chunk_size > max_bytes:
                    return 413, b""
                data = self.rfile.read(chunk_size)
                if len(data) != chunk_size:
                    return 400, b""
                if self.rfile.read(2) != b"\r\n":
                    return 400, b""
                chunks.append(data)
                total += chunk_size

        def _handle_sse(self) -> None:
            norm_hdrs, dup_err = _normalize_headers(self._headers_list())
            if dup_err is not None or norm_hdrs is None or not is_host_allowed(norm_hdrs, app.allowed_hosts):
                self._write_response(
                    403,
                    "application/json; charset=utf-8",
                    b'{"ok":false,"error":"disallowed_host"}',
                    {"Cache-Control": "no-store"},
                )
                return
            if not sse_gate.acquire(blocking=False):
                self._write_response(
                    503,
                    "application/json; charset=utf-8",
                    b'{"ok":false,"error":"sse_limit_reached"}',
                    {"Cache-Control": "no-store", "Retry-After": "10"},
                )
                return
            try:
                self.connection.settimeout(SSE_HEARTBEAT_SEC + 10.0)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Connection", "close")
                self.end_headers()

                started = time.monotonic()
                last_seq = app.refresh_bus.current_seq()
                last_mtime = _db_mtime_token(app.live_db_path)

                self.wfile.write(b'event: connected\ndata: {"ok":true}\n\n')
                self.wfile.flush()

                while (time.monotonic() - started) < SSE_MAX_LIFETIME_SEC:
                    changed, next_seq = app.refresh_bus.wait_for_change(last_seq, timeout=SSE_HEARTBEAT_SEC)
                    cur_mtime = _db_mtime_token(app.live_db_path)
                    if changed or cur_mtime != last_mtime:
                        last_seq = next_seq
                        last_mtime = cur_mtime
                        self.wfile.write(b'event: refresh\ndata: {"changed":true}\n\n')
                    else:
                        self.wfile.write(b": heartbeat\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
                pass
            finally:
                sse_gate.release()

        def do_HEAD(self) -> None:  # noqa: N802
            if not http_gate.acquire(blocking=False):
                self._write_response(503, "application/json; charset=utf-8", b"", {"Cache-Control": "no-store"}, head_only=True)
                return
            try:
                status, ctype, body, extra = app.handle_request("GET", self.path, self._headers_list())
                self._write_response(status, ctype, body, extra, head_only=True)
            except Exception:
                self._write_response(500, "application/json; charset=utf-8", b"", {"Cache-Control": "no-store"}, head_only=True)
            finally:
                http_gate.release()

        def do_GET(self) -> None:  # noqa: N802
            route = urlparse(self.path).path
            if route == "/api/v1/stream":
                self._handle_sse()
                return
            if not http_gate.acquire(blocking=False):
                self._write_response(
                    503,
                    "application/json; charset=utf-8",
                    b'{"ok":false,"error":"server_busy"}',
                    {"Cache-Control": "no-store"},
                )
                return
            try:
                status, ctype, body, extra = app.handle_request("GET", self.path, self._headers_list())
                self._write_response(status, ctype, body, extra)
            except Exception:
                self._write_response(
                    500,
                    "application/json; charset=utf-8",
                    b'{"ok":false,"error":"internal_error"}',
                    {"Cache-Control": "no-store"},
                )
            finally:
                http_gate.release()

        def do_POST(self) -> None:  # noqa: N802
            if not http_gate.acquire(blocking=False):
                self._write_response(
                    503,
                    "application/json; charset=utf-8",
                    b'{"ok":false,"error":"server_busy"}',
                    {"Cache-Control": "no-store"},
                )
                return
            try:
                route_path = urlparse(self.path).path
                if route_path == "/api/v1/actions/labs/vlm-extract":
                    max_body = MAX_LAB_UPLOAD_BODY_BYTES
                    self.connection.settimeout(100.0)
                elif route_path == "/api/v1/voice/turn":
                    max_body = MAX_VOICE_TURN_BODY_BYTES
                    self.connection.settimeout(30.0)
                elif route_path in ("/api/v1/actions/sensor-session", "/api/v1/actions/sensor-session-epochs"):
                    max_body = MAX_SENSOR_SESSION_BODY_BYTES
                    self.connection.settimeout(30.0)
                elif route_path == "/api/v1/lab/radar/translations":
                    max_body = MAX_RADAR_TRANSLATIONS_BODY_BYTES
                    self.connection.settimeout(60.0)
                elif route_path == "/api/v1/compute/jobs/complete":
                    max_body = MAX_RADAR_TRANSLATIONS_BODY_BYTES
                    self.connection.settimeout(30.0)
                else:
                    max_body = MAX_POST_BODY_BYTES
                te_vals = self.headers.get_all("Transfer-Encoding") or []
                cl_vals = self.headers.get_all("Content-Length") or []
                # RFC 9112 §6.3: reject ambiguous Transfer-Encoding + Content-Length or duplicate CL
                if (te_vals and cl_vals) or len(cl_vals) > 1 or len(te_vals) > 1:
                    self._write_response(
                        400,
                        "application/json; charset=utf-8",
                        b'{"ok":false,"error":"ambiguous_framing"}',
                        {"Cache-Control": "no-store"},
                    )
                    return

                if te_vals:
                    if "chunked" not in te_vals[0].lower():
                        self._write_response(
                            400,
                            "application/json; charset=utf-8",
                            b'{"ok":false,"error":"unsupported_transfer_encoding"}',
                            {"Cache-Control": "no-store"},
                        )
                        return
                    err_code, body = self._read_chunked_body(max_body)
                    if err_code is not None:
                        self._write_response(
                            err_code,
                            "application/json; charset=utf-8",
                            b'{"ok":false,"error":"invalid_body"}',
                            {"Cache-Control": "no-store"},
                        )
                        return
                elif cl_vals:
                    raw_cl = cl_vals[0].strip()
                    if not _DEC_RE.fullmatch(raw_cl):
                        self._write_response(
                            400,
                            "application/json; charset=utf-8",
                            b'{"ok":false,"error":"invalid_content_length"}',
                            {"Cache-Control": "no-store"},
                        )
                        return
                    clen = int(raw_cl)
                    if clen > max_body:
                        self._write_response(
                            413,
                            "application/json; charset=utf-8",
                            b'{"ok":false,"error":"payload_too_large"}',
                            {"Cache-Control": "no-store"},
                        )
                        return
                    body = self.rfile.read(clen) if clen > 0 else b""
                    if len(body) != clen:
                        self._write_response(
                            400,
                            "application/json; charset=utf-8",
                            b'{"ok":false,"error":"incomplete_body"}',
                            {"Cache-Control": "no-store"},
                        )
                        return
                else:
                    self._write_response(
                        411,
                        "application/json; charset=utf-8",
                        b'{"ok":false,"error":"content_length_required"}',
                        {"Cache-Control": "no-store"},
                    )
                    return

                status, ctype, resp_body, extra = app.handle_request("POST", self.path, self._headers_list(), body)
                self._write_response(status, ctype, resp_body, extra)
            except Exception:
                self._write_response(
                    500,
                    "application/json; charset=utf-8",
                    b'{"ok":false,"error":"internal_error"}',
                    {"Cache-Control": "no-store"},
                )
            finally:
                http_gate.release()

    if ":" in clean_host:
        class _IPv6ThreadingHTTPServer(ThreadingHTTPServer):
            address_family = socket.AF_INET6

        server: ThreadingHTTPServer = _IPv6ThreadingHTTPServer((clean_host, int(port)), YamirHubHandler)
    else:
        server = ThreadingHTTPServer((clean_host, int(port)), YamirHubHandler)
    bound_port = int(server.server_address[1])
    app.allowed_hosts = frozenset(
        {f"127.0.0.1:{bound_port}", f"localhost:{bound_port}", f"[::1]:{bound_port}"}
    )
    server.daemon_threads = True
    server.app = app  # type: ignore[attr-defined]
    return server


def init_yamir_hub_tables(live_db_path: Path | str) -> Path:
    """Ensure full YAMIR Hub SQLite schema and transparently upgrade standalone `yamir-core` demo tables."""
    from memory_plane import yamir_activity, yamir_body, yamir_calendar, yamir_cognitive, yamir_compute_queue, yamir_day_plan, yamir_day_synthesis, yamir_environment, yamir_hub_api, yamir_ingest, yamir_lab_engine, yamir_muse_debrief, yamir_research, yamir_science_radar
    raw_p = Path(str(live_db_path)).expanduser()
    if raw_p.is_symlink():
        raise ValidationError("Refusing symlink live_db_path")
    resolved = validate_safe_health_db_path(raw_p)
    resolved.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    core_ints, core_labs, core_radars = [], [], []
    try:
        cols = lambda t: {str(r[1]) for r in conn.execute(f"PRAGMA table_info({t})").fetchall()}  # noqa: E731
        for tbl, alters, upd in (
            ("environment_snapshots", (("exposure_precision", "TEXT NOT NULL DEFAULT 'room_sensor'"), ("ingested_at", "TEXT NOT NULL DEFAULT '2026-01-01T00:00:00Z'")), "UPDATE environment_snapshots SET ingested_at = observed_at"),
            ("muse_sessions", (("preset", "TEXT NOT NULL DEFAULT 'p1035'"), ("recording_status", "TEXT NOT NULL DEFAULT 'completed'"), ("chunks_flushed", "INTEGER NOT NULL DEFAULT 30"), ("eeg_samples", "INTEGER NOT NULL DEFAULT 345600"), ("motion_samples", "INTEGER NOT NULL DEFAULT 34560"), ("optics_samples", "INTEGER NOT NULL DEFAULT 86400"), ("motion_coverage_pct", "REAL NOT NULL DEFAULT 94.0"), ("quality_flags_json", "TEXT NOT NULL DEFAULT '[]'"), ("manifest_sha256", "TEXT NOT NULL DEFAULT '0000000000000000000000000000000000000000000000000000000000000000'"), ("recorded_at", "TEXT NOT NULL DEFAULT '2026-01-01T00:00:00Z'")), "UPDATE muse_sessions SET recorded_at = ended_at"),
            ("yamir_day_events", (("created_at", "TEXT NOT NULL DEFAULT '2026-01-01T00:00:00Z'"),), None),
            ("research_trials", (("contract_id", "TEXT NOT NULL DEFAULT 'yamir.r01q/1'"), ("why_it_matters", "TEXT NOT NULL DEFAULT ''"), ("primary_outcome_definition", "TEXT NOT NULL DEFAULT '1-5'"), ("min_eligible_cases", "INTEGER NOT NULL DEFAULT 6"), ("min_per_arm", "INTEGER NOT NULL DEFAULT 3"), ("stop_rule", "TEXT NOT NULL DEFAULT '14d'"), ("confounders_json", "TEXT NOT NULL DEFAULT '[]'"), ("created_at", "TEXT NOT NULL DEFAULT '2026-01-01T00:00:00Z'"), ("closed_at", "TEXT")), "UPDATE research_trials SET created_at = started_date || 'T08:00:00Z'"),
            ("research_trial_cases", (("outcome_observed", "INTEGER NOT NULL DEFAULT 0"), ("outcome_note", "TEXT"), ("confounders_note", "TEXT"), ("event_time_at", "TEXT NOT NULL DEFAULT '2026-01-01T20:00:00Z'"), ("available_at", "TEXT NOT NULL DEFAULT '2026-01-01T20:00:00Z'"), ("updated_at", "TEXT NOT NULL DEFAULT '2026-01-01T20:00:00Z'")), "UPDATE research_trial_cases SET outcome_observed = CASE WHEN outcome_score IS NOT NULL THEN 1 ELSE 0 END, event_time_at = case_date || 'T20:00:00Z', available_at = case_date || 'T20:00:00Z', updated_at = case_date || 'T20:00:00Z'"),
        ):
            if existing := cols(tbl):
                added = [conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {c} {d}") for c, d in alters if c not in existing]
                if added and upd:
                    conn.execute(upd)
        if "doi" not in (sr_c := cols("science_radar_items")) and sr_c:
            core_radars = conn.execute("SELECT external_id, source_db, topic, title, published_date, bucket, evidence_level, limitations FROM science_radar_items").fetchall()
            conn.execute("DROP TABLE science_radar_items")
        if "item_id" not in (bi_c := cols("body_interventions")) and bi_c:
            core_ints = conn.execute("SELECT intervention_id, name, kind, dosage, schedule, status, started_date, ended_date FROM body_interventions").fetchall()
            conn.execute("DROP TABLE body_interventions")
        if "recorded_at" not in (bl_c := cols("body_lab_observations")) and bl_c:
            core_labs = conn.execute("SELECT marker_key, collected_date, value, unit, lab_ref_low, lab_ref_high FROM body_lab_observations").fetchall()
            conn.execute("DROP TABLE body_lab_observations")
        for fn in (yamir_ingest._ensure_live_ingest_schema, yamir_body._ensure_body_schema, yamir_research._ensure_research_schema, yamir_science_radar._ensure_radar_schema, yamir_environment._ensure_environment_schema, yamir_calendar.ensure_calendar_events_schema, yamir_activity.ensure_activity_and_prefs_schema, yamir_cognitive._ensure_warmup_schema, yamir_compute_queue.init_compute_queue_schema, yamir_day_plan.ensure_day_plan_schema, yamir_day_synthesis.ensure_day_synthesis_schema, yamir_hub_api._ensure_observations_schema, yamir_lab_engine._ensure_lab_hub_schema, yamir_muse_debrief._ensure_deep_analyses_schema):
            fn(conn)
        for ext_id, sdb, top, tit, pd, bkt, gr, lim in core_radars:
            conn.execute("INSERT OR REPLACE INTO science_radar_items (external_id, source_db, topic, title, published_date, bucket, design_label, evidence_level, limitations, first_seen_at, last_seen_at, translation_status) VALUES (?, ?, ?, ?, ?, ?, 'randomized_controlled_trial', ?, ?, ?, ?, 'original_en')", (ext_id, sdb, top, tit, pd, bkt, gr, lim, f"{pd}T09:00:00Z", f"{pd}T09:00:00Z"))
        for iid, name, kind, dose, sched, st, sd, ed in core_ints:
            conn.execute("INSERT OR REPLACE INTO body_interventions (item_id, name, kind, schedule, status, prescriber, started_date, ended_date, updated_at, dose_text, timing_rule) VALUES (?, ?, ?, ?, ?, 'self', ?, ?, ?, ?, ?)", (iid, name, kind, sched, st, sd, ed, f"{sd}T08:00:00Z", dose, sched))
        if cols("health_daily_metrics"):
            conn.execute("INSERT OR IGNORE INTO health_daily_metrics SELECT 'wbs|' || date, date, 'weight_kg', value, unit, 'withings_body_smart', 'Demo Scale', available_at, ingested_at, delivery_id FROM health_daily_metrics WHERE source_id = 'withings_scale' AND metric_name = 'weight_kg'")
            conn.execute("INSERT OR IGNORE INTO health_blood_pressure SELECT 'bp|' || s.date, s.date, s.date || 'T08:05:00Z', s.value, d.value, 61.0, 'omron_connect', 'Demo BP Monitor', s.available_at, s.ingested_at, s.delivery_id FROM health_daily_metrics s JOIN health_daily_metrics d ON s.date = d.date AND d.source_id = 'omron_bp' AND d.metric_name = 'blood_pressure_diastolic_mmhg' WHERE s.source_id = 'omron_bp' AND s.metric_name = 'blood_pressure_systolic_mmhg'")
    finally:
        conn.close()
    mk_map = {"vitamin_d_25oh": "vitamin_d", "fasting_glucose": "glucose", "fasting_insulin": "insulin", "hdl_cholesterol": "hdl"}
    for mk, c_date, val, unit, lo, hi in core_labs:
        yamir_body.log_lab_result(resolved, marker=mk_map.get(str(mk), str(mk)), value=float(val), unit=str(unit), collected_date=str(c_date), ref_low=lo, ref_high=hi)
    return resolved


_NOTIF_EXACT_EN: dict[str, str] = {"ЯМИР · Ритм дня": "YAMIR · Daily Rhythm", "Замечен устойчивый сдвиг ритма. Открой, чтобы ответить в один тап или отложить.": "Sustained rhythm shift noticed. Open to reply in one tap or snooze.", "Ответить": "Reply", "Отложить на 4 ч": "Snooze for 4 h", "Шёл пешком / дорога": "Commute / walk", "Нагрузка / спорт": "Workout / sport", "Созвон / стресс": "Call / stress", "ЯМИР · Чек-ин эксперимента": "YAMIR · Trial Check-in", "Отметь сегодняшний день эксперимента в 1 тап прямо с уведомления (пропуск тоже честный результат).": "Log today's trial day in 1 tap right from the notification (a skip is an honest outcome too).", "Позже (30м)": "Later (30m)", "Пропустил": "Skipped", "Пропустить": "Skip", "Пропустить сегодня": "Skip today", "День А · 5/5": "Arm A · 5/5", "День А · 4/5": "Arm A · 4/5", "День А · 3/5": "Arm A · 3/5", "День Б · 4/5": "Arm B · 4/5", "ЯМИР · Пауза в сессии": "YAMIR · Session Break", "ЯМИР · Пора выполнить шаг": "YAMIR · Time for Trial Step", "Сделал ✓ (День А)": "Done ✓ (Arm A)", "Сделал ✓": "Done ✓", "Ещё +15 мин": "Snooze +15 min", "Обычный режим (Б)": "Control (Arm B)", "Обычный режим (День Б)": "Control (Arm B)", "Сделать сейчас (День А)": "Do now (Arm A)", "Через 30 мин": "In 30 min", "Через 1 ч": "In 1 h", "Выполнено ✓": "Completed ✓", "На завтра →": "Move to tomorrow →", "ЯМИР · Напоминание по плану дня": "YAMIR · Day Plan Reminder", "Запланированный шаг наблюдения готов — открой ЯМИР или отметь в 1 тап.": "Scheduled plan step is due — open YAMIR or mark it in 1 tap.", "ЯМИР · Гипотеза на старте сессии": "YAMIR · Session Start Hypothesis", "ЯМИР · Перерыв по гипотезе": "YAMIR · Hypothesis Break", "ЯМИР · Отметка после сессии": "YAMIR · Post-Session Check-in", "У тебя в тесте активная гипотеза: выбери действие (День А), контроль (День Б) или таймер паузы.": "Active hypothesis in your trial: choose action (Arm A), control (Arm B), or break timer.", "Сессия завершена — отметь результат активной гипотезы в 1 тап.": "Session completed — log your active hypothesis outcome in 1 tap.", "ЯМИР · Тест напоминания по гипотезе": "YAMIR · Hypothesis Reminder Test", "Напоминаем про активный эксперимент — выбери действие или отметь день в 1 тап.": "Active trial reminder — choose an action or log today in 1 tap.", "ЯМИР · Окно для эксперимента": "YAMIR · Trial Window", "ЯМИР · Утро · приём": "YAMIR · Morning · Intake", "ЯМИР · День · приём": "YAMIR · Daytime · Intake", "ЯМИР · Вечер · приём": "YAMIR · Evening · Intake", "ЯМИР · Приём · приём": "YAMIR · Intake", "Отметить плановый приём в 1 тап прямо с уведомления?": "Log scheduled intake in 1 tap right from the notification?", "Принял": "Taken", "Принял ✓": "Taken ✓", "ЯМИР · Новые разборы в Лаборатории": "YAMIR · New Papers in Lab", "Открыть радар": "Open Radar", "Помять (отложить)": "Save for later", "В гипотезу": "To hypothesis", "Ознакомился": "Mark read", "Отбраковать": "Dismiss", "ЯМИР · Сцепка дня готова": "YAMIR · Day Coupling Ready", "Открыть Линию": "Open Timeline"}
_loc_nstep = lambda s: ("Evening at home: " + s[14:]) if s.startswith("Вечером дома: ") else (("Morning at home: " + s[12:]) if s.startswith("Утром дома: ") else ("active trial step" if s == "шаг эксперимента" else _EXACT_EN.get(s, s)))  # noqa: E731
_NOTIF_RES: tuple[tuple[re.Pattern[str], Callable[[re.Match[str]], str]], ...] = tuple((re.compile(p), fn) for p, fn in ((r"^Запустить \((\d{1,4}) мин\)$", lambda m: f"Start ({m.group(1)} min)"), (r"^Напомнить через (\d{1,4}) мин$", lambda m: f"Remind in {m.group(1)} min"), (r"^Таймер \((\d{1,4}) мин\) сработал — отметь шаг активного эксперимента в 1 тап\.$", lambda m: f"Timer ({m.group(1)} min) elapsed — log your active trial step in 1 tap."), (r"^Таймер \((\d{1,4}) мин\): ([^\r\n]{1,200})\. Отметить результат в 1 тап\?$", lambda m: f"Timer ({m.group(1)} min): {_loc_nstep(m.group(2))}. Log outcome in 1 tap?"), (r"^([^\r\n]{1,200}) — отметить выполнение или перенести\?$", lambda m: f"{_loc_nstep(m.group(1))} — mark completed or reschedule?"), (r"^([^\r\n]{1,140}?) — запустить «([^\r\n]{1,140})» сейчас и напомнить через (\d{1,4}) мин\?$", lambda m: f"{_tr_str(m.group(1))} — start '{_loc_nstep(m.group(2))}' now and remind in {m.group(3)} min?"), (r"^([^\r\n]{1,140}?) — запустить активный эксперимент сейчас и напомнить через (\d{1,4}) мин\?$", lambda m: f"{_tr_str(m.group(1))} — start active trial now and remind in {m.group(2)} min?"), (r"^Отметить плановый приём \(([^\r\n]{1,200})\) в 1 тап\?$", lambda m: f"Log scheduled intake ({'scheduled supplement' if m.group(1) == 'плановая добавка' else m.group(1)}) in 1 tap?"), (r"^Переведены и добавлены (\d{1,5}) свежих материалов(?: \(с выжимкой в контексте: (\d{1,5})\))?\. Загляни на 2 мин: сразу отбрось лишнее или отложи интересное помять\.$", lambda m: f"{m.group(1)} new papers ready{f' ({m.group(2)} with personal context digest)' if m.group(2) else ''}. Take 2 min to dismiss noise or save interesting picks."), (r"^Готов разбор связок за (\d{4}-\d{2}-\d{2}) — открой «Линию», чтобы посмотреть совпадения и вынести идею в гипотезу\.$", lambda m: f"Cross-layer synthesis for {m.group(1)} is ready — open Timeline to inspect co-occurrences and draft a hypothesis.")))
_tr_notif_str = lambda s: _NOTIF_EXACT_EN[s] if s in _NOTIF_EXACT_EN else next((fn(m) for pat, fn in _NOTIF_RES if (m := pat.match(s))), _tr_str(s))  # noqa: E731


def _localize_pending_notifications(raw_payload: dict[str, Any], eff_locale: str) -> dict[str, Any]:
    loc = localize_api_payload({**raw_payload, "not_a_diagnosis": True, "locale": eff_locale}, eff_locale)
    if loc.get("locale") != "en": return loc
    out_items: list[Any] = []
    for raw_n, loc_n in zip(raw_payload.get("notifications") or [], loc.get("notifications") or []):
        if not isinstance(raw_n, dict) or not isinstance(loc_n, dict): out_items.append(loc_n); continue
        it = {**loc_n, "title": _tr_notif_str(str(raw_n.get("title") or "")), "body": _tr_notif_str(str(raw_n.get("body") or "")), **{k: raw_n[k] for k in ("trial_question", "planned_action") if k in raw_n}}
        if isinstance(raw_n.get("actions"), list): it["actions"] = [{**a, "label_ru": _tr_notif_str(str(a["label_ru"]))} if isinstance(a, dict) and "label_ru" in a else a for a in raw_n["actions"]]
        if isinstance(kb := raw_n.get("telegram_inline_keyboard"), dict) and isinstance(kb.get("inline_keyboard"), list): it["telegram_inline_keyboard"] = {**kb, "inline_keyboard": [[{**b, "text": _tr_notif_str(str(b["text"]))} if isinstance(b, dict) and "text" in b else b for b in row] if isinstance(row, list) else row for row in kb["inline_keyboard"]]}
        out_items.append(it)
    return {**loc, "notifications": out_items}

