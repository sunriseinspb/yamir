"""Pure-stdlib NOAA astronomical solar calculator and adaptive circadian windows (MIT)."""

from __future__ import annotations

from datetime import date
import math
from typing import Any

from .config import DEFAULT_LAT, DEFAULT_LOCATION_LABEL, DEFAULT_LON, DEFAULT_TZ_OFFSET_MINUTES


def _minutes_to_hhmm(total_minutes: float) -> str:
    wrapped = int(round(total_minutes)) % (24 * 60)
    return f"{wrapped // 60:02d}:{wrapped % 60:02d}"


def compute_solar_day(
    target_date: date,
    *,
    lat: float = DEFAULT_LAT,
    lon: float = DEFAULT_LON,
    tz_offset_minutes: int = DEFAULT_TZ_OFFSET_MINUTES,
    location_label: str = DEFAULT_LOCATION_LABEL,
) -> dict[str, Any]:
    """Compute local sunrise, solar noon, sunset, and daylight duration using NOAA formulas."""
    day_of_year = target_date.timetuple().tm_yday
    gamma = 2.0 * math.pi / 365.0 * (day_of_year - 1)
    eq_time = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2.0 * gamma)
        - 0.040849 * math.sin(2.0 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2.0 * gamma)
        + 0.000907 * math.sin(2.0 * gamma)
        - 0.002697 * math.cos(3.0 * gamma)
        + 0.00148 * math.sin(3.0 * gamma)
    )
    lat_rad = math.radians(lat)
    zenith_rad = math.radians(90.833)
    cos_ha = (math.cos(zenith_rad) / (math.cos(lat_rad) * math.cos(decl))) - (
        math.tan(lat_rad) * math.tan(decl)
    )
    polar_state = "normal"
    if cos_ha > 1.0:
        polar_state = "polar_night"
        ha_deg = 0.0
    elif cos_ha < -1.0:
        polar_state = "polar_day"
        ha_deg = 180.0
    else:
        ha_deg = math.degrees(math.acos(cos_ha))

    solar_noon_min = 720.0 - 4.0 * lon - eq_time + float(tz_offset_minutes)
    sunrise_min = solar_noon_min - 4.0 * ha_deg
    sunset_min = solar_noon_min + 4.0 * ha_deg
    daylight_min = max(0.0, sunset_min - sunrise_min)
    dl_h, dl_m = divmod(int(round(daylight_min)), 60)

    return {
        "date": target_date.isoformat(),
        "location": location_label,
        "lat": round(lat, 4),
        "lon": round(lon, 4),
        "polar_state": polar_state,
        "sunrise_local": _minutes_to_hhmm(sunrise_min) if polar_state == "normal" else None,
        "solar_noon_local": _minutes_to_hhmm(solar_noon_min),
        "sunset_local": _minutes_to_hhmm(sunset_min) if polar_state == "normal" else None,
        "sunrise_minutes": int(round(sunrise_min)) if polar_state == "normal" else None,
        "sunset_minutes": int(round(sunset_min)) if polar_state == "normal" else None,
        "daylight_minutes": int(round(daylight_min)),
        "daylight_label": f"{dl_h}h {dl_m:02d}m",
        "evidence_level": "C2",
    }


def build_adaptive_circadian_windows(solar: dict[str, Any]) -> list[dict[str, Any]]:
    """Build 5 descriptive circadian guidance windows anchored to local sunrise and sunset."""
    sr = solar.get("sunrise_minutes")
    ss = solar.get("sunset_minutes")
    sunrise_m = int(sr) if isinstance(sr, int) else 7 * 60 + 30
    sunset_m = int(ss) if isinstance(ss, int) else 18 * 60 + 30
    bright_start = min(sunrise_m, 8 * 60 + 30)
    bright_end = bright_start + 90
    focus_end = max(bright_end + 120, min(sunset_m, 15 * 60 + 30))
    dim_start = max(19 * 60 + 30, min(sunset_m + 180, 21 * 60 + 30))

    return [
        {
            "key": "morning_light",
            "label": "Morning light anchor",
            "start": _minutes_to_hhmm(bright_start),
            "end": _minutes_to_hhmm(bright_end),
            "evidence_level": "C3",
        },
        {
            "key": "cognitive_peak",
            "label": "Primary focus window",
            "start": _minutes_to_hhmm(bright_end),
            "end": _minutes_to_hhmm(focus_end),
            "evidence_level": "C2",
        },
        {
            "key": "afternoon_buffer",
            "label": "Low-glare afternoon buffer",
            "start": _minutes_to_hhmm(focus_end),
            "end": _minutes_to_hhmm(dim_start),
            "evidence_level": "C2",
        },
        {
            "key": "evening_dim",
            "label": "Warm dim wind-down",
            "start": _minutes_to_hhmm(dim_start),
            "end": "23:00",
            "evidence_level": "C3",
        },
        {
            "key": "sleep_dark",
            "label": "Darkness & recovery",
            "start": "23:00",
            "end": _minutes_to_hhmm(bright_start),
            "evidence_level": "C3",
        },
    ]
