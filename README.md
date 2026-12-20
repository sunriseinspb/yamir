# YAMIR · Sleep, air quality and focus

**You slept less last night. Did you also react more slowly this morning?**

YAMIR is a local dashboard for Apple Health and wearable data. Compare sleep, bedroom CO₂ and reaction time on one timeline. Your measurements stay in a SQLite database on your computer.

**[Try the live demo](https://sunriseinspb.github.io/yamir/?lang=en)** · [Run locally](#run-locally) · [Import your data](#import-your-data) · [Русская версия](README.ru.md)

![YAMIR showing a short night, a 35-day timeline and four simulated EEG channels](media/preview.gif)

## Try the demo

On GitHub, choose **Code → Download ZIP**. Extract the archive and open `gh-pages/index.html` in your browser. The demo runs offline with synthetic data. You can try it without Python, an account or a wearable.

### What changed between two mornings?

| Measurement | Previous day | Selected day |
| --- | ---: | ---: |
| Sleep recorded by the watch | 7 h 37 min | 5 h 55 min |
| Peak bedroom CO₂ | 640 ppm | 1,380 ppm |
| Heart rate variability (HRV) | 52 ms | 34 ms |
| Median reaction time | 248 ms | 334 ms |

Median reaction time rose by **86 ms**. Both sleep duration and CO₂ changed, so two mornings cannot explain the difference. The demo includes a 14-day experiment plan to compare nights with and without ventilation.

1. Choose **Explore the day** to see when the readings changed.
2. Select **Compare all 35 days** to see what’s typical for this person. Switch between watch and ring to compare their step counts.
3. Back on **Today**, select **Inspect the missing day**. The chart keeps a gap where the watch missed a night. That night doesn’t lower the average.

[Watch the 7-second clip](media/preview.mp4) · [Desktop view](media/today-en-mist-1440x900.png) · [Phone view](media/today-en-polar-390x844.png)

## Run locally

To try recording a check-in, run the interactive Hub from the extracted folder. Choose **Python** or **Docker**. Both start a fresh demo and use the same local port.

### Python 3.12 or later

On macOS or Linux, the Hub uses only the Python standard library.

```sh
python3 -m yamir serve --demo --lang en
```

Open [the demo on this computer](http://127.0.0.1:18792/?lang=en). Press Ctrl+C to stop. A normal shutdown removes the temporary database.

### Docker Compose

```sh
docker compose up --build
```

Open [the container demo](http://127.0.0.1:18792/?lang=en). The container runs as a non-root user with temporary storage and no personal folders mounted. Stop with Ctrl+C, then run `docker compose down`.

To use Docker without Compose, run these two commands instead.

```sh
docker build -t yamir-demo .
docker run --rm --read-only --tmpfs /tmp:rw,noexec,nosuid,nodev,size=128m,mode=1777 -p 127.0.0.1:18792:18792 yamir-demo
```

## Import your data

Stop the demo and use the Python CLI. The personal profile runs on **18793** and keeps data between sessions. Keep your exports and profile outside the repository. You can start with one file.

| Source | What you can import |
| --- | --- |
| Apple Health | The original ZIP containing `export.xml` or the XML itself. Use `--since YYYY-MM-DD` to limit the date range. |
| Oura, Garmin, WHOOP, Health Connect | Daily values in UTF-8 JSON or CSV, up to 32 MiB. Choose `oura`, `garmin`, `whoop`, `health_connect` or `auto`. Export formats vary. |
| Your own spreadsheet | A CSV using the column names below. The generic CSV importer shares a source identifier with Health Connect. |

For an Apple Health export, run the following from the repository root.

```sh
python3 -m yamir import-apple-health ~/Downloads/export.zip
python3 -m yamir serve --lang en
```

Open [your personal profile](http://127.0.0.1:18793/?lang=en). Check the number of accepted readings before importing more files. These commands read exports from disk. They do not connect to vendor accounts. Bedroom sensors and calendar events in the demo are examples.

### Try a small CSV first

Save these two fictional days as `~/Downloads/daily.csv`. The empty HRV field on the second day stays missing. Use a separate practice folder to keep sample readings out of your personal history.

```csv
date,sleep_minutes,hrv_ms,resting_hr_bpm,steps
2026-01-05,448,52,56,8312
2026-01-06,406,,59,7543
```

```sh
python3 -m yamir import-wearable ~/Downloads/daily.csv --provider generic_csv --data-dir ~/.yamir/practice
python3 -m yamir serve --lang en --data-dir ~/.yamir/practice --port 18794
```

Open [the practice profile](http://127.0.0.1:18794/?lang=en) and select January 5 or 6, 2026. Reimporting the same metric for the same source and date updates that entry.

## How to read the charts

- **Compare devices.** Select the source of each reading. Steps from a phone and a watch stay separate, so the same walk doesn’t count twice.
- **See your usual range.** The [calculation engine](packages/yamir-core/README.md) shows the 10th, 50th and 90th percentiles when at least 24 of the preceding 30 days have readings. The selected day stays out of its own baseline.
- **Track an experiment.** Record the condition you followed. A skipped day has its own status.
- **Review lab results.** Check extracted values before saving. PDF text extraction may require `pdftotext`. The package does not include an image recognition model.
- **Explore the Body & CNS Atlas.** Open **Me → Atlas** for an offline educational diagram with switchable **female & male body plates**, a **brain & CNS** sagittal cutaway, clickable organ pathways, plain-language signal & biomarker explainers, and a surface EEG electrode guide (`AF7`, `AF8`, `TP9`, `TP10`). No personal values enter the diagram (`sensor != organ`, not a diagnosis).

## Optional tools

### NeuroLab and EEG

The in-browser simulator works without a headset. The separate [NeuroLab studio](extras/neurolab/README.md) needs NumPy for simulation and BrainFlow for hardware. To connect a running local studio, use `python3 -m yamir serve --neurolab` with a personal profile. The demo rejects this option. Summary forwarding is off by default and requires a separate compatible receiver.

### Read-only MCP

After creating a personal profile, configure a trusted MCP client to run `python3 -m yamir mcp` from the repository root over standard input and output. It can read a daily summary, up to 90 days of measurements, active trials and personal ranges. Check how the client handles these sensitive values before connecting it.

## Extension points (Tier 0 default + optional hooks)

Out of the box, YAMIR runs in **Tier 0** (`0 MB` model weights, Python 3.12+ standard library and SQLite). Optional heavier workers can be attached on loopback and fall back cleanly to Tier 0 whenever unavailable:

- **White-box biophysics & state-space N-of-1 (`yamir-core`, MIT):** Explainable ODE models (`biophysics.py`: Borbely sleep pressure, circadian light phase, caffeine cutoff window) and autocorrelation-aware state-space trial evaluation (`n1_statespace.py`, missing days never zero-filled).
- **Interactive Body & Brain Atlas:** Local bilingual organ and biomarker overview inside the **Me** screen (`atlas-*.js`, `atlas-*.png`, zero external requests).
- **Biosignal ring & DSP (`yamir-core`, MIT):** Bounded raw signal ring buffer (`biosignal_ring.py`: `EDF+`, JSONL.gz, optional Parquet) and pure-stdlib preprocessing (`biosignal_dsp.py`: optical MBLL/SCR, frontal PPG, IMU/respiration, conservative REM vs. N2 separation).
- **Idempotent compute pull queue (`yamir_compute_queue.py`):** SQLite WAL job queue with lease-epoch fencing, fail-closed deletion propagation, and Bearer-only `/api/v1/compute/jobs/*` HTTP routes returning `system_proposal/pending_review` drafts only.
- **Search Hook (zero-LLM FTS5 → optional local embedder):** Built-in unified search in **Lab → Science Radar** queries local starter evidence cards, measurement passports and saved radar items via SQLite FTS5 plus an EN↔RU term dictionary (`answer_verified: false`). An optional loopback embedder (`Ollama` / `LiteRT`, e.g. `embeddinggemma-2:270m` or `qwen3-embedding:0.6b`) can be added behind a strict abstain threshold with instant fallback to FTS5.
- **Signal Hook (`YASA` calibration check):** Optional `yasa.bandpower` spectral validation can run over `extras/neurolab` two-phase eyes-open → eyes-closed calibration (strictly calibration, not sleep staging), falling back to built-in NumPy PSD.
- **Lab OCR / VLM Hook:** Digital lab PDFs are parsed locally with 2D column-geometry extraction (`pdftotext -bbox-layout`, quarantining previous-result columns, preserving `<` / `>` comparators, `0` bytes to cloud, manual confirmation required). For scanned PDFs or photos, an optional local loopback VLM worker (`Qwen2.5-VL` or `MedGemma 2 E4B`) can propose draft rows with `auto_committed: false`; without it, YAMIR falls back to text extraction or manual review.
- **Wearable Providers:** New CSV/JSON export adapters can be added to `import-wearable` while keeping each device under its own `source_id` and leaving missing days empty. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Privacy and storage

Your personal profile defaults to `~/.yamir/hub`. For a different location, choose a new folder outside the repository and pass the same `--data-dir` whenever you use that profile. Omit `--data-dir` with `--demo`. The default time offset is UTC. For a fixed offset, use the same `--tz-offset-minutes` for Apple Health, the Hub and MCP.

The Hub has no login and does not encrypt the database. Keep it on loopback on a trusted computer. Use separate ports for separate profiles. See [security and reporting](SECURITY.md) and [intended use](DISCLAIMER.md). YAMIR is for personal observation.

## Contributing and licensing

[Contribute a fix](CONTRIBUTING.md) with a small synthetic example. Keep personal exports, notes and recordings out of reports.

The project uses [Apache-2.0](LICENSE). YAMIR Core retains its [MIT license](packages/yamir-core/LICENSE). See [NOTICE](NOTICE) and [names and logos](TRADEMARK.md).
