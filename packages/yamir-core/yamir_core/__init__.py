"""YAMIR Core (MIT): local-first physiology, environment, dual-verdict labs, and R-01Q research engine."""

from .biophysics import (
    DEFAULT_BIOPHYSICS_PARAMS,
    BiophysicsParams,
    calibrate_personal_biophysics,
    compute_caffeine_pk,
    fit_autonomic_hr_recovery,
    simulate_borbely_sleep_pressure,
    simulate_fjk99_circadian,
)
from .biosignal_dsp import (
    compute_fnirs_mbll_scr,
    extract_frontal_ppg_features,
    extract_imu_posture_resp_bcg,
    score_sleep_epoch_multimodal,
)
from .biosignal_ring import (
    MUSE_PRESET_SPECS,
    HotRingStore,
    export_session_edfd,
    parse_edfd_header_and_tal,
    run_hot_ring_gc,
)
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
from .n1_statespace import cluster_synoptic_episodes, evaluate_n1_statespace
from .pico_search import route_epistemic_query, search_pico_graph
from .solar import build_adaptive_circadian_windows, compute_solar_day

__all__ = [
    "A033_MIN_OBSERVED_DAYS",
    "A033_WINDOW_DAYS",
    "BiophysicsParams",
    "CORE_CONTRACT_ID",
    "DEFAULT_BIOPHYSICS_PARAMS",
    "DEFAULT_DEMO_ANCHOR_DATE",
    "DEMO_SPAN_DAYS",
    "HotRingStore",
    "LAB_SPECS",
    "MUSE_PRESET_SPECS",
    "YamirConfig",
    "build_adaptive_circadian_windows",
    "calibrate_personal_biophysics",
    "cluster_synoptic_episodes",
    "compute_a033_baselines",
    "compute_caffeine_pk",
    "compute_fnirs_mbll_scr",
    "compute_solar_day",
    "evaluate_dual_verdict_labs",
    "evaluate_n1_statespace",
    "evaluate_r01q_trials",
    "export_session_edfd",
    "extract_frontal_ppg_features",
    "extract_imu_posture_resp_bcg",
    "extract_pdf_words_bbox",
    "fit_autonomic_hr_recovery",
    "get_demo_timeline",
    "get_demo_today_snapshot",
    "init_yamir_schema",
    "parse_edfd_header_and_tal",
    "parse_lab_table_2d",
    "route_epistemic_query",
    "run_hot_ring_gc",
    "score_sleep_epoch_multimodal",
    "search_pico_graph",
    "seed_demo_database",
    "simulate_borbely_sleep_pressure",
    "simulate_fjk99_circadian",
]
