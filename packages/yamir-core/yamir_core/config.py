"""Environment and CLI configuration for YAMIR Core (MIT, zero hardcoded personal paths)."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path

DEFAULT_LAT = 51.5074
DEFAULT_LON = -0.1278
DEFAULT_TZ_OFFSET_MINUTES = 0
DEFAULT_LOCATION_LABEL = "Local"


def _parse_bounded_float(raw: str | None, *, default: float, lo: float, hi: float, name: str) -> float:
    if raw is None or not str(raw).strip():
        return default
    try:
        val = float(str(raw).strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be a finite float") from exc
    if not math.isfinite(val) or val < lo or val > hi:
        raise ValueError(f"{name} must be in [{lo}, {hi}]")
    return val


def _parse_bounded_int(raw: str | None, *, default: int, lo: int, hi: int, name: str) -> int:
    if raw is None or not str(raw).strip():
        return default
    try:
        val = int(str(raw).strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if val < lo or val > hi:
        raise ValueError(f"{name} must be in [{lo}, {hi}]")
    return val


def _validate_path(raw: str | Path, *, name: str) -> Path:
    text = str(raw).strip()
    if not text or "\x00" in text:
        raise ValueError(f"{name} must be a non-empty path without null bytes")
    p = Path(text).expanduser()
    if ".." in p.parts:
        raise ValueError(f"{name} must not contain parent traversal ('..')")
    return p


@dataclass(frozen=True)
class YamirConfig:
    """Explicit runtime configuration sourced solely from env vars or CLI arguments."""

    db_path: Path
    state_path: Path
    raw_dir: Path
    tz_offset_minutes: int = DEFAULT_TZ_OFFSET_MINUTES
    lat: float = DEFAULT_LAT
    lon: float = DEFAULT_LON
    location_label: str = DEFAULT_LOCATION_LABEL

    @classmethod
    def from_env(
        cls,
        *,
        db_path: Path | str | None = None,
        state_path: Path | str | None = None,
        raw_dir: Path | str | None = None,
    ) -> "YamirConfig":
        db_p = _validate_path(db_path or os.environ.get("YAMIR_DB_PATH") or "./yamir_demo.db", name="YAMIR_DB_PATH")
        st_p = _validate_path(
            state_path or os.environ.get("YAMIR_STATE_PATH") or "./yamir_state.json",
            name="YAMIR_STATE_PATH",
        )
        raw_p = _validate_path(raw_dir or os.environ.get("YAMIR_RAW_DIR") or "./raw_sessions", name="YAMIR_RAW_DIR")
        tz_off = _parse_bounded_int(
            os.environ.get("YAMIR_TZ_OFFSET_MINUTES"),
            default=DEFAULT_TZ_OFFSET_MINUTES,
            lo=-840,
            hi=840,
            name="YAMIR_TZ_OFFSET_MINUTES",
        )
        lat = _parse_bounded_float(
            os.environ.get("YAMIR_LAT"),
            default=DEFAULT_LAT,
            lo=-66.0,
            hi=66.0,
            name="YAMIR_LAT",
        )
        lon = _parse_bounded_float(
            os.environ.get("YAMIR_LON"),
            default=DEFAULT_LON,
            lo=-180.0,
            hi=180.0,
            name="YAMIR_LON",
        )
        loc_raw = (os.environ.get("YAMIR_LOCATION_LABEL") or DEFAULT_LOCATION_LABEL).strip()
        loc = loc_raw[:80] if loc_raw else DEFAULT_LOCATION_LABEL
        return cls(
            db_path=db_p,
            state_path=st_p,
            raw_dir=raw_p,
            tz_offset_minutes=tz_off,
            lat=lat,
            lon=lon,
            location_label=loc,
        )
