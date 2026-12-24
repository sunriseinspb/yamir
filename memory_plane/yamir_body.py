"""Pure stdlib Yamir Body Model: 30-day baselines, labs, interventions, and circadian rhythm (ADR-009, Wave 4).

Epistemic, clinical & privacy invariants:
- Strictly stdlib (zero third-party deps).
- 30-day personal baselines follow A-033 (prior 30 days excluding target_date, coverage >= 24/30 = 0.8,
  strict parsed-UTC `available_at <= cutoff_utc` no-future-leakage, source-separated without silent device stitching,
  fixes legacy F06 HR-sum, F07 leakage, and F09 missing-as-zero).
- Lab panel fails closed on unrecognized units for known markers, converts custom ref_low/ref_high using
  the identical unit transform, keeps Lab Reference Status (authoritative, triggers critical red flags) strictly
  separate from Preventive Clinical Optimum (`C3`–`C4` preference with explicit OPTIMUM_DISCLAIMER).
- Critical lab values immediately short-circuit to clinician referral (`RED_FLAG_GUIDANCE`).
- Medications/supplements ledger emits an honest interaction disclaimer whenever >= 2 active items exist,
  never recommends dosing changes, and never diagnoses.
- Circadian windows are strictly behavioral `C2` proxies (never claimed as lab DLMO phase).
- `get_safe_body_summary` exposes ONLY non-clinical summary counts + baseline bands + circadian phase
  (NEVER raw lab values or medication names/notes) for `telegram_health_dm`.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import math
import os
from pathlib import Path
import re
import sqlite3
from statistics import median
from typing import Any, Callable, Mapping, Sequence

from .yamir_runtime_config import (
    _add_column_if_missing,
    _existing_table_columns,
    _is_protected_from_proposal,
    _preserve_reconciled_approval,
    _resolve_provenance,
    _validate_positive_int_opt,
)
from .muse_tracker import _ensure_private_dir
from .types import (
    ACTIVE_APPROVAL_STATUSES,
    APPROVAL_STATUSES,
    INTAKE_LOG_STATUSES,
    INVENTORY_STATUSES,
    LIFE_ORIGINS,
    ValidationError,
    utc_now_iso,
)
from .yamir_environment import validate_civil_date_str
from .yamir_probe import (
    RED_FLAG_GUIDANCE,
    detect_text_red_flags,
    validate_safe_health_db_path,
)
try:
    from .yamir_units import convert_lab_marker_display as _convert_lab_display
except ImportError:  # pragma: no cover
    def _convert_lab_display(mk: str, val: float, cur_u: str, sys_k: str) -> tuple[float, str]:
        f = {"glucose": 18.0182, "fasting_glucose": 18.0182, "total_cholesterol": 38.67, "ldl": 38.67, "hdl": 38.67, "triglycerides": 88.57}.get(mk.lower())
        nu = cur_u.strip().lower().replace(" ", "")
        if f and nu in ("mmol/l", "ммоль/л"):
            return (round(val, 2), "mmol/L") if sys_k == "si" else (round(val * f, 1), "mg/dL")
        if f and nu in ("mg/dl", "мг/дл"):
            return (round(val, 1), "mg/dL") if sys_k == "conventional" else (round(val / f, 2), "mmol/L")
        return round(val, 3), cur_u

BODY_CONTRACT_ID = "yamir.body-model/1"
BASELINE_WINDOW_DAYS = 30
BASELINE_MIN_ELIGIBLE_DAYS = 24  # coverage ratio 24/30 = 0.80 (A-033)

OPTIMUM_DISCLAIMER = (
    "Профилактический оптимум — осторожный ориентир (C3–C4), а не диагноз и не "
    "назначение врача. Любые изменения обследований или приёма обсуждай с врачом."
)
INTERACTION_DISCLAIMER = (
    "Ямир не проверяет лекарственные и нутрицевтические взаимодействия — "
    "совместимость нескольких препаратов и добавок оценивает врач или фармацевт."
)
CIRCADIAN_DISCLAIMER = (
    "Циркадные окна рассчитаны как поведенческое приближение (C2) по времени сна; "
    "точная циркадная фаза (DLMO) измеряется только лабораторно."
)

INTERVENTION_KINDS: tuple[str, ...] = ("medication", "supplement", "habit_good", "habit_bad")
INTERVENTION_SCHEDULES: tuple[str, ...] = ("morning", "evening", "with_food", "prn", "other")
INTERVENTION_STATUSES: tuple[str, ...] = ("active", "paused", "stopped")
INTERVENTION_PRESCRIBERS: tuple[str, ...] = ("doctor", "self")

_UNSET = object()
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{2,63}$")
_SAFE_UNIT_RE = re.compile(r"^[A-Za-zА-Яа-яЁё0-9/%µμ°·._^ -]{1,32}$")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")

_METRIC_FAMILIES: dict[str, tuple[str, ...]] = {
    "sleep": ("sleep_duration_minutes", "sleep_minutes_asleep", "sleep_minutes", "sleep_hours"),
    "steps": ("steps", "steps_total", "step_count", "steps_daily"),
    "resting_hr": ("resting_heart_rate_bpm", "resting_hr_bpm", "resting_hr", "resting_heart_rate"),
    "hrv": ("hrv_avg_ms", "hrv_rmssd_ms", "hrv_ms"),
}
_METRIC_TO_FAMILY: dict[str, str] = {
    m: fam for fam, metrics in _METRIC_FAMILIES.items() for m in metrics
}


@dataclass(frozen=True)
class LabMarkerSpec:
    key: str
    display_ru: str
    canonical_unit: str
    ref_low: float | None
    ref_high: float | None
    opt_direction: str  # "range" | "lower" | "higher"
    opt_low: float | None
    opt_high: float | None
    opt_confidence: str  # "C3" | "C4"
    crit_low: float | None
    crit_high: float | None
    retest_days: int
    # Linear conversions: (normalized_unit_lower, multiplier_to_canonical)
    # Include both canonical aliases (1.0) and SI units. Any unlisted unit FAILS CLOSED!
    unit_factors: tuple[tuple[str, float], ...] = ()
    # Affine conversions: (normalized_unit_lower, (slope, intercept)) -> canonical = value * slope + intercept
    affine_units: tuple[tuple[str, tuple[float, float]], ...] = ()
    aliases: tuple[str, ...] = ()


LAB_MARKER_SPECS: dict[str, LabMarkerSpec] = {
    "vitamin_d": LabMarkerSpec(
        key="vitamin_d",
        display_ru="Витамин D (25-OH)",
        canonical_unit="ng/mL",
        ref_low=30.0,
        ref_high=100.0,
        opt_direction="range",
        opt_low=40.0,
        opt_high=60.0,
        opt_confidence="C3",
        crit_low=None,
        crit_high=150.0,
        retest_days=180,
        unit_factors=(
            ("ng/ml", 1.0),
            ("нг/мл", 1.0),
            ("ug/l", 1.0),
            ("мкг/л", 1.0),
            ("nmol/l", 1.0 / 2.496),
            ("нмоль/л", 1.0 / 2.496),
        ),
        aliases=("25-oh vitamin d", "25(oh)d", "vitamin d 25-oh", "витамин d", "витамин д", "vit_d", "vitd"),
    ),
    "ferritin": LabMarkerSpec(
        key="ferritin",
        display_ru="Ферритин",
        canonical_unit="ng/mL",
        ref_low=30.0,
        ref_high=400.0,
        opt_direction="range",
        opt_low=50.0,
        opt_high=150.0,
        opt_confidence="C3",
        crit_low=10.0,
        crit_high=1000.0,
        retest_days=180,
        unit_factors=(
            ("ng/ml", 1.0),
            ("нг/мл", 1.0),
            ("ug/l", 1.0),
            ("мкг/л", 1.0),
        ),
        aliases=("ферритин",),
    ),
    "hba1c": LabMarkerSpec(
        key="hba1c",
        display_ru="Гликированный гемоглобин (HbA1c)",
        canonical_unit="%",
        ref_low=4.0,
        ref_high=5.6,
        opt_direction="lower",
        opt_low=None,
        opt_high=5.4,
        opt_confidence="C4",
        crit_low=None,
        crit_high=9.0,
        retest_days=180,
        unit_factors=(("%", 1.0), ("pct", 1.0)),
        # IFCC mmol/mol -> NGSP % : (mmol/mol / 10.929) + 2.15
        affine_units=(
            ("mmol/mol", (1.0 / 10.929, 2.15)),
            ("ммоль/моль", (1.0 / 10.929, 2.15)),
        ),
        aliases=("гликированный гемоглобин", "a1c", "glycated hemoglobin"),
    ),
    "glucose": LabMarkerSpec(
        key="glucose",
        display_ru="Глюкоза натощак",
        canonical_unit="mg/dL",
        ref_low=70.0,
        ref_high=99.0,
        opt_direction="range",
        opt_low=72.0,
        opt_high=85.0,
        opt_confidence="C3",
        crit_low=54.0,
        crit_high=250.0,
        retest_days=180,
        unit_factors=(
            ("mg/dl", 1.0),
            ("мг/дл", 1.0),
            ("mg/l", 0.1),
            ("мг/л", 0.1),
            ("mmol/l", 18.0182),
            ("ммоль/л", 18.0182),
        ),
        aliases=("глюкоза", "fasting glucose", "blood glucose"),
    ),
    "insulin": LabMarkerSpec(
        key="insulin",
        display_ru="Инсулин натощак",
        canonical_unit="uIU/mL",
        ref_low=2.6,
        ref_high=24.9,
        opt_direction="range",
        opt_low=2.0,
        opt_high=6.0,
        opt_confidence="C3",
        crit_low=None,
        crit_high=60.0,
        retest_days=365,
        unit_factors=(
            ("uiu/ml", 1.0),
            ("miu/l", 1.0),
            ("мкед/мл", 1.0),
            ("мкме/мл", 1.0),
            ("ммед/л", 1.0),
            ("pmol/l", 1.0 / 6.945),
            ("пмоль/л", 1.0 / 6.945),
        ),
        aliases=("инсулин", "fasting insulin"),
    ),
    "ldl": LabMarkerSpec(
        key="ldl",
        display_ru="Холестерин ЛПНП (LDL)",
        canonical_unit="mg/dL",
        ref_low=0.0,
        ref_high=129.0,
        opt_direction="lower",
        opt_low=None,
        opt_high=100.0,
        opt_confidence="C4",
        crit_low=None,
        crit_high=190.0,
        retest_days=365,
        unit_factors=(("mg/dl", 1.0), ("мг/дл", 1.0), ("mmol/l", 38.67), ("ммоль/л", 38.67)),
        aliases=("лпнп", "ldl-c", "ldl cholesterol"),
    ),
    "hdl": LabMarkerSpec(
        key="hdl",
        display_ru="Холестерин ЛПВП (HDL)",
        canonical_unit="mg/dL",
        ref_low=40.0,
        ref_high=120.0,
        opt_direction="higher",
        opt_low=60.0,
        opt_high=None,
        opt_confidence="C3",
        crit_low=25.0,
        crit_high=None,
        retest_days=365,
        unit_factors=(("mg/dl", 1.0), ("мг/дл", 1.0), ("mmol/l", 38.67), ("ммоль/л", 38.67)),
        aliases=("лпвп", "hdl-c", "hdl cholesterol"),
    ),
    "triglycerides": LabMarkerSpec(
        key="triglycerides",
        display_ru="Триглицериды",
        canonical_unit="mg/dL",
        ref_low=0.0,
        ref_high=149.0,
        opt_direction="lower",
        opt_low=None,
        opt_high=100.0,
        opt_confidence="C3",
        crit_low=None,
        crit_high=500.0,
        retest_days=365,
        unit_factors=(("mg/dl", 1.0), ("мг/дл", 1.0), ("mmol/l", 88.57), ("ммоль/л", 88.57)),
        aliases=("триглицериды", "tg"),
    ),
    "total_cholesterol": LabMarkerSpec(
        key="total_cholesterol",
        display_ru="Общий холестерин",
        canonical_unit="mg/dL",
        ref_low=125.0,
        ref_high=200.0,
        opt_direction="range",
        opt_low=140.0,
        opt_high=200.0,
        opt_confidence="C3",
        crit_low=None,
        crit_high=320.0,
        retest_days=365,
        unit_factors=(("mg/dl", 1.0), ("мг/дл", 1.0), ("mmol/l", 38.67), ("ммоль/л", 38.67)),
        aliases=("общий холестерин", "холестерин", "cholesterol", "total cholesterol"),
    ),
    "hs_crp": LabMarkerSpec(
        key="hs_crp",
        display_ru="С-реактивный белок высокочувств. (hs-CRP)",
        canonical_unit="mg/L",
        ref_low=0.0,
        ref_high=3.0,
        opt_direction="lower",
        opt_low=None,
        opt_high=1.0,
        opt_confidence="C3",
        crit_low=None,
        crit_high=10.0,
        retest_days=180,
        unit_factors=(("mg/l", 1.0), ("мг/л", 1.0), ("mg/dl", 10.0), ("мг/дл", 10.0)),
        aliases=("crp", "срб", "с-реактивный белок", "hscrp", "c-reactive protein"),
    ),
    "tsh": LabMarkerSpec(
        key="tsh",
        display_ru="Тиреотропный гормон (ТТГ / TSH)",
        canonical_unit="mIU/L",
        ref_low=0.4,
        ref_high=4.0,
        opt_direction="range",
        opt_low=0.5,
        opt_high=2.5,
        opt_confidence="C3",
        crit_low=0.05,
        crit_high=10.0,
        retest_days=365,
        unit_factors=(
            ("miu/l", 1.0),
            ("uiu/ml", 1.0),
            ("ммед/л", 1.0),
            ("мме/л", 1.0),
            ("мкме/мл", 1.0),
            ("мкед/мл", 1.0),
        ),
        aliases=("ттг",),
    ),
    "b12": LabMarkerSpec(
        key="b12",
        display_ru="Витамин B12",
        canonical_unit="pg/mL",
        ref_low=200.0,
        ref_high=900.0,
        opt_direction="range",
        opt_low=500.0,
        opt_high=900.0,
        opt_confidence="C3",
        crit_low=150.0,
        crit_high=None,
        retest_days=365,
        unit_factors=(
            ("pg/ml", 1.0),
            ("пг/мл", 1.0),
            ("ng/l", 1.0),
            ("нг/л", 1.0),
            ("pmol/l", 1.355),
            ("пмоль/л", 1.355),
        ),
        aliases=("витамин b12", "витамин в12", "vitamin b12", "cobalamin"),
    ),
    "hemoglobin": LabMarkerSpec(
        key="hemoglobin",
        display_ru="Гемоглобин",
        canonical_unit="g/dL",
        ref_low=13.5,
        ref_high=17.5,
        opt_direction="range",
        opt_low=14.0,
        opt_high=16.5,
        opt_confidence="C3",
        crit_low=8.0,
        crit_high=20.0,
        retest_days=365,
        unit_factors=(
            ("g/dl", 1.0),
            ("г/дл", 1.0),
            ("g/l", 0.1),
            ("г/л", 0.1),
            ("mmol/l", 1.6114),
            ("ммоль/л", 1.6114),
        ),
        aliases=("гемоглобин", "hgb", "hb"),
    ),
    "alt": LabMarkerSpec(
        key="alt",
        display_ru="АЛТ (ALT)",
        canonical_unit="U/L",
        ref_low=0.0,
        ref_high=41.0,
        opt_direction="lower",
        opt_low=None,
        opt_high=25.0,
        opt_confidence="C3",
        crit_low=None,
        crit_high=150.0,
        retest_days=365,
        unit_factors=(("u/l", 1.0), ("iu/l", 1.0), ("ед/л", 1.0), ("ме/л", 1.0)),
        aliases=("алт", "алат"),
    ),
    "ast": LabMarkerSpec(
        key="ast",
        display_ru="АСТ (AST)",
        canonical_unit="U/L",
        ref_low=0.0,
        ref_high=37.0,
        opt_direction="lower",
        opt_low=None,
        opt_high=25.0,
        opt_confidence="C3",
        crit_low=None,
        crit_high=150.0,
        retest_days=365,
        unit_factors=(("u/l", 1.0), ("iu/l", 1.0), ("ед/л", 1.0), ("ме/л", 1.0)),
        aliases=("аст", "асат"),
    ),
    "gamma_gt": LabMarkerSpec(
        key="gamma_gt",
        display_ru="Гамма-ГТ (GGT)",
        canonical_unit="U/L",
        ref_low=0.0,
        ref_high=49.0,
        opt_direction="lower",
        opt_low=None,
        opt_high=30.0,
        opt_confidence="C3",
        crit_low=None,
        crit_high=200.0,
        retest_days=365,
        unit_factors=(("u/l", 1.0), ("iu/l", 1.0), ("ед/л", 1.0), ("ме/л", 1.0)),
        aliases=("gamma-gt", "ggt", "ггт", "гамма-гт"),
    ),
    "serum_iron": LabMarkerSpec(
        key="serum_iron",
        display_ru="Сывороточное железо",
        canonical_unit="umol/L",
        ref_low=11.6,
        ref_high=31.3,
        opt_direction="range",
        opt_low=13.0,
        opt_high=28.0,
        opt_confidence="C3",
        crit_low=4.0,
        crit_high=60.0,
        retest_days=180,
        unit_factors=(
            ("umol/l", 1.0),
            ("мкмоль/л", 1.0),
            ("ug/dl", 0.1791),
            ("мкг/дл", 0.1791),
        ),
        aliases=("serum iron", "железо", "сывороточное железо"),
    ),
    "uric_acid": LabMarkerSpec(
        key="uric_acid",
        display_ru="Мочевая кислота",
        canonical_unit="umol/L",
        ref_low=210.0,
        ref_high=420.0,
        opt_direction="range",
        opt_low=220.0,
        opt_high=360.0,
        opt_confidence="C3",
        crit_low=None,
        crit_high=700.0,
        retest_days=365,
        unit_factors=(
            ("umol/l", 1.0),
            ("мкмоль/л", 1.0),
            ("mg/dl", 59.48),
            ("мг/дл", 59.48),
        ),
        aliases=("uric acid", "мочевая кислота"),
    ),
    "creatinine": LabMarkerSpec(
        key="creatinine",
        display_ru="Креатинин",
        canonical_unit="umol/L",
        ref_low=64.0,
        ref_high=104.0,
        opt_direction="range",
        opt_low=65.0,
        opt_high=100.0,
        opt_confidence="C3",
        crit_low=None,
        crit_high=300.0,
        retest_days=365,
        unit_factors=(
            ("umol/l", 1.0),
            ("мкмоль/л", 1.0),
            ("mg/dl", 88.4),
            ("мг/дл", 88.4),
        ),
        aliases=("креатинин",),
    ),
    "wbc": LabMarkerSpec(
        key="wbc",
        display_ru="Лейкоциты (WBC)",
        canonical_unit="10^9/L",
        ref_low=4.5,
        ref_high=11.0,
        opt_direction="range",
        opt_low=4.5,
        opt_high=8.5,
        opt_confidence="C3",
        crit_low=2.0,
        crit_high=30.0,
        retest_days=365,
        unit_factors=(("10^9/l", 1.0), ("10*9/l", 1.0), ("k/ul", 1.0), ("тыс/мкл", 1.0)),
        aliases=("white blood cells", "лейкоциты"),
    ),
    "platelets": LabMarkerSpec(
        key="platelets",
        display_ru="Тромбоциты (PLT)",
        canonical_unit="10^9/L",
        ref_low=150.0,
        ref_high=400.0,
        opt_direction="range",
        opt_low=180.0,
        opt_high=350.0,
        opt_confidence="C3",
        crit_low=50.0,
        crit_high=800.0,
        retest_days=365,
        unit_factors=(("10^9/l", 1.0), ("10*9/l", 1.0), ("k/ul", 1.0), ("тыс/мкл", 1.0)),
        aliases=("тромбоциты", "plt"),
    ),
    "magnesium": LabMarkerSpec(
        key="magnesium",
        display_ru="Магний (сыворотка)",
        canonical_unit="mmol/L",
        ref_low=0.66,
        ref_high=1.07,
        opt_direction="range",
        opt_low=0.85,
        opt_high=1.0,
        opt_confidence="C3",
        crit_low=0.5,
        crit_high=2.0,
        retest_days=365,
        unit_factors=(("mmol/l", 1.0), ("ммоль/л", 1.0), ("mg/dl", 0.4114), ("мг/дл", 0.4114)),
        aliases=("магний",),
    ),
    "total_testosterone": LabMarkerSpec(
        key="total_testosterone",
        display_ru="Тестостерон общий",
        canonical_unit="nmol/L",
        ref_low=8.9,
        ref_high=42.0,
        opt_direction="range",
        opt_low=15.0,
        opt_high=30.0,
        opt_confidence="C3",
        crit_low=3.0,
        crit_high=None,
        retest_days=365,
        unit_factors=(("nmol/l", 1.0), ("нмоль/л", 1.0), ("ng/dl", 0.0347), ("нг/дл", 0.0347)),
        aliases=("total testosterone", "тестостерон общий"),
    ),
    "free_testosterone": LabMarkerSpec(
        key="free_testosterone",
        display_ru="Тестостерон свободный",
        canonical_unit="pg/mL",
        ref_low=12.3,
        ref_high=46.6,
        opt_direction="range",
        opt_low=15.0,
        opt_high=40.0,
        opt_confidence="C3",
        crit_low=5.0,
        crit_high=None,
        retest_days=365,
        unit_factors=(("pg/ml", 1.0), ("пг/мл", 1.0)),
        aliases=("free testosterone", "свободный тестостерон"),
    ),
    "shbg": LabMarkerSpec(
        key="shbg",
        display_ru="ГСПГ (SHBG)",
        canonical_unit="nmol/L",
        ref_low=13.0,
        ref_high=71.0,
        opt_direction="range",
        opt_low=20.0,
        opt_high=50.0,
        opt_confidence="C3",
        crit_low=None,
        crit_high=None,
        retest_days=365,
        unit_factors=(("nmol/l", 1.0), ("нмоль/л", 1.0)),
        aliases=("гспг",),
    ),
    "free_t3": LabMarkerSpec(
        key="free_t3",
        display_ru="Т3 свободный",
        canonical_unit="pmol/L",
        ref_low=3.0,
        ref_high=5.6,
        opt_direction="range",
        opt_low=3.5,
        opt_high=5.4,
        opt_confidence="C3",
        crit_low=None,
        crit_high=None,
        retest_days=365,
        unit_factors=(("pmol/l", 1.0), ("пмоль/л", 1.0)),
        aliases=("free t3", "т3 свободный", "ft3"),
    ),
    "free_t4": LabMarkerSpec(
        key="free_t4",
        display_ru="Т4 свободный",
        canonical_unit="pmol/L",
        ref_low=9.0,
        ref_high=19.05,
        opt_direction="range",
        opt_low=11.0,
        opt_high=17.0,
        opt_confidence="C3",
        crit_low=None,
        crit_high=None,
        retest_days=365,
        unit_factors=(("pmol/l", 1.0), ("пмоль/л", 1.0)),
        aliases=("free t4", "т4 свободный", "ft4"),
    ),
    "esr": LabMarkerSpec(
        key="esr",
        display_ru="СОЭ (ESR)",
        canonical_unit="mm/h",
        ref_low=0.0,
        ref_high=15.0,
        opt_direction="lower",
        opt_low=None,
        opt_high=10.0,
        opt_confidence="C3",
        crit_low=None,
        crit_high=60.0,
        retest_days=365,
        unit_factors=(("mm/h", 1.0), ("мм/ч", 1.0)),
        aliases=("соэ",),
    ),
    "alkaline_phosphatase": LabMarkerSpec(
        key="alkaline_phosphatase",
        display_ru="Щелочная фосфатаза (ALP)",
        canonical_unit="U/L",
        ref_low=40.0,
        ref_high=150.0,
        opt_direction="range",
        opt_low=45.0,
        opt_high=100.0,
        opt_confidence="C3",
        crit_low=None,
        crit_high=400.0,
        retest_days=365,
        unit_factors=(("u/l", 1.0), ("iu/l", 1.0), ("ед/л", 1.0)),
        aliases=("alkaline phosphatase", "щелочная фосфатаза", "алф"),
    ),
}

_MARKER_ALIAS_MAP: dict[str, str] = {}
for _k, _spec in LAB_MARKER_SPECS.items():
    _MARKER_ALIAS_MAP[_k] = _k
    _MARKER_ALIAS_MAP[_spec.display_ru.lower()] = _k
    for _al in _spec.aliases:
        _MARKER_ALIAS_MAP[_al.lower()] = _k


def _normalize_unit_key(raw_unit: str) -> str:
    """Normalize micro symbols (µ / μ -> u), whitespace, and case for deterministic unit matching."""
    return (
        raw_unit.strip()
        .replace("\u00b5", "u")  # MICRO SIGN µ
        .replace("\u03bc", "u")  # GREEK SMALL LETTER MU μ
        .replace(" ", "")
        .lower()
    )


def _validate_clean_unit(raw_unit: str | None) -> str:
    if raw_unit is None:
        return ""
    if not isinstance(raw_unit, str):
        raise ValidationError("unit must be a string")
    if _CTRL_CHARS_RE.search(raw_unit):
        raise ValidationError("unit must not contain control or NUL characters")
    cleaned = raw_unit.strip()
    if not cleaned:
        return ""
    if not _SAFE_UNIT_RE.fullmatch(cleaned):
        raise ValidationError(f"unit contains unsupported characters or exceeds 32 chars: {cleaned!r}")
    return cleaned


def resolve_lab_marker_spec(raw_marker: str) -> LabMarkerSpec | None:
    if not isinstance(raw_marker, str) or not raw_marker.strip():
        return None
    norm = raw_marker.strip().lower().replace("ё", "е")
    key = _MARKER_ALIAS_MAP.get(norm)
    return LAB_MARKER_SPECS.get(key) if key else None


def _build_unit_converter(spec: LabMarkerSpec | None, clean_unit: str) -> Callable[[float], float]:
    """Return a validated numeric converter to `spec.canonical_unit`, failing closed on unknown units."""
    if spec is None or not clean_unit:
        return lambda x: round(x, 3)

    unit_key = _normalize_unit_key(clean_unit)
    if unit_key == _normalize_unit_key(spec.canonical_unit):
        return lambda x: round(x, 3)

    for candidate, mult in spec.unit_factors:
        if unit_key == _normalize_unit_key(candidate):
            return lambda x, m=mult: round(x * m, 3)

    for candidate, (slope, intercept) in spec.affine_units:
        if unit_key == _normalize_unit_key(candidate):
            return lambda x, s=slope, b=intercept: round(x * s + b, 3)

    supported = sorted(
        {spec.canonical_unit, *(u for u, _ in spec.unit_factors), *(u for u, _ in spec.affine_units)}
    )
    raise ValidationError(
        f"Unsupported unit {clean_unit!r} for marker {spec.key!r}; supported units: {supported}"
    )


_CYRILLIC_TO_ASCII: dict[str, str] = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n",
    "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
    "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y",
    "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def _build_unlisted_marker_key(raw_marker: str, *, fallback_prefix: str) -> str:
    """Build a collision-free ASCII marker_key for markers outside LAB_MARKER_SPECS."""
    norm = " ".join(raw_marker.strip().lower().split()).replace("ё", "е")
    if all(ord(c) <= 127 for c in norm):
        return re.sub(r"[^a-z0-9_]+", "_", norm).strip("_")[:48] or fallback_prefix
    translit = "".join(_CYRILLIC_TO_ASCII.get(ch, ch) for ch in norm)
    prefix = re.sub(r"[^a-z0-9_]+", "_", translit).strip("_")[:36].strip("_") or fallback_prefix
    digest = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:8]
    return f"{prefix}_{digest}"


def normalize_lab_measurement(
    raw_marker: str,
    value: float,
    unit: str | None = None,
) -> tuple[str, str, float, str, LabMarkerSpec | None]:
    """Normalize a lab measurement into canonical marker key and conventional unit (fail-closed on unknown unit)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValidationError("Lab value must be a finite number")
    num = float(value)
    if num < 0.0:
        raise ValidationError("Lab value must be non-negative")

    clean_unit = _validate_clean_unit(unit)
    spec = resolve_lab_marker_spec(raw_marker)
    if spec is None:
        slug = _build_unlisted_marker_key(raw_marker, fallback_prefix="custom_marker")
        return slug, raw_marker.strip()[:80], round(num, 3), clean_unit or "unit", None

    convert = _build_unit_converter(spec, clean_unit)
    return spec.key, spec.display_ru, convert(num), spec.canonical_unit, spec


def assess_lab_value(
    spec: LabMarkerSpec | None,
    value: float,
    *,
    custom_ref_low: float | None = None,
    custom_ref_high: float | None = None,
) -> dict[str, Any]:
    """Produce dual verdict: Lab Reference Status (authoritative) + Preventive Optimum (C3-C4)."""
    ref_low = custom_ref_low if custom_ref_low is not None else (spec.ref_low if spec else None)
    ref_high = custom_ref_high if custom_ref_high is not None else (spec.ref_high if spec else None)

    ref_status = "unknown"
    is_critical = False
    if spec is not None:
        if spec.crit_low is not None and value <= spec.crit_low:
            ref_status = "critical_low"
            is_critical = True
        elif spec.crit_high is not None and value >= spec.crit_high:
            ref_status = "critical_high"
            is_critical = True
    if not is_critical:
        if ref_low is not None and value < ref_low:
            ref_status = "low"
        elif ref_high is not None and value > ref_high:
            ref_status = "high"
        elif ref_low is not None or ref_high is not None:
            ref_status = "normal"

    opt_status = "unknown"
    opt_confidence = spec.opt_confidence if spec else None
    if is_critical:
        opt_status = "suppressed_critical"
    elif spec is not None:
        if spec.opt_direction == "range":
            if spec.opt_low is not None and value < spec.opt_low:
                opt_status = "below_optimal"
            elif spec.opt_high is not None and value > spec.opt_high:
                opt_status = "above_optimal"
            else:
                opt_status = "optimal"
        elif spec.opt_direction == "lower":
            opt_status = "optimal" if (spec.opt_high is None or value <= spec.opt_high) else "above_optimal"
        elif spec.opt_direction == "higher":
            opt_status = "optimal" if (spec.opt_low is None or value >= spec.opt_low) else "below_optimal"

    return {
        "reference_status": ref_status,
        "reference_low": ref_low,
        "reference_high": ref_high,
        "optimal_status": opt_status,
        "optimal_low": spec.opt_low if spec else None,
        "optimal_high": spec.opt_high if spec else None,
        "optimal_confidence": opt_confidence,
        "is_critical": is_critical,
    }


def _clean_text(value: Any, *, field: str, max_len: int, required: bool = True) -> str:
    if not isinstance(value, str):
        if required:
            raise ValidationError(f"{field} must be a non-empty string")
        return ""
    cleaned = value.strip()
    if required and not cleaned:
        raise ValidationError(f"{field} must not be empty or whitespace-only")
    if _CTRL_CHARS_RE.search(cleaned):
        raise ValidationError(f"{field} must not contain control or NUL characters")
    if len(cleaned) > max_len:
        raise ValidationError(f"{field} exceeds maximum length ({max_len})")
    return cleaned


def _clean_optional_text(value: Any, *, field: str, max_len: int) -> str | None:
    if value is None:
        return None
    cleaned = _clean_text(value, field=field, max_len=max_len, required=False)
    return cleaned or None


def _validate_id(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value.strip()):
        raise ValidationError(f"{field} must match ^[a-z0-9][a-z0-9_-]{{2,63}}$")
    return value.strip()


def _safe_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed):
        return None
    return parsed


def _parse_utc_dt(raw: Any) -> datetime | None:
    """Strictly parse ISO-8601 timestamp into timezone-aware UTC datetime (returns None if invalid)."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _is_available_before_cutoff(raw_avail: Any, cutoff_dt: datetime) -> bool:
    """Fail-closed F07 check: if available_at is present, it must parse cleanly and be <= cutoff_dt."""
    if raw_avail is None:
        return True
    text = str(raw_avail).strip()
    if not text:
        return True
    parsed = _parse_utc_dt(text)
    if parsed is None:
        return False
    return parsed <= cutoff_dt


def _migrate_body_schema(conn: sqlite3.Connection) -> None:
    """Idempotently migrate pre-M1 body_lab_observations & body_interventions and create logs table."""
    blo_cols = _existing_table_columns(conn, "body_lab_observations")
    _add_column_if_missing(conn, "body_lab_observations", "qualitative_result", "TEXT", blo_cols)

    bi_cols = _existing_table_columns(conn, "body_interventions")
    _add_column_if_missing(
        conn,
        "body_interventions",
        "origin",
        "TEXT NOT NULL DEFAULT 'user_fact' CHECK (origin IN ('user_fact', 'system_proposal'))",
        bi_cols,
    )
    _add_column_if_missing(conn, "body_interventions", "source_ref", "TEXT", bi_cols)
    _add_column_if_missing(
        conn,
        "body_interventions",
        "approval_status",
        "TEXT NOT NULL DEFAULT 'confirmed' CHECK (approval_status IN ('pending_review', 'confirmed', 'edited', 'rejected'))",
        bi_cols,
    )
    _add_column_if_missing(conn, "body_interventions", "dose_text", "TEXT", bi_cols)
    _add_column_if_missing(conn, "body_interventions", "timing_rule", "TEXT", bi_cols)
    _add_column_if_missing(conn, "body_interventions", "spacing_notes", "TEXT", bi_cols)
    _add_column_if_missing(
        conn,
        "body_interventions",
        "remaining_units",
        "REAL CHECK (remaining_units IS NULL OR remaining_units >= 0.0)",
        bi_cols,
    )
    _add_column_if_missing(
        conn,
        "body_interventions",
        "units_per_dose",
        "REAL CHECK (units_per_dose IS NULL OR units_per_dose > 0.0)",
        bi_cols,
    )
    _add_column_if_missing(
        conn,
        "body_interventions",
        "reorder_threshold_days",
        "INTEGER CHECK (reorder_threshold_days IS NULL OR reorder_threshold_days >= 1)",
        bi_cols,
    )
    _add_column_if_missing(conn, "body_interventions", "linked_inventory_id", "TEXT", bi_cols)
    _add_column_if_missing(conn, "body_interventions", "review_notes", "TEXT", bi_cols)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_bi_approval_status ON body_interventions(approval_status, status, kind)"
    )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS body_intervention_logs (
            id TEXT PRIMARY KEY,
            item_id TEXT NOT NULL REFERENCES body_interventions(item_id) ON DELETE CASCADE,
            local_date TEXT NOT NULL CHECK (length(local_date) = 10),
            slot TEXT NOT NULL CHECK (length(trim(slot)) > 0),
            status TEXT NOT NULL CHECK (status IN ('taken', 'skipped', 'snoozed')),
            note TEXT,
            source TEXT NOT NULL DEFAULT 'explicit_user' CHECK (length(trim(source)) > 0),
            receipt_id TEXT,
            stock_decremented REAL NOT NULL DEFAULT 0.0 CHECK (stock_decremented >= 0.0),
            logged_at TEXT NOT NULL,
            UNIQUE(item_id, local_date, slot)
        )
        """
    )
    bil_cols = _existing_table_columns(conn, "body_intervention_logs")
    _add_column_if_missing(
        conn,
        "body_intervention_logs",
        "stock_decremented",
        "REAL NOT NULL DEFAULT 0.0 CHECK (stock_decremented >= 0.0)",
        bil_cols,
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_bil_date_item ON body_intervention_logs(local_date, item_id)"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_bil_receipt ON body_intervention_logs(receipt_id) WHERE receipt_id IS NOT NULL"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS body_intervention_receipts (
            receipt_id TEXT PRIMARY KEY,
            log_id TEXT NOT NULL,
            item_id TEXT NOT NULL REFERENCES body_interventions(item_id) ON DELETE CASCADE,
            local_date TEXT NOT NULL CHECK (length(local_date) = 10),
            slot TEXT NOT NULL CHECK (length(trim(slot)) > 0),
            status TEXT NOT NULL CHECK (status IN ('taken', 'skipped', 'snoozed')),
            note TEXT,
            source TEXT NOT NULL,
            logged_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_bir_item_date_slot ON body_intervention_receipts(item_id, local_date, slot)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS body_stock_replenish_receipts (
            receipt_id TEXT PRIMARY KEY,
            item_id TEXT NOT NULL REFERENCES body_interventions(item_id) ON DELETE CASCADE,
            remaining_units REAL,
            applied_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS body_questionnaire_receipts (
            receipt_id TEXT PRIMARY KEY,
            request_sha256 TEXT NOT NULL,
            response_json TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )


def _ensure_body_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS body_lab_observations (
            obs_id TEXT PRIMARY KEY,
            marker_key TEXT NOT NULL,
            display_name TEXT NOT NULL,
            value REAL NOT NULL,
            unit TEXT NOT NULL,
            raw_value REAL NOT NULL,
            raw_unit TEXT NOT NULL,
            collected_date TEXT NOT NULL,
            lab_name TEXT,
            ref_low REAL,
            ref_high REAL,
            note TEXT,
            recorded_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_blo_marker_date ON body_lab_observations(marker_key, collected_date)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS body_interventions (
            item_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            kind TEXT NOT NULL,
            schedule TEXT NOT NULL,
            status TEXT NOT NULL,
            prescriber TEXT NOT NULL,
            started_date TEXT NOT NULL,
            ended_date TEXT,
            note TEXT,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_bi_status ON body_interventions(status, kind)"
    )
    _migrate_body_schema(conn)


def _open_rw_body_db(live_db_path: Path | str) -> tuple[sqlite3.Connection, Path]:
    resolved = validate_safe_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    _ensure_body_schema(conn)
    return conn, resolved


def _open_ro_body_db(db_path: Path | str | None) -> sqlite3.Connection | None:
    if db_path is None:
        return None
    resolved = validate_safe_health_db_path(db_path)
    if not resolved.is_file():
        return None
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def _chmod_0600_best_effort(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (name,),
        ).fetchone()
        is not None
    )


def log_lab_result(
    live_db_path: Path | str,
    *,
    marker: str,
    value: float,
    unit: str | None = None,
    collected_date: str,
    lab_name: str | None = None,
    ref_low: float | None = None,
    ref_high: float | None = None,
    note: str | None = None,
    qualitative_result: str | None = None,
) -> dict[str, Any]:
    """Normalize (failing closed on unknown units), convert custom ref bounds, check red flags, and persist."""
    clean_marker = _clean_text(marker, field="marker", max_len=80)
    valid_date = validate_civil_date_str(collected_date).isoformat()
    clean_unit = _validate_clean_unit(unit)
    clean_lab = _clean_optional_text(lab_name, field="lab_name", max_len=120)
    clean_note = _clean_optional_text(note, field="note", max_len=500)
    clean_qual = _clean_optional_text(qualitative_result, field="qualitative_result", max_len=200)

    r_low_raw = _safe_float(ref_low) if ref_low is not None else None
    r_high_raw = _safe_float(ref_high) if ref_high is not None else None
    if ref_low is not None and r_low_raw is None:
        raise ValidationError("ref_low must be a finite number")
    if ref_high is not None and r_high_raw is None:
        raise ValidationError("ref_high must be a finite number")
    if r_low_raw is not None and r_high_raw is not None and r_low_raw > r_high_raw:
        raise ValidationError("ref_low must be <= ref_high")

    text_red_flags = detect_text_red_flags(f"{clean_marker} {clean_note or ''} {clean_qual or ''}")
    if text_red_flags:
        return {
            "ok": False,
            "red_flag": True,
            "red_flags": text_red_flags,
            "red_flag_guidance": RED_FLAG_GUIDANCE,
            "not_a_diagnosis": True,
        }

    if clean_qual is not None:
        marker_key = _build_unlisted_marker_key(clean_marker, fallback_prefix="qual_marker")
        display_ru = clean_marker[:80]
        canon_val = float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)) else 0.0
        canon_unit = clean_unit or "qualitative"
        spec = None
        r_low = None
        r_high = None
        assessment = assess_lab_value(None, canon_val)
        if clean_note is None:
            clean_note = f"qualitative: {clean_qual}"
    else:
        marker_key, display_ru, canon_val, canon_unit, spec = normalize_lab_measurement(
            clean_marker,
            value,
            clean_unit or None,
        )
        # Apply the EXACT same unit conversion to lab-printed ref_low / ref_high before assessment & persistence!
        convert = _build_unit_converter(spec, clean_unit)
        r_low = convert(r_low_raw) if r_low_raw is not None else None
        r_high = convert(r_high_raw) if r_high_raw is not None else None
        assessment = assess_lab_value(spec, canon_val, custom_ref_low=r_low, custom_ref_high=r_high)

    now_iso = utc_now_iso()
    obs_id = "lab-" + hashlib.sha256(
        f"{marker_key}|{valid_date}|{canon_val}|{clean_qual or ''}|{clean_lab or ''}".encode("utf-8")
    ).hexdigest()[:16]

    conn, resolved = _open_rw_body_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT OR REPLACE INTO body_lab_observations (
                obs_id, marker_key, display_name, value, unit,
                raw_value, raw_unit, collected_date, lab_name,
                ref_low, ref_high, note, qualitative_result, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                obs_id,
                marker_key,
                display_ru,
                canon_val,
                canon_unit,
                float(value) if clean_qual is None else canon_val,
                clean_unit or canon_unit,
                valid_date,
                clean_lab,
                r_low,
                r_high,
                clean_note,
                clean_qual,
                now_iso,
            ),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)

    out: dict[str, Any] = {
        "ok": True,
        "obs_id": obs_id,
        "marker_key": marker_key,
        "display_name": display_ru,
        "value": canon_val,
        "unit": canon_unit,
        "qualitative_result": clean_qual,
        "collected_date": valid_date,
        "assessment": assessment,
        "red_flag": bool(assessment["is_critical"]),
        "not_a_diagnosis": True,
        "disclaimer": RED_FLAG_GUIDANCE if assessment["is_critical"] else OPTIMUM_DISCLAIMER,
    }
    if assessment["is_critical"]:
        out["red_flag_guidance"] = RED_FLAG_GUIDANCE
    return out


def upsert_body_intervention(
    live_db_path: Path | str,
    *,
    name: str,
    kind: str,
    schedule: str = "other",
    status: str = "active",
    prescriber: str = "self",
    started_date: str,
    ended_date: str | None = None,
    note: str | None = None,
    item_id: str | None = None,
    origin: Any = _UNSET,
    source_ref: Any = _UNSET,
    approval_status: Any = _UNSET,
    dose_text: Any = _UNSET,
    timing_rule: Any = _UNSET,
    spacing_notes: Any = _UNSET,
    remaining_units: Any = _UNSET,
    units_per_dose: Any = _UNSET,
    reorder_threshold_days: Any = _UNSET,
    linked_inventory_id: Any = _UNSET,
    review_notes: Any = _UNSET,
    allow_explicit_transition: bool = False,
) -> dict[str, Any]:
    """Record or update one medication, supplement, or habit in the body intervention ledger."""
    clean_name = _clean_text(name, field="name", max_len=160)
    if kind not in INTERVENTION_KINDS:
        raise ValidationError(f"kind must be one of {INTERVENTION_KINDS}")
    if schedule not in INTERVENTION_SCHEDULES:
        raise ValidationError(f"schedule must be one of {INTERVENTION_SCHEDULES}")
    if status not in INTERVENTION_STATUSES:
        raise ValidationError(f"status must be one of {INTERVENTION_STATUSES}")
    if prescriber not in INTERVENTION_PRESCRIBERS:
        raise ValidationError(f"prescriber must be one of {INTERVENTION_PRESCRIBERS}")
    valid_start = validate_civil_date_str(started_date).isoformat()
    valid_end = validate_civil_date_str(ended_date).isoformat() if ended_date else None
    if valid_end is not None and valid_end < valid_start:
        raise ValidationError("ended_date must be >= started_date")
    clean_note = _clean_optional_text(note, field="note", max_len=500)

    eff_origin_arg = None if origin is _UNSET else origin
    eff_approval_arg = None if approval_status is _UNSET else approval_status
    req_origin, req_approval = _resolve_provenance(eff_origin_arg, eff_approval_arg)
    clean_source_ref = _clean_optional_text(source_ref, field="source_ref", max_len=500) if source_ref is not _UNSET else _UNSET
    clean_dose = _clean_optional_text(dose_text, field="dose_text", max_len=200) if dose_text is not _UNSET else _UNSET
    clean_timing = _clean_optional_text(timing_rule, field="timing_rule", max_len=200) if timing_rule is not _UNSET else _UNSET
    clean_spacing = _clean_optional_text(spacing_notes, field="spacing_notes", max_len=500) if spacing_notes is not _UNSET else _UNSET
    clean_linked_inv = _clean_optional_text(linked_inventory_id, field="linked_inventory_id", max_len=128) if linked_inventory_id is not _UNSET else _UNSET
    clean_review = _clean_optional_text(review_notes, field="review_notes", max_len=500) if review_notes is not _UNSET else _UNSET

    clean_rem: Any = _UNSET
    if remaining_units is not _UNSET:
        if remaining_units is None:
            clean_rem = None
        else:
            parsed_rem = _safe_float(remaining_units)
            if parsed_rem is None or parsed_rem < 0.0:
                raise ValidationError("remaining_units must be a finite number >= 0")
            clean_rem = round(parsed_rem, 3)

    clean_upd: Any = _UNSET
    if units_per_dose is not _UNSET:
        if units_per_dose is None:
            clean_upd = None
        else:
            parsed_upd = _safe_float(units_per_dose)
            if parsed_upd is None or parsed_upd <= 0.0:
                raise ValidationError("units_per_dose must be a finite number > 0")
            clean_upd = round(parsed_upd, 3)

    clean_thresh: Any = _UNSET
    if reorder_threshold_days is not _UNSET:
        if reorder_threshold_days is None:
            clean_thresh = None
        else:
            if isinstance(reorder_threshold_days, bool) or not isinstance(reorder_threshold_days, int) or reorder_threshold_days < 1:
                raise ValidationError("reorder_threshold_days must be an integer >= 1")
            clean_thresh = int(reorder_threshold_days)

    rf_parts = [
        clean_name,
        clean_note or "",
        "" if clean_dose is _UNSET or clean_dose is None else clean_dose,
        "" if clean_timing is _UNSET or clean_timing is None else clean_timing,
        "" if clean_spacing is _UNSET or clean_spacing is None else clean_spacing,
        "" if clean_review is _UNSET or clean_review is None else clean_review,
    ]
    red_flags = detect_text_red_flags(" ".join(rf_parts))
    if red_flags:
        return {
            "ok": False,
            "red_flag": True,
            "red_flags": red_flags,
            "red_flag_guidance": RED_FLAG_GUIDANCE,
            "not_a_diagnosis": True,
        }

    eff_id = (
        _validate_id(item_id, field="item_id")
        if item_id is not None
        else "int-" + hashlib.sha256(f"{kind}|{clean_name.lower()}".encode("utf-8")).hexdigest()[:12]
    )
    now_iso = utc_now_iso()

    conn, resolved = _open_rw_body_db(live_db_path)
    protected = False
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT * FROM body_interventions WHERE item_id = ?", (eff_id,)
        ).fetchone()
        if existing is None:
            ins_origin = req_origin
            ins_approval = req_approval
            ins_source_ref = None if clean_source_ref is _UNSET else clean_source_ref
            ins_dose = None if clean_dose is _UNSET else clean_dose
            ins_timing = None if clean_timing is _UNSET else clean_timing
            ins_spacing = None if clean_spacing is _UNSET else clean_spacing
            ins_rem = None if clean_rem is _UNSET else clean_rem
            ins_upd = None if clean_upd is _UNSET else clean_upd
            ins_thresh = None if clean_thresh is _UNSET else clean_thresh
            ins_linked = None if clean_linked_inv is _UNSET else clean_linked_inv
            ins_review = None if clean_review is _UNSET else clean_review
            conn.execute(
                """
                INSERT INTO body_interventions (
                    item_id, name, kind, schedule, status, prescriber,
                    started_date, ended_date, note, updated_at,
                    origin, source_ref, approval_status, dose_text, timing_rule,
                    spacing_notes, remaining_units, units_per_dose,
                    reorder_threshold_days, linked_inventory_id, review_notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eff_id,
                    clean_name,
                    kind,
                    schedule,
                    status,
                    prescriber,
                    valid_start,
                    valid_end,
                    clean_note,
                    now_iso,
                    ins_origin,
                    ins_source_ref,
                    ins_approval,
                    ins_dose,
                    ins_timing,
                    ins_spacing,
                    ins_rem,
                    ins_upd,
                    ins_thresh,
                    ins_linked,
                    ins_review,
                ),
            )
            final_origin = ins_origin
            final_approval = ins_approval
            final_dose = ins_dose
            final_timing = ins_timing
            final_spacing = ins_spacing
            final_rem = ins_rem
            final_upd = ins_upd
            final_thresh = ins_thresh
            final_linked = ins_linked
            final_review = ins_review
            final_source_ref = ins_source_ref
        else:
            if not allow_explicit_transition and origin is not _UNSET and _is_protected_from_proposal(existing, req_origin):
                protected = True
                final_origin = str(existing["origin"] or "user_fact")
                final_approval = str(existing["approval_status"] or "confirmed")
                final_dose = existing["dose_text"]
                final_timing = existing["timing_rule"]
                final_spacing = existing["spacing_notes"]
                final_rem = existing["remaining_units"]
                final_upd = existing["units_per_dose"]
                final_thresh = existing["reorder_threshold_days"]
                final_linked = existing["linked_inventory_id"]
                final_review = existing["review_notes"]
                final_source_ref = existing["source_ref"]
            else:
                final_origin = str(existing["origin"] or "user_fact") if origin is _UNSET else req_origin
                if approval_status is _UNSET:
                    final_approval = str(existing["approval_status"] or "confirmed")
                else:
                    final_approval = _preserve_reconciled_approval(
                        existing,
                        req_approval,
                        allow_explicit_transition=allow_explicit_transition,
                    )
                upd_source_ref = existing["source_ref"] if clean_source_ref is _UNSET else clean_source_ref
                upd_dose = existing["dose_text"] if clean_dose is _UNSET else clean_dose
                upd_timing = existing["timing_rule"] if clean_timing is _UNSET else clean_timing
                upd_spacing = existing["spacing_notes"] if clean_spacing is _UNSET else clean_spacing
                upd_rem = existing["remaining_units"] if clean_rem is _UNSET else clean_rem
                upd_upd = existing["units_per_dose"] if clean_upd is _UNSET else clean_upd
                upd_thresh = existing["reorder_threshold_days"] if clean_thresh is _UNSET else clean_thresh
                upd_linked = existing["linked_inventory_id"] if clean_linked_inv is _UNSET else clean_linked_inv
                upd_review = existing["review_notes"] if clean_review is _UNSET else clean_review
                final_dose = upd_dose
                final_timing = upd_timing
                final_spacing = upd_spacing
                final_rem = upd_rem
                final_upd = upd_upd
                final_thresh = upd_thresh
                final_linked = upd_linked
                final_review = upd_review
                final_source_ref = upd_source_ref
                conn.execute(
                    """
                    UPDATE body_interventions
                    SET name = ?, kind = ?, schedule = ?, status = ?, prescriber = ?,
                        started_date = ?, ended_date = ?, note = ?, updated_at = ?,
                        origin = ?, source_ref = ?, approval_status = ?,
                        dose_text = ?, timing_rule = ?, spacing_notes = ?,
                        remaining_units = ?, units_per_dose = ?, reorder_threshold_days = ?,
                        linked_inventory_id = ?, review_notes = ?
                    WHERE item_id = ?
                    """,
                    (
                        clean_name,
                        kind,
                        schedule,
                        status,
                        prescriber,
                        valid_start,
                        valid_end,
                        clean_note,
                        now_iso,
                        final_origin,
                        upd_source_ref,
                        final_approval,
                        upd_dose,
                        upd_timing,
                        upd_spacing,
                        upd_rem,
                        upd_upd,
                        upd_thresh,
                        upd_linked,
                        upd_review,
                        eff_id,
                    ),
                )
        if not protected:
            saved = conn.execute(
                """SELECT name,kind,schedule,status,prescriber,started_date,ended_date,note,
                          origin,source_ref,approval_status,dose_text,remaining_units
                   FROM body_interventions WHERE item_id=?""", (eff_id,),
            ).fetchone()
            if saved is None or tuple(saved) != (
                clean_name, kind, schedule, status, prescriber, valid_start, valid_end, clean_note,
                final_origin, final_source_ref, final_approval, final_dose, final_rem,
            ):
                raise ValidationError("Intervention was not saved")
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)

    days_rem, reorder_needed = _compute_stock_summary(final_rem, final_upd, final_thresh)
    out_res: dict[str, Any] = {
        "ok": True,
        "item_id": eff_id,
        "name": clean_name,
        "kind": kind,
        "schedule": schedule,
        "status": status,
        "prescriber": prescriber,
        "started_date": valid_start,
        "ended_date": valid_end,
        "note": clean_note,
        "origin": final_origin,
        "source_ref": final_source_ref,
        "approval_status": final_approval,
        "dose_text": final_dose,
        "timing_rule": final_timing,
        "spacing_notes": final_spacing,
        "remaining_units": final_rem,
        "units_per_dose": final_upd,
        "reorder_threshold_days": final_thresh,
        "days_remaining": days_rem,
        "reorder_needed": reorder_needed,
        "linked_inventory_id": final_linked,
        "review_notes": final_review,
        "updated_at": now_iso,
        "not_a_diagnosis": True,
        "disclaimer": INTERACTION_DISCLAIMER,
    }
    if protected:
        out_res["protected"] = True
    return out_res


def _compute_stock_summary(
    remaining_units: float | None,
    units_per_dose: float | None,
    reorder_threshold_days: int | None,
) -> tuple[float | None, bool]:
    if remaining_units is None:
        return None, False
    upd = float(units_per_dose) if units_per_dose is not None else 1.0
    days_rem = round(float(remaining_units) / upd, 2) if upd > 0.0 else None
    reorder = float(remaining_units) <= 0.0 or (
        reorder_threshold_days is not None
        and days_rem is not None
        and days_rem <= float(reorder_threshold_days)
    )
    return days_rem, reorder


def record_body_intervention_log(
    live_db_path: Path | str,
    *,
    item_id: str,
    local_date: str,
    slot: str,
    status: str,
    note: str | None = None,
    source: str = "explicit_user",
    receipt_id: str | None = None,
    decrement_stock: bool = True,
) -> dict[str, Any]:
    """Record or update an intake checkoff (taken/skipped/snoozed) keyed by (item_id, local_date, slot)."""
    eff_item_id = _validate_id(item_id, field="item_id")
    valid_date = validate_civil_date_str(local_date).isoformat()
    clean_slot = _clean_text(slot, field="slot", max_len=32)
    if status not in INTAKE_LOG_STATUSES:
        raise ValidationError(f"status must be one of {INTAKE_LOG_STATUSES}")
    clean_note = _clean_optional_text(note, field="note", max_len=500)
    clean_source = _clean_text(source, field="source", max_len=64)
    clean_receipt = _clean_optional_text(receipt_id, field="receipt_id", max_len=128)

    if clean_note:
        red_flags = detect_text_red_flags(clean_note)
        if red_flags:
            return {
                "ok": False,
                "red_flag": True,
                "red_flags": red_flags,
                "red_flag_guidance": RED_FLAG_GUIDANCE,
                "not_a_diagnosis": True,
            }

    now_iso = utc_now_iso()
    conn, resolved = _open_rw_body_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        if clean_receipt is not None:
            prev_rcpt = conn.execute(
                "SELECT receipt_id, log_id, item_id, local_date, slot, status, note, logged_at "
                "FROM body_intervention_receipts WHERE receipt_id = ?",
                (clean_receipt,),
            ).fetchone()
            if prev_rcpt is None:
                prev_rcpt = conn.execute(
                    "SELECT receipt_id, id AS log_id, item_id, local_date, slot, status, note, logged_at "
                    "FROM body_intervention_logs WHERE receipt_id = ?",
                    (clean_receipt,),
                ).fetchone()
            if prev_rcpt is not None:
                if (
                    str(prev_rcpt["item_id"]) != eff_item_id
                    or str(prev_rcpt["local_date"]) != valid_date
                    or str(prev_rcpt["slot"]) != clean_slot
                    or str(prev_rcpt["status"]) != status
                ):
                    raise ValidationError(
                        f"receipt_id {clean_receipt!r} was already used with different intake parameters"
                    )
                iv_row = conn.execute(
                    "SELECT * FROM body_interventions WHERE item_id = ?",
                    (eff_item_id,),
                ).fetchone()
                rem_val = iv_row["remaining_units"] if iv_row is not None else None
                upd_val = iv_row["units_per_dose"] if iv_row is not None else None
                thr_val = iv_row["reorder_threshold_days"] if iv_row is not None else None
                days_rem, reorder_needed = _compute_stock_summary(rem_val, upd_val, thr_val)
                conn.execute("COMMIT")
                return {
                    "ok": True,
                    "replayed": True,
                    "log_id": str(prev_rcpt["log_id"]),
                    "item_id": eff_item_id,
                    "local_date": valid_date,
                    "slot": clean_slot,
                    "status": status,
                    "note": prev_rcpt["note"],
                    "receipt_id": clean_receipt,
                    "logged_at": str(prev_rcpt["logged_at"]),
                    "remaining_units": rem_val,
                    "days_remaining": days_rem,
                    "reorder_needed": reorder_needed,
                    "linked_inventory_id": iv_row["linked_inventory_id"] if iv_row is not None else None,
                }

        iv_row = conn.execute(
            "SELECT * FROM body_interventions WHERE item_id = ?",
            (eff_item_id,),
        ).fetchone()
        if iv_row is None:
            raise ValidationError(f"Body intervention not found: {eff_item_id}")
        if str(iv_row["approval_status"]) not in ACTIVE_APPROVAL_STATUSES:
            raise ValidationError(
                f"Cannot log intake for unapproved intervention {eff_item_id} "
                f"(approval_status={iv_row['approval_status']!r})"
            )

        prev_slot = conn.execute(
            "SELECT id, status, stock_decremented FROM body_intervention_logs "
            "WHERE item_id = ? AND local_date = ? AND slot = ?",
            (eff_item_id, valid_date, clean_slot),
        ).fetchone()
        prev_status = str(prev_slot["status"]) if prev_slot is not None else None
        prev_dec = (
            float(prev_slot["stock_decremented"])
            if prev_slot is not None and prev_slot["stock_decremented"] is not None
            else 0.0
        )
        log_id = (
            str(prev_slot["id"])
            if prev_slot is not None
            else "bil-" + hashlib.sha256(f"{eff_item_id}|{valid_date}|{clean_slot}".encode("utf-8")).hexdigest()[:16]
        )

        cur_rem = iv_row["remaining_units"]
        new_rem = float(cur_rem) if cur_rem is not None else None
        new_dec = prev_dec
        if status == "taken":
            if decrement_stock and prev_status != "taken" and prev_dec == 0.0 and cur_rem is not None:
                step = float(iv_row["units_per_dose"]) if iv_row["units_per_dose"] is not None else 1.0
                new_rem = round(max(0.0, float(cur_rem) - step), 3)
                new_dec = round(float(cur_rem) - new_rem, 3)
                conn.execute(
                    "UPDATE body_interventions SET remaining_units = ?, updated_at = ? WHERE item_id = ?",
                    (new_rem, now_iso, eff_item_id),
                )
        elif prev_dec > 0.0:
            if cur_rem is not None:
                new_rem = round(float(cur_rem) + prev_dec, 3)
                conn.execute(
                    "UPDATE body_interventions SET remaining_units = ?, updated_at = ? WHERE item_id = ?",
                    (new_rem, now_iso, eff_item_id),
                )
            new_dec = 0.0

        conn.execute(
            """
            INSERT INTO body_intervention_logs (
                id, item_id, local_date, slot, status, note, source, receipt_id, stock_decremented, logged_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(item_id, local_date, slot) DO UPDATE SET
                status = excluded.status,
                note = excluded.note,
                source = excluded.source,
                receipt_id = COALESCE(excluded.receipt_id, body_intervention_logs.receipt_id),
                stock_decremented = excluded.stock_decremented,
                logged_at = excluded.logged_at
            """,
            (
                log_id,
                eff_item_id,
                valid_date,
                clean_slot,
                status,
                clean_note,
                clean_source,
                clean_receipt,
                new_dec,
                now_iso,
            ),
        )
        if clean_receipt is not None:
            conn.execute(
                """
                INSERT INTO body_intervention_receipts (
                    receipt_id, log_id, item_id, local_date, slot, status, note, source, logged_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_receipt,
                    log_id,
                    eff_item_id,
                    valid_date,
                    clean_slot,
                    status,
                    clean_note,
                    clean_source,
                    now_iso,
                ),
            )

        days_rem, reorder_needed = _compute_stock_summary(
            new_rem,
            iv_row["units_per_dose"],
            iv_row["reorder_threshold_days"],
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)

    return {
        "ok": True,
        "replayed": False,
        "log_id": log_id,
        "item_id": eff_item_id,
        "local_date": valid_date,
        "slot": clean_slot,
        "status": status,
        "note": clean_note,
        "receipt_id": clean_receipt,
        "logged_at": now_iso,
        "remaining_units": new_rem,
        "days_remaining": days_rem,
        "reorder_needed": reorder_needed,
        "linked_inventory_id": iv_row["linked_inventory_id"],
    }


def list_body_intervention_logs(
    conn_or_path: sqlite3.Connection | Path | str | None,
    *,
    target_date: str,
    item_id: str | None = None,
) -> list[dict[str, Any]]:
    """RO-safe list of body_intervention_logs for target_date (returns [] if table missing)."""
    valid_date = validate_civil_date_str(target_date).isoformat()
    eff_item = _validate_id(item_id, field="item_id") if item_id is not None else None
    owns_conn = not isinstance(conn_or_path, sqlite3.Connection)
    conn = conn_or_path if isinstance(conn_or_path, sqlite3.Connection) else _open_ro_body_db(conn_or_path)
    if conn is None:
        return []
    try:
        if not _table_exists(conn, "body_intervention_logs"):
            return []
        if eff_item is not None:
            rows = conn.execute(
                "SELECT * FROM body_intervention_logs WHERE local_date = ? AND item_id = ? ORDER BY logged_at ASC, id ASC",
                (valid_date, eff_item),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM body_intervention_logs WHERE local_date = ? ORDER BY logged_at ASC, id ASC",
                (valid_date,),
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        if owns_conn:
            conn.close()


def _normalize_intervention_row(row: sqlite3.Row, cols: set[str]) -> dict[str, Any]:
    d = dict(row)
    return {
        "item_id": str(d["item_id"]),
        "name": str(d["name"]),
        "kind": str(d["kind"]),
        "schedule": str(d["schedule"]),
        "status": str(d["status"]),
        "prescriber": str(d["prescriber"]),
        "started_date": str(d["started_date"]),
        "ended_date": d.get("ended_date"),
        "note": d.get("note"),
        "updated_at": d.get("updated_at"),
        "origin": d.get("origin") if "origin" in cols and d.get("origin") else "user_fact",
        "source_ref": d.get("source_ref") if "source_ref" in cols else None,
        "approval_status": d.get("approval_status") if "approval_status" in cols and d.get("approval_status") else "confirmed",
        "dose_text": d.get("dose_text") if "dose_text" in cols else None,
        "timing_rule": d.get("timing_rule") if "timing_rule" in cols else None,
        "spacing_notes": d.get("spacing_notes") if "spacing_notes" in cols else None,
        "remaining_units": d.get("remaining_units") if "remaining_units" in cols else None,
        "units_per_dose": d.get("units_per_dose") if "units_per_dose" in cols else None,
        "reorder_threshold_days": d.get("reorder_threshold_days") if "reorder_threshold_days" in cols else None,
        "linked_inventory_id": d.get("linked_inventory_id") if "linked_inventory_id" in cols else None,
        "review_notes": d.get("review_notes") if "review_notes" in cols else None,
    }


def list_body_interventions(
    live_db_path_or_conn: sqlite3.Connection | Path | str | None,
    *,
    include_unapproved: bool = False,
    status: str | None = None,
    approval_status: str | None = None,
) -> list[dict[str, Any]]:
    """RO-safe list of body_interventions enforcing confirmed/edited active schedule invariant by default."""
    if status is not None and status not in INTERVENTION_STATUSES:
        raise ValidationError(f"status must be one of {INTERVENTION_STATUSES}")
    if approval_status is not None and approval_status not in APPROVAL_STATUSES:
        raise ValidationError(f"approval_status must be one of {APPROVAL_STATUSES}")

    owns_conn = not isinstance(live_db_path_or_conn, sqlite3.Connection)
    conn = (
        live_db_path_or_conn
        if isinstance(live_db_path_or_conn, sqlite3.Connection)
        else _open_ro_body_db(live_db_path_or_conn)
    )
    if conn is None:
        return []
    try:
        if not _table_exists(conn, "body_interventions"):
            return []
        cols = _existing_table_columns(conn, "body_interventions")
        has_approval = "approval_status" in cols
        clauses: list[str] = []
        params: list[Any] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if has_approval:
            if approval_status is not None:
                clauses.append("approval_status = ?")
                params.append(approval_status)
            elif not include_unapproved:
                clauses.append("approval_status IN ('confirmed', 'edited')")
        elif approval_status is not None and approval_status != "confirmed":
            return []

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"SELECT * FROM body_interventions {where_sql} "
            f"ORDER BY CASE WHEN status='active' THEN 0 ELSE 1 END, started_date ASC, item_id ASC",
            params,
        ).fetchall()
        return [_normalize_intervention_row(r, cols) for r in rows]
    finally:
        if owns_conn:
            conn.close()


def _today_local_iso(tz_offset_minutes: int = 180) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=int(tz_offset_minutes))).date().isoformat()


def reconcile_body_intervention(
    live_db_path: Path | str,
    *,
    item_id: str,
    decision: str,
    updates: Mapping[str, Any] | None = None,
    review_notes: str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Explicitly reconcile (confirm / reject / edit) a body_intervention for R2 triage."""
    eff_id = _validate_id(item_id, field="item_id")
    norm_dec = str(decision or "").strip().lower()
    if norm_dec not in ("confirm", "reject", "edit"):
        raise ValidationError(f"decision must be 'confirm', 'reject', or 'edit', got {decision!r}")
    upd = dict(updates or {})
    if "frequency_days" in upd:
        _validate_positive_int_opt(upd.get("frequency_days"), "frequency_days")
    inv_status = upd.get("inventory_status")
    inv_low: str | None = None
    if "inventory_status" in upd and inv_status is not None:
        if not isinstance(inv_status, str):
            raise ValidationError(
                f"Invalid inventory_status: {inv_status!r} (allowed: {INVENTORY_STATUSES})"
            )
        inv_low = inv_status.strip().lower()
        if inv_low not in INVENTORY_STATUSES:
            raise ValidationError(
                f"Invalid inventory_status: {inv_status!r} (allowed: {INVENTORY_STATUSES})"
            )

    ro_conn = _open_ro_body_db(live_db_path)
    if ro_conn is None:
        raise ValidationError(f"Body intervention database does not exist: {live_db_path}")
    try:
        if not _table_exists(ro_conn, "body_interventions"):
            raise ValidationError(f"Body intervention not found: {eff_id}")
        cols = _existing_table_columns(ro_conn, "body_interventions")
        row = ro_conn.execute("SELECT * FROM body_interventions WHERE item_id = ?", (eff_id,)).fetchone()
        if row is None:
            raise ValidationError(f"Body intervention not found: {eff_id}")
        existing = _normalize_intervention_row(row, cols)
    finally:
        ro_conn.close()

    next_approval = {"confirm": "confirmed", "edit": "edited", "reject": "rejected"}[norm_dec]

    def _norm_schedule_slot(val: Any, field: str) -> str:
        if not isinstance(val, str) or not val.strip():
            raise ValidationError(f"Invalid {field}: {val!r} (allowed: {INTERVENTION_SCHEDULES})")
        cand = val.strip().lower()
        if cand in INTERVENTION_SCHEDULES:
            return cand
        if cand == "daytime":
            return "with_food"
        if cand == "any":
            return "other"
        raise ValidationError(f"Invalid {field}: {val!r} (allowed: {INTERVENTION_SCHEDULES})")

    has_sched = "schedule" in upd and upd.get("schedule") is not None
    has_slot = "slot" in upd and upd.get("slot") is not None
    if has_sched and has_slot:
        s1 = _norm_schedule_slot(upd.get("schedule"), "schedule")
        s2 = _norm_schedule_slot(upd.get("slot"), "slot")
        if s1 != s2:
            raise ValidationError(f"Conflicting schedule ({upd.get('schedule')!r}) and slot ({upd.get('slot')!r})")
        next_sched = s1
    elif has_sched:
        next_sched = _norm_schedule_slot(upd.get("schedule"), "schedule")
    elif has_slot:
        next_sched = _norm_schedule_slot(upd.get("slot"), "slot")
    else:
        next_sched = existing["schedule"]

    if norm_dec == "reject":
        next_status = str(upd.get("status") or "stopped").strip().lower()
    else:
        next_status = str(upd.get("status") or "active").strip().lower()
        if next_status not in INTERVENTION_STATUSES:
            next_status = "active"

    next_rem = upd["remaining_units"] if "remaining_units" in upd else existing.get("remaining_units")
    if inv_low in ("missing", "empty") and "remaining_units" not in upd:
        next_rem = 0.0
    elif inv_low == "low" and "remaining_units" not in upd and next_rem is None:
        upd_dose = upd["units_per_dose"] if "units_per_dose" in upd else (existing.get("units_per_dose") or 1.0)
        thr = upd["reorder_threshold_days"] if "reorder_threshold_days" in upd else (existing.get("reorder_threshold_days") or 7)
        next_rem = round(float(upd_dose or 1.0) * float(min(int(thr or 7), 3)), 3)

    next_review = (
        review_notes
        if review_notes is not None
        else (upd.get("review_notes") if "review_notes" in upd else (upd.get("note") if norm_dec == "reject" else existing.get("review_notes")))
    )
    next_name = str(upd.get("name") or upd.get("title") or existing["name"])
    next_started = str(upd.get("started_date") or existing["started_date"] or _today_local_iso(tz_offset_minutes))
    next_ended = upd["ended_date"] if "ended_date" in upd else (
        _today_local_iso(tz_offset_minutes) if (norm_dec == "reject" and not existing.get("ended_date")) else existing.get("ended_date")
    )
    if next_ended is not None and str(next_ended) < next_started:
        next_ended = next_started

    return upsert_body_intervention(
        live_db_path,
        item_id=eff_id,
        name=next_name,
        kind=str(upd.get("kind") or existing["kind"]),
        schedule=next_sched,
        status=next_status,
        prescriber=str(upd.get("prescriber") or existing["prescriber"]),
        started_date=next_started,
        ended_date=next_ended,
        note=upd["note"] if "note" in upd else existing.get("note"),
        origin=existing.get("origin") or "user_fact",
        source_ref=existing.get("source_ref"),
        approval_status=next_approval,
        dose_text=upd["dose_text"] if "dose_text" in upd else existing.get("dose_text"),
        timing_rule=upd["timing_rule"] if "timing_rule" in upd else existing.get("timing_rule"),
        spacing_notes=upd["spacing_notes"] if "spacing_notes" in upd else existing.get("spacing_notes"),
        remaining_units=next_rem,
        units_per_dose=upd["units_per_dose"] if "units_per_dose" in upd else existing.get("units_per_dose"),
        reorder_threshold_days=upd["reorder_threshold_days"] if "reorder_threshold_days" in upd else existing.get("reorder_threshold_days"),
        linked_inventory_id=upd["linked_inventory_id"] if "linked_inventory_id" in upd else existing.get("linked_inventory_id"),
        review_notes=next_review,
        allow_explicit_transition=True,
    )


def rollback_body_bridge_snapshot(
    live_db_path: Path | str,
    *,
    snapshot: Mapping[str, Any],
) -> dict[str, Any]:
    """Compensating rollback for cross-DB LifeState<->YAMIR bridge failures (Single-Writer)."""
    if not isinstance(snapshot, Mapping):
        raise ValidationError("snapshot must be a mapping")
    raw_interventions = snapshot.get("interventions")
    if raw_interventions is None and isinstance(snapshot.get("intervention"), Mapping):
        raw_interventions = [snapshot["intervention"]]
    interventions: list[Mapping[str, Any]] = (
        [iv for iv in raw_interventions if isinstance(iv, Mapping)]
        if isinstance(raw_interventions, Sequence)
        else []
    )
    intake_snap = snapshot.get("intake_log") if isinstance(snapshot.get("intake_log"), Mapping) else None

    conn, resolved = _open_rw_body_db(live_db_path)
    restored_interventions = 0
    restored_logs = 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        cols = _existing_table_columns(conn, "body_interventions")
        for iv in interventions:
            iid = iv.get("item_id")
            if not isinstance(iid, str) or not iid.strip():
                continue
            restore_fields = [
                "name", "kind", "schedule", "status", "prescriber", "started_date",
                "ended_date", "note", "updated_at", "origin", "source_ref", "approval_status",
                "dose_text", "timing_rule", "spacing_notes", "remaining_units", "units_per_dose",
                "reorder_threshold_days", "linked_inventory_id", "review_notes",
            ]
            set_cols = [c for c in restore_fields if c in cols and c in iv]
            if not set_cols:
                continue
            assignments = ", ".join(f"{c} = ?" for c in set_cols)
            params = [iv[c] for c in set_cols] + [iid.strip()]
            res = conn.execute(f"UPDATE body_interventions SET {assignments} WHERE item_id = ?", params)
            restored_interventions += int(res.rowcount)

        if intake_snap is not None:
            iid = str(intake_snap.get("item_id") or "").strip()
            ldate = str(intake_snap.get("local_date") or "").strip()
            slot = str(intake_snap.get("slot") or "").strip()
            prev_log = intake_snap.get("prev_log")
            if isinstance(prev_log, Mapping):
                conn.execute(
                    """
                    INSERT OR REPLACE INTO body_intervention_logs (
                        id, item_id, local_date, slot, status, note, source, receipt_id, stock_decremented, logged_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        prev_log.get("id"),
                        prev_log.get("item_id"),
                        prev_log.get("local_date"),
                        prev_log.get("slot"),
                        prev_log.get("status"),
                        prev_log.get("note"),
                        prev_log.get("source"),
                        prev_log.get("receipt_id"),
                        prev_log.get("stock_decremented"),
                        prev_log.get("logged_at"),
                    ),
                )
                restored_logs += 1
            elif iid and ldate and slot:
                res_del = conn.execute(
                    "DELETE FROM body_intervention_logs WHERE item_id = ? AND local_date = ? AND slot = ?",
                    (iid, ldate, slot),
                )
                restored_logs += int(res_del.rowcount)
            del_rcpt = intake_snap.get("delete_receipt_id")
            if isinstance(del_rcpt, str) and del_rcpt.strip():
                conn.execute(
                    "DELETE FROM body_intervention_receipts WHERE receipt_id = ?",
                    (del_rcpt.strip(),),
                )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)
    return {
        "ok": True,
        "rolled_back": True,
        "restored_interventions": restored_interventions,
        "restored_logs": restored_logs,
    }


def snapshot_body_interventions_ro(
    live_db_path: Path | str | None,
    item_ids: Sequence[str],
) -> dict[str, Any] | None:
    """Read-only snapshot of target body_interventions rows for cross-DB rollback."""
    clean_ids = [str(x).strip() for x in item_ids if isinstance(x, str) and str(x).strip()]
    if not clean_ids:
        return None
    conn = _open_ro_body_db(live_db_path)
    if conn is None:
        return None
    try:
        if not _table_exists(conn, "body_interventions"):
            return None
        ph = ", ".join("?" for _ in clean_ids)
        rows = conn.execute(
            f"SELECT * FROM body_interventions WHERE item_id IN ({ph})",
            clean_ids,
        ).fetchall()
        items = [dict(r) for r in rows]
        return {"interventions": items} if items else None
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def get_questionnaire_receipt_ro(
    live_db_path: Path | str | None,
    receipt_id: str | None,
) -> dict[str, str] | None:
    """Read-only lookup of an idempotent questionnaire receipt in health_live.db."""
    if not isinstance(receipt_id, str) or not receipt_id.strip():
        return None
    conn = _open_ro_body_db(live_db_path)
    if conn is None:
        return None
    try:
        if not _table_exists(conn, "body_questionnaire_receipts"):
            return None
        row = conn.execute(
            "SELECT request_sha256, response_json FROM body_questionnaire_receipts WHERE receipt_id = ?",
            (receipt_id.strip(),),
        ).fetchone()
        if row is None:
            return None
        return {
            "request_sha256": str(row["request_sha256"]),
            "response_json": str(row["response_json"]),
        }
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def record_questionnaire_receipt(
    live_db_path: Path | str,
    *,
    receipt_id: str,
    request_sha256: str,
    response_json: str,
) -> None:
    """Persist an idempotent questionnaire receipt in health_live.db."""
    clean_receipt = _clean_text(receipt_id, field="receipt_id", max_len=128)
    now_iso = utc_now_iso()
    conn, resolved = _open_rw_body_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT OR IGNORE INTO body_questionnaire_receipts (
                receipt_id, request_sha256, response_json, applied_at
            ) VALUES (?, ?, ?, ?)
            """,
            (clean_receipt, request_sha256, response_json, now_iso),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)


def replenish_body_intervention_stock(
    live_db_path: Path | str,
    *,
    item_id: str | None = None,
    linked_inventory_id: str | None = None,
    units_delta: float | None = None,
    new_remaining_units: float | None = None,
    receipt_id: str | None = None,
) -> dict[str, Any]:
    """Idempotently replenish remaining_units on a YAMIR intervention when biohacking shopping is bought."""
    eff_item_id = _validate_id(item_id, field="item_id") if item_id else None
    eff_linked = _clean_optional_text(linked_inventory_id, field="linked_inventory_id", max_len=128)
    if not eff_item_id and not eff_linked:
        raise ValidationError("Either item_id or linked_inventory_id is required")
    clean_receipt = _clean_optional_text(receipt_id, field="receipt_id", max_len=160)

    parsed_delta: float | None = None
    if units_delta is not None:
        parsed_delta = _safe_float(units_delta)
        if parsed_delta is None or parsed_delta <= 0.0:
            raise ValidationError("units_delta must be a finite number > 0")
    parsed_new: float | None = None
    if new_remaining_units is not None:
        parsed_new = _safe_float(new_remaining_units)
        if parsed_new is None or parsed_new < 0.0:
            raise ValidationError("new_remaining_units must be a finite number >= 0")

    now_iso = utc_now_iso()
    conn, resolved = _open_rw_body_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        if clean_receipt is not None:
            prev = conn.execute(
                "SELECT receipt_id, item_id, remaining_units, applied_at FROM body_stock_replenish_receipts WHERE receipt_id = ?",
                (clean_receipt,),
            ).fetchone()
            if prev is not None:
                iv = conn.execute(
                    "SELECT * FROM body_interventions WHERE item_id = ?",
                    (str(prev["item_id"]),),
                ).fetchone()
                days_rem, reorder_needed = _compute_stock_summary(
                    iv["remaining_units"] if iv else prev["remaining_units"],
                    iv["units_per_dose"] if iv else None,
                    iv["reorder_threshold_days"] if iv else None,
                )
                conn.execute("COMMIT")
                return {
                    "ok": True,
                    "replayed": True,
                    "item_id": str(prev["item_id"]),
                    "name": str(iv["name"]) if iv else None,
                    "remaining_units": iv["remaining_units"] if iv else prev["remaining_units"],
                    "days_remaining": days_rem,
                    "reorder_needed": reorder_needed,
                    "linked_inventory_id": iv["linked_inventory_id"] if iv else eff_linked,
                }

        row: sqlite3.Row | None = None
        if eff_item_id:
            row = conn.execute("SELECT * FROM body_interventions WHERE item_id = ?", (eff_item_id,)).fetchone()
        if row is None and eff_linked:
            row = conn.execute(
                "SELECT * FROM body_interventions WHERE linked_inventory_id = ? ORDER BY updated_at DESC LIMIT 1",
                (eff_linked,),
            ).fetchone()
        if row is None and eff_linked and eff_linked.startswith("yamir:"):
            cand_id = eff_linked[len("yamir:") :]
            row = conn.execute("SELECT * FROM body_interventions WHERE item_id = ?", (cand_id,)).fetchone()
        if row is None:
            raise ValidationError(f"Body intervention not found for stock replenish (item_id={eff_item_id!r}, linked_inventory_id={eff_linked!r})")

        cur_rem = float(row["remaining_units"]) if row["remaining_units"] is not None else 0.0
        upd = float(row["units_per_dose"]) if row["units_per_dose"] is not None else 1.0
        thr = int(row["reorder_threshold_days"]) if row["reorder_threshold_days"] is not None else 7
        if parsed_new is not None:
            next_rem = round(parsed_new, 3)
        else:
            delta = parsed_delta if parsed_delta is not None else max(30.0, round(upd * max(30, thr * 3), 3))
            next_rem = round(cur_rem + delta, 3)

        target_id = str(row["item_id"])
        conn.execute(
            "UPDATE body_interventions SET remaining_units = ?, updated_at = ? WHERE item_id = ?",
            (next_rem, now_iso, target_id),
        )
        if clean_receipt is not None:
            conn.execute(
                "INSERT INTO body_stock_replenish_receipts (receipt_id, item_id, remaining_units, applied_at) VALUES (?, ?, ?, ?)",
                (clean_receipt, target_id, next_rem, now_iso),
            )
        days_rem, reorder_needed = _compute_stock_summary(next_rem, row["units_per_dose"], row["reorder_threshold_days"])
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)
    return {
        "ok": True,
        "replayed": False,
        "item_id": target_id,
        "name": str(row["name"]),
        "remaining_units": next_rem,
        "days_remaining": days_rem,
        "reorder_needed": reorder_needed,
        "linked_inventory_id": row["linked_inventory_id"],
    }


def list_reconciliation_items(
    live_db_path_or_conn: sqlite3.Connection | Path | str | None,
    *,
    ref_date: str | None = None,
    approval_status: str | None = None,
    origin: str | None = None,
) -> list[dict[str, Any]]:
    """Return all body_interventions formatted as canonical R2 reconciliation items (sphere='health')."""
    if origin is not None and origin not in LIFE_ORIGINS:
        raise ValidationError(f"Invalid origin: {origin!r}")
    rows = list_body_interventions(
        live_db_path_or_conn,
        include_unapproved=True,
        approval_status=approval_status,
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        item_origin = str(r.get("origin") or "user_fact")
        if origin is not None and item_origin != origin:
            continue
        rem = r.get("remaining_units")
        days_rem, reorder_needed = _compute_stock_summary(
            rem, r.get("units_per_dose"), r.get("reorder_threshold_days")
        )
        if rem is not None and float(rem) <= 0.0:
            inv_st = "missing"
        elif reorder_needed:
            inv_st = "low"
        elif rem is not None:
            inv_st = "in_stock"
        else:
            inv_st = "unknown"
        out.append(
            {
                "target_store": "yamir",
                "entity_type": "body_intervention",
                "item_id": str(r["item_id"]),
                "title": str(r["name"]),
                "name": str(r["name"]),
                "sphere": "health",
                "origin": item_origin,
                "approval_status": str(r.get("approval_status") or "confirmed"),
                "source_ref": r.get("source_ref"),
                "review_notes": r.get("review_notes"),
                "inventory_status": inv_st,
                "purchase_needed": bool(reorder_needed or inv_st == "missing"),
                "linked_shopping_bucket": "biohacking",
                "frequency_days": 1 if r.get("schedule") in ("morning", "evening", "with_food") else None,
                "schedule_rule": r.get("schedule"),
                "slot": r.get("schedule"),
                "kind": r.get("kind"),
                "status": r.get("status"),
                "prescriber": r.get("prescriber"),
                "started_date": r.get("started_date"),
                "ended_date": r.get("ended_date"),
                "note": r.get("note"),
                "dose_text": r.get("dose_text"),
                "timing_rule": r.get("timing_rule"),
                "spacing_notes": r.get("spacing_notes"),
                "remaining_units": rem,
                "units_per_dose": r.get("units_per_dose"),
                "reorder_threshold_days": r.get("reorder_threshold_days"),
                "days_remaining": days_rem,
                "reorder_needed": reorder_needed,
                "linked_inventory_id": r.get("linked_inventory_id"),
                "updated_at": r.get("updated_at"),
                "ref_date": ref_date,
            }
        )
    return out


def _percentile(sorted_vals: Sequence[float], pct: float) -> float:
    if not sorted_vals:
        raise ValueError("empty sequence")
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (len(sorted_vals) - 1) * pct
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac)


def _resolve_cutoff_dt(ref_date: date, cutoff_utc: str | None) -> datetime:
    if cutoff_utc is not None:
        parsed = _parse_utc_dt(cutoff_utc)
        if parsed is None:
            raise ValidationError(f"Invalid cutoff_utc timestamp: {cutoff_utc!r}")
        return parsed
    return datetime(ref_date.year, ref_date.month, ref_date.day, 23, 59, 59, 999999, tzinfo=timezone.utc)


HISTORICAL_ANCHOR_DISCLAIMER = (
    "Исторический личный ориентир (последнее полное 30-дневное окно с покрытием >= 24/30 дней); "
    "не заменяет текущую 30-дневную базу A-033."
)


def _find_latest_historical_anchor(
    fam: str,
    all_src_days: Mapping[str, Mapping[str, list[float]]],
    *,
    ref_date: date,
) -> dict[str, Any] | None:
    """Find the most recent valid source-separated 30-day window (>= 24/30 days) strictly before ref_date."""
    best: tuple[date, int, str, date, list[float]] | None = None
    for src, day_map in all_src_days.items():
        if len(day_map) < BASELINE_MIN_ELIGIBLE_DAYS:
            continue
        parsed_days: list[tuple[date, float]] = []
        for day_iso, vals in day_map.items():
            try:
                d_obj = date.fromisoformat(day_iso)
            except ValueError:
                continue
            if d_obj >= ref_date or not vals:
                continue
            agg_val = max(vals) if fam == "steps" else float(median(vals))
            parsed_days.append((d_obj, agg_val))
        if len(parsed_days) < BASELINE_MIN_ELIGIBLE_DAYS:
            continue
        parsed_days.sort(key=lambda item: item[0])

        # Sliding two-pointer scan from newest day backwards to find the most recent 30-day window
        # [anchor_end - 29d .. anchor_end] containing >= BASELINE_MIN_ELIGIBLE_DAYS observations.
        left = len(parsed_days) - 1
        for right in range(len(parsed_days) - 1, BASELINE_MIN_ELIGIBLE_DAYS - 2, -1):
            anchor_end = parsed_days[right][0]
            anchor_start = anchor_end - timedelta(days=BASELINE_WINDOW_DAYS - 1)
            if left > right:
                left = right
            while left > 0 and parsed_days[left - 1][0] >= anchor_start:
                left -= 1
            count = right - left + 1
            if count >= BASELINE_MIN_ELIGIBLE_DAYS:
                window_vals = [v for _, v in parsed_days[left : right + 1]]
                cand = (anchor_end, count, src, anchor_start, window_vals)
                if best is None or (cand[0], cand[1], cand[2]) > (best[0], best[1], best[2]):
                    best = cand
                break

    if best is None:
        return None

    anchor_end, eligible_days, anchor_src, anchor_start, window_vals = best
    ordered = sorted(window_vals)
    return {
        "status": "historical_anchor",
        "source_id": anchor_src,
        "window_start": anchor_start.isoformat(),
        "window_end": anchor_end.isoformat(),
        "eligible_days": eligible_days,
        "required_days": BASELINE_MIN_ELIGIBLE_DAYS,
        "coverage_ratio": round(eligible_days / float(BASELINE_WINDOW_DAYS), 3),
        "p10": round(_percentile(ordered, 0.10), 1),
        "median": round(_percentile(ordered, 0.50), 1),
        "p90": round(_percentile(ordered, 0.90), 1),
        "age_days_since_window_end": max(0, (ref_date - anchor_end).days),
        "disclaimer": HISTORICAL_ANCHOR_DISCLAIMER,
    }


def compute_personal_baselines(
    live_db_path: Path | str | None,
    *,
    target_date: str,
    cutoff_utc: str | None = None,
) -> dict[str, Any]:
    """Compute A-033 compliant 30-day personal baselines (parsed-UTC no-future-leakage, source-separated)."""
    ref_date = validate_civil_date_str(target_date)
    win_start = (ref_date - timedelta(days=BASELINE_WINDOW_DAYS)).isoformat()
    win_end = (ref_date - timedelta(days=1)).isoformat()
    target_iso = ref_date.isoformat()
    cutoff_dt = _resolve_cutoff_dt(ref_date, cutoff_utc)

    by_fam_src_day: dict[str, dict[str, dict[str, list[float]]]] = {
        fam: defaultdict(lambda: defaultdict(list)) for fam in _METRIC_FAMILIES
    }
    hist_fam_src_day: dict[str, dict[str, dict[str, list[float]]]] = {
        fam: defaultdict(lambda: defaultdict(list)) for fam in _METRIC_FAMILIES
    }
    target_day_vals: dict[str, dict[str, list[float]]] = {
        fam: defaultdict(list) for fam in _METRIC_FAMILIES
    }

    conn = _open_ro_body_db(live_db_path)
    if conn is not None:
        try:
            if _table_exists(conn, "health_daily_metrics"):
                cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(health_daily_metrics)").fetchall()}
                src_col = "source_id" if "source_id" in cols else "'default'"
                avail_col = "available_at" if "available_at" in cols else "NULL"
                allowed = tuple(_METRIC_TO_FAMILY.keys())
                ph = ",".join("?" for _ in allowed)
                rows = conn.execute(
                    f"SELECT date, metric_name, value, {src_col} AS src, {avail_col} AS avail "
                    f"FROM health_daily_metrics "
                    f"WHERE metric_name IN ({ph}) AND date <= ?",
                    (*allowed, target_iso),
                ).fetchall()
                for row in rows:
                    day_str = str(row["date"] or "")[:10]
                    metric = str(row["metric_name"] or "")
                    fam = _METRIC_TO_FAMILY.get(metric)
                    val = _safe_float(row["value"])
                    src = str(row["src"] or "default")
                    if not fam or val is None:
                        continue
                    # Strict parsed-UTC F07 cutoff check (fail-closed on unparseable timestamps)
                    if not _is_available_before_cutoff(row["avail"], cutoff_dt):
                        continue
                    if metric == "sleep_hours":
                        val = val * 60.0
                    # F09 fix: never treat zero/non-positive unworn placeholders as valid observations
                    if val <= 0.0:
                        continue
                    if day_str == target_iso:
                        target_day_vals[fam][src].append(val)
                    elif day_str < target_iso:
                        hist_fam_src_day[fam][src][day_str].append(val)
                        if win_start <= day_str <= win_end:
                            by_fam_src_day[fam][src][day_str].append(val)
        finally:
            conn.close()

    results: dict[str, Any] = {}
    for fam in ("sleep", "steps", "resting_hr", "hrv"):
        src_map = by_fam_src_day[fam]
        if not src_map:
            results[fam] = {
                "family": fam,
                "status": "abstention",
                "reason": "no_observations_in_30d_window",
                "source_id": None,
                "eligible_days": 0,
                "required_days": BASELINE_MIN_ELIGIBLE_DAYS,
                "coverage_ratio": 0.0,
                "historical_anchor": _find_latest_historical_anchor(
                    fam, hist_fam_src_day[fam], ref_date=ref_date
                ),
            }
            continue

        best_src = max(src_map.keys(), key=lambda s: (len(src_map[s]), max(src_map[s].keys())))
        day_buckets = src_map[best_src]
        per_day: list[float] = []
        for _d, vals in sorted(day_buckets.items()):
            per_day.append(max(vals) if fam == "steps" else float(median(vals)))

        eligible_days = len(per_day)
        coverage = round(eligible_days / float(BASELINE_WINDOW_DAYS), 3)
        if eligible_days < BASELINE_MIN_ELIGIBLE_DAYS:
            results[fam] = {
                "family": fam,
                "status": "abstention",
                "reason": "insufficient_coverage",
                "source_id": best_src,
                "eligible_days": eligible_days,
                "required_days": BASELINE_MIN_ELIGIBLE_DAYS,
                "coverage_ratio": coverage,
                "historical_anchor": _find_latest_historical_anchor(
                    fam, hist_fam_src_day[fam], ref_date=ref_date
                ),
            }
            continue

        ordered = sorted(per_day)
        p10 = round(_percentile(ordered, 0.10), 1)
        p50 = round(_percentile(ordered, 0.50), 1)
        p90 = round(_percentile(ordered, 0.90), 1)

        t_vals = target_day_vals[fam].get(best_src) or []
        target_val: float | None = None
        position = "no_target_day_observation"
        if t_vals:
            target_val = round(max(t_vals) if fam == "steps" else float(median(t_vals)), 1)
            if target_val < p10:
                position = "below_typical_range"
            elif target_val > p90:
                position = "above_typical_range"
            else:
                position = "within_typical_range"

        results[fam] = {
            "family": fam,
            "status": "eligible",
            "source_id": best_src,
            "window_start": win_start,
            "window_end": win_end,
            "eligible_days": eligible_days,
            "required_days": BASELINE_MIN_ELIGIBLE_DAYS,
            "coverage_ratio": coverage,
            "p10": p10,
            "median": p50,
            "p90": p90,
            "target_day_value": target_val,
            "descriptive_position": position,
            "historical_anchor": None,
        }

    return {
        "window_days": BASELINE_WINDOW_DAYS,
        "min_eligible_days": BASELINE_MIN_ELIGIBLE_DAYS,
        "window_start": win_start,
        "window_end": win_end,
        "families": results,
    }


def _evaluate_labs_panel(conn: sqlite3.Connection | None, *, ref_date: date) -> dict[str, Any]:
    if conn is None or not _table_exists(conn, "body_lab_observations"):
        return {
            "markers_tracked": 0,
            "has_critical_flag": False,
            "retest_due_count": 0,
            "markers": [],
            "derived_ratios": [],
            "disclaimer": OPTIMUM_DISCLAIMER,
        }

    # Strictly as-of ref_date with deterministic tie-breaking on same-day redraws/corrections
    rows = conn.execute(
        """
        SELECT * FROM body_lab_observations
        WHERE collected_date <= ?
        ORDER BY marker_key ASC, collected_date ASC, recorded_at ASC, obs_id ASC
        """,
        (ref_date.isoformat(),),
    ).fetchall()
    by_marker: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for r in rows:
        by_marker[str(r["marker_key"])].append(r)

    markers_out: list[dict[str, Any]] = []
    latest_by_key: dict[str, tuple[date, float]] = {}
    has_critical = False
    retest_due = 0

    blo_cols = _existing_table_columns(conn, "body_lab_observations")
    has_qual_col = "qualitative_result" in blo_cols

    for m_key, pts in sorted(by_marker.items()):
        spec = LAB_MARKER_SPECS.get(m_key)
        latest = pts[-1]
        prev = pts[-2] if len(pts) >= 2 else None
        latest_val = float(latest["value"])
        latest_date = validate_civil_date_str(str(latest["collected_date"]))
        qual_res = latest["qualitative_result"] if has_qual_col else None
        if not qual_res:
            latest_by_key[m_key] = (latest_date, latest_val)

        age_days = max(0, (ref_date - latest_date).days)
        retest_cadence = spec.retest_days if spec else 365
        stale_for_retest = age_days >= retest_cadence
        if stale_for_retest:
            retest_due += 1

        assessment = assess_lab_value(
            spec,
            latest_val,
            custom_ref_low=_safe_float(latest["ref_low"]),
            custom_ref_high=_safe_float(latest["ref_high"]),
        )
        if assessment["is_critical"]:
            has_critical = True

        delta = round(latest_val - float(prev["value"]), 3) if (prev is not None and not qual_res) else None
        raw_u = str(latest["unit"])
        if qual_res or latest_val < 0.0:
            disp_vars = {"si": {"value": latest_val, "unit": raw_u}, "conventional": {"value": latest_val, "unit": raw_u}}
        else:
            si_v, si_u = _convert_lab_display(m_key, latest_val, raw_u, "si")
            cv_v, cv_u = _convert_lab_display(m_key, latest_val, raw_u, "conventional")
            disp_vars = {"si": {"value": si_v, "unit": si_u}, "conventional": {"value": cv_v, "unit": cv_u}}
        markers_out.append(
            {
                "marker_key": m_key,
                "display_name": str(latest["display_name"]),
                "unit": raw_u,
                "latest_value": latest_val,
                "canonical_value": latest_val,
                "canonical_unit": raw_u,
                "display_variants": disp_vars,
                "latest_date": latest_date.isoformat(),
                "previous_value": float(prev["value"]) if prev is not None else None,
                "previous_date": str(prev["collected_date"]) if prev is not None else None,
                "delta": delta,
                "points_count": len(pts),
                "age_days": age_days,
                "stale_for_retest": stale_for_retest,
                "retest_cadence_days": retest_cadence,
                "lab_name": latest["lab_name"],
                "note": latest["note"],
                "qualitative_result": qual_res,
                "is_qualitative": bool(qual_res),
                "assessment": assessment,
            }
        )

    derived_ratios: list[dict[str, Any]] = []
    if "glucose" in latest_by_key and "insulin" in latest_by_key:
        g_dt, g_val = latest_by_key["glucose"]
        i_dt, i_val = latest_by_key["insulin"]
        if abs((g_dt - i_dt).days) <= 7:
            homa_ir = round((g_val * i_val) / 405.0, 2)
            derived_ratios.append(
                {
                    "ratio_key": "homa_ir",
                    "display_name": "Индекс HOMA-IR (расчётный)",
                    "value": homa_ir,
                    "confidence": "C3",
                    "dates_used": {"glucose": g_dt.isoformat(), "insulin": i_dt.isoformat()},
                    "orientation_note": "Обычно ориентир < 2.0; расчётный индекс, интерпретируется врачом.",
                }
            )
    if "triglycerides" in latest_by_key and "hdl" in latest_by_key:
        tg_dt, tg_val = latest_by_key["triglycerides"]
        hdl_dt, hdl_val = latest_by_key["hdl"]
        if hdl_val > 0 and abs((tg_dt - hdl_dt).days) <= 7:
            tg_hdl = round(tg_val / hdl_val, 2)
            derived_ratios.append(
                {
                    "ratio_key": "tg_hdl_ratio",
                    "display_name": "Отношение Триглицериды / ЛПВП (mg/dL)",
                    "value": tg_hdl,
                    "confidence": "C3",
                    "dates_used": {"triglycerides": tg_dt.isoformat(), "hdl": hdl_dt.isoformat()},
                    "orientation_note": "Часто ориентируются на < 2.0 (в mg/dL); не является диагнозом.",
                }
            )
    if "total_cholesterol" in latest_by_key and "hdl" in latest_by_key:
        tc_dt, tc_val = latest_by_key["total_cholesterol"]
        hdl_dt, hdl_val = latest_by_key["hdl"]
        if abs((tc_dt - hdl_dt).days) <= 7:
            non_hdl = round(max(0.0, tc_val - hdl_val), 1)
            derived_ratios.append(
                {
                    "ratio_key": "non_hdl_cholesterol",
                    "display_name": "Не-ЛПВП холестерин (Non-HDL)",
                    "value": non_hdl,
                    "unit": "mg/dL",
                    "confidence": "C4",
                    "dates_used": {"total_cholesterol": tc_dt.isoformat(), "hdl": hdl_dt.isoformat()},
                    "orientation_note": "Общий холестерин минус ЛПВП; обсуждается с врачом в контексте профиля риска.",
                }
            )

    return {
        "markers_tracked": len(markers_out),
        "has_critical_flag": has_critical,
        "retest_due_count": retest_due,
        "markers": markers_out,
        "derived_ratios": derived_ratios,
        "disclaimer": RED_FLAG_GUIDANCE if has_critical else OPTIMUM_DISCLAIMER,
    }


def get_lab_panel(live_db_path: Path | str | None, *, target_date: str) -> dict[str, Any]:
    ref_date, conn = validate_civil_date_str(target_date), _open_ro_body_db(live_db_path)
    try:
        return _evaluate_labs_panel(conn, ref_date=ref_date)
    finally:
        if conn is not None:
            conn.close()


def _evaluate_interventions_ledger(
    conn: sqlite3.Connection | None,
    *,
    ref_date: date,
    include_unapproved: bool = False,
) -> dict[str, Any]:
    if conn is None or not _table_exists(conn, "body_interventions"):
        return {
            "active_count": 0,
            "active_meds_supplements_count": 0,
            "items": [],
            "review_questions": [],
            "interaction_disclaimer_required": False,
            "disclaimer": INTERACTION_DISCLAIMER,
        }

    normalized_rows = list_body_interventions(conn, include_unapproved=include_unapproved)
    ref_iso = ref_date.isoformat()
    logs_by_item: dict[str, list[dict[str, Any]]] = {}
    if _table_exists(conn, "body_intervention_logs"):
        for lg in list_body_intervention_logs(conn, target_date=ref_iso):
            logs_by_item.setdefault(str(lg["item_id"]), []).append(lg)

    items: list[dict[str, Any]] = []
    review_questions: list[dict[str, Any]] = []
    active_total = 0
    active_med_supp = 0

    for r in normalized_rows:
        status = str(r["status"])
        kind = str(r["kind"])
        start_d = validate_civil_date_str(str(r["started_date"]))
        duration_days = max(0, (ref_date - start_d).days) if status == "active" else None
        days_rem, reorder_needed = _compute_stock_summary(
            r.get("remaining_units"),
            r.get("units_per_dose"),
            r.get("reorder_threshold_days"),
        )
        item_logs = logs_by_item.get(str(r["item_id"]), [])
        sched = str(r.get("schedule") or "other")
        matching_log = next((lg for lg in reversed(item_logs) if lg["slot"] == sched), None)
        if matching_log is None and item_logs:
            matching_log = item_logs[-1]

        if status == "active":
            active_total += 1
            if kind in ("medication", "supplement"):
                active_med_supp += 1
                if duration_days is not None and duration_days >= 180:
                    review_questions.append(
                        {
                            "item_id": str(r["item_id"]),
                            "evidence_level": "C3",
                            "duration_days": duration_days,
                            "question_ru": (
                                "Приём длится более 6 месяцев — стоит ли на ближайшем визите "
                                "обсудить с врачом актуальность и нужность продолжения? (Это вопрос, не отмена.)"
                            ),
                        }
                    )
        items.append(
            {
                **r,
                "duration_days": duration_days,
                "days_remaining": days_rem,
                "reorder_needed": reorder_needed,
                "today_logs": item_logs,
                "log_status": str(matching_log["status"]) if matching_log else "pending",
                "logged_at": matching_log["logged_at"] if matching_log else None,
                "log_note": matching_log["note"] if matching_log else None,
            }
        )

    return {
        "active_count": active_total,
        "active_meds_supplements_count": active_med_supp,
        "items": items,
        "review_questions": review_questions,
        "interaction_disclaimer_required": active_med_supp >= 2,
        "disclaimer": INTERACTION_DISCLAIMER,
    }


def _fmt_clock_hour(h: float) -> str:
    """Format fractional clock hours safely with minute carry (fixes 7.995 -> 08:00, not 07:00)."""
    total_mins = int(round(float(h) * 60.0)) % (24 * 60)
    hh, mm = divmod(total_mins, 60)
    return f"{hh:02d}:{mm:02d}"


def evaluate_circadian_profile(
    conn: sqlite3.Connection | None,
    *,
    ref_date: date,
    typical_wake_hour: float = 7.0,
    cutoff_utc: str | None = None,
) -> dict[str, Any]:
    """Build cautious C2 behavioral circadian windows using source-separated, cutoff-safe recent sleep."""
    if (
        typical_wake_hour is None
        or isinstance(typical_wake_hour, bool)
        or not isinstance(typical_wake_hour, (int, float))
        or not math.isfinite(float(typical_wake_hour))
    ):
        raise ValidationError("typical_wake_hour must be a finite number")
    win_start = (ref_date - timedelta(days=13)).isoformat()
    win_end = ref_date.isoformat()
    cutoff_dt = _resolve_cutoff_dt(ref_date, cutoff_utc)

    by_src_day: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    if conn is not None and _table_exists(conn, "health_daily_metrics"):
        cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(health_daily_metrics)").fetchall()}
        src_col = "source_id" if "source_id" in cols else "'default'"
        avail_col = "available_at" if "available_at" in cols else "NULL"
        rows = conn.execute(
            f"""
            SELECT date, metric_name, value, {src_col} AS src, {avail_col} AS avail
            FROM health_daily_metrics
            WHERE metric_name IN ('sleep_duration_minutes', 'sleep_minutes_asleep', 'sleep_minutes', 'sleep_hours')
              AND date >= ? AND date <= ?
            ORDER BY date ASC
            """,
            (win_start, win_end),
        ).fetchall()
        for r in rows:
            val = _safe_float(r["value"])
            if val is None or val <= 0.0:
                continue
            if not _is_available_before_cutoff(r["avail"], cutoff_dt):
                continue
            if str(r["metric_name"]) == "sleep_hours":
                val = val * 60.0
            src = str(r["src"] or "default")
            by_src_day[src][str(r["date"])[:10]].append(val)

    recent_sleep_mins: list[float] = []
    sleep_source_id: str | None = None
    if by_src_day:
        sleep_source_id = max(by_src_day.keys(), key=lambda s: (len(by_src_day[s]), max(by_src_day[s].keys())))
        for vals in by_src_day[sleep_source_id].values():
            recent_sleep_mins.append(float(median(vals)))

    wake = max(4.0, min(12.0, float(typical_wake_hour)))
    windows = [
        {
            "phase": "morning_light",
            "label_ru": "Утренний свет и запуск ритма",
            "start_local": _fmt_clock_hour(wake),
            "end_local": _fmt_clock_hour(wake + 1.0),
        },
        {
            "phase": "primary_peak",
            "label_ru": "Основное окно устойчивого внимания",
            "start_local": _fmt_clock_hour(wake + 2.0),
            "end_local": _fmt_clock_hour(wake + 5.0),
        },
        {
            "phase": "midday_dip",
            "label_ru": "Дневной спад (пауза / рутина)",
            "start_local": _fmt_clock_hour(wake + 7.0),
            "end_local": _fmt_clock_hour(wake + 8.5),
        },
        {
            "phase": "secondary_peak",
            "label_ru": "Второе рабочее окно",
            "start_local": _fmt_clock_hour(wake + 9.0),
            "end_local": _fmt_clock_hour(wake + 12.0),
        },
        {
            "phase": "wind_down",
            "label_ru": "Снижение света и подготовка ко сну",
            "start_local": _fmt_clock_hour(wake + 14.5),
            "end_local": _fmt_clock_hour(wake + 16.0),
        },
    ]

    return {
        "evidence_level": "C2",
        "proxy_type": "behavioral_wake_anchor",
        "anchor_wake_local": _fmt_clock_hour(wake),
        "sleep_source_id": sleep_source_id,
        "recent_14d_sleep_days": len(recent_sleep_mins),
        "recent_14d_sleep_median_hours": (
            round(float(median(recent_sleep_mins)) / 60.0, 2) if recent_sleep_mins else None
        ),
        "windows": windows,
        "disclaimer": CIRCADIAN_DISCLAIMER,
    }


def get_full_body_model(
    live_db_path: Path | str | None,
    *,
    target_date: str,
    typical_wake_hour: float = 7.0,
    cutoff_utc: str | None = None,
) -> dict[str, Any]:
    """Strictly read-only full Body Model for trusted local Mac/Mobile channels (NEVER Telegram)."""
    ref_date = validate_civil_date_str(target_date)
    baselines = compute_personal_baselines(
        live_db_path,
        target_date=ref_date.isoformat(),
        cutoff_utc=cutoff_utc,
    )

    conn = _open_ro_body_db(live_db_path)
    try:
        labs = _evaluate_labs_panel(conn, ref_date=ref_date)
        interventions = _evaluate_interventions_ledger(conn, ref_date=ref_date)
        circadian = evaluate_circadian_profile(
            conn,
            ref_date=ref_date,
            typical_wake_hour=typical_wake_hour,
            cutoff_utc=cutoff_utc,
        )
    finally:
        if conn is not None:
            conn.close()

    red_flag = bool(labs["has_critical_flag"])
    caveats = [
        "Модель тела Ямира носит описательный и исследовательский характер и не является медицинским диагнозом.",
        "Личные 30-дневные коридоры требуют минимум 24 пригодных дня (покрытие ≥ 80%) без утечки данных текущего дня.",
        OPTIMUM_DISCLAIMER,
        CIRCADIAN_DISCLAIMER,
    ]
    if interventions["interaction_disclaimer_required"]:
        caveats.append(INTERACTION_DISCLAIMER)

    out: dict[str, Any] = {
        "contract_id": BODY_CONTRACT_ID,
        "target_date": ref_date.isoformat(),
        "generated_at": utc_now_iso(),
        "baselines_30d": baselines,
        "labs": labs,
        "interventions": interventions,
        "circadian": circadian,
        "red_flag": red_flag,
        "not_a_diagnosis": True,
        "caveats": caveats,
    }
    if red_flag:
        out["red_flag_guidance"] = RED_FLAG_GUIDANCE
    return out


def get_safe_body_summary(
    live_db_path: Path | str | None,
    *,
    target_date: str,
    typical_wake_hour: float = 7.0,
    cutoff_utc: str | None = None,
) -> dict[str, Any]:
    """Privacy-safe summary for `telegram_health_dm`: baselines + circadian + aggregate counts ONLY.

    NEVER exposes raw blood lab numbers, lab notes, or medication names/doses over Telegram!
    """
    full = get_full_body_model(
        live_db_path,
        target_date=target_date,
        typical_wake_hour=typical_wake_hour,
        cutoff_utc=cutoff_utc,
    )
    safe_baselines = {
        fam: {
            "status": item["status"],
            "reason": item.get("reason"),
            "eligible_days": item["eligible_days"],
            "required_days": item["required_days"],
            "descriptive_position": item.get("descriptive_position"),
            "has_historical_anchor": item.get("historical_anchor") is not None,
        }
        for fam, item in full["baselines_30d"]["families"].items()
    }
    intakes_items = [
        it
        for it in (full["interventions"].get("items") or [])
        if it.get("status") == "active"
        and (not it.get("started_date") or str(it["started_date"]) <= full["target_date"])
        and (not it.get("ended_date") or str(it["ended_date"]) >= full["target_date"])
    ]
    taken_count = sum(1 for it in intakes_items if it.get("log_status") == "taken")
    snoozed_count = sum(1 for it in intakes_items if it.get("log_status") == "snoozed")
    skipped_count = sum(1 for it in intakes_items if it.get("log_status") == "skipped")
    pending_count = sum(1 for it in intakes_items if it.get("log_status") not in ("taken", "snoozed", "skipped"))

    return {
        "contract_id": BODY_CONTRACT_ID,
        "surface": "telegram_safe_summary",
        "target_date": full["target_date"],
        "generated_at": full["generated_at"],
        "baselines_30d_summary": safe_baselines,
        "circadian": full["circadian"],
        "labs_summary": {
            "markers_tracked": full["labs"]["markers_tracked"],
            "retest_due_count": full["labs"]["retest_due_count"],
            "has_critical_flag": full["labs"]["has_critical_flag"],
            "details_location": "local_mac_only",
        },
        "interventions_summary": {
            "active_count": full["interventions"]["active_count"],
            "review_questions_count": len(full["interventions"]["review_questions"]),
            "details_location": "local_mac_only",
        },
        "intakes_today_summary": {
            "due_count": len(intakes_items),
            "taken_count": taken_count,
            "pending_count": pending_count,
            "snoozed_count": snoozed_count,
            "skipped_count": skipped_count,
            "details_location": "local_mac_only",
        },
        "red_flag": full["red_flag"],
        "red_flag_guidance": full.get("red_flag_guidance"),
        "not_a_diagnosis": True,
        "caveats": [
            "В Telegram передаётся только безопасная сводка без числовых бланков анализов и названий препаратов.",
            "Полная модель тела и анализы крови доступны только в доверенном локальном интерфейсе.",
            CIRCADIAN_DISCLAIMER,
        ],
    }
