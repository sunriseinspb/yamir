# YAMIR Core (MIT)

Local-first, pure Python standard-library engine for personal physiological tracking, indoor environment context, N-of-1 self-experiments (`R-01Q`), dual-verdict blood biomarker review, and astronomical circadian windows.

## Epistemic & Privacy Guarantees

- **Zero diagnoses (`not_a_diagnosis: true`):** YAMIR is an observational and self-research tool, never a medical device or diagnostic system.
- **Honest missingness (`missing != 0`):** missing days stay explicitly `null`, timelines never interpolate across gaps, and skipped experiment days never turn into `0`.
- **Strict device separation (`source_id`):** distinct physical devices (for example, a wearable watch vs. a smartphone pedometer) are never summed into a blended total and cross-device corridor comparisons explicitly return `source_mismatch`.
- **Personal 30-day baselines (`A-033`):** rolling personal corridors (`p10 / p50 / p90`) exclude the target day and require at least `24 / 30` observed days before switching from `abstention` to `eligible`.
- **Local-only, zero dependencies:** Python 3.12+ standard library + SQLite (`mode=ro` for reads, `0600` WAL for writes). Zero cloud telemetry, zero API keys required.

## Quickstart (35-Day Synthetic Demo)

```bash
# 1. Generate a deterministic 35-day synthetic SQLite database (zero real data)
PYTHONPATH=packages/yamir-core python3 -m yamir_core.cli seed-demo --db /tmp/yamir_demo.db

# 2. Inspect a JSON snapshot of Today, A-033 baselines, dual-verdict labs, and R-01Q trials
PYTHONPATH=packages/yamir-core python3 -m yamir_core.cli summary --db /tmp/yamir_demo.db

# 3. Launch the local loopback demo server (127.0.0.1:8799)
PYTHONPATH=packages/yamir-core python3 -m yamir_core.cli serve-demo --db /tmp/yamir_demo.db --port 8799
```

## Configuration via Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `YAMIR_DB_PATH` | `./yamir_demo.db` | SQLite database file path |
| `YAMIR_STATE_PATH` | `./yamir_state.json` | Optional cooldown state file path |
| `YAMIR_RAW_DIR` | `./raw_sessions` | Optional raw EEG/sensor archive directory |
| `YAMIR_TZ_OFFSET_MINUTES` | `0` | Local timezone offset in minutes (`-840..840`) |
| `YAMIR_LAT` | `51.5074` | Latitude in decimal degrees (`-66.0..66.0`) |
| `YAMIR_LON` | `-0.1278` | Longitude in decimal degrees (`-180.0..180.0`) |
| `YAMIR_LOCATION_LABEL` | `Local` | Display label for solar calculations |

## Running Standalone Tests

```bash
PYTHONPATH=packages/yamir-core python3 -m unittest discover -s packages/yamir-core/tests -v
```

## Pure-Stdlib Modules

| Module | Purpose |
| :--- | :--- |
| `yamir_core/engine.py` | 30-day rolling personal corridors (`A-033`), dual-verdict labs, and `R-01Q` trial stats |
| `yamir_core/biophysics.py` | White-box ODE models (Borbely Process S + C, Forger-Jewett-Kronauer circadian phase, caffeine clearance, HR recovery) |
| `yamir_core/n1_statespace.py` | Autocorrelation-aware N-of-1 state-space analysis, carryover checks, and synoptic episode clustering |
| `yamir_core/lab_table2d.py` | 2D column-geometry lab PDF table parser (`pdftotext -bbox-layout`, quarantining previous-result columns) |
| `yamir_core/pico_search.py` | Local PICO routing with explicit `abstain` gating |
| `yamir_core/biosignal_ring.py` | Bounded raw biosignal ring buffer (`EDF+`, JSONL.gz, optional `pyarrow` Parquet) with TTL rotation |
| `yamir_core/biosignal_dsp.py` | Pure-stdlib optical MBLL/SCR, frontal PPG, IMU/respiration/BCG features, and conservative REM vs. N2 separation |
| `yamir_core/solar.py` | Local astronomical sunrise, sunset, and twilight windows |
