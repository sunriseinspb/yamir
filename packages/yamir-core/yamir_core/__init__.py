"""YAMIR Core (MIT): local-first physiology, environment, dual-verdict labs, and R-01Q research engine."""

from .config import YamirConfig
from .demo_seed import DEFAULT_DEMO_ANCHOR_DATE, DEMO_SPAN_DAYS, seed_demo_database
from .engine import (
    A033_MIN_OBSERVED_DAYS,
    A033_WINDOW_DAYS,
    CORE_CONTRACT_ID,
    LAB_SPECS,
    compute_a033_baselines,
    evaluate_dual_verdict_labs,
    evaluate_r01q_trials,
    get_demo_timeline,
    get_demo_today_snapshot,
    init_yamir_schema,
)
from .lab_table2d import extract_pdf_words_bbox, parse_lab_table_2d
from .pico_search import route_epistemic_query, search_pico_graph
from .solar import build_adaptive_circadian_windows, compute_solar_day

__all__ = [
    "A033_MIN_OBSERVED_DAYS",
    "A033_WINDOW_DAYS",
    "CORE_CONTRACT_ID",
    "DEFAULT_DEMO_ANCHOR_DATE",
    "DEMO_SPAN_DAYS",
    "LAB_SPECS",
    "YamirConfig",
    "build_adaptive_circadian_windows",
    "compute_a033_baselines",
    "compute_solar_day",
    "evaluate_dual_verdict_labs",
    "evaluate_r01q_trials",
    "extract_pdf_words_bbox",
    "get_demo_timeline",
    "get_demo_today_snapshot",
    "init_yamir_schema",
    "parse_lab_table_2d",
    "route_epistemic_query",
    "search_pico_graph",
    "seed_demo_database",
]
