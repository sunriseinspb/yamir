"""Pure-stdlib unit conversion & display helpers for global YAMIR (SI/Metric <-> US Imperial & Conventional)."""
from __future__ import annotations
import math
from typing import Any
from .types import ValidationError

UNIT_SYSTEMS: frozenset[str] = frozenset({"metric", "imperial"})
LAB_UNIT_SYSTEMS: frozenset[str] = frozenset({"si", "conventional"})
_KG_TO_LB, _KM_TO_MI = 2.20462262185, 0.621371192237
_LAB_MGDL_PER_MMOL: dict[str, float] = {
    "glucose": 18.0182, "fasting_glucose": 18.0182, "triglycerides": 88.57,
    "total_cholesterol": 38.67, "ldl": 38.67, "ldl_cholesterol": 38.67, "hdl": 38.67, "hdl_cholesterol": 38.67,
}

def _fin(val: Any, name: str = "value", *, non_neg: bool = False) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
        raise ValidationError(f"{name} must be a finite number")
    num = float(val)
    if non_neg and num < 0.0:
        raise ValidationError(f"{name} must be non-negative")
    return num

def _sys(unit_system: Any) -> str:
    if not isinstance(unit_system, str) or unit_system.strip().lower() not in UNIT_SYSTEMS:
        raise ValidationError(f"unit_system must be one of {sorted(UNIT_SYSTEMS)}")
    return unit_system.strip().lower()

def celsius_to_fahrenheit(temp_c: float) -> float:
    return round(_fin(temp_c, "temp_c") * 9.0 / 5.0 + 32.0, 2)

def fahrenheit_to_celsius(temp_f: float) -> float:
    return round((_fin(temp_f, "temp_f") - 32.0) * 5.0 / 9.0, 2)

def format_temperature(temp_c: float | None, unit_system: str = "metric") -> str:
    sk = _sys(unit_system)
    return "—" if temp_c is None else (f"{celsius_to_fahrenheit(temp_c):.1f} °F" if sk == "imperial" else f"{_fin(temp_c, 'temp_c'):.1f} °C")

def kg_to_lb(weight_kg: float) -> float:
    return round(_fin(weight_kg, "weight_kg", non_neg=True) * _KG_TO_LB, 2)

def lb_to_kg(weight_lb: float) -> float:
    return round(_fin(weight_lb, "weight_lb", non_neg=True) / _KG_TO_LB, 2)

def format_weight(weight_kg: float | None, unit_system: str = "metric") -> str:
    sk = _sys(unit_system)
    return "—" if weight_kg is None else (f"{kg_to_lb(weight_kg):.1f} lb" if sk == "imperial" else f"{_fin(weight_kg, 'weight_kg', non_neg=True):.1f} kg")

def km_to_mi(km: float) -> float:
    return round(_fin(km, "km", non_neg=True) * _KM_TO_MI, 2)

def format_distance(km: float | None, unit_system: str = "metric") -> str:
    sk = _sys(unit_system)
    return "—" if km is None else (f"{km_to_mi(km):.2f} mi" if sk == "imperial" else f"{_fin(km, 'km', non_neg=True):.2f} km")

def convert_lab_marker_display(marker_key: str, value: float, current_unit: str, target_lab_system: str) -> tuple[float, str]:
    if not isinstance(target_lab_system, str) or target_lab_system.strip().lower() not in LAB_UNIT_SYSTEMS:
        raise ValidationError(f"target_lab_system must be one of {sorted(LAB_UNIT_SYSTEMS)}")
    target, num, raw_u = target_lab_system.strip().lower(), _fin(value, "value", non_neg=True), str(current_unit or "").strip()
    if (factor := _LAB_MGDL_PER_MMOL.get(str(marker_key or "").strip().lower())) is None:
        return round(num, 3), raw_u
    nu = raw_u.lower().replace(" ", "")
    if nu in ("mmol/l", "ммоль/л"):
        return (round(num, 2), "mmol/L") if target == "si" else (round(num * factor, 1), "mg/dL")
    if nu in ("mg/dl", "мг/дл"):
        return (round(num, 1), "mg/dL") if target == "conventional" else (round(num / factor, 2), "mmol/L")
    return round(num, 3), raw_u
