# Contributing

Use Python 3.12 or newer on Linux or macOS. Run these checks from the repository root.

```sh
python3 -B -m unittest discover -s tests -v
(cd packages/yamir-core && python3 -B -m unittest discover -s tests -v)
```

Include a small synthetic example and a regression test. Keep device identifiers distinct and leave missing measurements empty. Check visible changes in English and Russian. Never submit health archives, private notes, calendars, EEG recordings or local settings.

## Extension points & wearable providers

YAMIR stays `Tier 0` by default (`0 MB` weights, Python 3.12+ stdlib + SQLite). Any optional hook (`Search Hook`, `Signal Hook`, `Lab OCR/VLM Hook`) must bind to loopback only, keep `auto_committed: false` for extracted clinical data, and degrade cleanly back to Tier 0 when the external worker is offline.

To add a new provider to `python3 -m yamir import-wearable`:

1. Add a pure-stdlib parser in `memory_plane/yamir_importers.py` with a unique canonical `source_id` (never merge two devices into one source).
2. Enforce file-size bounds, UTF-8 decoding, and no-symlink path checks; represent missing days as `None` (never `0`).
3. Register the `--provider <name>` option in `yamir/__main__.py` and add a small synthetic fixture plus unit tests verifying idempotent re-import and gap preservation.

The default license for contributions is Apache-2.0. Changes under [packages/yamir-core](packages/yamir-core/LICENSE) retain MIT. See [security guidance](SECURITY.md) for private reporting.
