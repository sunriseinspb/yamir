"""Unit, security, EDF+D round-trip, and preset-wiring tests for W4a (Hot Ring + p1033)."""

from __future__ import annotations

import json, math, os, stat, struct, sys, tempfile, unittest
from pathlib import Path

from yamir_core import (  # noqa: E402
    MUSE_PRESET_SPECS,
    HotRingStore,
    export_session_edfd,
    parse_edfd_header_and_tal,
    run_hot_ring_gc,
)

FORBIDDEN_KEYS = frozenset({"readiness_score", "fatigue_pct", "recovery_score", "bad_day_warning"})


def _assert_no_nocebo(obj: object) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            assert k not in FORBIDDEN_KEYS, f"Forbidden anti-nocebo key emitted: {k}"
            _assert_no_nocebo(v)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _assert_no_nocebo(item)


def _make_wave(n: int, ch: int, amp: float, off: float = 0.0) -> list[list[float]]:
    return [[round(off + amp * math.sin(2.0 * math.pi * (c + 1) * i / n), 4) for c in range(ch)] for i in range(n)]


def _decode_edfd_records(edf_path: Path) -> tuple[list[dict[str, list[float]]], list[list[dict[str, object]]]]:
    data = edf_path.read_bytes()
    hdr_bytes = int(data[184:192].decode("ascii").strip())
    num_records = int(data[236:244].decode("ascii").strip())
    ns = int(data[252:256].decode("ascii").strip())
    off = 256
    labels = [data[off + i * 16 : off + (i + 1) * 16].decode("ascii").strip() for i in range(ns)]; off += 104 * ns
    pmins = [float(data[off + i * 8 : off + (i + 1) * 8].decode("ascii").strip()) for i in range(ns)]; off += 8 * ns
    pmaxs = [float(data[off + i * 8 : off + (i + 1) * 8].decode("ascii").strip()) for i in range(ns)]; off += 8 * ns
    dmins = [int(data[off + i * 8 : off + (i + 1) * 8].decode("ascii").strip()) for i in range(ns)]; off += 8 * ns
    dmaxs = [int(data[off + i * 8 : off + (i + 1) * 8].decode("ascii").strip()) for i in range(ns)]; off += 88 * ns
    sprs = [int(data[off + i * 8 : off + (i + 1) * 8].decode("ascii").strip()) for i in range(ns)]
    records: list[dict[str, list[float]]] = []
    rec_anns: list[list[dict[str, object]]] = []
    pos = hdr_bytes
    for _ in range(num_records):
        rec_vals: dict[str, list[float]] = {}
        anns_here: list[dict[str, object]] = []
        for s_idx in range(ns):
            nb = sprs[s_idx] * 2
            chunk, pos = data[pos : pos + nb], pos + nb
            if labels[s_idx] == "EDF Annotations":
                for tal in chunk.split(b"\x00"):
                    parts = tal.split(b"\x14") if tal else []
                    on_s = parts[0].split(b"\x15", 1)[0].decode("ascii", errors="ignore") if parts else ""
                    if not on_s or on_s[0] not in "+-":
                        continue
                    ov = float(on_s)
                    for lb in parts[1:]:
                        if lb:
                            anns_here.append({"onset_sec": ov, "label": lb.decode("utf-8", errors="replace")})
            else:
                digs = struct.unpack(f"<{sprs[s_idx]}h", chunk)
                denom = float(dmaxs[s_idx] - dmins[s_idx])
                rec_vals[labels[s_idx]] = [pmins[s_idx] + (d - dmins[s_idx]) * (pmaxs[s_idx] - pmins[s_idx]) / denom for d in digs]
        records.append(rec_vals)
        rec_anns.append(anns_here)
    return records, rec_anns


class TestW4aBiosignalRing(unittest.TestCase):
    def test_preset_specs_immutable_and_p1033(self) -> None:
        self.assertEqual(set(MUSE_PRESET_SPECS.keys()), {"p1041", "p1031", "p1033", "p1035", "p1021"})
        self.assertEqual(MUSE_PRESET_SPECS["p1033"]["optics_channels"], 8)
        self.assertTrue(MUSE_PRESET_SPECS["p1033"]["has_outer_optics"])
        self.assertFalse(MUSE_PRESET_SPECS["p1033"]["has_ambient"])
        with self.assertRaises(TypeError):
            MUSE_PRESET_SPECS["p9999"] = {}  # type: ignore[index]

    def test_hot_ring_roundtrip_parquet_and_jsonl_gz_with_gap(self) -> None:
        import importlib.util
        has_pyarrow = importlib.util.find_spec("pyarrow") is not None
        pq_expected = "parquet_zstd" if has_pyarrow else "jsonl_gz"
        for prefer_pq, exp_fmt in ((True, pq_expected), (False, "jsonl_gz")):
            with self.subTest(prefer_parquet=prefer_pq):
                with tempfile.TemporaryDirectory(dir="/tmp", prefix="yamir_w4a_") as td:
                    store = HotRingStore(Path(td) / "ring", prefer_parquet=prefer_pq)
                    m = store.create_session("sess-001", preset="p1033", started_at_utc="2026-12-01T22:00:00Z", firmware_version="ms03-2.1")
                    _assert_no_nocebo(m)
                    self.assertIs(m["not_a_diagnosis"], True)
                    self.assertEqual(m["pinned_by_owner"], 0)
                    eeg1 = _make_wave(256, 4, 25.0)
                    eeg1[10][2] = None  # type: ignore[assignment]
                    eeg2 = _make_wave(256, 4, 15.0, off=5.0)
                    t0 = 1_764_626_400_000_000_000
                    s1 = store.append_segment("sess-001", stream="eeg", samples=eeg1, utc_ns_start=t0, hw_packet_seq_start=0)
                    s2 = store.append_segment(
                        "sess-001", stream="eeg", samples=eeg2,
                        utc_ns_start=t0 + 241_000_000_000, hw_packet_seq_start=256,
                        gap_before_ms=240_000.0, hsi_precision=(1.0, 0.55, 1.0, 1.0),
                    )
                    self.assertEqual(s1["format"], exp_fmt)
                    self.assertEqual(s2["sample_count"], 256)
                    segs = store.read_session_segments("sess-001", stream="eeg")
                    self.assertEqual(len(segs), 2)
                    self.assertEqual(sum(len(s["samples"]) for s in segs), 512)
                    self.assertIsNone(segs[0]["samples"][10][2])  # missing != 0
                    self.assertEqual(segs[1]["gap_before_ms"], 240_000.0)
                    self.assertEqual(segs[1]["hsi_precision"], [1.0, 0.55, 1.0, 1.0])
                    _, manifest = store._load("sess-001")
                    self.assertEqual(manifest["total_gap_ms"], 240_000.0)
                    self.assertEqual(manifest["gap_count"], 1)
                    self.assertEqual(manifest["storage_formats"], [exp_fmt])
                    # Verify permissions 0700 dirs / 0600 files
                    self.assertEqual(stat.S_IMODE(store.root_dir.stat().st_mode), 0o700)
                    self.assertEqual(stat.S_IMODE((store.root_dir / "sess-001").stat().st_mode), 0o700)
                    self.assertEqual(stat.S_IMODE((store.root_dir / "sess-001" / "session.json").stat().st_mode), 0o600)
                    self.assertEqual(stat.S_IMODE((store.root_dir / "sess-001" / s1["file"]).stat().st_mode), 0o600)

    def test_p1021_rejects_optics_and_annotation_validation(self) -> None:
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="yamir_w4a_") as td:
            store = HotRingStore(Path(td) / "ring", prefer_parquet=False)
            store.create_session("sess-p1021", preset="p1021", started_at_utc="2026-12-10T22:00:00Z")
            with self.assertRaises(ValueError):
                store.append_segment("sess-p1021", stream="optics", samples=[[1.0]], utc_ns_start=0, hw_packet_seq_start=0)
            with self.assertRaises(ValueError):
                store.add_annotation("sess-p1021", onset_sec=1.0, label="bad\x14label")
            with self.assertRaises(ValueError):
                store.add_annotation("sess-p1021", onset_sec=1.0, label="bad\x00nul")
            with self.assertRaises(ValueError):
                store.add_annotation("sess-p1021", onset_sec=1.0, label="bad\x15sep")
            with self.assertRaises(ValueError):
                store.add_annotation("sess-p1021", onset_sec=1.0, label="x" * 65)
            for bad_samples, bad_hsi in (
                ([[float("nan"), 0, 0, 0]], (1, 1, 1, 1)), ([[float("inf"), 0, 0, 0]], (1, 1, 1, 1)),
                ([[True, 0, 0, 0]], (1, 1, 1, 1)), ([[1.0, 2.0, 3.0]], (1, 1, 1, 1)),
                ([[1.0, 2.0, 3.0, 4.0]], (1.2, 1.0, 1.0, 1.0)), ([[1.0, 2.0, 3.0, 4.0]], (1.0, 1.0, 1.0)),
            ):
                with self.assertRaises(ValueError):
                    store.append_segment("sess-p1021", stream="eeg", samples=bad_samples, utc_ns_start=0, hw_packet_seq_start=0, hsi_precision=bad_hsi)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                store.create_session("sess-badfw", preset="p1021", started_at_utc="2026-12-10T22:00:00Z", firmware_version="ms03-2.1\n")
            # Unsorted utc_ns_start segments must be returned in ascending chronological order
            store.append_segment("sess-p1021", stream="eeg", samples=[[1.0, 1.0, 1.0, 1.0]], utc_ns_start=2_000_000_000, hw_packet_seq_start=2)
            store.append_segment("sess-p1021", stream="eeg", samples=[[2.0, 2.0, 2.0, 2.0]], utc_ns_start=1_000_000_000, hw_packet_seq_start=1)
            self.assertEqual([s["utc_ns_start"] for s in store.read_session_segments("sess-p1021", stream="eeg")], [1_000_000_000, 2_000_000_000])
            ann = store.add_annotation("sess-p1021", onset_sec=0.5, label="owner_tap")
            self.assertEqual(ann["label"], "owner_tap")

    def test_gc_ttl_quota_pinned_protection_and_symlink_skip(self) -> None:
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="yamir_w4a_") as td:
            ring = Path(td) / "ring"
            outside = Path(td) / "outside_secret"
            outside.mkdir()
            (outside / "keep.txt").write_text("do-not-delete", encoding="utf-8")
            store = HotRingStore(ring, prefer_parquet=False)
            for sid, ts, pin in (
                ("old-unpinned", "2026-12-01T00:00:00Z", False),
                ("old-pinned", "2026-12-01T00:00:00Z", True),
                ("mid-unpinned", "2026-12-10T00:00:00Z", False),
                ("new-unpinned", "2026-12-19T00:00:00Z", False),
            ):
                store.create_session(sid, preset="p1035", started_at_utc=ts, pinned_by_owner=pin)
                store.append_segment(sid, stream="eeg", samples=_make_wave(256, 4, 20.0), utc_ns_start=0, hw_packet_seq_start=0)
            os.symlink(outside, ring / "evil-link")

            res1 = run_hot_ring_gc(ring, now_utc="2026-12-20T00:00:00Z", ttl_days=14, max_bytes=10_000_000)
            _assert_no_nocebo(res1)
            self.assertEqual(res1["deleted_sessions"], ["old-unpinned"])
            self.assertIn("old-pinned", res1["pinned_kept"])
            self.assertTrue((outside / "keep.txt").exists())

            # Quota forces deletion of unpinned oldest-first, never pinned.
            res2 = run_hot_ring_gc(ring, now_utc="2026-12-20T00:00:00Z", ttl_days=30, max_bytes=10)
            self.assertEqual(res2["deleted_sessions"], ["mid-unpinned", "new-unpinned"])
            self.assertEqual(res2["pinned_kept"], ["old-pinned"])
            self.assertTrue(res2["pinned_over_quota_warning"])
            self.assertTrue((ring / "old-pinned" / "session.json").exists())
            self.assertTrue((outside / "keep.txt").exists())

    def test_security_symlink_and_disallowed_roots(self) -> None:
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="yamir_w4a_") as td:
            real_dir = Path(td) / "real"
            real_dir.mkdir()
            sym_root = Path(td) / "sym_root"
            os.symlink(real_dir, sym_root)
            with self.assertRaises(ValueError):
                HotRingStore(sym_root)
            with self.assertRaises(ValueError):
                HotRingStore("/")
            with self.assertRaises(ValueError):
                HotRingStore(Path.home())
            with self.assertRaises(ValueError):
                HotRingStore(Path(td) / "no_tmp", allow_tmp=False)
            with self.assertRaises(ValueError):
                HotRingStore(real_dir, ttl_days=True)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                export_session_edfd(real_dir, "bad", sym_root / "out.edf")

    def test_edfd_export_roundtrip_p1033_and_p1021(self) -> None:
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="yamir_w4a_") as td:
            ring = Path(td) / "ring"
            store = HotRingStore(ring, prefer_parquet=False)
            t0 = 1_764_626_400_000_000_000
            store.create_session("edfd-p1033", preset="p1033", started_at_utc="2026-12-01T22:00:00Z")
            eeg0, opt0, imu0 = _make_wave(256, 4, 40.0), _make_wave(64, 8, 12.0, off=100.0), _make_wave(52, 6, 0.8)
            store.append_segment("edfd-p1033", stream="eeg", samples=eeg0, utc_ns_start=t0, hw_packet_seq_start=0)
            store.append_segment("edfd-p1033", stream="optics", samples=opt0, utc_ns_start=t0, hw_packet_seq_start=0)
            store.append_segment("edfd-p1033", stream="imu", samples=imu0, utc_ns_start=t0, hw_packet_seq_start=0)
            # 240s BLE gap (next record starts at t0 + 241s -> gap jump = 240.0s)
            t1 = t0 + 241_000_000_000
            store.append_segment("edfd-p1033", stream="eeg", samples=_make_wave(256, 4, 30.0), utc_ns_start=t1, hw_packet_seq_start=256, gap_before_ms=240_000.0)
            store.append_segment("edfd-p1033", stream="optics", samples=_make_wave(64, 8, 10.0, off=90.0), utc_ns_start=t1, hw_packet_seq_start=64, gap_before_ms=240_000.0)
            store.append_segment("edfd-p1033", stream="imu", samples=_make_wave(52, 6, 0.5), utc_ns_start=t1, hw_packet_seq_start=52, gap_before_ms=240_000.0)
            store.add_annotation("edfd-p1033", onset_sec=0.5, label="lights_off")
            store.add_annotation("edfd-p1033", onset_sec=241.25, label="awaken")

            out_edf = Path(td) / "out_p1033.edf"
            meta = export_session_edfd(store, "edfd-p1033", out_edf)
            _assert_no_nocebo(meta)
            self.assertEqual(stat.S_IMODE(out_edf.stat().st_mode), 0o600)
            parsed = parse_edfd_header_and_tal(out_edf)
            self.assertEqual(parsed["reserved"], "EDF+D")
            self.assertEqual(parsed["record_duration_sec"], 1.0)
            self.assertEqual(parsed["num_records"], 2)
            self.assertEqual(parsed["num_signals"], 19)  # 4 EEG + 8 Optics + 6 IMU + 1 Annotations
            self.assertEqual(parsed["record_onsets_sec"], [0.0, 241.0])
            self.assertEqual(parsed["gap_jumps_sec"], [240.0])
            self.assertEqual(parsed["annotations"], [{"onset_sec": 0.5, "label": "lights_off"}, {"onset_sec": 241.25, "label": "awaken"}])
            # Check int16 physical round-trip accuracy for EEG TP9 and OPTICS8
            for i in range(256):
                self.assertAlmostEqual(parsed["record0_physical"]["TP9"][i], eeg0[i][0], delta=0.02)
            for i in range(64):
                self.assertAlmostEqual(parsed["record0_physical"]["OPTICS8"][i], opt0[i][7], delta=0.02)

            # p1021 export omits optics channels cleanly (4 EEG + 6 IMU + 1 Annotations = 11)
            store.create_session("edfd-p1021", preset="p1021", started_at_utc="2026-12-02T22:00:00Z")
            store.append_segment("edfd-p1021", stream="eeg", samples=_make_wave(256, 4, 20.0), utc_ns_start=t0, hw_packet_seq_start=0)
            store.append_segment("edfd-p1021", stream="imu", samples=_make_wave(52, 6, 0.5), utc_ns_start=t0, hw_packet_seq_start=0)
            out_21 = Path(td) / "out_p1021.edf"
            export_session_edfd(ring, "edfd-p1021", out_21)
            p21 = parse_edfd_header_and_tal(out_21)
            self.assertEqual(p21["num_signals"], 11)
            self.assertFalse(any(lbl.startswith("OPTICS") for lbl in p21["signal_labels"]))

            # P1-1 regression: exact even 64-byte TAL MUST still end with trailing 0x00 byte.
            lbl48 = "a" * 48
            store.add_annotation("edfd-p1033", onset_sec=241.25, label=lbl48)
            out_tal = Path(td) / "out_tal64.edf"
            export_session_edfd(store, "edfd-p1033", out_tal)
            self.assertEqual(out_tal.read_bytes()[-1:], b"\x00")
            self.assertIn({"onset_sec": 241.25, "label": lbl48}, parse_edfd_header_and_tal(out_tal)["annotations"])
            # P2-1 regression: reject NUL in out_path, bad filename (including explicit "."), and prefix-confusion root /tmp_evil.
            for bad in (str(out_tal) + "\x00x", ".", str(Path(td)) + "/.", "/tmp_evil/out.edf"):
                with self.assertRaises(ValueError):
                    export_session_edfd(store, "edfd-p1033", bad)
            # P2 extreme magnitude >=1e10 must not trigger ZeroDivisionError in EDF+D scaling
            store.create_session("edfd-big", preset="p1021", started_at_utc="2026-12-03T22:00:00Z")
            store.append_segment("edfd-big", stream="eeg", samples=[[1e10, 1e10 + 1.0, -1e10, -1e10 - 1.0]] * 8, utc_ns_start=t0, hw_packet_seq_start=0)
            out_big = Path(td) / "out_big.edf"
            export_session_edfd(store, "edfd-big", out_big)
            self.assertEqual(parse_edfd_header_and_tal(out_big)["num_records"], 1)

    def test_imu_52hz_multisecond_no_drop_or_tail_pad(self) -> None:
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="yamir_w4a_") as td:
            store = HotRingStore(Path(td) / "ring", prefer_parquet=False)
            t0 = 1_764_626_400_000_000_000
            store.create_session("imu-52hz", preset="p1021", started_at_utc="2026-12-01T22:00:00Z")
            imu_rows = [[round(i * 0.01, 4), round(-i * 0.01, 4), 1.0, 0.0, 0.0, 0.0] for i in range(104)]
            store.append_segment("imu-52hz", stream="imu", samples=imu_rows, utc_ns_start=t0, hw_packet_seq_start=0)

            segs = store.read_session_segments("imu-52hz", stream="imu")
            ts = segs[0]["utc_ns"]
            self.assertEqual(len(ts), 104)
            self.assertLess(ts[51] - t0, 1_000_000_000)
            self.assertEqual(ts[52] - t0, 1_000_000_000)
            self.assertLess(ts[103] - t0, 2_000_000_000)

            out_edf = Path(td) / "imu_52hz.edf"
            export_session_edfd(store, "imu-52hz", out_edf)
            parsed = parse_edfd_header_and_tal(out_edf)
            self.assertEqual(parsed["num_records"], 2)
            self.assertEqual(parsed["record_onsets_sec"], [0.0, 1.0])
            self.assertEqual(parsed["gap_jumps_sec"], [])
            records, _ = _decode_edfd_records(out_edf)
            acc_x_all = records[0]["ACC_X"] + records[1]["ACC_X"]
            self.assertEqual(len(records[0]["ACC_X"]), 52)
            self.assertEqual(len(records[1]["ACC_X"]), 52)
            for i in range(104):
                self.assertAlmostEqual(acc_x_all[i], imu_rows[i][0], delta=0.001)
            # Explicitly check boundary samples 51, 52, 102, 103
            self.assertAlmostEqual(records[0]["ACC_X"][51], 0.51, delta=0.001)
            self.assertAlmostEqual(records[1]["ACC_X"][0], 0.52, delta=0.001)
            self.assertAlmostEqual(records[1]["ACC_X"][50], 1.02, delta=0.001)
            self.assertAlmostEqual(records[1]["ACC_X"][51], 1.03, delta=0.001)

    def test_custom_sample_rate_hz_preserved_in_edfd(self) -> None:
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="yamir_w4a_") as td:
            store = HotRingStore(Path(td) / "ring", prefer_parquet=False)
            t0 = 1_764_626_400_000_000_000
            store.create_session("custom-hz", preset="p1021", started_at_utc="2026-12-01T22:00:00Z")
            eeg_rows = [[round(i * 0.5, 4), 1.0, 2.0, 3.0] for i in range(100)]
            imu_rows = [[round(i * 0.02, 4), 0.0, 0.0, 0.0, 0.0, 0.0] for i in range(100)]
            store.append_segment("custom-hz", stream="eeg", samples=eeg_rows, utc_ns_start=t0, hw_packet_seq_start=0, sample_rate_hz=100.0)
            store.append_segment("custom-hz", stream="imu", samples=imu_rows, utc_ns_start=t0, hw_packet_seq_start=0, sample_rate_hz=100.0)

            out_edf = Path(td) / "custom_hz.edf"
            export_session_edfd(store, "custom-hz", out_edf)
            parsed = parse_edfd_header_and_tal(out_edf)
            self.assertEqual(parsed["num_records"], 1)
            # 4 EEG + 6 IMU all at 100 Hz (not truncated to 52 or padded to 256)
            self.assertEqual(parsed["samples_per_record"][:10], [100] * 10)
            records, _ = _decode_edfd_records(out_edf)
            for i in range(100):
                self.assertAlmostEqual(records[0]["TP9"][i], eeg_rows[i][0], delta=0.01)
                self.assertAlmostEqual(records[0]["ACC_X"][i], imu_rows[i][0], delta=0.001)

    def test_direct_tmp_export_allowed_but_hot_ring_store_rejected(self) -> None:
        with self.assertRaises(ValueError):
            HotRingStore("/tmp", allow_tmp=True)
        with self.assertRaises(ValueError):
            run_hot_ring_gc("/tmp", allow_tmp=True)
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="yamir_w4a_") as td:
            store = HotRingStore(Path(td) / "ring", prefer_parquet=False)
            t0 = 1_764_626_400_000_000_000
            store.create_session("direct-tmp", preset="p1021", started_at_utc="2026-12-01T22:00:00Z")
            store.append_segment("direct-tmp", stream="imu", samples=_make_wave(52, 6, 0.5), utc_ns_start=t0, hw_packet_seq_start=0)
            direct_out = Path("/tmp/test_direct_export.edf")
            try:
                res = export_session_edfd(store, "direct-tmp", direct_out, allow_tmp=True)
                self.assertTrue(direct_out.exists())
                self.assertEqual(res["num_records"], 1)
                self.assertEqual(parse_edfd_header_and_tal(direct_out)["num_records"], 1)
                with self.assertRaises(ValueError):
                    export_session_edfd(store, "direct-tmp", direct_out, allow_tmp=False)
            finally:
                direct_out.unlink(missing_ok=True)

    def test_bisect_annotations_edge_cases(self) -> None:
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="yamir_w4a_") as td:
            store = HotRingStore(Path(td) / "ring", prefer_parquet=False)
            t0 = 1_764_626_400_000_000_000
            store.create_session("ann-bisect", preset="p1021", started_at_utc="2026-12-01T22:00:00Z")
            # obs_secs = [0, 3, 8]
            for off_s, seq in ((0, 0), (3, 52), (8, 104)):
                store.append_segment("ann-bisect", stream="imu", samples=_make_wave(52, 6, 0.4), utc_ns_start=t0 + off_s * 1_000_000_000, hw_packet_seq_start=seq)
            store.add_annotation("ann-bisect", onset_sec=0.0, label="exact_first")
            store.add_annotation("ann-bisect", onset_sec=3.0, label="exact_mid")
            store.add_annotation("ann-bisect", onset_sec=5.4, label="between_mid_last")
            store.add_annotation("ann-bisect", onset_sec=25.0, label="past_last")
            # Inject an onset < obs_secs[0] directly into manifest to cover bisect_right == 0.
            sdir, m = store._load("ann-bisect")
            m["annotations"].append({"onset_sec": -0.5, "label": "before_first"})
            (sdir / "session.json").write_text(json.dumps(m), encoding="utf-8")

            out_edf = Path(td) / "ann_bisect.edf"
            export_session_edfd(store, "ann-bisect", out_edf)
            _, rec_anns = _decode_edfd_records(out_edf)
            self.assertEqual(len(rec_anns), 3)
            self.assertEqual(sorted(str(a["label"]) for a in rec_anns[0]), ["before_first", "exact_first"])
            self.assertEqual(sorted(str(a["label"]) for a in rec_anns[1]), ["between_mid_last", "exact_mid"])
            self.assertEqual(sorted(str(a["label"]) for a in rec_anns[2]), ["past_last"])


if __name__ == "__main__":
    unittest.main()
