"""Pure stdlib NOAA astronomical solar & adaptive circadian module for YAMIR (Track 2).

Computes exact local civil dawn, sunrise, solar noon, sunset, civil dusk, and daylight
duration for any civil date and geographic coordinates (configurable via host profile or
`YAMIR_LAT`, `YAMIR_LON`, `YAMIR_CITY_RU`), with zero network calls and zero third-party
dependencies.

Epistemic boundary:
- Solar times are exact astronomical calculations (`C4`).
- Behavioral circadian windows are cautious `C2` proxies combining local daylight geometry
  with typical/observed sleep anchor (never lab DLMO phase; `not_a_diagnosis=True`).
"""

from __future__ import annotations

from datetime import date
import math
import os
from typing import Any

from .yamir_runtime_config import get_yamir_host_profile

_HOST_PROFILE = get_yamir_host_profile()
DEFAULT_LAT: float = _HOST_PROFILE.default_lat
DEFAULT_LON: float = _HOST_PROFILE.default_lon
DEFAULT_CITY_RU: str = _HOST_PROFILE.default_city_ru
_INITIAL_DEFAULT_LAT: float = DEFAULT_LAT
_INITIAL_DEFAULT_LON: float = DEFAULT_LON
_INITIAL_DEFAULT_CITY_RU: str = DEFAULT_CITY_RU

CIRCADIAN_SOLAR_DISCLAIMER = (
    "Восход и закат рассчитаны астрономически (NOAA, C4) для твоей широты; "
    "окна бодрости и спада — поведенческий ориентир (C2), не лабораторный DLMO и не диагноз."
)


def resolve_location_config(
    *,
    lat: float | None = None,
    lon: float | None = None,
    city_ru: str | None = None,
) -> tuple[float, float, str]:
    def _env_float(name: str, fallback: float, lo: float, hi: float) -> float:
        raw = os.environ.get(name, "").strip()
        if not raw:
            return fallback
        try:
            v = float(raw)
        except ValueError:
            return fallback
        return v if (math.isfinite(v) and lo <= v <= hi) else fallback

    prof = get_yamir_host_profile()
    base_lat = prof.default_lat if DEFAULT_LAT is _INITIAL_DEFAULT_LAT else DEFAULT_LAT
    base_lon = prof.default_lon if DEFAULT_LON is _INITIAL_DEFAULT_LON else DEFAULT_LON
    base_city = prof.default_city_ru if DEFAULT_CITY_RU is _INITIAL_DEFAULT_CITY_RU else DEFAULT_CITY_RU
    eff_lat = lat if (lat is not None and -66.0 <= lat <= 66.0) else _env_float("YAMIR_LAT", base_lat, -66.0, 66.0)
    eff_lon = lon if (lon is not None and -180.0 <= lon <= 180.0) else _env_float("YAMIR_LON", base_lon, -180.0, 180.0)
    eff_city = (city_ru or os.environ.get("YAMIR_CITY_RU", "").strip() or base_city)[:60]
    return float(eff_lat), float(eff_lon), eff_city


def _fmt_minutes(total_min: float | None) -> str | None:
    if total_min is None or not math.isfinite(total_min):
        return None
    m = int(round(total_min)) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


def _solar_event_minutes(
    ref_date: date,
    *,
    lat: float,
    lon: float,
    tz_offset_minutes: int,
    zenith_deg: float,
) -> tuple[float | None, float | None, float]:
    """NOAA fractional-year approximation returning `(rise_min, set_min, noon_min)` in local time."""
    doy = ref_date.timetuple().tm_yday
    # Fractional year in radians at local noon
    gamma = (2.0 * math.pi / 365.0) * (doy - 1)

    eqtime = 229.18 * (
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
        + 0.001480 * math.sin(3.0 * gamma)
    )

    solar_noon_min = 720.0 - 4.0 * lon - eqtime + float(tz_offset_minutes)

    lat_rad = math.radians(lat)
    zen_rad = math.radians(zenith_deg)
    cos_ha = (math.cos(zen_rad) / (math.cos(lat_rad) * math.cos(decl))) - (math.tan(lat_rad) * math.tan(decl))
    if cos_ha > 1.0:
        return None, None, solar_noon_min  # Polar night
    if cos_ha < -1.0:
        return 0.0, 1440.0, solar_noon_min  # Polar day / white nights civil twilight

    ha_deg = math.degrees(math.acos(cos_ha))
    rise_min = solar_noon_min - 4.0 * ha_deg
    set_min = solar_noon_min + 4.0 * ha_deg
    return rise_min, set_min, solar_noon_min


def compute_solar_day(
    ref_date: date,
    *,
    lat: float | None = None,
    lon: float | None = None,
    tz_offset_minutes: int = 180,
    city_ru: str | None = None,
) -> dict[str, Any]:
    """Compute exact local sunrise, sunset, solar noon, civil twilight, and daylight hours."""
    eff_lat, eff_lon, eff_city = resolve_location_config(lat=lat, lon=lon, city_ru=city_ru)
    sunrise_m, sunset_m, noon_m = _solar_event_minutes(
        ref_date,
        lat=eff_lat,
        lon=eff_lon,
        tz_offset_minutes=tz_offset_minutes,
        zenith_deg=90.833,
    )
    dawn_m, dusk_m, _ = _solar_event_minutes(
        ref_date,
        lat=eff_lat,
        lon=eff_lon,
        tz_offset_minutes=tz_offset_minutes,
        zenith_deg=96.0,
    )
    daylight_min = (
        max(0.0, sunset_m - sunrise_m)
        if (sunrise_m is not None and sunset_m is not None)
        else 0.0
    )
    dl_h = int(daylight_min // 60)
    dl_m = int(round(daylight_min % 60))
    if dl_m == 60:
        dl_h += 1
        dl_m = 0

    if daylight_min < 450.0:
        season_mode = "short_winter_day"
        light_note_ru = (
            f"Короткий световой день ({dl_h} ч {dl_m:02d} мин, рассвет в {_fmt_minutes(sunrise_m)}): "
            f"до восхода поможет яркий нейтральный рабочий свет, а ранний закат в {_fmt_minutes(sunset_m)} "
            f"не означает ранний отбой — приглушай свет за 2 ч до сна."
        )
    elif daylight_min > 1020.0:
        season_mode = "white_nights_long_day"
        light_note_ru = (
            f"Очень длинный световой день ({dl_h} ч {dl_m:02d} мин, закат в {_fmt_minutes(sunset_m)}): "
            f"вечером для выработки мелатонина особенно важны плотные шторы и тёплый приглушённый свет."
        )
    else:
        season_mode = "balanced_daylight"
        light_note_ru = (
            f"Световой день {dl_h} ч {dl_m:02d} мин (рассвет {_fmt_minutes(sunrise_m)}, закат {_fmt_minutes(sunset_m)}): "
            f"утренний естественный свет в первый час после пробуждения стабилизирует ритм."
        )

    return {
        "city_ru": eff_city,
        "lat": round(eff_lat, 4),
        "lon": round(eff_lon, 4),
        "date": ref_date.isoformat(),
        "civil_dawn_local": _fmt_minutes(dawn_m),
        "sunrise_local": _fmt_minutes(sunrise_m),
        "solar_noon_local": _fmt_minutes(noon_m),
        "sunset_local": _fmt_minutes(sunset_m),
        "civil_dusk_local": _fmt_minutes(dusk_m),
        "sunrise_minutes": round(sunrise_m, 1) if sunrise_m is not None else None,
        "sunset_minutes": round(sunset_m, 1) if sunset_m is not None else None,
        "dawn_minutes": round(dawn_m, 1) if dawn_m is not None else None,
        "dusk_minutes": round(dusk_m, 1) if dusk_m is not None else None,
        "daylight_minutes": round(daylight_min, 1),
        "daylight_label_ru": f"{dl_h} ч {dl_m:02d} мин",
        "season_mode": season_mode,
        "light_note_ru": light_note_ru,
    }


def build_solar_aware_circadian(
    ref_date: date,
    *,
    typical_wake_hour: float = 7.5,
    recent_sleep_days: int = 0,
    recent_sleep_median_hours: float | None = None,
    sleep_source_id: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    tz_offset_minutes: int = 180,
    city_ru: str | None = None,
) -> dict[str, Any]:
    """Combine exact local solar geometry with wake anchor to produce honest circadian windows."""
    solar = compute_solar_day(
        ref_date,
        lat=lat,
        lon=lon,
        tz_offset_minutes=tz_offset_minutes,
        city_ru=city_ru,
    )
    wake_m = max(4.5, min(11.5, float(typical_wake_hour))) * 60.0
    sunrise_m = solar["sunrise_minutes"]
    sunset_m = solar["sunset_minutes"]

    # Anchor morning natural light cue cleanly to sunrise when sunrise is near wake,
    # or explicitly note artificial bright-light bridge when waking before winter sunrise.
    if sunrise_m is not None and sunrise_m > wake_m + 45.0:
        morning_label = f"Утренний старт (рассвет поздно — в {solar['sunrise_local']}, нужен яркий рабочий свет)"
        light_start_m = wake_m
        light_end_m = min(sunrise_m + 30.0, wake_m + 120.0)
    elif sunrise_m is not None:
        morning_label = f"Естественный свет после рассвета ({solar['sunrise_local']})"
        light_start_m = max(wake_m, sunrise_m - 15.0)
        light_end_m = light_start_m + 60.0
    else:
        morning_label = "Утренний свет и запуск ритма"
        light_start_m = wake_m
        light_end_m = wake_m + 60.0

    # Evening wind-down: ~2h before target bedtime (~wake + 16h), respecting early winter sunset vs late white nights
    target_sleep_m = wake_m + 16.0 * 60.0
    wind_start_m = target_sleep_m - 110.0
    if sunset_m is not None and sunset_m < wind_start_m - 180.0:
        wind_label = f"Снижение света ко сну (закат ранний в {solar['sunset_local']} — теплее свет после 21:00)"
    elif sunset_m is not None and sunset_m > wind_start_m:
        wind_label = f"Принудительное приглушение (закат поздно в {solar['sunset_local']}, шторы + тёплый свет)"
    else:
        wind_label = "Закат и мягкий переход ко сну (тёплый свет < 2700 K)"

    windows = [
        {
            "phase": "morning_light",
            "label_ru": morning_label,
            "start_local": _fmt_minutes(light_start_m),
            "end_local": _fmt_minutes(light_end_m),
            "start_min": round(light_start_m),
            "end_min": round(light_end_m),
        },
        {
            "phase": "primary_peak",
            "label_ru": "Главное окно глубокого фокуса (сложные задачи)",
            "start_local": _fmt_minutes(wake_m + 120.0),
            "end_local": _fmt_minutes(wake_m + 300.0),
            "start_min": round(wake_m + 120.0),
            "end_min": round(wake_m + 300.0),
        },
        {
            "phase": "midday_dip",
            "label_ru": "Дневной спад · пауза 10–12 мин или рутина",
            "start_local": _fmt_minutes(wake_m + 420.0),
            "end_local": _fmt_minutes(wake_m + 510.0),
            "start_min": round(wake_m + 420.0),
            "end_min": round(wake_m + 510.0),
        },
        {
            "phase": "secondary_peak",
            "label_ru": "Второе рабочее окно (общение, разбор, синтез)",
            "start_local": _fmt_minutes(wake_m + 540.0),
            "end_local": _fmt_minutes(wake_m + 720.0),
            "start_min": round(wake_m + 540.0),
            "end_min": round(wake_m + 720.0),
        },
        {
            "phase": "wind_down",
            "label_ru": wind_label,
            "start_local": _fmt_minutes(wind_start_m),
            "end_local": _fmt_minutes(target_sleep_m),
            "start_min": round(wind_start_m),
            "end_min": round(target_sleep_m),
        },
    ]

    return {
        "evidence_level": "C2",
        "proxy_type": "solar_plus_wake_anchor",
        "anchor_wake_local": _fmt_minutes(wake_m),
        "sleep_source_id": sleep_source_id,
        "recent_14d_sleep_days": recent_sleep_days,
        "recent_14d_sleep_median_hours": recent_sleep_median_hours,
        "solar": solar,
        "windows": windows,
        "disclaimer": CIRCADIAN_SOLAR_DISCLAIMER,
    }
