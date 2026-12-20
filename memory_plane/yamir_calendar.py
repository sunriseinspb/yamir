"""Pure-stdlib Read-Only Calendar Engine for YAMIR Hub (Track 2, T2-M7).

Supports Apple and standard work calendars.

Security & privacy invariants (Fail-Closed):
- Strictly read-only HTTP methods (`PROPFIND`, `REPORT`, `GET`, `OPTIONS`); NEVER mutates upstream calendars.
- Strictly HTTPS with DNS-resolved SSRF blocking (rejects loopback/private/link-local/CGNAT/reserved IPs)
  unless `allow_loopback_test=True` for unit tests.
- Strict same-origin / Apple-CalDAV redirect pinning (never forwards credentials across origins).
- XXE protection (`<!DOCTYPE` / `<!ENTITY` rejected before XML parsing) and strict response byte caps.
- Full meeting details (`title`, `description`, `location`, `organizer`, `attendees`, `participation_status`)
  are stored strictly locally in `health_live.db` (`0600`) for owner-only YAMIR Hub (`Сегодня` / `Линия`).
  External MCP summaries (`yamir_get_timeline_summary`), open channels, and MIT core receive ONLY numeric counts.
- Zero secrets, passwords, or private ICS URLs ever written to logs, error messages, or sync status tables.
"""

from __future__ import annotations

import base64
from calendar import monthrange
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import ssl
import stat
from typing import Any, Callable, Final, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .muse_tracker import _ensure_private_dir
from .types import MemoryPlaneError, ValidationError, utc_now_iso
from .yamir_ingest import _chmod_0600_best_effort
from .yamir_probe import validate_safe_health_db_path

CALENDAR_SOURCES: Final[frozenset[str]] = frozenset({"apple_calendar", "work_caldav"})
READ_ONLY_DAV_METHODS: Final[frozenset[str]] = frozenset({"PROPFIND", "REPORT", "GET", "OPTIONS"})
DEFAULT_ICLOUD_CALDAV_URL: Final[str] = "https://caldav.icloud.com/"
DEFAULT_TIMEOUT_SECONDS: Final[float] = 15.0
MAX_CALDAV_RESPONSE_BYTES: Final[int] = 4 * 1024 * 1024
MAX_ICS_RESPONSE_BYTES: Final[int] = 10 * 1024 * 1024
MAX_REDIRECTS: Final[int] = 3
MAX_CALENDARS_PER_ACCOUNT: Final[int] = 20
MAX_ATTENDEES_PER_EVENT: Final[int] = 40
MAX_RRULE_STEPS: Final[int] = 4000
MAX_TITLE_CHARS: Final[int] = 200
MAX_DESCRIPTION_CHARS: Final[int] = 1200
MAX_LOCATION_CHARS: Final[int] = 240
MAX_ORGANIZER_CHARS: Final[int] = 160
MAX_CRED_FILE_BYTES: Final[int] = 4096

_DAV_NS = "DAV:"
_CALDAV_NS = "urn:ietf:params:xml:ns:caldav"
_ICLOUD_HOST_RE = re.compile(r"^(?:caldav|p[0-9]{1,6}-caldav)\.icloud\.com$")
_XML_UNSAFE_DECL_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", flags=re.IGNORECASE)
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HTML_BR_RE = re.compile(r"<\s*(?:br|/p|/div|/li)\s*/?\s*>", flags=re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_DT_BASIC_RE = re.compile(r"^(\d{8})(?:T(\d{2})(\d{2})(\d{2})(Z?))?$")
_DURATION_RE = re.compile(
    r"^([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$"
)
_WEEKDAY_MAP: Final[dict[str, int]] = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
_BYDAY_TOK_RE = re.compile(r"^([+-]?\d+)?(MO|TU|WE|TH|FR|SA|SU)$")
_TZID_ALIASES: Final[dict[str, str]] = {
    "russian standard time": "Europe/Moscow",
    "moscow standard time": "Europe/Moscow",
    "msk": "Europe/Moscow",
    "utc+03:00": "Europe/Moscow",
    "gmt+03:00": "Europe/Moscow",
    "utc": "UTC",
    "gmt": "UTC",
    "etc/gmt-3": "Europe/Moscow",
    "europe/moscow": "Europe/Moscow",
    "europe/minsk": "Europe/Minsk",
    "europe/samara": "Europe/Samara",
    "asia/yekaterinburg": "Asia/Yekaterinburg",
}
_MEETING_HINT_RE = re.compile(
    r"(?:встреч|созвон|синк|sync|1[:\-]1|план[её]рк|комитет|демо|стендап|standup|интервью|совещ|разбор|ревью|review|call|meeting)",
    re.IGNORECASE,
)
_FOCUS_HINT_RE = re.compile(r"(?:фокус|focus|глубок\w*\s+работ|deep\s*work|слот\s+на|подготовк)", re.IGNORECASE)
_HEALTH_HINT_RE = re.compile(
    r"(?:врач|клиник|анализ|стоматолог|массаж|спорт|зал|трен[ие]ровк|бассейн|пробежк|бег|йог|сон)",
    re.IGNORECASE,
)
_HABIT_HINT_RE = re.compile(r"(?:прогулк|обед|завтрак|ужин|отдых|пауза|чтени|медитац)", re.IGNORECASE)


class CalendarSyncError(MemoryPlaneError):
    """Raised on calendar network, auth, XML, or validation errors (never leaks credentials)."""


@dataclass(frozen=True)
class CalendarEvent:
    """Normalized calendar occurrence projected to a single local civil day."""

    external_uid: str
    date: str
    start_local: str | None
    end_local: str | None
    all_day: bool
    title: str
    category: str
    source: str
    calendar_name: str
    description: str | None = None
    location: str | None = None
    organizer: str | None = None
    attendees: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    participation_status: str | None = None
    sequence: int = 0
    attendee_field: bool = False
    organizer_field: bool = False
    reply_conflict: bool = False

    def event_id(self) -> str:
        raw = f"{self.source}|{self.external_uid}|{self.date}|{self.start_local or 'allday'}"
        return "cal-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:18]


def _clean_line(raw: Any, *, max_len: int = 200) -> str:
    if not isinstance(raw, str):
        return ""
    s = _HTML_TAG_RE.sub("", raw)
    s = _CTRL_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:max_len]


def _clean_multiline(raw: Any, *, max_len: int = MAX_DESCRIPTION_CHARS) -> str | None:
    if not isinstance(raw, str):
        return None
    s = _HTML_BR_RE.sub("\n", raw)
    s = _HTML_TAG_RE.sub("", s)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = _CTRL_RE.sub("", s)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.split("\n")]
    compact = "\n".join(ln for ln in lines if ln)
    if not compact:
        return None
    return compact[:max_len]


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    ):
        return True
    if isinstance(addr, ipaddress.IPv4Address):
        # Explicitly block CGNAT (RFC 6598)
        if addr in ipaddress.IPv4Network((0x64400000, 10)):
            return True
    return False


def _norm_port(port: int | None, *, default: int = 443) -> int:
    return int(default if port is None else port)


def _resolve_and_verify_public_ips(host: str, port: int) -> tuple[str, ...]:
    """Resolve `host` and verify every returned IP is outside private/loopback/CGNAT/reserved ranges."""
    clean_host = (host or "").strip().lower()
    if not clean_host:
        raise ValidationError("Calendar hostname must not be empty")
    try:
        ipaddress.ip_address(clean_host)
    except ValueError:
        pass
    else:
        if _is_forbidden_ip(clean_host):
            raise ValidationError("Calendar URL IP is in a blocked private/internal range")
        return (clean_host,)

    try:
        infos = socket.getaddrinfo(clean_host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise CalendarSyncError(f"DNS lookup failed for calendar host {clean_host!r}") from None
    if not infos:
        raise CalendarSyncError(f"DNS lookup returned no addresses for {clean_host!r}")

    verified: list[str] = []
    seen: set[str] = set()
    for info in infos:
        ip_s = str(info[4][0])
        if _is_forbidden_ip(ip_s):
            raise ValidationError(f"Calendar host {clean_host!r} resolves to a blocked private/internal IP")
        if ip_s not in seen:
            seen.add(ip_s)
            verified.append(ip_s)
    return tuple(verified)


def _check_target_origin(
    target_url: str,
    *,
    origin_host: str,
    origin_port: int,
    icloud_only: bool,
    context_label: str = "target",
) -> None:
    parsed = urlsplit(target_url)
    t_host = (parsed.hostname or "").lower()
    t_port = _norm_port(parsed.port)
    if icloud_only:
        if not _ICLOUD_HOST_RE.fullmatch(t_host) or t_port != 443:
            raise CalendarSyncError(f"Blocked cross-domain iCloud {context_label}")
    else:
        if t_host != origin_host or t_port != origin_port:
            raise CalendarSyncError(f"Blocked cross-origin calendar {context_label}")


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection that resolves DNS once, rejects private/CGNAT IPs, and pins the TCP connect IP."""

    def __init__(
        self,
        host: str,
        port: int | None = None,
        *,
        timeout: Any = socket._GLOBAL_DEFAULT_TIMEOUT,
        source_address: tuple[str, int] | None = None,
        context: ssl.SSLContext | None = None,
        blocksize: int = 8192,
    ) -> None:
        super().__init__(
            host,
            port=port,
            timeout=timeout,
            source_address=source_address,
            context=context,
            blocksize=blocksize,
        )

    def connect(self) -> None:
        port = _norm_port(self.port)
        ips = _resolve_and_verify_public_ips(self.host, port)
        last_err: OSError | None = None
        raw_sock: socket.socket | None = None
        for ip_addr in ips:
            try:
                raw_sock = socket.create_connection(
                    (ip_addr, port),
                    self.timeout,
                    self.source_address,
                )
                break
            except OSError as exc:
                last_err = exc
        if raw_sock is None:
            raise CalendarSyncError(
                f"Could not connect to calendar host {self.host!r} ({type(last_err).__name__ if last_err else 'OSError'})"
            ) from None
        try:
            self.sock = self._context.wrap_socket(raw_sock, server_hostname=self.host)
        except Exception:
            raw_sock.close()
            raise


class _PinnedHTTPSHandler(HTTPSHandler):
    def https_open(self, req: Request) -> Any:
        return self.do_open(_PinnedHTTPSConnection, req, context=self._context)


def validate_calendar_https_url(
    url: str,
    *,
    icloud_only: bool = False,
    allow_loopback_test: bool = False,
    resolve_dns: bool = True,
) -> str:
    """Strictly validate an HTTPS calendar URL (CalDAV or ICS) with anti-SSRF protection."""
    if not isinstance(url, str):
        raise ValidationError("Calendar URL must be a string")
    cleaned = url.strip()
    if not cleaned or len(cleaned) > 2048:
        raise ValidationError("Calendar URL must be 1..2048 characters")
    if any(ord(ch) <= 32 or ord(ch) >= 127 for ch in cleaned):
        raise ValidationError("Calendar URL must contain printable ASCII only")
    if "\\" in cleaned or "#" in cleaned:
        raise ValidationError("Calendar URL must not contain backslashes or fragments")

    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValidationError("Calendar URL must not contain embedded credentials")
    raw_host = (parsed.hostname or "").strip().lower()
    if not raw_host:
        raise ValidationError("Calendar URL must include a hostname")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValidationError("Calendar URL has invalid port") from exc

    path_segments = [seg for seg in parsed.path.split("/") if seg]
    if any(seg in (".", "..") for seg in path_segments):
        raise ValidationError("Calendar URL path must not contain dot segments")

    if allow_loopback_test and scheme == "http" and raw_host in ("127.0.0.1", "::1"):
        if port is None or not (1 <= port <= 65535):
            raise ValidationError("Loopback test URL requires an explicit port")
        return cleaned

    if scheme != "https":
        raise ValidationError("Calendar URL must use https://")

    if icloud_only:
        if not _ICLOUD_HOST_RE.fullmatch(raw_host):
            raise ValidationError("iCloud CalDAV URL must target caldav.icloud.com or p<n>-caldav.icloud.com")
        if port not in (None, 443):
            raise ValidationError("iCloud CalDAV URL must use port 443")
        if resolve_dns:
            _resolve_and_verify_public_ips(raw_host, 443)
        return cleaned

    if raw_host in ("localhost", "localhost.localdomain") or raw_host.endswith(".local") or raw_host.endswith(".internal"):
        raise ValidationError("Calendar URL must not target local/internal hostnames")

    # Reject raw IP literals that are private/loopback/CGNAT
    is_ip_literal = False
    try:
        ipaddress.ip_address(raw_host)
        is_ip_literal = True
    except ValueError:
        is_ip_literal = False
    if is_ip_literal:
        if _is_forbidden_ip(raw_host):
            raise ValidationError("Calendar URL IP is in a blocked private/internal range")
        return cleaned

    if "." not in raw_host:
        raise ValidationError("Calendar URL hostname must be a public FQDN")

    if resolve_dns:
        _resolve_and_verify_public_ips(raw_host, _norm_port(port))

    return cleaned


def load_calendar_secret(
    *,
    credential_name: str,
    fallback_path: Path | None = None,
    env_var: str | None = None,
) -> str | None:
    """Load calendar credential from systemd CREDENTIALS_DIRECTORY, strict 0600 file (O_NOFOLLOW), or env."""
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", credential_name):
        raise ValidationError("Invalid credential_name")

    cred_dir = os.environ.get("CREDENTIALS_DIRECTORY", "").strip()
    chosen: Path | None = None
    from_systemd = False
    if cred_dir:
        cd_path = Path(cred_dir)
        if cd_path.is_absolute():
            cand = cd_path / credential_name
            try:
                st_c = os.lstat(cand)
            except FileNotFoundError:
                st_c = None
            if st_c is not None:
                if stat.S_ISLNK(st_c.st_mode):
                    raise CalendarSyncError(f"Credential {credential_name} cannot be a symlink")
                chosen = cand
                from_systemd = True

    if chosen is None and fallback_path is not None:
        if fallback_path.exists() or fallback_path.is_symlink():
            chosen = fallback_path

    if chosen is not None:
        if not chosen.is_absolute():
            raise CalendarSyncError(f"Credential path for {credential_name} must be absolute")
        flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        if hasattr(os, "O_NONBLOCK"):
            flags |= os.O_NONBLOCK
        try:
            fd = os.open(str(chosen), flags)
        except OSError as exc:
            raise CalendarSyncError(f"Cannot safely open credential {credential_name}") from exc
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise CalendarSyncError(f"Credential {credential_name} must be a regular file")
            if st.st_uid not in (0, os.geteuid()):
                raise CalendarSyncError(f"Credential {credential_name} must be owned by root or current user")
            systemd_ro = from_systemd and st.st_uid == 0 and (st.st_mode & 0o237) == 0
            if not systemd_ro and (st.st_mode & 0o077) != 0:
                raise CalendarSyncError(f"Credential {credential_name} must have 0600 permissions or stricter")
            if st.st_size > MAX_CRED_FILE_BYTES:
                raise CalendarSyncError(f"Credential {credential_name} exceeds size limit")
            with os.fdopen(fd, "rb") as fh:
                fd = -1
                raw = fh.read(MAX_CRED_FILE_BYTES + 1)
        finally:
            if fd >= 0:
                os.close(fd)
        if len(raw) > MAX_CRED_FILE_BYTES:
            raise CalendarSyncError(f"Credential {credential_name} exceeds size limit")
        val = raw.decode("utf-8", errors="strict").strip()
        return val or None

    if env_var:
        env_val = os.environ.get(env_var, "").strip()
        if env_val:
            return env_val
    return None


def _scrub_text(text: str, secrets: Sequence[str]) -> str:
    out = str(text)
    for sec in secrets:
        if sec and len(sec) >= 4:
            out = out.replace(sec, "[REDACTED]")
            compact = re.sub(r"\s+", "", sec)
            if compact and len(compact) >= 4:
                out = out.replace(compact, "[REDACTED]")
    return out


class _SafeCalendarRedirect(HTTPRedirectHandler):
    def __init__(
        self,
        *,
        origin_host: str,
        origin_port: int | None,
        icloud_only: bool,
        allow_loopback_test: bool,
    ) -> None:
        super().__init__()
        self._origin_host = origin_host.lower()
        self._origin_port = _norm_port(origin_port)
        self._icloud_only = icloud_only
        self._allow_loopback_test = allow_loopback_test
        self._count = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        self._count += 1
        if self._count > MAX_REDIRECTS:
            raise CalendarSyncError("Calendar redirect limit exceeded")
        target = urljoin(req.full_url, newurl)
        validated = validate_calendar_https_url(
            target,
            icloud_only=self._icloud_only,
            allow_loopback_test=self._allow_loopback_test,
            resolve_dns=not self._allow_loopback_test,
        )
        _check_target_origin(
            validated,
            origin_host=self._origin_host,
            origin_port=self._origin_port,
            icloud_only=self._icloud_only,
            context_label="redirect",
        )

        new_headers = {
            k: v
            for k, v in req.header_items()
            if k.lower() not in ("host", "content-length")
        }
        new_req = Request(
            validated,
            data=req.data,
            headers=new_headers,
            method=req.get_method(),
        )
        return new_req

    def http_error_302(self, req, fp, code, msg, headers):  # type: ignore[override]
        loc = headers.get("location") or headers.get("uri")
        if not loc:
            return None
        m = req.get_method().upper()
        if m not in READ_ONLY_DAV_METHODS:
            raise ValidationError(f"Non-read-only redirect blocked: {m!r}")
        new_req = self.redirect_request(req, fp, code, msg, headers, loc)
        if new_req is None:
            return None
        try:
            fp.read(65536)
        finally:
            fp.close()
        return self.parent.open(new_req, timeout=req.timeout)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


# ---------------------------------------------------------------------------
# RFC 5545 iCalendar (.ics) Parser with Full Details + RRULE Expansion
# ---------------------------------------------------------------------------


def _unfold_ics_lines(text: str) -> list[str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    for raw_line in normalized.split("\n"):
        if raw_line.startswith((" ", "\t")) and out:
            out[-1] += raw_line[1:]
        else:
            out.append(raw_line)
    return out


def _unescape_ics_text(raw: str) -> str:
    out: list[str] = []
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "\\" and i + 1 < n:
            nxt = raw[i + 1]
            if nxt in ("n", "N"):
                out.append("\n")
            elif nxt in (",", ";", "\\"):
                out.append(nxt)
            else:
                out.append(nxt)
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _split_ics_property(line: str) -> tuple[str, dict[str, str], str] | None:
    # Find first ':' outside quoted parameter values
    in_quotes = False
    colon_idx = -1
    for i, ch in enumerate(line):
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == ":" and not in_quotes:
            colon_idx = i
            break
    if colon_idx <= 0:
        return None
    left = line[:colon_idx]
    val = line[colon_idx + 1 :]

    # Split left on ';' outside quotes
    parts: list[str] = []
    buf: list[str] = []
    in_q = False
    for ch in left:
        if ch == '"':
            in_q = not in_q
            buf.append(ch)
        elif ch == ";" and not in_q:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))

    prop_name = parts[0].strip().upper()
    if not prop_name:
        return None
    params: dict[str, str] = {}
    for seg in parts[1:]:
        if "=" in seg:
            k, v = seg.split("=", 1)
            k_norm = k.strip().upper()
            v_clean = v.strip()
            if len(v_clean) >= 2 and v_clean[0] == '"' and v_clean[-1] == '"':
                v_clean = v_clean[1:-1]
            params[k_norm] = v_clean
    return prop_name, params, val


def _resolve_tz(tzid: str | None, fallback_tz: timezone) -> Any:
    if not tzid:
        return fallback_tz
    cleaned = tzid.strip().strip('"')
    alias = _TZID_ALIASES.get(cleaned.lower(), cleaned)
    try:
        return ZoneInfo(alias)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return fallback_tz


def _parse_ics_dt(
    raw_val: str,
    params: Mapping[str, str],
    *,
    local_tz: timezone,
    preserve_tz: bool = False,
) -> tuple[datetime | None, bool]:
    val = raw_val.strip()
    m = _DT_BASIC_RE.fullmatch(val)
    if not m:
        return None, False
    ymd, hh, mm, ss, zulu = m.groups()
    y, mo, d = int(ymd[0:4]), int(ymd[4:6]), int(ymd[6:8])
    try:
        if hh is None or params.get("VALUE", "").upper() == "DATE":
            return datetime(y, mo, d, 0, 0, 0, tzinfo=local_tz), True
        if zulu == "Z":
            dt_utc = datetime(y, mo, d, int(hh), int(mm), int(ss), tzinfo=timezone.utc)
            return (dt_utc if preserve_tz else dt_utc.astimezone(local_tz)), False
        src_tz = _resolve_tz(params.get("TZID"), local_tz)
        dt_aware = datetime(y, mo, d, int(hh), int(mm), int(ss), tzinfo=src_tz)
        return (dt_aware if preserve_tz else dt_aware.astimezone(local_tz)), False
    except ValueError:
        return None, False


def _parse_ics_duration(raw_val: str) -> timedelta | None:
    m = _DURATION_RE.fullmatch(raw_val.strip().upper())
    if not m:
        return None
    sign, weeks, days, hours, mins, secs = m.groups()
    td = timedelta(
        weeks=int(weeks or 0),
        days=int(days or 0),
        hours=int(hours or 0),
        minutes=int(mins or 0),
        seconds=int(secs or 0),
    )
    return -td if sign == "-" else td


def _parse_rrule_dict(raw_rrule: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for seg in raw_rrule.strip().split(";"):
        if "=" in seg:
            k, v = seg.split("=", 1)
            out[k.strip().upper()] = v.strip().upper()
    return out


def _monthly_candidate_days(
    year: int,
    month: int,
    *,
    default_day: int,
    byday_specs: Sequence[tuple[int | None, int]],
    bymonthday_specs: Sequence[int],
) -> list[int]:
    last_dom = monthrange(year, month)[1]
    days: set[int] = set()
    if byday_specs:
        for ordinal, wd in byday_specs:
            matching = [d for d in range(1, last_dom + 1) if date(year, month, d).weekday() == wd]
            if not matching:
                continue
            if ordinal is None:
                days.update(matching)
            elif ordinal > 0 and ordinal <= len(matching):
                days.add(matching[ordinal - 1])
            elif ordinal < 0 and abs(ordinal) <= len(matching):
                days.add(matching[ordinal])
    elif bymonthday_specs:
        for md in bymonthday_specs:
            if md > 0 and md <= last_dom:
                days.add(md)
            elif md < 0:
                resolved = last_dom + 1 + md
                if 1 <= resolved <= last_dom:
                    days.add(resolved)
    elif default_day <= last_dom:
        days.add(default_day)
    return sorted(days)


def _expand_occurrences(
    *,
    dtstart: datetime,
    all_day: bool,
    rrule_raw: str | None,
    exdates: set[date],
    override_dates: set[date],
    win_start: date,
    win_end: date,
    local_tz: timezone,
) -> list[datetime]:
    def _occ_local_date(dt_obj: datetime) -> date:
        return dt_obj.date() if all_day else dt_obj.astimezone(local_tz).date()

    if not rrule_raw:
        if _occ_local_date(dtstart) in exdates:
            return []
        return [dtstart]

    rule = _parse_rrule_dict(rrule_raw)
    freq = rule.get("FREQ", "")
    if freq not in ("DAILY", "WEEKLY", "MONTHLY"):
        return [] if _occ_local_date(dtstart) in exdates else [dtstart]

    try:
        interval = max(1, min(int(rule.get("INTERVAL", "1")), 52))
    except ValueError:
        interval = 1

    max_count: int | None = None
    if "COUNT" in rule:
        try:
            max_count = max(1, min(int(rule["COUNT"]), MAX_RRULE_STEPS))
        except ValueError:
            max_count = None

    until_dt: datetime | None = None
    if "UNTIL" in rule:
        parsed_u, u_is_date = _parse_ics_dt(rule["UNTIL"], {}, local_tz=local_tz, preserve_tz=True)
        if parsed_u is not None:
            if u_is_date:
                # RFC 5545 §3.3.10: DATE-only UNTIL is inclusive through end of that day
                until_dt = datetime(
                    parsed_u.year,
                    parsed_u.month,
                    parsed_u.day,
                    23,
                    59,
                    59,
                    999999,
                    tzinfo=dtstart.tzinfo,
                )
            else:
                until_dt = parsed_u

    byday_specs: list[tuple[int | None, int]] = []
    if "BYDAY" in rule:
        for tok in rule["BYDAY"].split(","):
            m_bd = _BYDAY_TOK_RE.fullmatch(tok.strip())
            if not m_bd:
                continue
            ord_raw, code = m_bd.groups()
            ordinal = int(ord_raw) if ord_raw else None
            if ordinal == 0:
                continue
            byday_specs.append((ordinal, _WEEKDAY_MAP[code]))

    bymonthday_specs: list[int] = []
    if "BYMONTHDAY" in rule:
        for tok in rule["BYMONTHDAY"].split(","):
            try:
                val_md = int(tok.strip())
            except ValueError:
                continue
            if -31 <= val_md <= 31 and val_md != 0:
                bymonthday_specs.append(val_md)

    # Allow 1-day cushion in source timezone before stopping, while filtering strictly by local_tz date
    stop_src_date = win_end + timedelta(days=1)

    results: list[datetime] = []
    produced_total = 0
    steps = 0

    if freq == "DAILY":
        cur_d = dtstart.date()
        while steps < MAX_RRULE_STEPS:
            steps += 1
            if cur_d > stop_src_date:
                break
            cur = datetime(
                cur_d.year,
                cur_d.month,
                cur_d.day,
                dtstart.hour,
                dtstart.minute,
                dtstart.second,
                tzinfo=dtstart.tzinfo,
            )
            if until_dt is not None and cur > until_dt:
                break
            if max_count is not None and produced_total >= max_count:
                break
            produced_total += 1
            loc_d = _occ_local_date(cur)
            if loc_d > win_end:
                break
            if loc_d >= win_start and loc_d not in exdates and loc_d not in override_dates:
                results.append(cur)
            cur_d = cur_d + timedelta(days=interval)

    elif freq == "WEEKLY":
        days_of_week = sorted({wd for _, wd in byday_specs}) or [dtstart.weekday()]
        week_monday = dtstart.date() - timedelta(days=dtstart.weekday())
        while steps < MAX_RRULE_STEPS:
            steps += 1
            if week_monday > stop_src_date:
                break
            stop_now = False
            for wd in days_of_week:
                cand_date = week_monday + timedelta(days=wd)
                cand_dt = datetime(
                    cand_date.year,
                    cand_date.month,
                    cand_date.day,
                    dtstart.hour,
                    dtstart.minute,
                    dtstart.second,
                    tzinfo=dtstart.tzinfo,
                )
                if cand_dt < dtstart:
                    continue
                if until_dt is not None and cand_dt > until_dt:
                    stop_now = True
                    break
                if max_count is not None and produced_total >= max_count:
                    stop_now = True
                    break
                produced_total += 1
                loc_d = _occ_local_date(cand_dt)
                if loc_d > win_end:
                    stop_now = True
                    break
                if loc_d >= win_start and loc_d not in exdates and loc_d not in override_dates:
                    results.append(cand_dt)
            if stop_now:
                break
            week_monday = week_monday + timedelta(weeks=interval)

    elif freq == "MONTHLY":
        year = dtstart.year
        month = dtstart.month
        target_day = dtstart.day
        while steps < MAX_RRULE_STEPS:
            steps += 1
            stop_now = False
            for dom in _monthly_candidate_days(
                year,
                month,
                default_day=target_day,
                byday_specs=byday_specs,
                bymonthday_specs=bymonthday_specs,
            ):
                cand_dt = datetime(
                    year,
                    month,
                    dom,
                    dtstart.hour,
                    dtstart.minute,
                    dtstart.second,
                    tzinfo=dtstart.tzinfo,
                )
                if cand_dt < dtstart:
                    continue
                if until_dt is not None and cand_dt > until_dt:
                    stop_now = True
                    break
                if max_count is not None and produced_total >= max_count:
                    stop_now = True
                    break
                produced_total += 1
                loc_d = _occ_local_date(cand_dt)
                if loc_d > win_end:
                    stop_now = True
                    break
                if loc_d >= win_start and loc_d not in exdates and loc_d not in override_dates:
                    results.append(cand_dt)
            if stop_now:
                break
            total_m = (year * 12 + (month - 1)) + interval
            year, month = divmod(total_m, 12)
            month += 1
            if date(year, month, 1) > stop_src_date:
                break

    return results


def _parse_person_value(raw_val: str, params: Mapping[str, str]) -> tuple[str | None, str | None]:
    cn = _clean_line(params.get("CN") or "", max_len=120) or None
    val = raw_val.strip()
    email: str | None = None
    if val.lower().startswith("mailto:"):
        cand = _clean_line(val[7:], max_len=160)
        if "@" in cand:
            email = cand
    elif "@" in val and ":" not in val:
        email = _clean_line(val, max_len=160)
    if not email:
        # A calendar address may be an opaque URI with a separate EMAIL parameter.
        candidate = _clean_line(params.get("EMAIL"), max_len=160)
        if re.fullmatch(r"[^\s@:<>]+@[^\s@:<>]+", candidate):
            email = candidate
    return cn, email


def _merge_calendar_copies(old: CalendarEvent, new: CalendarEvent) -> CalendarEvent:
    """Combine partial rosters only within one occurrence and one revision."""
    def rank(person):
        return (person.get("partstat") not in (None, "NEEDS-ACTION"),
                person.get("name") != person.get("email"), json.dumps(person, sort_keys=True))

    attendees = {}
    for participant in old.attendees + new.attendees:
        key = ("email", participant["email"].casefold()) if participant.get("email") else (
            "name", str(participant.get("name") or "").casefold()
        )
        if key not in attendees or rank(participant) > rank(attendees[key]):
            attendees[key] = participant
    replies = {v for v in (old.participation_status, new.participation_status) if v}
    if len(replies) > 1:
        replies.discard("needs-action")
    conflict = old.reply_conflict or new.reply_conflict or len(replies) > 1
    return replace(
        new, organizer=max((old.organizer or "", new.organizer or ""), key=lambda s: (len(s), s)) or None,
        end_local=max(old.end_local or "", new.end_local or "") or None,
        attendees=tuple(attendees[k] for k in sorted(attendees)[:MAX_ATTENDEES_PER_EVENT]),
        participation_status=None if conflict else next(iter(replies), None), reply_conflict=conflict,
        attendee_field=old.attendee_field or new.attendee_field,
        organizer_field=old.organizer_field or new.organizer_field,
    )


def _unique_occurrences(events: Sequence[CalendarEvent]) -> list[CalendarEvent]:
    """Reconcile copies in this fetch only. Never resurrect invitees from a previous revision."""
    by_id: dict[str, CalendarEvent] = {}
    for event in events:
        key = event.event_id()
        old = by_id.get(key)
        if old is not None and event.source == "work_caldav":
            if old.sequence > event.sequence:
                continue
            if old.sequence == event.sequence:
                event = _merge_calendar_copies(old, event)
        by_id[key] = event
    return sorted(by_id.values(), key=lambda e: (e.date, e.start_local or "00:00", e.title))


def calendar_people_counts(events: Sequence[CalendarEvent]) -> dict[str, int]:
    """Occurrence counts only, so a missing field is distinguishable from a failed parse."""
    return {
        "events_with_attendee_field": sum(e.attendee_field or bool(e.attendees) for e in events),
        "events_with_invitees": sum(bool(e.attendees) for e in events),
        "events_with_organizer_field": sum(e.organizer_field or bool(e.organizer) for e in events),
        "events_with_organizer": sum(bool(e.organizer) for e in events),
    }


def _infer_event_category(
    *,
    title: str,
    source: str,
    attendees_count: int,
) -> str:
    if _HEALTH_HINT_RE.search(title):
        return "health"
    if _FOCUS_HINT_RE.search(title):
        return "focus"
    if _HABIT_HINT_RE.search(title) and attendees_count == 0:
        return "habit"
    if attendees_count >= 1 or _MEETING_HINT_RE.search(title) or source == "work_caldav":
        return "meeting"
    return "personal"


def parse_ics_vevents(
    ics_text: str,
    *,
    source: str,
    calendar_name: str,
    window_start: date,
    window_end: date,
    tz_offset_minutes: int = 180,
    owner_email: str | None = None,
) -> list[CalendarEvent]:
    """Parse RFC 5545 iCalendar text into normalized `CalendarEvent` rows inside `[window_start, window_end]`."""
    if source not in CALENDAR_SOURCES:
        raise ValidationError(f"Unsupported calendar source: {source!r}")
    local_tz = timezone(timedelta(minutes=tz_offset_minutes))
    owner_low = owner_email.strip().lower() if owner_email and owner_email.strip() else None

    raw_vevents: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    depth_other = 0

    for line in _unfold_ics_lines(ics_text):
        stripped = line.strip()
        if not stripped:
            continue
        upper = stripped.upper()
        if upper == "BEGIN:VEVENT":
            cur = {
                "uid": "",
                "summary": "",
                "description": "",
                "location": "",
                "status": "CONFIRMED",
                "dtstart": None,
                "dtend": None,
                "duration": None,
                "all_day": False,
                "rrule": None,
                "exdates": set(),
                "recurrence_id_date": None,
                "organizer": None,
                "attendees": [],
                "owner_replies": set(),
                "attendee_field": False,
                "organizer_field": False,
                "sequence": 0,
            }
            depth_other = 0
            continue
        if upper == "END:VEVENT":
            if cur is not None:
                raw_vevents.append(cur)
            cur = None
            depth_other = 0
            continue
        if cur is None:
            continue
        if upper.startswith("BEGIN:"):
            depth_other += 1
            continue
        if upper.startswith("END:"):
            depth_other = max(0, depth_other - 1)
            continue
        if depth_other > 0:
            # Skip nested VALARM blocks
            continue

        parsed = _split_ics_property(line)
        if parsed is None:
            continue
        prop, params, val = parsed

        if prop == "UID":
            cur["uid"] = _clean_line(val, max_len=160)
        elif prop == "SUMMARY":
            cur["summary"] = _clean_line(_unescape_ics_text(val), max_len=MAX_TITLE_CHARS)
        elif prop == "DESCRIPTION":
            cur["description"] = _clean_multiline(_unescape_ics_text(val), max_len=MAX_DESCRIPTION_CHARS)
        elif prop == "LOCATION":
            cur["location"] = _clean_line(_unescape_ics_text(val), max_len=MAX_LOCATION_CHARS) or None
        elif prop == "STATUS":
            cur["status"] = val.strip().upper()
        elif prop == "SEQUENCE" and re.fullmatch(r"[0-9]{1,10}", val.strip()):
            cur["sequence"] = int(val)
        elif prop == "DTSTART":
            dt_v, is_ad = _parse_ics_dt(val, params, local_tz=local_tz, preserve_tz=True)
            cur["dtstart"] = dt_v
            cur["all_day"] = is_ad
        elif prop == "DTEND":
            dt_v, _ = _parse_ics_dt(val, params, local_tz=local_tz, preserve_tz=True)
            cur["dtend"] = dt_v
        elif prop == "DURATION":
            cur["duration"] = _parse_ics_duration(val)
        elif prop == "RRULE":
            cur["rrule"] = val.strip()
        elif prop == "EXDATE":
            for tok in val.split(","):
                ex_dt, _ = _parse_ics_dt(tok, params, local_tz=local_tz)
                if ex_dt is not None:
                    cur["exdates"].add(ex_dt.date())
        elif prop == "RECURRENCE-ID":
            rec_dt, _ = _parse_ics_dt(val, params, local_tz=local_tz)
            if rec_dt is not None:
                cur["recurrence_id_date"] = rec_dt.date()
        elif prop == "ORGANIZER":
            cur["organizer_field"] = True
            cn, email = _parse_person_value(val, params)
            if cn and email and cn.lower() != email.lower():
                cur["organizer"] = _clean_line(f"{cn} ({email})", max_len=MAX_ORGANIZER_CHARS)
            elif cn or email:
                cur["organizer"] = _clean_line(cn or email or "", max_len=MAX_ORGANIZER_CHARS)
        elif prop == "ATTENDEE":
            cur["attendee_field"] = True
            full = len(cur["attendees"]) >= MAX_ATTENDEES_PER_EVENT
            if full and not owner_low:
                continue
            cn, email = _parse_person_value(val, params)
            partstat = (params.get("PARTSTAT") or "NEEDS-ACTION").strip().upper()
            # Beyond the roster limit remember only the owner's RSVP.
            if owner_low and email and email.lower() == owner_low and partstat in (
                "ACCEPTED", "DECLINED", "TENTATIVE", "DELEGATED", "NEEDS-ACTION"
            ):
                cur["owner_replies"].add(partstat.lower())
            label = cn or email
            if label and not full:
                cur["attendees"].append({
                    "name": label[:120], "email": email, "partstat": partstat,
                    "role": (params.get("ROLE") or "REQ-PARTICIPANT").strip().upper(),
                })

    # Track RECURRENCE-ID override dates per UID so parent RRULE skips overridden instances
    overrides_by_uid: dict[str, set[date]] = {}
    for ev in raw_vevents:
        if ev["uid"] and ev["recurrence_id_date"] is not None:
            overrides_by_uid.setdefault(ev["uid"], set()).add(ev["recurrence_id_date"])

    out: list[CalendarEvent] = []
    cal_clean = _clean_line(calendar_name or source, max_len=80) or source

    for idx, ev in enumerate(raw_vevents):
        if ev["status"] == "CANCELLED":
            continue
        dtstart: datetime | None = ev["dtstart"]
        if dtstart is None:
            continue
        title = ev["summary"] or "Без названия"
        all_day = bool(ev["all_day"])
        dtend: datetime | None = ev["dtend"]
        if dtend is not None and dtend > dtstart:
            span = (
                (dtend - dtstart)
                if all_day
                else (dtend.astimezone(timezone.utc) - dtstart.astimezone(timezone.utc))
            )
        elif ev["duration"] is not None and ev["duration"] > timedelta(0):
            span = ev["duration"]
        else:
            # A date-only entry covers the civil day. For a timed entry keep
            # the start day for recurrence expansion but don't infer a finish.
            span = timedelta(days=1) if all_day else timedelta(0)

        uid = ev["uid"] or f"anon-{idx}-{hashlib.sha256(title.encode('utf-8')).hexdigest()[:10]}"
        ov_dates = overrides_by_uid.get(uid, set()) if ev["recurrence_id_date"] is None else set()

        # Find earliest start that could still overlap window_start (e.g. multi-day event)
        max_span_days = min(31, max(1, span.days + 1))
        occs = _expand_occurrences(
            dtstart=dtstart,
            all_day=all_day,
            rrule_raw=ev["rrule"] if ev["recurrence_id_date"] is None else None,
            exdates=ev["exdates"],
            override_dates=ov_dates,
            win_start=window_start - timedelta(days=max_span_days),
            win_end=window_end,
            local_tz=local_tz,
        )

        # STATUS describes the event itself. Only the owner's PARTSTAT is an RSVP.
        replies = ev["owner_replies"]
        if len(replies) > 1:
            replies.discard("needs-action")
        p_status = next(iter(replies)) if len(replies) == 1 else None

        cat = _infer_event_category(
            title=title,
            source=source,
            attendees_count=len(ev["attendees"]),
        )

        for occ_start in occs:
            if all_day:
                occ_end = occ_start + span
                # RFC 5545 exclusive DTEND for VALUE=DATE
                last_day = (occ_end - timedelta(seconds=1)).date()
                cur_day = max(occ_start.date(), window_start)
                cap_day = min(last_day, window_end)
                while cur_day <= cap_day:
                    out.append(
                        CalendarEvent(
                            external_uid=uid,
                            date=cur_day.isoformat(),
                            start_local=None,
                            end_local=None,
                            all_day=True,
                            title=title,
                            category=cat,
                            source=source,
                            calendar_name=cal_clean,
                            description=ev["description"],
                            location=ev["location"],
                            organizer=ev["organizer"],
                            attendees=tuple(ev["attendees"]),
                            sequence=ev["sequence"],
                            attendee_field=ev["attendee_field"],
                            organizer_field=ev["organizer_field"],
                            participation_status=p_status,
                            reply_conflict=len(replies) > 1,
                        )
                    )
                    cur_day += timedelta(days=1)
            else:
                occ_local_start = occ_start.astimezone(local_tz)
                occ_local_end = (occ_start.astimezone(timezone.utc) + span).astimezone(local_tz)
                if occ_local_end <= occ_local_start:
                    last_day = occ_local_start.date()
                elif (
                    occ_local_end.date() > occ_local_start.date()
                    and occ_local_end.hour == 0
                    and occ_local_end.minute == 0
                    and occ_local_end.second == 0
                ):
                    last_day = occ_local_end.date() - timedelta(days=1)
                else:
                    last_day = occ_local_end.date()

                cur_day = max(occ_local_start.date(), window_start)
                cap_day = min(last_day, window_end)
                while cur_day <= cap_day:
                    st_str = occ_local_start.strftime("%H:%M") if cur_day == occ_local_start.date() else "00:00"
                    en_str = occ_local_end.strftime("%H:%M") if cur_day == occ_local_end.date() else "23:59"
                    if en_str < st_str:
                        en_str = st_str
                    out.append(
                        CalendarEvent(
                            external_uid=uid,
                            date=cur_day.isoformat(),
                            start_local=st_str,
                            end_local=en_str if span else None,
                            all_day=False,
                            title=title,
                            category=cat,
                            source=source,
                            calendar_name=cal_clean,
                            description=ev["description"],
                            location=ev["location"],
                            organizer=ev["organizer"],
                            attendees=tuple(ev["attendees"]),
                            sequence=ev["sequence"],
                            attendee_field=ev["attendee_field"],
                            organizer_field=ev["organizer_field"],
                            participation_status=p_status,
                            reply_conflict=len(replies) > 1,
                        )
                    )
                    cur_day += timedelta(days=1)

    return _unique_occurrences(out)


# ---------------------------------------------------------------------------
# Hardened Read-Only CalDAV & ICS Fetchers
# ---------------------------------------------------------------------------


def _parse_xml_safe(raw: bytes) -> ET.Element:
    if len(raw) > MAX_CALDAV_RESPONSE_BYTES:
        raise CalendarSyncError("CalDAV XML response exceeds size cap")
    if _XML_UNSAFE_DECL_RE.search(raw.decode("utf-8", errors="ignore")):
        raise CalendarSyncError("Rejected unsafe XML declaration in CalDAV response")
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise CalendarSyncError("Invalid XML returned by CalDAV server") from exc


def _dav_tag(ns: str, name: str) -> str:
    return f"{{{ns}}}{name}"


class CalDAVReadOnlyClient:
    """Hardened pure-stdlib read-only CalDAV client for Apple iCloud and work CalDAV."""

    def __init__(
        self,
        *,
        base_url: str,
        username: str,
        password: str,
        icloud_only: bool = False,
        allow_loopback_test: bool = False,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self.base_url = validate_calendar_https_url(
            base_url,
            icloud_only=icloud_only,
            allow_loopback_test=allow_loopback_test,
            resolve_dns=not allow_loopback_test,
        )
        if not username or not username.strip():
            raise ValidationError("CalDAV username is required")
        if not password or not password.strip():
            raise ValidationError("CalDAV password is required")
        self._username = username.strip()
        self._password = password.strip()
        self._icloud_only = icloud_only
        self._allow_loopback_test = allow_loopback_test
        self._timeout = max(2.0, min(float(timeout), 30.0))

        parsed = urlsplit(self.base_url)
        self._origin_host = (parsed.hostname or "").lower()
        self._origin_port = _norm_port(parsed.port)

    def __repr__(self) -> str:
        return f"CalDAVReadOnlyClient(host={self._origin_host!r}, icloud_only={self._icloud_only})"

    def _auth_header(self, password_value: str) -> str:
        raw = f"{self._username}:{password_value}".encode("utf-8")
        return "Basic " + base64.b64encode(raw).decode("ascii")

    def _make_opener(self) -> Any:
        handlers: list[Any] = [
            ProxyHandler({}),
            _SafeCalendarRedirect(
                origin_host=self._origin_host,
                origin_port=self._origin_port,
                icloud_only=self._icloud_only,
                allow_loopback_test=self._allow_loopback_test,
            ),
        ]
        if not self._allow_loopback_test:
            ctx = ssl.create_default_context()
            handlers.append(_PinnedHTTPSHandler(context=ctx))
        return build_opener(*handlers)

    def _request_once(
        self,
        method: str,
        url: str,
        *,
        password_value: str,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        max_bytes: int = MAX_CALDAV_RESPONSE_BYTES,
    ) -> tuple[int, str, bytes]:
        m_up = method.upper()
        if m_up not in READ_ONLY_DAV_METHODS:
            raise ValidationError(f"Non-read-only CalDAV method blocked: {m_up!r}")
        safe_url = validate_calendar_https_url(
            url,
            icloud_only=self._icloud_only,
            allow_loopback_test=self._allow_loopback_test,
            resolve_dns=not self._allow_loopback_test,
        )
        _check_target_origin(
            safe_url,
            origin_host=self._origin_host,
            origin_port=self._origin_port,
            icloud_only=self._icloud_only,
            context_label="request",
        )
        hdrs = {
            "Authorization": self._auth_header(password_value),
            "User-Agent": "YAMIR-Calendar-ReadOnly/1.0",
            **(dict(headers) if headers else {}),
        }
        req = Request(safe_url, data=body, headers=hdrs, method=m_up)
        opener = self._make_opener()
        try:
            with opener.open(req, timeout=self._timeout) as resp:
                status = int(getattr(resp, "status", 200))
                final_url = str(resp.geturl() or safe_url)
                buf = bytearray()
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    if len(buf) + len(chunk) > max_bytes:
                        raise CalendarSyncError("CalDAV response exceeded safety byte limit")
                    buf.extend(chunk)
                return status, final_url, bytes(buf)
        except HTTPError as exc:
            return int(exc.code), safe_url, b""
        except (URLError, http.client.HTTPException, OSError, TimeoutError) as exc:
            raise CalendarSyncError(
                _scrub_text(f"CalDAV network error ({type(exc).__name__})", [self._password])
            ) from None

    def _request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        max_bytes: int = MAX_CALDAV_RESPONSE_BYTES,
    ) -> tuple[int, str, bytes]:
        status, final_url, data = self._request_once(
            method, url, password_value=self._password, headers=headers, body=body, max_bytes=max_bytes
        )
        if status == 401:
            alt_passwords: list[str] = []
            # work CalDAV displays application passwords with spaces ("xxxx xxxx xxxx xxxx")
            if re.search(r"\s", self._password):
                compact_pw = re.sub(r"\s+", "", self._password)
                if compact_pw and compact_pw != self._password:
                    alt_passwords.append(compact_pw)
                if self._icloud_only:
                    dashed_pw = re.sub(r"\s+", "-", self._password.strip())
                    if dashed_pw and dashed_pw not in (self._password, *alt_passwords):
                        alt_passwords.append(dashed_pw)
            # Apple iCloud app-specific passwords require xxxx-xxxx-xxxx-xxxx dashes
            if self._icloud_only and re.fullmatch(r"[A-Za-z0-9]{16}", self._password):
                p = self._password.lower()
                dashed = f"{p[0:4]}-{p[4:8]}-{p[8:12]}-{p[12:16]}"
                if dashed not in (self._password, *alt_passwords):
                    alt_passwords.append(dashed)

            for alt_pw in alt_passwords:
                status2, final_url2, data2 = self._request_once(
                    method, url, password_value=alt_pw, headers=headers, body=body, max_bytes=max_bytes
                )
                if status2 != 401:
                    self._password = alt_pw
                    return status2, final_url2, data2
        return status, final_url, data

    def _resolve_href(self, base: str, href: str) -> str:
        resolved = validate_calendar_https_url(
            urljoin(base, href.strip()),
            icloud_only=self._icloud_only,
            allow_loopback_test=self._allow_loopback_test,
            resolve_dns=not self._allow_loopback_test,
        )
        _check_target_origin(
            resolved,
            origin_host=self._origin_host,
            origin_port=self._origin_port,
            icloud_only=self._icloud_only,
            context_label="href",
        )
        return resolved

    def discover_calendars(self, *, probe_paths: Sequence[str] = ()) -> list[dict[str, str]]:
        """Discover VEVENT calendars via RFC 4791 PROPFIND (current-user-principal -> calendar-home-set)."""
        principal_body = (
            b'<?xml version="1.0" encoding="utf-8"?>'
            b'<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
            b"<D:prop><D:current-user-principal/><C:calendar-home-set/></D:prop></D:propfind>"
        )
        parsed_base = urlsplit(self.base_url)
        candidates: list[str] = []
        base_for_join = self.base_url if self.base_url.endswith("/") else self.base_url + "/"
        if parsed_base.path in ("", "/"):
            for p in probe_paths:
                cand = urljoin(base_for_join, p)
                if cand not in candidates:
                    candidates.append(cand)
            if self.base_url not in candidates:
                candidates.append(self.base_url)
        else:
            candidates.append(self.base_url)
            for p in probe_paths:
                cand = urljoin(base_for_join, p)
                if cand not in candidates:
                    candidates.append(cand)

        principal_url: str | None = None
        home_url: str | None = None
        last_status = 0
        saw_401 = False
        for start_url in candidates:
            status, final_url, raw = self._request(
                "PROPFIND",
                start_url,
                headers={"Depth": "0", "Content-Type": "application/xml; charset=utf-8"},
                body=principal_body,
            )
            last_status = status
            if status == 401:
                saw_401 = True
                continue
            if status in (200, 207) and raw:
                try:
                    root = _parse_xml_safe(raw)
                except CalendarSyncError:
                    continue
                chs_direct = root.find(f".//{_dav_tag(_CALDAV_NS, 'calendar-home-set')}/{_dav_tag(_DAV_NS, 'href')}")
                if chs_direct is not None and chs_direct.text and chs_direct.text.strip():
                    home_url = self._resolve_href(final_url, chs_direct.text.strip())
                    break
                cup = root.find(f".//{_dav_tag(_DAV_NS, 'current-user-principal')}/{_dav_tag(_DAV_NS, 'href')}")
                if cup is not None and cup.text and cup.text.strip():
                    principal_url = self._resolve_href(final_url, cup.text.strip())
                    break

        if not home_url and not principal_url:
            if saw_401:
                raise CalendarSyncError("CalDAV authentication failed at principal stage (HTTP 401)")
            raise CalendarSyncError(f"Could not discover CalDAV principal (last HTTP {last_status})")

        if not home_url:
            home_body = (
                b'<?xml version="1.0" encoding="utf-8"?>'
                b'<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
                b"<D:prop><C:calendar-home-set/></D:prop></D:propfind>"
            )
            status, final_p_url, raw = self._request(
                "PROPFIND",
                principal_url or self.base_url,
                headers={"Depth": "0", "Content-Type": "application/xml; charset=utf-8"},
                body=home_body,
            )
            if status not in (200, 207) or not raw:
                raise CalendarSyncError(f"CalDAV home stage lookup failed (HTTP {status})")
            root = _parse_xml_safe(raw)
            chs = root.find(f".//{_dav_tag(_CALDAV_NS, 'calendar-home-set')}/{_dav_tag(_DAV_NS, 'href')}")
            if chs is None or not chs.text or not chs.text.strip():
                raise CalendarSyncError("CalDAV server returned no calendar-home-set")
            home_url = self._resolve_href(final_p_url, chs.text.strip())

        list_body = (
            b'<?xml version="1.0" encoding="utf-8"?>'
            b'<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
            b"<D:prop><D:displayname/><D:resourcetype/><C:supported-calendar-component-set/></D:prop>"
            b"</D:propfind>"
        )
        status, final_h_url, raw = self._request(
            "PROPFIND",
            home_url,
            headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8"},
            body=list_body,
        )
        if status not in (200, 207) or not raw:
            raise CalendarSyncError(f"CalDAV list stage failed (HTTP {status})")

        root = _parse_xml_safe(raw)
        calendars: list[dict[str, str]] = []
        seen_urls: set[str] = set()
        for resp_el in root.findall(f".//{_dav_tag(_DAV_NS, 'response')}"):
            href_el = resp_el.find(_dav_tag(_DAV_NS, "href"))
            if href_el is None or not href_el.text or not href_el.text.strip():
                continue
            rt = resp_el.find(f".//{_dav_tag(_DAV_NS, 'resourcetype')}")
            if rt is None or rt.find(_dav_tag(_CALDAV_NS, "calendar")) is None:
                continue
            comp_set = resp_el.find(f".//{_dav_tag(_CALDAV_NS, 'supported-calendar-component-set')}")
            if comp_set is not None:
                comps = {
                    (c.attrib.get("name") or "").upper()
                    for c in comp_set.findall(_dav_tag(_CALDAV_NS, "comp"))
                }
                if comps and "VEVENT" not in comps:
                    continue
            cal_url = self._resolve_href(final_h_url, href_el.text.strip())
            if cal_url in seen_urls:
                continue
            seen_urls.add(cal_url)
            dn_el = resp_el.find(f".//{_dav_tag(_DAV_NS, 'displayname')}")
            display_name = _clean_line(dn_el.text if dn_el is not None and dn_el.text else "", max_len=80)
            if not display_name:
                display_name = Path(urlsplit(cal_url).path.rstrip("/")).name or "Календарь"
            calendars.append({"url": cal_url, "name": display_name})
            if len(calendars) >= MAX_CALENDARS_PER_ACCOUNT:
                break
        return calendars

    def fetch_calendar_ics_blobs(
        self,
        calendar_url: str,
        *,
        window_start: date,
        window_end: date,
    ) -> list[str]:
        """Fetch raw `.ics` calendar-data payloads in `[window_start, window_end]` via REPORT calendar-query."""
        start_utc = (datetime(window_start.year, window_start.month, window_start.day, tzinfo=timezone.utc) - timedelta(days=1)).strftime("%Y%m%dT000000Z")
        end_utc = (datetime(window_end.year, window_end.month, window_end.day, tzinfo=timezone.utc) + timedelta(days=2)).strftime("%Y%m%dT235959Z")
        report_body = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<C:calendar-query xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
            "<D:prop><D:getetag/><C:calendar-data/></D:prop>"
            "<C:filter><C:comp-filter name=\"VCALENDAR\">"
            f'<C:comp-filter name="VEVENT"><C:time-range start="{start_utc}" end="{end_utc}"/></C:comp-filter>'
            "</C:comp-filter></C:filter>"
            "</C:calendar-query>"
        ).encode("utf-8")

        status, _, raw = self._request(
            "REPORT",
            calendar_url,
            headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8"},
            body=report_body,
        )
        if status not in (200, 207) or not raw:
            raise CalendarSyncError(f"CalDAV REPORT calendar-query failed (HTTP {status})")

        root = _parse_xml_safe(raw)
        blobs: list[str] = []
        for cd in root.findall(f".//{_dav_tag(_CALDAV_NS, 'calendar-data')}"):
            if cd.text and "BEGIN:VEVENT" in cd.text:
                blobs.append(cd.text)
        return blobs


def fetch_caldav_events(
    *,
    source: str,
    base_url: str,
    username: str,
    password: str,
    window_start: date,
    window_end: date,
    tz_offset_minutes: int = 180,
    allow_calendars: Sequence[str] | None = None,
    icloud_only: bool = False,
    allow_loopback_test: bool = False,
    probe_paths: Sequence[str] = (),
) -> tuple[list[CalendarEvent], int]:
    """Discover and fetch all VEVENTs across allowed calendars (strictly read-only)."""
    client = CalDAVReadOnlyClient(
        base_url=base_url,
        username=username,
        password=password,
        icloud_only=icloud_only,
        allow_loopback_test=allow_loopback_test,
    )
    calendars = client.discover_calendars(probe_paths=probe_paths)
    allow_set = {c.strip().lower() for c in (allow_calendars or ()) if c and c.strip()}
    selected = [
        cal for cal in calendars if not allow_set or cal["name"].strip().lower() in allow_set
    ]
    all_events: list[CalendarEvent] = []
    for cal in selected:
        blobs = client.fetch_calendar_ics_blobs(
            cal["url"],
            window_start=window_start,
            window_end=window_end,
        )
        for blob in blobs:
            all_events.extend(
                parse_ics_vevents(
                    blob,
                    source=source,
                    calendar_name=cal["name"],
                    window_start=window_start,
                    window_end=window_end,
                    tz_offset_minutes=tz_offset_minutes,
                    owner_email=username,
                )
            )
    return _unique_occurrences(all_events), len(selected)


def fetch_ics_feed_events(
    *,
    source: str,
    ics_url: str,
    calendar_name: str,
    window_start: date,
    window_end: date,
    tz_offset_minutes: int = 180,
    owner_email: str | None = None,
    allow_loopback_test: bool = False,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[CalendarEvent]:
    """Fetch and parse a private read-only iCal (`.ics`) feed over HTTPS."""
    safe_url = validate_calendar_https_url(
        ics_url,
        icloud_only=False,
        allow_loopback_test=allow_loopback_test,
        resolve_dns=not allow_loopback_test,
    )
    parsed = urlsplit(safe_url)
    handlers: list[Any] = [
        ProxyHandler({}),
        _SafeCalendarRedirect(
            origin_host=(parsed.hostname or "").lower(),
            origin_port=parsed.port,
            icloud_only=False,
            allow_loopback_test=allow_loopback_test,
        ),
    ]
    if not allow_loopback_test:
        handlers.append(_PinnedHTTPSHandler(context=ssl.create_default_context()))
    opener = build_opener(*handlers)
    req = Request(
        safe_url,
        headers={"User-Agent": "YAMIR-Calendar-ReadOnly/1.0", "Accept": "text/calendar, text/plain"},
        method="GET",
    )
    try:
        with opener.open(req, timeout=max(2.0, min(float(timeout), 30.0))) as resp:
            status = int(getattr(resp, "status", 200))
            if status != 200:
                raise CalendarSyncError(f"ICS feed fetch failed (HTTP {status})")
            buf = bytearray()
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                if len(buf) + len(chunk) > MAX_ICS_RESPONSE_BYTES:
                    raise CalendarSyncError("ICS feed exceeded 10 MiB size cap")
                buf.extend(chunk)
            ics_text = bytes(buf).decode("utf-8", errors="replace")
    except HTTPError as exc:
        raise CalendarSyncError(f"ICS feed fetch failed (HTTP {exc.code})") from None
    except (URLError, http.client.HTTPException, OSError, TimeoutError) as exc:
        raise CalendarSyncError(f"ICS feed network error ({type(exc).__name__})") from None

    return parse_ics_vevents(
        ics_text,
        source=source,
        calendar_name=calendar_name,
        window_start=window_start,
        window_end=window_end,
        tz_offset_minutes=tz_offset_minutes,
        owner_email=owner_email,
    )


# ---------------------------------------------------------------------------
# Atomic SQLite Schema Upgrade & Window Reconciliation (`health_live.db`)
# ---------------------------------------------------------------------------


_EXTRA_EVENT_COLUMNS: tuple[tuple[str, str], ...] = (
    ("external_uid", "TEXT"),
    ("calendar_name", "TEXT"),
    ("description", "TEXT"),
    ("location", "TEXT"),
    ("organizer", "TEXT"),
    ("attendees_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("participation_status", "TEXT"),
    ("all_day", "INTEGER NOT NULL DEFAULT 0"),
    ("updated_at", "TEXT"),
)


def ensure_calendar_events_schema(conn: sqlite3.Connection) -> None:
    """Create or safely migrate `yamir_day_events` and `yamir_calendar_sync_status`."""
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS yamir_day_events (
            event_id TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            start_local TEXT,
            end_local TEXT,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'manual',
            created_at TEXT NOT NULL
        )
        """
    )
    existing_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(yamir_day_events)").fetchall()}
    for col_name, col_ddl in _EXTRA_EVENT_COLUMNS:
        if col_name not in existing_cols:
            conn.execute(f"ALTER TABLE yamir_day_events ADD COLUMN {col_name} {col_ddl}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_yde_date_start ON yamir_day_events(date, start_local)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_yde_source_date ON yamir_day_events(source, date)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS yamir_calendar_sync_status (
            source TEXT PRIMARY KEY,
            last_sync_at TEXT NOT NULL,
            status TEXT NOT NULL,
            calendars_count INTEGER NOT NULL DEFAULT 0,
            events_synced INTEGER NOT NULL DEFAULT 0,
            window_start TEXT NOT NULL,
            window_end TEXT NOT NULL,
            error_code TEXT
        )
        """
    )


def sync_calendar_events_to_db(
    live_db_path: Path | str,
    *,
    source: str,
    events: Sequence[CalendarEvent],
    window_start: date,
    window_end: date,
    calendars_count: int = 1,
) -> dict[str, Any]:
    """Atomically reconcile synced events for ONE `source` inside `[window_start, window_end]` (`0600`).

    Never touches `source='manual'` or other calendar sources. Removes cancelled/moved instances
    of `source` inside the window and upserts all fresh events in one `BEGIN IMMEDIATE` transaction.
    """
    if source not in CALENDAR_SOURCES:
        raise ValidationError(f"Unsupported sync source: {source!r}")
    if window_start > window_end:
        raise ValidationError("window_start must be <= window_end")

    resolved = validate_safe_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)
    now_iso = utc_now_iso()
    win_s = window_start.isoformat()
    win_e = window_end.isoformat()

    filtered = _unique_occurrences([ev for ev in events if ev.source == source and win_s <= ev.date <= win_e])
    keep_ids = {ev.event_id() for ev in filtered}

    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    removed_count = 0
    try:
        ensure_calendar_events_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        existing_rows = conn.execute(
            "SELECT event_id FROM yamir_day_events WHERE source = ? AND date >= ? AND date <= ?",
            (source, win_s, win_e),
        ).fetchall()
        stale_ids = [str(r[0]) for r in existing_rows if str(r[0]) not in keep_ids]
        for sid in stale_ids:
            conn.execute("DELETE FROM yamir_day_events WHERE event_id = ?", (sid,))
            removed_count += 1

        for ev in filtered:
            att_json = json.dumps(list(ev.attendees), ensure_ascii=False, separators=(",", ":"))
            conn.execute(
                """
                INSERT INTO yamir_day_events (
                    event_id, date, start_local, end_local, title, category, source, created_at,
                    external_uid, calendar_name, description, location, organizer,
                    attendees_json, participation_status, all_day, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(event_id) DO UPDATE SET
                    end_local = excluded.end_local,
                    title = excluded.title,
                    category = excluded.category,
                    calendar_name = excluded.calendar_name,
                    description = excluded.description,
                    location = excluded.location,
                    organizer = excluded.organizer,
                    attendees_json = excluded.attendees_json,
                    participation_status = excluded.participation_status,
                    all_day = excluded.all_day,
                    updated_at = excluded.updated_at
                """,
                (
                    ev.event_id(),
                    ev.date,
                    ev.start_local,
                    ev.end_local,
                    ev.title,
                    ev.category,
                    source,
                    now_iso,
                    ev.external_uid,
                    ev.calendar_name,
                    ev.description,
                    ev.location,
                    ev.organizer,
                    att_json,
                    ev.participation_status,
                    1 if ev.all_day else 0,
                    now_iso,
                ),
            )

        conn.execute(
            """
            INSERT INTO yamir_calendar_sync_status (
                source, last_sync_at, status, calendars_count, events_synced, window_start, window_end, error_code
            ) VALUES (?, ?, 'ok', ?, ?, ?, ?, NULL)
            ON CONFLICT(source) DO UPDATE SET
                last_sync_at = excluded.last_sync_at,
                status = 'ok',
                calendars_count = excluded.calendars_count,
                events_synced = excluded.events_synced,
                window_start = excluded.window_start,
                window_end = excluded.window_end,
                error_code = NULL
            """,
            (source, now_iso, int(calendars_count), len(filtered), win_s, win_e),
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
        "source": source,
        "calendars_count": int(calendars_count),
        "events_synced": len(filtered),
        **calendar_people_counts(filtered),
        "events_removed": removed_count,
        "window_start": win_s,
        "window_end": win_e,
        "synced_at": now_iso,
    }


def record_calendar_sync_error(
    live_db_path: Path | str,
    *,
    source: str,
    error_code: str,
    window_start: date,
    window_end: date,
) -> None:
    """Record a sanitized sync error code (ZERO credentials or URLs) in `yamir_calendar_sync_status`."""
    if source not in CALENDAR_SOURCES:
        return
    resolved = validate_safe_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)
    now_iso = utc_now_iso()
    clean_err = re.sub(r"[^A-Za-z0-9_.:-]", "_", str(error_code or "sync_error"))[:80]
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    try:
        ensure_calendar_events_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT INTO yamir_calendar_sync_status (
                source, last_sync_at, status, calendars_count, events_synced, window_start, window_end, error_code
            ) VALUES (?, ?, 'error', 0, 0, ?, ?, ?)
            ON CONFLICT(source) DO UPDATE SET
                last_sync_at = excluded.last_sync_at,
                status = 'error',
                window_start = excluded.window_start,
                window_end = excluded.window_end,
                error_code = excluded.error_code
            """,
            (source, now_iso, window_start.isoformat(), window_end.isoformat(), clean_err),
        )
        conn.execute("COMMIT")
    finally:
        _chmod_0600_best_effort(resolved)
        conn.close()


def get_calendar_sync_statuses_ro(conn: sqlite3.Connection | None) -> dict[str, dict[str, Any]]:
    """Read-only lookup of calendar sync statuses for Screen 4 («Я») and diagnostics."""
    if conn is None:
        return {}
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='yamir_calendar_sync_status'"
    ).fetchone()
    if exists is None:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for r in conn.execute(
        """
        SELECT source, last_sync_at, status, calendars_count, events_synced, window_start, window_end, error_code
        FROM yamir_calendar_sync_status
        ORDER BY source ASC
        """
    ).fetchall():
        out[str(r["source"])] = {
            "source": str(r["source"]),
            "last_sync_at": str(r["last_sync_at"]),
            "status": str(r["status"]),
            "calendars_count": int(r["calendars_count"] or 0),
            "events_synced": int(r["events_synced"] or 0),
            "window_start": str(r["window_start"]),
            "window_end": str(r["window_end"]),
            "error_code": str(r["error_code"]) if r["error_code"] else None,
        }
    return out
