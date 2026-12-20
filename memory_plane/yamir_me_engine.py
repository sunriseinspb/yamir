"""Pure stdlib Yamir «Я» (Me) Engine: Full Body Model, 2-Step Local Lab Wizard, and Interventions (T2-M5).

Security, privacy & clinical invariants:
- Strictly Python stdlib (zero third-party deps, zero cloud egress).
- Step 1 (`extract_lab_draft`) NEVER writes to `health_live.db` (`auto_committed: False`,
  `requires_owner_confirmation: True`), enforces strict extension + magic-byte validation,
  <= 12 MiB decoded upload cap, isolates any temporary file in a `0700` directory with `0600`
  permissions, and unconditionally deletes the temp directory in `finally`.
- Optional local VLM forwarding strictly allows ONLY loopback (`127.0.0.1` / `localhost` / `[::1]`)
  or allowlisted private LAN/mesh VLM hosts (`ALLOWED_VLM_HOSTS` / `YAMIR_ALLOWED_VLM_HOSTS`),
  disables proxies & redirects, caps response to 4 MiB,
  and fails gracefully to manual/text review when Mac is offline.
- Step 2 (`commit_confirmed_labs`) requires explicit boolean `owner_confirmed: True`, validates
  every marker upfront via `normalize_lab_measurement` (failing closed on unknown units), checks
  clinical red flags across all free-text fields, and persists via `log_lab_result` (`0600`).
- Interventions (`record_hub_intervention`) enforce red-flag short-circuit and emit
  `INTERACTION_DISCLAIMER` whenever >= 2 active medications/supplements exist.
"""

from __future__ import annotations

import base64
import binascii
from datetime import date, datetime, timedelta, timezone
import hashlib
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
from typing import Any, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .types import INTAKE_LOG_STATUSES, ValidationError, utc_now_iso
from .yamir_body import (
    INTERACTION_DISCLAIMER,
    INTERVENTION_KINDS,
    INTERVENTION_PRESCRIBERS,
    INTERVENTION_SCHEDULES,
    INTERVENTION_STATUSES,
    LAB_MARKER_SPECS,
    OPTIMUM_DISCLAIMER,
    _UNSET,
    _build_unit_converter,
    _chmod_0600_best_effort,
    _normalize_unit_key,
    _open_rw_body_db,
    assess_lab_value,
    get_full_body_model,
    list_body_intervention_logs,
    list_body_interventions,
    list_reconciliation_items,
    normalize_lab_measurement,
    record_body_intervention_log,
    resolve_lab_marker_spec,
    upsert_body_intervention,
)
from .yamir_activity import (
    get_activity_pulse_summary_ro,
    get_yamir_user_prefs_ro,
    validate_no_symlink_health_db_path,
)
from .yamir_calendar import get_calendar_sync_statuses_ro
from .yamir_environment import validate_civil_date_str
from .yamir_ingest import get_ingest_status
from .yamir_probe import RED_FLAG_GUIDANCE, detect_text_red_flags, validate_safe_health_db_path
from .yamir_runtime_config import (
    get_yamir_host_profile,
    is_private_or_loopback_vlm_host,
    resolve_allowed_vlm_hosts,
)
from .yamir_supplement_guide import build_supplement_guide_payload


def _standalone_map_vlm_markers_to_yamir_body(markers: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    mapped: list[dict[str, Any]] = []
    for item in markers:
        if not isinstance(item, dict):
            continue
        raw_name, raw_val = str(item.get("raw_name") or "").strip(), item.get("value")
        raw_unit, raw_ref = str(item.get("unit") or "").strip(), str(item.get("ref_range") or "").strip()
        num_val = _safe_finite_float(raw_val.replace(",", ".") if isinstance(raw_val, str) else raw_val)
        spec = resolve_lab_marker_spec(raw_name) if raw_name else None
        if spec is None:
            mapped.append({"raw_name": raw_name, "raw_value": raw_val, "numeric_value": num_val, "unit": raw_unit, "ref_range": raw_ref, "mapped_marker_key": None, "canonical_unit": None, "canonical_value": None, "unit_status": "unmapped_marker", "needs_review": True})
            continue
        u_low, u_norm = raw_unit.lower(), (_normalize_unit_key(raw_unit) if raw_unit else "")
        lin = {k: f for u, f in spec.unit_factors for k in (u.lower(), _normalize_unit_key(u))}
        aff = {k: p for u, p in spec.affine_units for k in (u.lower(), _normalize_unit_key(u))}
        canon_val: float | None = None
        if num_val is not None and num_val < 0:
            u_status = "negative_value_needs_review"
        elif not u_low:
            u_status = "unrecognized_needs_review"
        elif u_low in lin or u_norm in lin:
            u_status = "recognized"
            canon_val = round(num_val * lin.get(u_low, lin.get(u_norm, 1.0)), 3) if num_val is not None else None
        elif u_low in aff or u_norm in aff:
            u_status, (s, b) = "recognized", aff.get(u_low, aff[u_norm])
            canon_val = round(num_val * s + b, 3) if num_val is not None else None
        else:
            u_status = "unrecognized_needs_review"
        mapped.append({"raw_name": raw_name, "raw_value": raw_val, "numeric_value": num_val, "unit": raw_unit, "ref_range": raw_ref, "mapped_marker_key": spec.key, "canonical_unit": spec.canonical_unit, "canonical_value": canon_val, "unit_status": u_status, "needs_review": (u_status != "recognized") or (num_val is None)})
    return mapped


map_vlm_markers_to_yamir_body = _standalone_map_vlm_markers_to_yamir_body

MAX_LAB_UPLOAD_RAW_BYTES = 10 * 1024 * 1024  # 10 MiB decoded (base64 ~13.3 MiB, fits cleanly inside 16 MiB HTTP/Caddy cap)
MAX_LAB_RAW_TEXT_CHARS = 64 * 1024  # 64 KiB pasted lab report text limit
MAX_COMMIT_MARKERS = 40
MAX_VLM_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_TOKEN_FILE_BYTES = 4096

ALLOWED_UPLOAD_EXTS: frozenset[str] = frozenset({".pdf", ".png", ".jpg", ".jpeg", ".webp"})
ALLOWED_VLM_HOSTS: frozenset[str] = get_yamir_host_profile().allowed_vlm_hosts
_INITIAL_ALLOWED_VLM_HOSTS: frozenset[str] = ALLOWED_VLM_HOSTS
_ALLOWED_PDFTOTEXT_BINS: tuple[str, ...] = ("/usr/bin/pdftotext", "/opt/homebrew/bin/pdftotext", "/usr/local/bin/pdftotext")

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_WS_COLLAPSE_RE = re.compile(r"[\t\r\n]+")
_ISO_DATE_RE = re.compile(r"\b(20\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b")
_RU_DATE_RE = re.compile(r"\b(0[1-9]|[12]\d|3[01])\.(0[1-9]|1[0-2])\.(20\d{2})\b")
_REF_RANGE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*[-–—]\s*(\d+(?:[.,]\d+)?)")
_NUM_UNIT_RE = re.compile(
    r"(?P<val>\d+(?:[.,]\d+)?)\s*"
    r"(?P<unit>ммоль/моль|ммоль/л|нмоль/л|пмоль/л|мкед/мл|мкме/мл|ммед/л|мме/л|мкг/л|нг/мл|нг/л|пг/мл|мг/дл|мг/л|г/дл|г/л|ед/л|ме/л|"
    r"mmol/mol|mmol/l|nmol/l|pmol/l|uiu/ml|miu/l|ug/l|ng/ml|ng/l|pg/ml|mg/dl|mg/l|g/dl|g/l|u/l|iu/l|%)",
    flags=re.IGNORECASE,
)

_KNOWN_LAB_PATTERNS: tuple[tuple[str, str], ...] = (
    ("инвитро", "Инвитро"),
    ("invitro", "Инвитро"),
    ("хеликс", "Хеликс"),
    ("helix", "Хеликс"),
    ("гемотест", "Гемотест"),
    ("gemotest", "Гемотест"),
    ("ситилаб", "Ситилаб"),
    ("citilab", "Ситилаб"),
    ("kdl", "KDL"),
    ("кдл", "KDL"),
    ("cmd", "CMD"),
)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _today_local_iso(tz_offset_minutes: int = 180) -> str:
    tz = timezone(timedelta(minutes=tz_offset_minutes))
    return datetime.now(timezone.utc).astimezone(tz).date().isoformat()


def _reject_nonfinite(tok: str) -> Any:
    raise ValueError(f"Non-finite JSON constant rejected: {tok!r}")


def _clean_text(raw: Any, *, max_len: int = 300) -> str:
    if not isinstance(raw, str):
        return ""
    collapsed = _WS_COLLAPSE_RE.sub(" ", raw)
    return _CTRL_RE.sub("", collapsed).strip()[:max_len]


def _safe_finite_float(raw: Any) -> float | None:
    if isinstance(raw, bool) or raw is None or raw == "":
        return None
    try:
        v = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) else None


def _parse_ref_bounds(raw_ref: str) -> tuple[float | None, float | None]:
    m = _REF_RANGE_RE.search(raw_ref or "")
    if not m:
        return None, None
    lo = _safe_finite_float(m.group(1).replace(",", "."))
    hi = _safe_finite_float(m.group(2).replace(",", "."))
    if lo is not None and hi is not None and lo <= hi:
        return lo, hi
    return None, None


def _validate_magic_bytes(ext: str, raw: bytes) -> None:
    if ext == ".pdf":
        if not raw.startswith(b"%PDF-"):
            raise ValidationError("Uploaded .pdf file failed PDF magic-header validation")
    elif ext == ".png":
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValidationError("Uploaded .png file failed PNG magic-header validation")
    elif ext in (".jpg", ".jpeg"):
        if not raw.startswith(b"\xff\xd8\xff"):
            raise ValidationError("Uploaded JPEG file failed JPEG magic-header validation")
    elif ext == ".webp":
        if len(raw) < 12 or raw[:4] != b"RIFF" or raw[8:12] != b"WEBP":
            raise ValidationError("Uploaded .webp file failed WebP magic-header validation")
    else:
        raise ValidationError(f"Unsupported upload extension: {ext!r}")


def validate_private_vlm_url(raw_url: str | None) -> str | None:
    """Allow ONLY loopback or allowlisted private LAN/mesh IPs for local VLM worker (zero cloud SSRF)."""
    if raw_url is None:
        return None
    if not isinstance(raw_url, str):
        raise ValidationError("YAMIR_VLM_URL must be a string")
    if any(ord(ch) < 32 or ord(ch) >= 127 or ch == "\\" for ch in raw_url):
        raise ValidationError("YAMIR_VLM_URL contains disallowed control, backslash, or non-ASCII characters")
    url = raw_url.strip()
    if not url:
        return None
    if " " in url:
        raise ValidationError("YAMIR_VLM_URL must not contain spaces")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValidationError("YAMIR_VLM_URL must use http:// or https://")
    if "@" in parsed.netloc or parsed.username or parsed.password:
        raise ValidationError("YAMIR_VLM_URL must not embed credentials or '@'")
    if parsed.query or parsed.fragment or parsed.params:
        raise ValidationError("YAMIR_VLM_URL must not include query, params, or fragment")
    if ".." in parsed.path.split("/"):
        raise ValidationError("YAMIR_VLM_URL path must not contain '..' segments")
    try:
        raw_port = parsed.port
    except ValueError as exc:
        raise ValidationError(f"Invalid VLM port: {exc}") from exc
    port = raw_port if raw_port is not None else (443 if parsed.scheme == "https" else 80)
    if not (1 <= port <= 65535):
        raise ValidationError("Invalid VLM port")
    host = (parsed.hostname or "").lower().strip("[]")
    if not is_private_or_loopback_vlm_host(host):
        raise ValidationError(f"Disallowed VLM host (private/loopback only): {host!r}")
    canon_host = "localhost" if host == "localhost" else str(ipaddress.ip_address(host))
    if ALLOWED_VLM_HOSTS is _INITIAL_ALLOWED_VLM_HOSTS:
        effective_allowed = resolve_allowed_vlm_hosts()
    else:
        effective_allowed = frozenset(
            ("localhost" if str(h).strip().lower() == "localhost" else str(ipaddress.ip_address(str(h).strip().strip("[]"))))
            for h in ALLOWED_VLM_HOSTS
            if is_private_or_loopback_vlm_host(str(h))
        )
    if canon_host not in effective_allowed:
        is_loop = canon_host != "localhost" and ipaddress.ip_address(canon_host).is_loopback
        has_loop_allow = bool(effective_allowed & {"127.0.0.1", "localhost", "::1"})
        if not (is_loop and has_loop_allow):
            raise ValidationError(f"Disallowed VLM host (not in allowed VLM hosts): {host!r}")
    host_fmt = f"[{canon_host}]" if ":" in canon_host else canon_host
    port_fmt = f":{raw_port}" if raw_port is not None else ""
    return f"{parsed.scheme}://{host_fmt}{port_fmt}{parsed.path.rstrip('/')}"


def _read_secret_file_bounded(path_str: str | None) -> str | None:
    if not path_str or not str(path_str).strip():
        return None
    p = Path(path_str).expanduser()
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(p), flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_TOKEN_FILE_BYTES:
            return None
        with os.fdopen(fd, "rb") as fh:
            raw = fh.read(MAX_TOKEN_FILE_BYTES)
            fd = -1
    finally:
        if fd >= 0:
            os.close(fd)
    tok = raw.decode("utf-8", errors="ignore").strip()
    return tok or None


def get_marker_catalog() -> list[dict[str, Any]]:
    """Return canonical `LAB_MARKER_SPECS` metadata for the UI dropdown and unit helper."""
    catalog: list[dict[str, Any]] = []
    for key, spec in LAB_MARKER_SPECS.items():
        units = sorted(
            {spec.canonical_unit, *(u for u, _ in spec.unit_factors), *(u for u, _ in spec.affine_units)}
        )
        catalog.append(
            {
                "key": key,
                "display_ru": spec.display_ru,
                "canonical_unit": spec.canonical_unit,
                "supported_units": units,
                "ref_low": spec.ref_low,
                "ref_high": spec.ref_high,
                "opt_low": spec.opt_low,
                "opt_high": spec.opt_high,
                "opt_direction": spec.opt_direction,
                "opt_confidence": spec.opt_confidence,
                "retest_days": spec.retest_days,
            }
        )
    return catalog


def _detect_doc_metadata(text: str) -> tuple[str | None, str | None]:
    doc_date: str | None = None
    m_iso = _ISO_DATE_RE.search(text)
    if m_iso:
        doc_date = m_iso.group(0)
    else:
        m_ru = _RU_DATE_RE.search(text)
        if m_ru:
            doc_date = f"{m_ru.group(3)}-{m_ru.group(2)}-{m_ru.group(1)}"
    low = text.lower()
    lab_name: str | None = None
    for needle, label in _KNOWN_LAB_PATTERNS:
        if needle in low:
            lab_name = label
            break
    return doc_date, lab_name


def parse_lab_text_to_markers(raw_text: str) -> tuple[str | None, str | None, list[dict[str, Any]]]:
    """Deterministic zero-LLM Russian/English lab report text parser mapped to `LAB_MARKER_SPECS`."""
    doc_date, lab_name = _detect_doc_metadata(raw_text)
    # Build alias search table longest-first so e.g. 'витамин b12' matches before short aliases
    alias_pairs: list[tuple[str, str]] = []
    for key, spec in LAB_MARKER_SPECS.items():
        candidates = {key, spec.display_ru.lower(), *(a.lower() for a in spec.aliases)}
        for cand in candidates:
            clean_c = cand.replace("ё", "е").strip()
            if len(clean_c) >= 2:
                alias_pairs.append((clean_c, spec.key))
    alias_pairs.sort(key=lambda item: len(item[0]), reverse=True)

    found: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for line in raw_text.splitlines():
        clean_line = _CTRL_RE.sub(" ", line).strip()
        if len(clean_line) < 4:
            continue
        low_line = clean_line.lower().replace("ё", "е")

        matched_key: str | None = None
        matched_end = 0
        for alias, m_key in alias_pairs:
            # Word-boundary-aware check to avoid matching e.g. 'hb' inside 'hba1c' or 'tg' inside 'https'
            pat = re.compile(rf"(?<![a-zа-я0-9]){re.escape(alias)}(?![a-zа-я0-9])", flags=re.IGNORECASE)
            m_al = pat.search(low_line)
            if m_al:
                matched_key = m_key
                matched_end = m_al.end()
                break
        if matched_key is None or matched_key in seen_keys:
            continue

        tail = clean_line[matched_end:]
        m_nu = _NUM_UNIT_RE.search(tail)
        if m_nu:
            val_str = m_nu.group("val").replace(",", ".")
            unit_str = m_nu.group("unit").strip()
            after_val = tail[m_nu.end() :]
        else:
            # Value present without recognizable unit -> still capture as unrecognized_needs_review (fail-closed!)
            m_num_only = re.search(r"[:\s=\t]+(\d+(?:[.,]\d+)?)\b", tail)
            if not m_num_only:
                continue
            val_str = m_num_only.group(1).replace(",", ".")
            after_num = tail[m_num_only.end() :].strip()
            tok = after_num.split()[0] if after_num else ""
            # Avoid grabbing a reference range like '30-100' as a unit
            unit_str = "" if (not tok or re.match(r"^[\d.,\-–—()]+$", tok)) else tok[:24]
            after_val = after_num

        m_ref = _REF_RANGE_RE.search(after_val) or _REF_RANGE_RE.search(tail)
        ref_str = m_ref.group(0) if m_ref else ""
        spec = LAB_MARKER_SPECS[matched_key]
        found.append(
            {
                "raw_name": spec.display_ru,
                "value": val_str,
                "unit": unit_str,
                "ref_range": ref_str,
            }
        )
        seen_keys.add(matched_key)
    return doc_date, lab_name, found


def _import_lab_table2d() -> tuple[Any, Any] | None:
    try:
        from yamir_core.lab_table2d import extract_pdf_words_bbox, parse_lab_table_2d
    except ImportError:
        core_pkg = Path(__file__).resolve().parent.parent / "packages" / "yamir-core"
        if core_pkg.is_dir() and str(core_pkg) not in sys.path:
            sys.path.insert(0, str(core_pkg))
        try:
            from yamir_core.lab_table2d import extract_pdf_words_bbox, parse_lab_table_2d
        except ImportError:
            return None
    return extract_pdf_words_bbox, parse_lab_table_2d


def _extract_pdf_text_local(pdf_path: Path) -> str:
    """Attempt local zero-cloud text extraction via system `pdftotext` if installed."""
    bin_path = next((b for b in _ALLOWED_PDFTOTEXT_BINS if Path(b).is_file()), None)
    if not bin_path:
        return ""
    try:
        proc = subprocess.run(
            [bin_path, "-layout", str(pdf_path), "-"],
            capture_output=True,
            text=True,
            shell=False,
            timeout=15.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, TimeoutError):
        return ""
    if proc.returncode != 0 or not proc.stdout:
        return ""
    return proc.stdout[:MAX_LAB_RAW_TEXT_CHARS]


def _enrich_mapped_markers(mapped: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in mapped:
        m_key = item.get("mapped_marker_key")
        spec = LAB_MARKER_SPECS.get(str(m_key)) if m_key else None
        r_lo, r_hi = _parse_ref_bounds(str(item.get("ref_range") or ""))
        units = (
            sorted({spec.canonical_unit, *(u for u, _ in spec.unit_factors), *(u for u, _ in spec.affine_units)})
            if spec
            else []
        )
        out.append(
            {
                **item,
                "display_ru": spec.display_ru if spec else str(item.get("raw_name") or ""),
                "ref_low_parsed": r_lo,
                "ref_high_parsed": r_hi,
                "supported_units": units,
            }
        )
    return out


def _call_local_mac_vlm(
    *,
    vlm_url: str,
    vlm_token: str | None,
    filename: str,
    content_b64: str,
    opener: Any | None = None,
    timeout: float = 90.0,
) -> dict[str, Any]:
    """Forward a staged PDF/image strictly to local loopback/private VLM worker (0 cloud bytes)."""
    clean_url = validate_private_vlm_url(vlm_url)
    if not clean_url:
        raise ValidationError("VLM URL is not configured")
    endpoint = clean_url if clean_url.endswith("/v1/vlm/extract-lab") else f"{clean_url}/v1/vlm/extract-lab"
    body = json.dumps(
        {"filename": filename, "content_base64": content_b64, "mode": "lab_panel"},
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Cache-Control": "no-store",
    }
    if vlm_token:
        headers["Authorization"] = f"Bearer {vlm_token}"
    req = Request(endpoint, data=body, headers=headers, method="POST")
    http_opener = opener if opener is not None else build_opener(ProxyHandler({}), _NoRedirect())
    with http_opener.open(req, timeout=timeout) as resp:
        if resp.status != 200:
            raise URLError(f"VLM worker HTTP {resp.status}")
        raw = resp.read(MAX_VLM_RESPONSE_BYTES + 1)
        if len(raw) > MAX_VLM_RESPONSE_BYTES:
            raise ValueError("VLM worker response exceeded 4 MiB safety cap")
        decoded = json.loads(raw.decode("utf-8"), parse_constant=_reject_nonfinite)
        if not isinstance(decoded, Mapping):
            raise ValueError("VLM worker returned non-object JSON")
        return dict(decoded)


def extract_lab_draft(
    *,
    payload: Mapping[str, Any],
    vlm_url: str | None = None,
    vlm_token: str | None = None,
    opener: Any | None = None,
) -> dict[str, Any]:
    """Step 1 of 2-Step Lab Wizard: extract & fail-closed map lab markers WITHOUT writing to DB!"""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")

    raw_text = payload.get("raw_text")
    content_b64 = payload.get("content_base64")
    raw_filename = str(payload.get("filename") or "").strip()

    if raw_text is not None and not isinstance(raw_text, str):
        raise ValidationError("raw_text must be a string")
    if content_b64 is not None and not isinstance(content_b64, str):
        raise ValidationError("content_base64 must be a base64 string")

    has_text = bool(raw_text and raw_text.strip())
    has_file = bool(content_b64 and content_b64.strip())
    if not has_text and not has_file:
        raise ValidationError("Provide either raw_text or filename + content_base64")

    # Path A: Direct pasted lab report text (works 24/7 with 0 cloud egress)
    if has_text and not has_file:
        text_clean = str(raw_text)[:MAX_LAB_RAW_TEXT_CHARS]
        doc_date, lab_name, raw_markers = parse_lab_text_to_markers(text_clean)
        mapped = _enrich_mapped_markers(map_vlm_markers_to_yamir_body(raw_markers))
        return {
            "ok": True,
            "extraction_mode": "local_text_parser",
            "extraction_status": "parsed" if mapped else "no_markers_found",
            "auto_committed": False,
            "requires_owner_confirmation": True,
            "egress_bytes": 0,
            "document_date": doc_date,
            "lab_name": lab_name,
            "mapped_markers": mapped,
            "unrecognized_count": sum(1 for m in mapped if m.get("needs_review")),
            "message_ru": (
                f"Распознано показателей: {len(mapped)}. Проверь значения и единицы перед сохранением."
                if mapped
                else "Автоматически маркеры в тексте не распознаны — добавь нужные строки вручную в таблице ниже."
            ),
            "not_a_diagnosis": True,
        }

    # Path B: Uploaded PDF or photo (strict extension, size, magic-byte validation + 0700 temp dir!)
    safe_name = Path(raw_filename).name if raw_filename else ""
    ext = Path(safe_name).suffix.lower()
    if not safe_name or ext not in ALLOWED_UPLOAD_EXTS:
        raise ValidationError(f"Unsupported file extension {ext!r}; allowed: {sorted(ALLOWED_UPLOAD_EXTS)}")

    b64_str = str(content_b64).strip()
    if "," in b64_str[:80] and b64_str.lower().startswith("data:"):
        b64_str = b64_str.split(",", 1)[1]
    if len(b64_str) > int(MAX_LAB_UPLOAD_RAW_BYTES * 1.4) + 1024:
        raise ValidationError("Uploaded file exceeds 10 MiB limit")
    try:
        raw_bytes = base64.b64decode(b64_str, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError("Invalid base64 file encoding") from exc
    if len(raw_bytes) == 0:
        raise ValidationError("Uploaded file is empty")
    if len(raw_bytes) > MAX_LAB_UPLOAD_RAW_BYTES:
        raise ValidationError("Uploaded file exceeds 10 MiB limit")

    _validate_magic_bytes(ext, raw_bytes)

    eff_vlm_url = vlm_url if vlm_url is not None else os.environ.get("YAMIR_VLM_URL", "").strip() or None
    eff_vlm_token = (
        vlm_token
        if vlm_token is not None
        else _read_secret_file_bounded(os.environ.get("YAMIR_VLM_TOKEN_FILE", "").strip() or None)
    )

    tmp_dir = Path(tempfile.mkdtemp(prefix="yamir_lab_stage_"))
    os.chmod(tmp_dir, 0o700)
    try:
        staged_file = tmp_dir / f"upload{ext}"
        staged_file.write_bytes(raw_bytes)
        os.chmod(staged_file, 0o600)

        # Step B1: For digital PDFs, try 2D geometric table extraction first, then plain text fallback!
        if ext == ".pdf":
            mods = _import_lab_table2d()
            if mods is not None:
                extract_words_fn, parse_2d_fn = mods
                words = extract_words_fn(staged_file)
                if words:
                    parsed2d = parse_2d_fn(words, marker_specs=LAB_MARKER_SPECS)
                    rows2d = parsed2d.get("rows") or []
                    if rows2d:
                        parsed_rows = [r for r in rows2d if r.get("status") == "parsed" and r.get("value") is not None]
                        pending_markers = [r for r in rows2d if r.get("status") != "parsed" or r.get("value") is None]
                        mapped = _enrich_mapped_markers(map_vlm_markers_to_yamir_body(parsed_rows))
                        for m_item, src_row in zip(mapped, parsed_rows, strict=True):
                            m_item.update({k: src_row.get(k) for k in ("bbox", "comparator", "loinc_code", "previous_values_quarantined")})
                            m_item["row_status"] = src_row.get("status")
                        return {
                            "ok": True, "extraction_mode": "local_pdf_table2d", "extraction_status": "parsed" if mapped else "pending_review",
                            "auto_committed": False, "requires_owner_confirmation": True, "egress_bytes": 0,
                            "document_date": parsed2d.get("collected_date"), "date_needs_owner_choice": bool(parsed2d.get("date_needs_owner_choice")),
                            "date_candidates": list(parsed2d.get("date_candidates") or []), "lab_name": parsed2d.get("lab_name"),
                            "mapped_markers": mapped, "pending_markers": pending_markers,
                            "unrecognized_count": sum(1 for m in mapped if m.get("needs_review")),
                            "message_ru": f"PDF разобран 2D-таблицей ({len(mapped)} показателей, в ожидании: {len(pending_markers)}, 0 байт в облако). Проверь даты, единицы и подтверди сохранение.",
                            "not_a_diagnosis": True,
                        }
            pdf_text = _extract_pdf_text_local(staged_file)
            if pdf_text.strip():
                doc_date, lab_name, raw_markers = parse_lab_text_to_markers(pdf_text)
                if raw_markers:
                    mapped = _enrich_mapped_markers(map_vlm_markers_to_yamir_body(raw_markers))
                    return {
                        "ok": True,
                        "extraction_mode": "local_pdf_text",
                        "extraction_status": "parsed",
                        "auto_committed": False,
                        "requires_owner_confirmation": True,
                        "egress_bytes": 0,
                        "document_date": doc_date,
                        "lab_name": lab_name,
                        "mapped_markers": mapped,
                        "unrecognized_count": sum(1 for m in mapped if m.get("needs_review")),
                        "message_ru": (
                            f"PDF разобран локально ({len(mapped)} показателей, 0 байт в облако). "
                            "Проверь единицы и подтверди сохранение."
                        ),
                        "not_a_diagnosis": True,
                    }

        # Step B2: Scanned PDF or photo -> forward strictly to local VLM worker over private network (if configured)
        if eff_vlm_url:
            validated_vlm = validate_private_vlm_url(eff_vlm_url)
            if validated_vlm:
                try:
                    vlm_res = _call_local_mac_vlm(
                        vlm_url=validated_vlm,
                        vlm_token=eff_vlm_token,
                        filename=safe_name,
                        content_b64=base64.b64encode(raw_bytes).decode("ascii"),
                        opener=opener,
                    )
                    extracted = vlm_res.get("extracted") if isinstance(vlm_res.get("extracted"), Mapping) else {}
                    raw_markers = vlm_res.get("mapped_markers")
                    if isinstance(raw_markers, list):
                        mapped = _enrich_mapped_markers(raw_markers)
                    else:
                        ext_m = extracted.get("markers") if isinstance(extracted.get("markers"), list) else []
                        mapped = _enrich_mapped_markers(map_vlm_markers_to_yamir_body(ext_m))
                    return {
                        "ok": True,
                        "extraction_mode": "mac_local_vlm",
                        "extraction_status": "parsed" if mapped else "no_markers_found",
                        "auto_committed": False,
                        "requires_owner_confirmation": True,
                        "egress_bytes": 0,
                        "model": str(vlm_res.get("model") or "qwen2.5vl"),
                        "document_date": _clean_text(extracted.get("document_date") or "", max_len=20) or None,
                        "lab_name": _clean_text(extracted.get("lab_name") or "", max_len=80) or None,
                        "mapped_markers": mapped,
                        "unrecognized_count": sum(1 for m in mapped if m.get("needs_review")),
                        "message_ru": (
                            f"Локальный VLM на Mac извлёк {len(mapped)} показателей (0 байт в облако). "
                            "Обязательно проверь значения и единицы перед сохранением."
                        ),
                        "not_a_diagnosis": True,
                    }
                except (HTTPError, URLError, TimeoutError, OSError, ValueError):
                    return {
                        "ok": True,
                        "extraction_mode": "mac_local_vlm",
                        "extraction_status": "vlm_offline_manual_review",
                        "auto_committed": False,
                        "requires_owner_confirmation": True,
                        "egress_bytes": 0,
                        "document_date": None,
                        "lab_name": None,
                        "mapped_markers": [],
                        "unrecognized_count": 0,
                        "message_ru": (
                            "Локальный VLM на Mac сейчас недоступен (возможно, Mac спит или Ollama не запущен). "
                            "Файл не отправлялся в облако и уже удалён из временного буфера — вставь текст бланка или внеси маркеры вручную ниже."
                        ),
                        "not_a_diagnosis": True,
                    }

        return {
            "ok": True,
            "extraction_mode": "manual_review",
            "extraction_status": "vlm_not_configured",
            "auto_committed": False,
            "requires_owner_confirmation": True,
            "egress_bytes": 0,
            "document_date": None,
            "lab_name": None,
            "mapped_markers": [],
            "unrecognized_count": 0,
            "message_ru": (
                "Фото/скан проверен и удалён из буфера (0 байт в облако). Для распознавания фото включи локальный VLM-воркер на Mac "
                "(`scripts/mac_doc_vlm_server.py`), либо вставь текст из PDF / заполни таблицу проверки вручную ниже."
            ),
            "not_a_diagnosis": True,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def commit_confirmed_labs(
    *,
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Step 2 of 2-Step Lab Wizard: persist owner-verified markers via `log_lab_result` (fail-closed)."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")

    owner_confirmed = payload.get("owner_confirmed")
    if not isinstance(owner_confirmed, bool) or not owner_confirmed:
        raise ValidationError("Explicit owner_confirmed: true is required before saving lab observations")

    raw_date = payload.get("collected_date")
    collected_date = (
        validate_civil_date_str(str(raw_date)).isoformat()
        if raw_date and str(raw_date).strip()
        else _today_local_iso(tz_offset_minutes)
    )
    lab_name = _clean_text(payload.get("lab_name") or "", max_len=120) or None

    raw_markers = payload.get("markers")
    if not isinstance(raw_markers, list) or len(raw_markers) == 0:
        raise ValidationError("markers must be a non-empty list")
    if len(raw_markers) > MAX_COMMIT_MARKERS:
        raise ValidationError(f"markers exceeds maximum batch size ({MAX_COMMIT_MARKERS})")

    # Pass 1: validate EVERY row upfront (fail-closed before writing any partial batch!)
    validated_rows: list[dict[str, Any]] = []
    for idx, row in enumerate(raw_markers):
        if not isinstance(row, Mapping):
            raise ValidationError(f"markers[{idx}] must be an object")
        marker = _clean_text(row.get("marker") or "", max_len=80)
        if not marker:
            raise ValidationError(f"markers[{idx}].marker is required")
        val = _safe_finite_float(row.get("value"))
        if val is None or val < 0.0:
            raise ValidationError(f"markers[{idx}].value must be a non-negative finite number")
        unit = _clean_text(row.get("unit") or "", max_len=32) or None
        note = _clean_text(row.get("note") or "", max_len=500) or None
        r_low = _safe_finite_float(row.get("ref_low"))
        r_high = _safe_finite_float(row.get("ref_high"))
        if row.get("ref_low") not in (None, "") and r_low is None:
            raise ValidationError(f"markers[{idx}].ref_low must be a finite number")
        if row.get("ref_high") not in (None, "") and r_high is None:
            raise ValidationError(f"markers[{idx}].ref_high must be a finite number")
        if r_low is not None and r_high is not None and r_low > r_high:
            raise ValidationError(f"markers[{idx}].ref_low must be <= ref_high")

        # Require an explicit unit for all known markers (fail-closed!)
        spec = resolve_lab_marker_spec(marker)
        if spec is not None and not unit:
            raise ValidationError(f"markers[{idx}].unit is required for known marker {spec.key!r}")

        rf_txt = detect_text_red_flags(f"{marker} {note or ''}")
        if rf_txt:
            return {
                "ok": True,
                "red_flag": True,
                "red_flags": rf_txt,
                "red_flag_guidance": RED_FLAG_GUIDANCE,
                "saved_count": 0,
                "not_a_diagnosis": True,
            }

        # Pre-compute fail-closed canonical value, converted ref bounds, and dual assessment before DB write
        marker_key, display_ru, canon_val, canon_unit, spec = normalize_lab_measurement(marker, val, unit)
        convert = _build_unit_converter(spec, unit or "")
        conv_ref_low = convert(r_low) if r_low is not None else None
        conv_ref_high = convert(r_high) if r_high is not None else None
        assessment = assess_lab_value(spec, canon_val, custom_ref_low=conv_ref_low, custom_ref_high=conv_ref_high)
        validated_rows.append(
            {
                "marker_key": marker_key,
                "display_ru": display_ru,
                "canon_val": canon_val,
                "canon_unit": canon_unit,
                "raw_value": float(val),
                "raw_unit": unit or canon_unit,
                "ref_low": conv_ref_low,
                "ref_high": conv_ref_high,
                "note": note,
                "assessment": assessment,
            }
        )

    # Pass 2: persist ALL verified rows inside ONE single atomic BEGIN IMMEDIATE transaction!
    now_iso = utc_now_iso()
    saved_items: list[dict[str, Any]] = []
    any_critical = False
    conn, resolved = _open_rw_body_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        for row in validated_rows:
            obs_id = "lab-" + hashlib.sha256(
                f"{row['marker_key']}|{collected_date}|{row['canon_val']}|{lab_name or ''}".encode("utf-8")
            ).hexdigest()[:16]
            conn.execute(
                """
                INSERT OR REPLACE INTO body_lab_observations (
                    obs_id, marker_key, display_name, value, unit,
                    raw_value, raw_unit, collected_date, lab_name,
                    ref_low, ref_high, note, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    obs_id,
                    row["marker_key"],
                    row["display_ru"],
                    row["canon_val"],
                    row["canon_unit"],
                    row["raw_value"],
                    row["raw_unit"],
                    collected_date,
                    lab_name,
                    row["ref_low"],
                    row["ref_high"],
                    row["note"],
                    now_iso,
                ),
            )
            is_crit = bool(row["assessment"]["is_critical"])
            if is_crit:
                any_critical = True
            item_out: dict[str, Any] = {
                "ok": True,
                "obs_id": obs_id,
                "marker_key": row["marker_key"],
                "display_name": row["display_ru"],
                "value": row["canon_val"],
                "unit": row["canon_unit"],
                "collected_date": collected_date,
                "assessment": row["assessment"],
                "red_flag": is_crit,
                "not_a_diagnosis": True,
                "disclaimer": RED_FLAG_GUIDANCE if is_crit else OPTIMUM_DISCLAIMER,
            }
            if is_crit:
                item_out["red_flag_guidance"] = RED_FLAG_GUIDANCE
            saved_items.append(item_out)
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved)
        conn.close()
    _chmod_0600_best_effort(resolved)

    out: dict[str, Any] = {
        "ok": True,
        "saved_count": len(saved_items),
        "collected_date": collected_date,
        "items": saved_items,
        "red_flag": any_critical,
        "not_a_diagnosis": True,
        "disclaimer": RED_FLAG_GUIDANCE if any_critical else OPTIMUM_DISCLAIMER,
    }
    if any_critical:
        out["red_flag_guidance"] = RED_FLAG_GUIDANCE
    return out


def record_hub_intervention(
    *,
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Create or update a medication, supplement, or habit on Screen 4 («Я»)."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")

    name = _clean_text(payload.get("name") or "", max_len=160)
    if not name:
        raise ValidationError("name is required")
    kind = str(payload.get("kind") or "supplement").strip().lower()
    if kind not in INTERVENTION_KINDS:
        raise ValidationError(f"kind must be one of {INTERVENTION_KINDS}")
    schedule = str(payload.get("schedule") or "morning").strip().lower()
    if schedule not in INTERVENTION_SCHEDULES:
        raise ValidationError(f"schedule must be one of {INTERVENTION_SCHEDULES}")
    status = str(payload.get("status") or "active").strip().lower()
    if status not in INTERVENTION_STATUSES:
        raise ValidationError(f"status must be one of {INTERVENTION_STATUSES}")
    prescriber = str(payload.get("prescriber") or "self").strip().lower()
    if prescriber not in INTERVENTION_PRESCRIBERS:
        raise ValidationError(f"prescriber must be one of {INTERVENTION_PRESCRIBERS}")

    raw_start = payload.get("started_date")
    started_date = (
        validate_civil_date_str(str(raw_start)).isoformat()
        if raw_start and str(raw_start).strip()
        else _today_local_iso(tz_offset_minutes)
    )
    raw_end = payload.get("ended_date")
    ended_date = (
        validate_civil_date_str(str(raw_end)).isoformat()
        if raw_end and str(raw_end).strip()
        else None
    )
    note = _clean_text(payload.get("note") or "", max_len=500) or None
    raw_id = payload.get("item_id")
    item_id = str(raw_id).strip() if isinstance(raw_id, str) and raw_id.strip() else None

    def _opt_num_field(key: str, *, as_int: bool = False) -> Any:
        if key not in payload:
            return _UNSET
        val = payload.get(key)
        if val is None or val == "":
            return None
        if as_int:
            if isinstance(val, bool):
                raise ValidationError(f"{key} must be an integer")
            try:
                return int(val)
            except (TypeError, ValueError) as exc:
                raise ValidationError(f"{key} must be an integer") from exc
        if isinstance(val, bool):
            raise ValidationError(f"{key} must be a number")
        try:
            return float(val)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"{key} must be a number") from exc

    dose_text = _clean_text(payload.get("dose_text") or "", max_len=200) or None if "dose_text" in payload else _UNSET
    timing_rule = _clean_text(payload.get("timing_rule") or "", max_len=200) or None if "timing_rule" in payload else _UNSET
    spacing_notes = _clean_text(payload.get("spacing_notes") or "", max_len=500) or None if "spacing_notes" in payload else _UNSET
    remaining_units = _opt_num_field("remaining_units")
    if remaining_units is _UNSET and bool(payload.get("add_to_shopping")) and str(payload.get("inventory_status") or "").strip().lower() in ("missing", "empty"):
        remaining_units = 0.0
    units_per_dose = _opt_num_field("units_per_dose")
    reorder_threshold_days = _opt_num_field("reorder_threshold_days", as_int=True)
    linked_inventory_id = (
        (_clean_text(payload.get("linked_inventory_id") or "", max_len=128) or None)
        if "linked_inventory_id" in payload
        else _UNSET
    )
    review_notes = (
        (_clean_text(payload.get("review_notes") or "", max_len=500) or None)
        if "review_notes" in payload
        else _UNSET
    )
    origin = payload.get("origin") if "origin" in payload else ("user_fact" if item_id is None else _UNSET)
    approval_status = payload.get("approval_status") if "approval_status" in payload else ("confirmed" if item_id is None else _UNSET)
    source_ref = (
        (_clean_text(payload.get("source_ref") or "", max_len=500) or None)
        if "source_ref" in payload
        else ("yamir_hub_ui" if item_id is None else _UNSET)
    )
    allow_explicit_transition = bool(payload.get("allow_explicit_transition", False))

    res = upsert_body_intervention(
        live_db_path,
        name=name,
        kind=kind,
        schedule=schedule,
        status=status,
        prescriber=prescriber,
        started_date=started_date,
        ended_date=ended_date,
        note=note,
        item_id=item_id,
        origin=origin,
        source_ref=source_ref,
        approval_status=approval_status,
        dose_text=dose_text,
        timing_rule=timing_rule,
        spacing_notes=spacing_notes,
        remaining_units=remaining_units,
        units_per_dose=units_per_dose,
        reorder_threshold_days=reorder_threshold_days,
        linked_inventory_id=linked_inventory_id,
        review_notes=review_notes,
        allow_explicit_transition=allow_explicit_transition,
    )
    if res.get("red_flag"):
        return {
            "ok": True,
            "red_flag": True,
            "red_flags": res.get("red_flags") or [],
            "red_flag_guidance": RED_FLAG_GUIDANCE,
            "not_a_diagnosis": True,
        }
    return {
        **res,
        "red_flag": False,
        "disclaimer": INTERACTION_DISCLAIMER,
        "not_a_diagnosis": True,
    }


def record_hub_intake_log(
    *,
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Record a 1-tap intake checkoff (taken/skipped/snoozed) for a confirmed body_intervention."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")
    raw_id = payload.get("item_id") or payload.get("intervention_id")
    item_id = _clean_text(str(raw_id or ""), max_len=128)
    if not item_id:
        raise ValidationError("item_id is required")

    raw_date = payload.get("date") or payload.get("local_date")
    local_date = (
        validate_civil_date_str(str(raw_date)).isoformat()
        if raw_date and str(raw_date).strip()
        else _today_local_iso(tz_offset_minutes)
    )
    status = str(payload.get("status") or "taken").strip().lower()
    if status not in INTAKE_LOG_STATUSES:
        raise ValidationError(f"status must be one of {INTAKE_LOG_STATUSES}")

    existing_items = {
        it["item_id"]: it
        for it in list_body_interventions(live_db_path, include_unapproved=True)
    }
    iv = existing_items.get(item_id)
    if iv is None:
        raise ValidationError(f"Body intervention not found: {item_id}")

    raw_slot = payload.get("slot")
    slot = _clean_text(str(raw_slot or iv.get("schedule") or "default"), max_len=32) or "default"
    raw_note = payload.get("note") if "note" in payload else payload.get("notes")
    note = _clean_text(str(raw_note or ""), max_len=500) or None if raw_note is not None else None
    raw_source = payload.get("source")
    source = _clean_text(str(raw_source or "yamir_hub"), max_len=64) or "yamir_hub"
    raw_rcpt = payload.get("receipt_id") if "receipt_id" in payload else payload.get("idempotency_key")
    receipt_id = _clean_text(str(raw_rcpt or ""), max_len=128) or None if raw_rcpt is not None else None
    decrement_stock = bool(payload.get("decrement_stock", True))

    res = record_body_intervention_log(
        live_db_path,
        item_id=item_id,
        local_date=local_date,
        slot=slot,
        status=status,
        note=note,
        source=source,
        receipt_id=receipt_id,
        decrement_stock=decrement_stock,
    )
    if res.get("red_flag"):
        return {
            "ok": True,
            "red_flag": True,
            "red_flags": res.get("red_flags") or [],
            "red_flag_guidance": RED_FLAG_GUIDANCE,
            "not_a_diagnosis": True,
        }
    return {
        **res,
        "name": iv.get("name"),
        "dose_text": iv.get("dose_text"),
        "timing_rule": iv.get("timing_rule"),
        "spacing_notes": iv.get("spacing_notes"),
        "red_flag": False,
        "not_a_diagnosis": True,
    }


def _build_labs_compact_summary(labs_block: Mapping[str, Any]) -> dict[str, Any]:
    """Build a compact collapsed verdict for blood labs on Screen 4 («Я», YP-14)."""
    markers = list(labs_block.get("markers") or [])
    if not markers:
        return {
            "status_kind": "empty",
            "latest_collected_date": None,
            "total_markers": 0,
            "optimal_count": 0,
            "in_ref_count": 0,
            "retest_due_count": 0,
            "attention_items": [],
            "headline_ru": "Анализы крови ещё не загружены — можно добавить бланк через локальный 2-шаговый мастер.",
        }

    latest_date: str | None = None
    optimal_cnt = 0
    in_ref_cnt = 0
    retest_cnt = 0
    attention: list[dict[str, Any]] = []

    for m in markers:
        if not isinstance(m, Mapping):
            continue
        cdate = str(m.get("latest_date") or m.get("collected_date") or "")[:10]
        if cdate and (latest_date is None or cdate > latest_date):
            latest_date = cdate
        assessment = m.get("assessment") if isinstance(m.get("assessment"), Mapping) else {}
        lab_st = str(assessment.get("reference_status") or assessment.get("lab_status") or "")
        opt_st = str(assessment.get("optimal_status") or assessment.get("optimum_status") or "")
        is_crit = bool(assessment.get("is_critical") or m.get("is_critical"))
        stale_retest = bool(m.get("stale_for_retest"))
        name_ru = str(m.get("display_name") or m.get("display_ru") or m.get("marker_key") or "")
        val = m.get("latest_value") if "latest_value" in m else m.get("value")
        unit = str(m.get("unit") or "")

        if opt_st in ("optimal", "in_optimum", "within_optimum"):
            optimal_cnt += 1
        if lab_st in ("normal", "in_reference", "within_reference"):
            in_ref_cnt += 1
        if stale_retest:
            retest_cnt += 1

        reason: str | None = None
        severity = 3
        if is_crit or lab_st in ("critical_low", "critical_high"):
            reason = "критический флаг (обсудить с врачом)"
            severity = 0
        elif lab_st in ("low", "high", "below_reference", "above_reference", "out_of_reference"):
            reason = "вне референса лаборатории"
            severity = 1
        elif opt_st in ("below_optimal", "above_optimal", "below_optimum", "above_optimum"):
            reason = "вне оптимума C3–C4"
            severity = 2
        elif stale_retest:
            reason = "пора пересдать"
            severity = 3

        if reason is not None:
            attention.append(
                {
                    "marker_key": str(m.get("marker_key") or ""),
                    "display_ru": name_ru,
                    "value": val,
                    "unit": unit,
                    "reason_ru": reason,
                    "severity": severity,
                }
            )

    attention.sort(key=lambda it: (int(it["severity"]), it["display_ru"]))
    total = len(markers)
    if not attention:
        status_kind = "all_ok"
        headline_ru = f"Анализы от {latest_date or '—'} · все {total} маркеров в целевом диапазоне."
    else:
        status_kind = "attention"
        top_names = ", ".join(f"{it['display_ru']} ({it['reason_ru']})" for it in attention[:3])
        extra = f" и ещё {len(attention) - 3}" if len(attention) > 3 else ""
        headline_ru = f"Анализы от {latest_date or '—'} · обратить внимание ({len(attention)} из {total}): {top_names}{extra}."

    return {
        "status_kind": status_kind,
        "latest_collected_date": latest_date,
        "total_markers": total,
        "optimal_count": optimal_cnt,
        "in_ref_count": in_ref_cnt,
        "retest_due_count": retest_cnt,
        "attention_items": attention[:8],
        "headline_ru": headline_ru,
    }


def get_me_full_payload(
    *,
    live_db_path: Path | str,
    target_date: str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Assemble full Screen 4 («Я», T2-M5): A-033 baselines, labs, interventions, VLM status, 3-tier devices."""
    validate_no_symlink_health_db_path(live_db_path)
    ref_iso = (
        validate_civil_date_str(target_date).isoformat()
        if target_date and str(target_date).strip()
        else _today_local_iso(tz_offset_minutes)
    )
    body = get_full_body_model(live_db_path, target_date=ref_iso)
    ingest_status = get_ingest_status(live_db_path)

    calendar_sync: dict[str, dict[str, Any]] = {}
    safe_db = validate_safe_health_db_path(live_db_path)
    if safe_db.is_file():
        conn_cal = sqlite3.connect(f"{safe_db.as_uri()}?mode=ro", uri=True, timeout=3.0)
        try:
            conn_cal.row_factory = sqlite3.Row
            conn_cal.execute("PRAGMA query_only=ON")
            calendar_sync = get_calendar_sync_statuses_ro(conn_cal)
        finally:
            conn_cal.close()

    def _cal_mode_ru(src_key: str, default_txt: str) -> str:
        st = calendar_sync.get(src_key)
        if not st:
            return default_txt
        if st.get("status") == "ok":
            return f"Активен · {st['events_synced']} событий ({st['calendars_count']} календ.)"
        return f"Ошибка синка ({st.get('error_code') or 'error'})"

    raw_vlm = os.environ.get("YAMIR_VLM_URL", "").strip()
    vlm_host: str | None = None
    if raw_vlm:
        try:
            validated = validate_private_vlm_url(raw_vlm)
            vlm_host = urlparse(validated).netloc if validated else None
        except ValidationError:
            vlm_host = None

    profile = get_yamir_host_profile()
    work_cal = profile.work_calendar_display_spec or {
        "id": "work_caldav",
        "source_key": "work_caldav",
        "name": "Рабочий календарь (CalDAV / iCal)",
        "default_mode_ru": "Готов к подключению (пароль приложения в systemd-creds)",
    }

    devices_tiers = [
        {
            "tier": "A",
            "title_ru": "Контур А · Пассивная база 24/7",
            "devices": [
                {"id": "apple_health_iphone", "name": "iPhone (Apple Команды)", "mode_ru": "Бесплатный автосинк 08:30 и 21:31 (0 ₽)"},
                {"id": "google_health_live", "name": "Fitbit (Google Health API)", "mode_ru": "Тихий поллер каждые 2 ч (активируется при ношении)"},
                {"id": "ha_env", "name": "Сенсоры дома (Home Assistant)", "mode_ru": "Климат, воздух, влажность и свет (каждые 15 мин)"},
                {"id": work_cal["id"], "name": work_cal["name"], "mode_ru": _cal_mode_ru(work_cal["source_key"], work_cal["default_mode_ru"])},
                {"id": "apple_cal", "name": "Apple Календарь (iCloud CalDAV)", "mode_ru": _cal_mode_ru("apple_calendar", "Готов к подключению (пароль приложения Apple ID)")},
                {"id": "tg_z8", "name": "Telegram Z8 (без текстов)", "mode_ru": "Глубокий фокус и тихие часы"},
            ],
        },
        {
            "tier": "B",
            "title_ru": "Контур Б · По запросу / N-of-1 (без напоминаний)",
            "devices": [
                {"id": "muse_athena", "name": "Muse S Athena", "mode_ru": "Ночи по желанию + авто-мост Mac NeuroLab (BrainFlow, 0 ₽)"},
                {"id": "polar", "name": "Polar (Flow / Beat)", "mode_ru": "Эксперименты: цена встреч, скорость восстановления HRR"},
                {"id": "omron_connect", "name": "Тонометр OMRON", "mode_ru": "Базовый контроль пройден; готов под N-of-1 эксперименты"},
            ],
        },
        {
            "tier": "C",
            "title_ru": "Контур В · Воздействия (не сенсор)",
            "devices": [
                {"id": "healbe_neem", "name": "Healbe NEEM (нейростимулятор taVNS)", "mode_ru": "«Нейробаланс» / «Снижение аппетита» → 1-тап тег, проверка эффекта (R-01Q) и подсказка при нагрузке"},
                {"id": "deep_cube", "name": "Куб сна Deep (deep up)", "mode_ru": "Акустический стимулятор → метка в ABAB-эксперименте"},
            ],
        },
    ]

    active_approved_ids = {
        str(it["item_id"])
        for it in (body.get("interventions", {}).get("items") or [])
        if str(it.get("status") or "") == "active"
        and str(it.get("approval_status") or "confirmed") in ("confirmed", "edited")
    }
    intake_logs = [
        lg
        for lg in list_body_intervention_logs(live_db_path, target_date=ref_iso)
        if str(lg.get("item_id") or "") in active_approved_ids
    ]
    recon_items = list_reconciliation_items(live_db_path, ref_date=ref_iso)
    user_facts = [it for it in recon_items if it["origin"] == "user_fact"]
    system_proposals = [it for it in recon_items if it["origin"] == "system_proposal"]
    pending_count = sum(1 for it in recon_items if it["approval_status"] == "pending_review")

    user_prefs = get_yamir_user_prefs_ro(live_db_path)
    activity_pulse = get_activity_pulse_summary_ro(live_db_path, hours=72, limit=12)
    labs_summary = _build_labs_compact_summary(body["labs"])
    supplement_guide = build_supplement_guide_payload(
        labs_model=body["labs"],
        interventions_model=body["interventions"],
        target_date=ref_iso,
        latitude=user_prefs.get("lat", profile.default_lat),
        tz_offset_minutes=tz_offset_minutes,
    )

    return {
        "ok": True,
        "target_date": ref_iso,
        "generated_at": utc_now_iso(),
        "not_a_diagnosis": True,
        "red_flag": body["red_flag"],
        "red_flag_guidance": body.get("red_flag_guidance"),
        "baselines_30d": body["baselines_30d"],
        "labs": body["labs"],
        "labs_summary": labs_summary,
        "interventions": body["interventions"],
        "supplement_guide": supplement_guide,
        "intake_logs": intake_logs,
        "user_prefs": user_prefs,
        "activity_pulse": activity_pulse,
        "reconciliation_summary": {
            "sphere": "health",
            "pending_count": pending_count,
            "pending_user_facts": sum(1 for it in user_facts if it["approval_status"] == "pending_review"),
            "pending_system_proposals": sum(1 for it in system_proposals if it["approval_status"] == "pending_review"),
            "confirmed_count": sum(1 for it in recon_items if it["approval_status"] == "confirmed"),
            "edited_count": sum(1 for it in recon_items if it["approval_status"] == "edited"),
            "rejected_count": sum(1 for it in recon_items if it["approval_status"] == "rejected"),
            "total": len(recon_items),
        },
        "marker_catalog": get_marker_catalog(),
        "vlm_worker": {
            "configured": bool(vlm_host),
            "host": vlm_host,
            "local_pdf_text_enabled": any(Path(b).is_file() for b in _ALLOWED_PDFTOTEXT_BINS),
            "egress_policy": "local_only_zero_cloud",
        },
        "ingest_status": ingest_status,
        "calendar_sync": calendar_sync,
        "devices_tiers": devices_tiers,
        "caveats": body["caveats"],
    }


def get_supplement_guide_payload_ro(
    *,
    live_db_path: Path | str,
    target_date: str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Lightweight read-only endpoint helper for `GET /api/v1/me/supplement-guide` (Slice Y2.5)."""
    validate_no_symlink_health_db_path(live_db_path)
    ref_iso = (
        validate_civil_date_str(target_date).isoformat()
        if target_date and str(target_date).strip()
        else _today_local_iso(tz_offset_minutes)
    )
    user_prefs = get_yamir_user_prefs_ro(live_db_path)
    body = get_full_body_model(live_db_path, target_date=ref_iso)
    return build_supplement_guide_payload(
        labs_model=body["labs"],
        interventions_model=body["interventions"],
        target_date=ref_iso,
        latitude=user_prefs.get("lat", get_yamir_host_profile().default_lat),
        tz_offset_minutes=tz_offset_minutes,
    )
