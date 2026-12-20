# YAMIR NeuroLab (`extras/neurolab`)

Русская версия → [README.ru.md](README.ru.md)

**YAMIR NeuroLab** is an optional local desktop companion studio for **Muse S Athena** (256 Hz 4-channel EEG `TP9/AF7/AF8/TP10` + 64 Hz prefrontal fNIRS optics + 52 Hz IMU motion via MIT-licensed `BrainFlow`) and a zero-hardware synthetic 4-wave simulator.

It binds strictly to `127.0.0.1`, stores raw streams locally on disk, and supports real-time signal quality gating, 2-minute eyes-open/eyes-closed Berger-effect calibration, guided breathing/audio stimuli, DMN resting prompt incubation, and self-directed N-of-1 experiments.

## Quickstart (2 Steps)

1. **Install** (Simulator-only with NumPy, or add `muse` extra for Bluetooth `BrainFlow` streaming):
   ```bash
   pip install -e .
   # Optional: physical Muse S Athena BLE support (disconnect mobile Muse app first)
   pip install -e ".[muse]"
   ```
2. **Launch** the local studio server:
   ```bash
   yamir-neurolab
   # or: ./run_neurolab.sh
   ```
   Open `http://127.0.0.1:8797` (automatically falls back to `8798–8817` if port `8797` is busy; add `?lang=en` or click `EN/RU` in the header to switch language). On macOS, grant Bluetooth permission to your terminal/Python runtime on first BLE scan.

## Simulator Mode (Zero Hardware Required)

Select **Simulator** in the Studio device menu to run end-to-end without a headband. Switch live synthetic regimes on the fly (`normal`, `focus`, `relax_dmn`, `jaw_artifact`, `disconnect`) to verify 4-channel waveforms, artifact rejection, Berger calibration, and rule triggers.

## Optional forwarding

Forwarding is off by default. This build of the Hub does not provide the ingest endpoint. To use a separate compatible receiver, explicitly set `YAMIR_NEUROLAB_BRIDGE=1`, `YAMIR_HUB_INGEST_URL`, `YAMIR_INGEST_TOKEN` or `YAMIR_INGEST_TOKEN_FILE`.


## Local `sessions/` Storage Layout

```text
sessions/<YYYYMMDD_HHMMSS_template>/
├── session.json          # Session manifest, clean-signal ratio, segment index
├── baseline.json         # Optional 2-min personal calibration & Berger check
├── events.jsonl          # Rule triggers, BLE reconnects, stimulus start/stop
├── notes.jsonl           # Local-only context tags & free-form session notes
├── report.md             # Generated N-of-1 Markdown session report
└── segments/seg_001/     # 15 s chunked flushes with automatic hourly rollover
    ├── eeg.csv           # 256 Hz 4-ch raw microvolt stream
    ├── optics.csv        # 64 Hz prefrontal fNIRS optical channels
    ├── motion.csv        # 52 Hz accelerometer / gyroscope IMU stream
    └── metrics.jsonl     # Per-window band shares, z-scores, engagement/fatigue
```

## Running Tests

```bash
python3 -B -m unittest discover -s tests -v
# Or with pytest:
pip install -e ".[dev]" && pytest tests -v
```

## Non-SaMD Disclaimer (Not a Medical Device)

YAMIR NeuroLab is **not a medical device** (`Non-SaMD`) and is provided solely for personal wellness, educational biosignal exploration, and self-directed N-of-1 research. Consumer 4-channel EEG and optical sensors are subject to motion and speech artifacts and **must never be used for clinical diagnosis, monitoring, treatment, or medical decision-making**.
