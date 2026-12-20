"""Public zero-leak runtime configuration and pure-stdlib SQLite helpers for standalone YAMIR 2.0 (GH-1)."""
from __future__ import annotations

from dataclasses import dataclass, field
import ipaddress
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from typing import Any, Callable, Mapping

from .types import APPROVAL_STATUSES, LIFE_ORIGINS, MemoryPlaneError, ValidationError

MIN_API_TOKEN_LENGTH = 24
MAX_TOKEN_FILE_BYTES = 4096
MAX_HA_SCENES_CONFIG_BYTES = 65536


class CompanionBridgeError(MemoryPlaneError):
    """Raised when an optional external companion life-state bridge fails."""


class CompanionConflictError(MemoryPlaneError):
    """Raised on optimistic-concurrency or idempotency conflict from companion bridge."""

    def __init__(self, message: str, *, current_version: int | None = None) -> None:
        super().__init__(message)
        self.current_version = current_version


def read_strict_token_file(
    token_file: Path | str, *, env_key: str | None = None, min_length: int = MIN_API_TOKEN_LENGTH
) -> str:
    """Read an ASCII Bearer token from an absolute non-symlink 0600/0400 file (`O_NOFOLLOW | O_NONBLOCK` + `fstat`)."""
    path = Path(token_file).expanduser()
    if not path.is_absolute() or path.is_symlink():
        raise ValidationError(f"Token file must be an absolute non-symlink path: {path}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(str(path), flags)
    except OSError as exc:
        raise ValidationError(f"Token file cannot be opened safely: {path}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or (st.st_mode & 0o077) != 0 or not (0 < st.st_size <= MAX_TOKEN_FILE_BYTES):
            raise ValidationError(f"Token file must be a regular 0600/0400 file <= {MAX_TOKEN_FILE_BYTES} bytes: {path}")
        raw = os.read(fd, MAX_TOKEN_FILE_BYTES + 1)
    finally:
        os.close(fd)
    if len(raw) > MAX_TOKEN_FILE_BYTES:
        raise ValidationError(f"Token file exceeds {MAX_TOKEN_FILE_BYTES} bytes")
    token = ""
    for line in raw.decode("utf-8").splitlines():
        clean = line.strip()
        if not clean or clean.startswith("#"):
            continue
        if env_key and clean.startswith(f"{env_key}="):
            clean = clean.split("=", 1)[1].strip().strip('"').strip("'")
        token = clean
        break
    if len(token) < min_length or any(ord(c) <= 32 or ord(c) >= 127 for c in token):
        raise ValidationError(f"Token must be >= {min_length} printable ASCII characters")
    return token
_FORBIDDEN_SYSTEM_SUBTREES: tuple[str, ...] = (
    "/etc", "/private/etc", "/usr", "/bin", "/sbin", "/system", "/dev", "/proc",
    "/sys", "/boot", "/lib", "/lib64", "/run", "/root", "/library", "/applications",
)
_BARE_CONTAINER_ROOTS: frozenset[str] = frozenset({
    "/", "/users", "/home", "/volumes", "/mnt", "/media", "/opt", "/srv",
    "/private", "/var", "/private/var", "/var/lib", "/private/var/lib", "/tmp", "/private/tmp",
})
_BLOCKED_EXACT_SEGMENTS: frozenset[str] = frozenset({
    ".ssh", ".aws", ".gnupg", ".kube", ".docker", ".gcloud", ".azure", ".netrc",
    ".pgpass", ".npmrc", ".pypirc", ".git-credentials", "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa",
})
_SSH_KEY_PREFIXES: tuple[str, ...] = ("id_rsa.", "id_ed25519.", "id_ecdsa.", "id_dsa.")
_SECRET_PATH_SEGMENTS: tuple[str, ...] = (
    "secret", "token", "cookie", "auth", "keychain", "credential", "password", "passwd", "shadow",
)
_BLOCKED_HA_SCRIPT_FRAGMENTS: tuple[str, ...] = (
    "lock", "unlock", "alarm", "disarm", "camera", "shell_command",
    "hassio", "secret", "token", "password", "pin", "code",
)
_SCENE_SLUG_RE = re.compile(r"^[a-z0-9_]{1,40}$")
_SCENE_ENTITY_RE = re.compile(r"^script\.[a-z0-9_]{1,64}$")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_SQL_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
_FORBIDDEN_DDL_TOKENS: tuple[str, ...] = (";", "--", "/*", "*/", "\x00")
_GENERIC_PRIVACY_BARRIER_RE = re.compile(
    r"(?:sk-(?:or-v1-)?[A-Za-z0-9_-]{16,}|\bBearer\s+[A-Za-z0-9._~+/=-]{16,}|"
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\bBEGIN PRIVATE KEY\b|"
    r"(?:^|[\s/\\'\"`])\.env(?:\.[A-Za-z0-9_-]+)?(?=$|[\s'\"`]))",
    re.IGNORECASE,
)
DEFAULT_HA_SCENE_SCRIPTS: dict[str, str] = {
    "evening_circadian": "script.home_evening_circadian",
    "bedroom_presleep": "script.home_bedroom_presleep",
    "morning_focus": "script.home_morning_focus",
    "air_refresh": "script.home_air_refresh",
    "cancel": "script.home_cancel",
}
DEFAULT_HA_SCENE_DESCRIPTIONS_RU: dict[str, str] = {
    "evening_circadian": "Вечерний циркадный тёплый приглушённый свет",
    "bedroom_presleep": "Подготовка спальни ко сну: свет и микроклимат",
    "morning_focus": "Утренний рабочий свет для фокуса",
    "air_refresh": "Проветривание и обновление воздуха",
    "cancel": "Отмена активных временных сценариев дома",
}


def check_blocked_path_parts(parts: tuple[str, ...], extra_fn: Callable[[str], bool] | None = None) -> None:
    for raw_part in parts:
        part = raw_part.strip().lower().replace("ё", "е")
        if not part:
            continue
        if part == "..":
            raise ValidationError("Path traversal '..' segment is forbidden")
        if extra_fn is not None and extra_fn(part):
            raise ValidationError("Path references a blocked private segment")
        if part.startswith(".env") or ".env." in part or part.endswith(".env"):
            raise ValidationError("Path references a blocked env file")
        if part in _BLOCKED_EXACT_SEGMENTS or part.startswith(_SSH_KEY_PREFIXES):
            raise ValidationError("Path references a blocked credential/dotfile segment")
        if any(seg in part for seg in _SECRET_PATH_SEGMENTS):
            raise ValidationError("Path references a blocked secret/auth segment")


def _has_blocked_segment(parts: tuple[str, ...], extra_fn: Callable[[str], bool] | None = None) -> bool:
    try:
        check_blocked_path_parts(parts, extra_fn)
        return False
    except ValidationError:
        return True


def is_forbidden_system_db_path(resolved: Path, *, is_data_root: bool = False) -> bool:
    res_str = str(resolved)
    if not res_str or "\x00" in res_str:
        return True
    norm_str = res_str.rstrip("/") or "/"
    low_str = norm_str.lower()
    if low_str in _BARE_CONTAINER_ROOTS or any(low_str == r or low_str.startswith(f"{r}/") for r in _FORBIDDEN_SYSTEM_SUBTREES):
        return True
    low_parts = tuple(p.lower() for p in resolved.parts)
    if is_data_root and len(low_parts) == 3 and low_parts[1] in ("users", "home"):
        return True
    try:
        home_norm = str(Path.home().resolve(strict=False)).rstrip("/") or "/"
    except (OSError, RuntimeError, ValueError):
        home_norm = ""
    if home_norm and (norm_str == home_norm or (not is_data_root and (str(resolved.parent).rstrip("/") or "/") == home_norm)):
        return True
    if low_str.startswith(("/var/", "/private/")):
        is_tmp = low_str.startswith("/private/tmp/")
        is_var_lib = len(low_parts) >= 4 and low_parts[:3] == ("/", "var", "lib") and bool(low_parts[3])
        is_pvar_lib = len(low_parts) >= 5 and low_parts[:4] == ("/", "private", "var", "lib") and bool(low_parts[4])
        is_mac_tmp = (
            (len(low_parts) >= 8 and low_parts[:4] == ("/", "private", "var", "folders") and low_parts[6] == "t")
            or (len(low_parts) >= 7 and low_parts[:3] == ("/", "var", "folders") and low_parts[5] == "t")
        )
        if not (is_tmp or is_var_lib or is_pvar_lib or is_mac_tmp):
            return True
    return False


def _parse_env_data_root(raw: str | None, extra_fn: Callable[[str], bool] | None = None) -> str | None:
    if not raw or not raw.strip() or "\x00" in raw:
        return None
    try:
        cand = Path(raw.strip()).expanduser()
        if not cand.is_absolute() or ".." in cand.parts or _has_blocked_segment(cand.parts, extra_fn):
            return None
        resolved = cand.resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        return None
    if is_forbidden_system_db_path(resolved, is_data_root=True) or _has_blocked_segment(resolved.parts, extra_fn):
        return None
    return str(resolved)


def is_private_or_loopback_vlm_host(raw_host: str) -> bool:
    host = str(raw_host or "").strip().lower().strip("[]")
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if ip.is_unspecified or ip.is_multicast or ip.is_link_local:
        return False
    if ip.is_loopback:
        return True
    if isinstance(ip, ipaddress.IPv4Address):
        b0, b1 = ip.packed[0], ip.packed[1]
        return (b0 == 10) or (b0 == 172 and 16 <= b1 <= 31) or (b0 == 192 and b1 == 168) or (b0 == 100 and 64 <= b1 <= 127)
    return isinstance(ip, ipaddress.IPv6Address) and (ip.packed[0] & 0xFE) == 0xFC


def parse_allowed_vlm_hosts_env(raw_env: str | None, *, strict: bool = True) -> frozenset[str]:
    if not raw_env or not raw_env.strip():
        return frozenset()
    out: set[str] = set()
    for token in raw_env.split(","):
        clean = token.strip().lower().strip("[]")
        if not clean:
            continue
        if not is_private_or_loopback_vlm_host(clean):
            if strict:
                raise ValidationError(f"Disallowed public or non-private VLM host: {token!r}")
            continue
        out.add("localhost" if clean == "localhost" else str(ipaddress.ip_address(clean)))
    return frozenset(out)


def validate_ha_scene_script_entity(entity_id: str, *, slug: str | None = None) -> str:
    clean = str(entity_id or "").strip().lower()
    if not _SCENE_ENTITY_RE.fullmatch(clean):
        raise ValidationError(f"Invalid HA scene script entity_id: {entity_id!r}")
    if slug is not None and not _SCENE_SLUG_RE.fullmatch(slug):
        raise ValidationError(f"Invalid HA scene intent slug: {slug!r}")
    targets = (clean.split(".", 1)[1], slug) if slug else (clean.split(".", 1)[1],)
    if any(frag in t for t in targets for frag in _BLOCKED_HA_SCRIPT_FRAGMENTS):
        raise ValidationError(f"HA scene script references blocked sensitive fragment: {entity_id!r}")
    return clean


def _read_ha_scenes_config_bytes(raw: str, extra_fn: Callable[[str], bool] | None = None) -> bytes:
    if "\x00" in raw:
        raise ValidationError("Invalid YAMIR_HA_SCENES_CONFIG containing null byte")
    if raw.startswith("{"):
        data = raw.encode("utf-8")
        if len(data) > MAX_HA_SCENES_CONFIG_BYTES:
            raise ValidationError("YAMIR_HA_SCENES_CONFIG exceeds 64 KiB limit")
        return data
    p = Path(raw).expanduser()
    if not p.is_absolute() or ".." in p.parts:
        raise ValidationError("YAMIR_HA_SCENES_CONFIG path must be absolute without '..'")
    check_blocked_path_parts(p.parts, extra_fn)
    if p.is_symlink():
        raise ValidationError("YAMIR_HA_SCENES_CONFIG must not be a symlink")
    check_blocked_path_parts(p.resolve(strict=False).parts, extra_fn)
    try:
        fd = os.open(str(p), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError as exc:
        raise ValidationError(f"Cannot open YAMIR_HA_SCENES_CONFIG: {exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_HA_SCENES_CONFIG_BYTES:
            raise ValidationError("YAMIR_HA_SCENES_CONFIG must be a regular file <= 64 KiB")
        chunks, total = [], 0
        while chunk := os.read(fd, 8192):
            total += len(chunk)
            if total > MAX_HA_SCENES_CONFIG_BYTES:
                raise ValidationError("YAMIR_HA_SCENES_CONFIG exceeds 64 KiB limit")
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _load_ha_scenes_from_env(extra_fn: Callable[[str], bool] | None = None) -> tuple[dict[str, str], dict[str, str]]:
    scripts, descriptions = dict(DEFAULT_HA_SCENE_SCRIPTS), dict(DEFAULT_HA_SCENE_DESCRIPTIONS_RU)
    raw = os.environ.get("YAMIR_HA_SCENES_CONFIG", "").strip()
    if not raw:
        return scripts, descriptions
    try:
        decoded = json.loads(_read_ha_scenes_config_bytes(raw, extra_fn).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValidationError(f"Invalid YAMIR_HA_SCENES_CONFIG JSON: {exc}") from exc
    if not isinstance(decoded, Mapping):
        raise ValidationError("YAMIR_HA_SCENES_CONFIG must decode to a JSON object")
    raw_scripts = decoded.get("scripts") if isinstance(decoded.get("scripts"), Mapping) else decoded
    for k, v in raw_scripts.items():
        if k == "descriptions_ru" and isinstance(v, Mapping):
            continue
        slug = str(k or "").strip().lower()
        scripts[slug] = validate_ha_scene_script_entity(str(v or ""), slug=slug)
    if isinstance(decoded.get("descriptions_ru"), Mapping):
        for k, v in decoded["descriptions_ru"].items():
            slug = str(k or "").strip().lower()
            if slug in scripts and isinstance(v, str) and (cleaned := _CTRL_CHARS_RE.sub("", v).strip()[:200]):
                descriptions[slug] = cleaned
    return scripts, descriptions


@dataclass(frozen=True)
class YamirHostProfile:
    default_lat: float = 51.5074
    default_lon: float = -0.1278
    default_city_ru: str = "Локальный профиль"
    default_city_en: str = "Local Profile"
    allowed_db_roots: tuple[str, ...] = field(default_factory=tuple)
    default_muse_raw_root: Path = field(default_factory=lambda: Path(os.environ.get("YAMIR_RAW_DIR") or (Path.home() / ".yamir" / "raw-muse")))
    allowed_vlm_hosts: frozenset[str] = field(default_factory=lambda: frozenset({"127.0.0.1", "localhost", "::1"}))
    ha_scene_scripts: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_HA_SCENE_SCRIPTS))
    ha_scene_descriptions_ru: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_HA_SCENE_DESCRIPTIONS_RU))
    extra_blocked_path_segment_fn: Callable[[str], bool] | None = None
    extra_text_privacy_barrier_fn: Callable[[str], bool] | None = None
    legacy_companion_flag_key: str | None = None
    legacy_widget_prefix: str | None = None
    work_calendar_display_spec: dict[str, str] | None = None
    default_neurolab_url: str = "http://127.0.0.1:8797"
    neurolab_route_label: str = "direct"
    extra_allowed_http_hosts: tuple[str, ...] = ()
    allow_cgnat_neurolab_proxy: bool = False
    companion_client_factory: Callable[..., Any] | None = None
    companion_exc_types_fn: Callable[[], tuple[tuple[type[BaseException], ...], tuple[type[BaseException], ...]]] | None = None
    zdr_client_factory: Callable[..., Any] | None = None
    questionnaire_default_fn: Callable[[], dict[str, Any]] | None = None
    questionnaire_prepare_fn: Callable[[Mapping[str, Any], Mapping[str, Any] | None], tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]] | None = None
    extra_calendar_sources: dict[str, str] = field(default_factory=lambda: {"work_caldav": "Work CalDAV / iCal"})
    extra_source_labels_ru: dict[str, str] = field(default_factory=dict)


def companion_exc_types() -> tuple[tuple[type[BaseException], ...], tuple[type[BaseException], ...]]:
    fn = get_yamir_host_profile().companion_exc_types_fn
    return fn() if fn is not None else ((CompanionConflictError,), (CompanionBridgeError,))


def build_standalone_host_profile() -> YamirHostProfile:
    roots: list[str] = []
    for cand in (
        Path.home() / ".yamir", Path.home() / ".local" / "share" / "yamir",
        Path("/var/lib/yamir"), Path("/private/var/lib/yamir"), Path("/data"), Path("/tmp"), Path("/private/tmp"),
    ):
        for variant in (str(cand), str(cand.resolve(strict=False))):
            if variant not in roots:
                roots.append(variant)
    if (env_root := _parse_env_data_root(os.environ.get("YAMIR_DATA_ROOT"))) and env_root not in roots:
        roots.append(env_root)
    vlm_extra = parse_allowed_vlm_hosts_env(os.environ.get("YAMIR_ALLOWED_VLM_HOSTS"), strict=False)
    scripts, descriptions = _load_ha_scenes_from_env()
    return YamirHostProfile(
        allowed_db_roots=tuple(roots),
        default_muse_raw_root=Path(os.environ.get("YAMIR_RAW_DIR") or (Path.home() / ".yamir" / "raw-muse")),
        allowed_vlm_hosts=frozenset({"127.0.0.1", "localhost", "::1"}) | vlm_extra,
        ha_scene_scripts=scripts,
        ha_scene_descriptions_ru=descriptions,
    )


_REGISTERED_HOST_PROFILE: YamirHostProfile | None = None


def register_yamir_host_profile(profile: YamirHostProfile) -> None:
    global _REGISTERED_HOST_PROFILE
    _REGISTERED_HOST_PROFILE = profile


def get_yamir_host_profile() -> YamirHostProfile:
    if os.environ.get("YAMIR_PUBLIC_PROFILE") == "1" or _REGISTERED_HOST_PROFILE is None:
        return build_standalone_host_profile()
    return _REGISTERED_HOST_PROFILE


def resolve_allowed_db_roots(base_roots: tuple[str, ...] | None = None) -> tuple[str, ...]:
    prof = get_yamir_host_profile()
    roots = list(base_roots if base_roots is not None else prof.allowed_db_roots)
    if (env_root := _parse_env_data_root(os.environ.get("YAMIR_DATA_ROOT"), prof.extra_blocked_path_segment_fn)) and env_root not in roots:
        roots.append(env_root)
    return tuple(roots)


def resolve_allowed_vlm_hosts(base_hosts: frozenset[str] | None = None) -> frozenset[str]:
    roots = base_hosts if base_hosts is not None else get_yamir_host_profile().allowed_vlm_hosts
    extra = parse_allowed_vlm_hosts_env(os.environ.get("YAMIR_ALLOWED_VLM_HOSTS"), strict=True)
    return frozenset(h for h in (roots | extra) if is_private_or_loopback_vlm_host(h))


def resolve_ha_scene_script(intent_id: str, *, allow_cancel: bool = False) -> str:
    if not isinstance(intent_id, str):
        raise ValidationError(f"home_intent must be a string, got {type(intent_id).__name__}")
    clean = intent_id.strip().lower()
    if clean == "cancel" and not allow_cancel:
        raise ValidationError("cancel is not a scene intent; pass allow_cancel=True for cancel actions")
    prof = get_yamir_host_profile()
    scripts = dict(prof.ha_scene_scripts)
    if os.environ.get("YAMIR_HA_SCENES_CONFIG", "").strip():
        scripts.update(_load_ha_scenes_from_env(prof.extra_blocked_path_segment_fn)[0])
    if (entity_id := scripts.get(clean)) is None:
        raise ValidationError(f"Unknown or disallowed home_intent: {intent_id!r}")
    return validate_ha_scene_script_entity(entity_id, slug=clean)


def is_blocked_by_privacy_barrier(text: str) -> bool:
    if not isinstance(text, str) or not text:
        return False
    if _GENERIC_PRIVACY_BARRIER_RE.search(text):
        return True
    extra_fn = get_yamir_host_profile().extra_text_privacy_barrier_fn
    return bool(extra_fn is not None and extra_fn(text))


def _validate_positive_int_opt(value: Any, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValidationError(f"{field_name} must be an integer >= 1")
    return value


def _resolve_provenance(origin: Any = None, approval_status: Any = None, *, default_origin: str = "user_fact", default_approval: str = "confirmed") -> tuple[str, str]:
    eff_origin = default_origin if origin is None else origin
    if not isinstance(eff_origin, str) or eff_origin not in LIFE_ORIGINS:
        raise ValidationError(f"Invalid origin: {eff_origin!r}")
    eff_approval = ("pending_review" if eff_origin == "system_proposal" else default_approval) if approval_status is None else approval_status
    if not isinstance(eff_approval, str) or eff_approval not in APPROVAL_STATUSES:
        raise ValidationError(f"Invalid approval_status: {eff_approval!r}")
    return eff_origin, eff_approval


def _is_protected_from_proposal(existing: sqlite3.Row | Mapping[str, Any] | None, new_origin: str) -> bool:
    if existing is None or new_origin != "system_proposal":
        return False
    ex_origin = str(existing["origin"]) if "origin" in existing.keys() and existing["origin"] else "user_fact"
    ex_approval = str(existing["approval_status"]) if "approval_status" in existing.keys() and existing["approval_status"] else "confirmed"
    return ex_origin == "user_fact" or ex_approval in ("confirmed", "edited", "rejected")


def _preserve_reconciled_approval(existing: sqlite3.Row | Mapping[str, Any] | None, requested_approval: str, *, allow_explicit_transition: bool = False) -> str:
    if existing is None or allow_explicit_transition:
        return requested_approval
    ex_approval = str(existing["approval_status"]) if "approval_status" in existing.keys() and existing["approval_status"] else "confirmed"
    if ex_approval in ("edited", "rejected") and requested_approval in ("pending_review", "confirmed"):
        return ex_approval
    return ex_approval if (ex_approval == "confirmed" and requested_approval == "pending_review") else requested_approval


def _validate_sql_ident(name: Any, kind: str) -> str:
    if not isinstance(name, str) or not _SQL_IDENT_RE.fullmatch(name):
        raise ValidationError(f"Invalid SQL {kind}: {name!r}")
    return name


def _existing_table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    tbl = _validate_sql_ident(table_name, "table_name")
    return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}


def _add_column_if_missing(conn: sqlite3.Connection, table_name: str, col_name: str, col_ddl: str, existing_cols: set[str]) -> None:
    tbl, col = _validate_sql_ident(table_name, "table_name"), _validate_sql_ident(col_name, "col_name")
    if not isinstance(col_ddl, str) or not col_ddl.strip() or any(tok in col_ddl for tok in _FORBIDDEN_DDL_TOKENS):
        raise ValidationError(f"Invalid SQL column DDL for {col!r}")
    if col not in existing_cols:
        conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {col_ddl}")
        existing_cols.add(col)

