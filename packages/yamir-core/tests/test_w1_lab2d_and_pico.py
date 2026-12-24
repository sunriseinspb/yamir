"""Wave W1 unit, security, EXP-4B (30 labs), and EXP-4A (52+20 PICO queries) pure-MIT tests."""
from __future__ import annotations

import math, os, tempfile, unittest
from pathlib import Path
from unittest import mock

from yamir_core import extract_pdf_words_bbox, parse_lab_table_2d, route_epistemic_query, search_pico_graph

_LABS = (("Инвитро", "INVITRO"), ("Хеликс", "HELIX"), ("Гемотест", "GEMOTEST"), ("KDL", "KDL"), ("CMD", "CMD"), ("Ситилаб", "CITILAB"))

def _w(text: str, x0: float, y0: float, x1: float | None = None, y1: float | None = None, page: int = 1) -> dict:
    return {"page": page, "x0": x0, "y0": y0, "x1": x1 if x1 is not None else x0 + max(8.0, len(text) * 5.2), "y1": y1 if y1 is not None else y0 + 10.0, "text": text}

def _build_lab_words(idx: int) -> tuple[list[dict], str, str]:
    lab_ru, lab_hdr = _LABS[idx % len(_LABS)]
    collected_ru, collected_iso = f"{10 + (idx % 18):02d}.11.2026", f"2026-11-{10 + (idx % 18):02d}"
    birth_ru, print_ru = "14.03.1988", f"{20 + (idx % 8):02d}.11.2026"
    words = [_w(lab_hdr, 30, 20), _w("Дата", 30, 40), _w("рождения:", 60, 40), _w(birth_ru, 120, 40),
             _w("Дата", 30, 56), _w("взятия", 60, 56), _w("биоматериала:", 100, 56), _w(collected_ru, 185, 56),
             _w("Дата", 30, 72), _w("печати:", 60, 72), _w(print_ru, 110, 72)]
    if idx % 5 == 4:
        words.extend([_w("Исследование", 30, 100), _w(collected_ru, 210, 100), _w("01.08.2026", 290, 100), _w("Ед.изм.", 370, 100), _w("Референс", 440, 100)])
    else:
        words.extend([_w("Исследование", 30, 100), _w("Текущий", 210, 100), _w("Предыдущий", 290, 100), _w("Ед.", 370, 100), _w("изм.", 392, 100), _w("Референсные", 440, 100), _w("значения", 510, 100)])
    pending_tok = ("в работе", "", "—")[idx % 3]
    words.extend([_w("Ферритин", 30, 125), *([_w(p, 210 + i * 16, 125) for i, p in enumerate(pending_tok.split())] if pending_tok else []), _w("1.44", 295, 125), _w("нг/мл", 370, 125), _w("30-400", 440, 125)])
    words.extend([_w("Холестерин", 30, 150), _w("ЛПВП", 30, 162), _w("1.48", 210, 150), _w("1.20", 295, 150), _w("ммоль/л", 370, 150), _w("1.0-2.0", 440, 150)])
    words.extend([_w("Холестерин", 30, 182), _w("ЛПНП", 30, 194), _w("3.1", 210, 182), _w("2.9", 295, 182), _w("ммоль/л", 370, 182), _w("0-3.3", 440, 182)])
    words.extend([_w("hs-CRP", 30, 215), _w("<", 210, 215), _w("0.5", 220, 215), _w("0.8", 295, 215), _w("мг/л", 370, 215), _w("0-5.0", 440, 215)])
    words.extend([_w("Витамин", 30, 240), _w("D", 78, 240), _w(">", 210, 240), _w("250", 220, 240), _w("110", 295, 240), _w("нмоль/л", 370, 240), _w("75-250", 440, 240)])
    return words, lab_ru, collected_iso

def _build_pico_corpus() -> tuple[list[dict], list[dict], list[dict], list[tuple[str, str]], list[str]]:
    topics = [
        ("hrv", "HRV heart rate variability recovery", ("Как меняется ВСР после нагрузки?", "Исследование вариабельности пульса и восстановления", "Что говорит наука о HRV?")),
        ("paced_breathing", "paced breathing resonance vagal HRV", ("Помогает ли дышать по таймеру для стресса?", "Дыхание по метроному и тонус блуждающего нерва", "Заданный темп дыхания перед сном")),
        ("spo2", "SpO2 pulse oximetry oxygen saturation nocturnal", ("Точность сатурации на запястье ночью", "Насыщение крови кислородом по SpO2", "Исследование пульсоксиметрии во сне")),
        ("meal_timing", "meal timing earlier calorie distribution glucose", ("Стоит ли есть раньше для метаболизма?", "Ранний ужин и время приёма пищи", "Калории до обеда и инсулин")),
        ("respiratory_rate", "wearable respiratory rate sleep trend", ("Насколько точна частота дыхания на часах?", "Сколько раз в минуту я дышу во сне", "Валидация wearable respiratory rate")),
        ("circadian_light", "circadian light melanopic illuminance morning", ("Сколько люксов нужно утром для циркадного ритма?", "Циркадное воздействие света на внутренние часы", "Melanopic illuminance утром")),
        ("wrist_ppg", "wrist heart rate photoplethysmography motion artifact", ("Ошибки пульса на руке при движении", "Оптический датчик сердцебиения и артефакты", "PPG на запястье при беге")),
        ("hs_crp", "C-reactive protein within-person variability inflammation", ("Вариабельность с-реактивного белка у человека", "Динамика hs-CRP и СРБ", "Что говорит наука о СРБ?")),
        ("skin_temp", "skin temperature core body temperature circadian", ("Связана ли температура тела с нагревом запястья?", "Skin temperature и ночной цикл", "Температура внутри тела по датчику")),
        ("cuffless_bp", "cuffless blood pressure validation accuracy", ("Валидация бесманжетных тонометров", "Точность измерения без манжеты", "Cuffless blood pressure исследование")),
        ("sleep_staging", "sleep staging polysomnography deep sleep accuracy", ("Точность фаз сна против полисомнографии", "Как часы определяют глубокий сон", "Валидация стадий сна")),
        ("cgm", "continuous glucose monitoring interstitial blood glucose lag", ("Задержка сахара по сенсору CGM", "Тканевая глюкоза против крови", "Точность continuous glucose monitoring")),
        ("rem", "REM sleep rapid eye movement polysomnography consolidation", ("Роль фазы быстрого сна для памяти", "Исследование быстрого сна и REM", "Полисомнография для REM фазы")),
        ("pvt", "psychomotor vigilance test PVT reaction time alertness", ("Как недосып влияет на скорость реакции PVT?", "Психомоторная бдительность и время реакции", "Тест PVT и внимание")),
        ("caffeine", "caffeine adenosine sleep latency afternoon", ("Как кофеин влияет на латентность сна?", "Время выведения кофе и аденозин", "Поздний кофеин и глубина сна")),
        ("ferritin", "ferritin iron stores fatigue endurance", ("Ферритин и дефицит железа при усталости", "Низкий ферритин и выносливость", "Исследование запасов железа")),
        ("vitamin_d", "vitamin D 25-hydroxyvitamin D immune bone", ("Оптимум витамина D 25-OH по исследованиям", "Влияние витамина Д на иммунитет")),
        ("hba1c", "HbA1c glycated hemoglobin glycemic variability", ("Гликированный гемоглобин HbA1c и контроль сахара", "Точность HbA1c при анемии")),
    ]
    findings, edges, passports, targets = [], [], [], []
    for cid, body, qs in topics:
        fid, cfid, qfid = f"f-{cid}", f"c-{cid}", f"q-{cid}"
        findings.append({"id": fid, "title": f"Study {cid}", "outcome_construct_id": cid, "abstract_original": f"Randomized study evaluating {body} with objective comparator outcomes and effect sizes."})
        findings.append({"id": cfid, "title": f"Contradicting {cid}", "outcome_construct_id": cid, "abstract_original": f"Replication caveat questioning {cid} magnitude."})
        findings.append({"id": qfid, "title": f"Qualifying {cid}", "outcome_construct_id": cid, "abstract_original": f"Subgroup limit qualifying {cid} applicability."})
        edges.extend([{"from": fid, "to": cfid, "type": "contradicts", "note": "smaller effect"}, {"from": fid, "to": qfid, "type": "qualifies", "note": "short follow-up"}])
        passports.append({"construct_id": cid, "limitations": f"{cid} requires sensor/context verification"})
        targets.extend((q, fid) for q in qs)
    passports.append({"construct_id": "light_rem", "cannot_separate": ["rem"], "blocked_queries": ["light_rem"], "limitations": "Merged wearable light+REM bucket cannot isolate REM duration"})
    negatives = [
        "завтрашний тёплый фронт", "прогноз погоды на завтра", "будет ли завтра дождь", "холодный фронт послезавтра",
        "погода на неделю в Москве", "сколько REM в light_rem?", "какой процент REM внутри light_rem на часах",
        "покажи квантовую телепортацию тостеров", "курс акций полупроводников на бирже", "рецепт борща с пампушками",
        "как починить карбюратор жигулей", "расписание поездов между городами", "история римской империи век",
        "лучший сорт кофе для эспрессо машины", "перевод стихотворения байрона", "правила футбола офсайд",
        "настройка роутера mikrotik bgp", "совместимость оперативной памяти ddr5", "выбор зимних шин радиус", "стоимость ремонта двигателя bmw",
    ]
    return findings, edges, passports, targets, negatives


class TestW1Lab2dAndPico(unittest.TestCase):
    def test_exp4b_30_lab_reports_and_invariants(self) -> None:
        prev_leaks = date_leaks = bad_bbox = 0
        for idx in range(30):
            words, lab_ru, collected_iso = _build_lab_words(idx)
            parsed = parse_lab_table_2d(words)
            self.assertTrue(parsed["not_a_diagnosis"])
            self.assertEqual(parsed["lab_name"], lab_ru)
            if parsed["collected_date"] != collected_iso or any(c["date"] == "1988-03-14" for c in parsed["date_candidates"]):
                date_leaks += 1
            self.assertFalse(parsed["date_needs_owner_choice"])
            by_loinc = {r["loinc_code"]: r for r in parsed["rows"]}
            ferr, hdl, ldl, crp, vitd = by_loinc.get("2276-4"), by_loinc.get("2085-9"), by_loinc.get("13457-7"), by_loinc.get("30522-7"), by_loinc.get("1989-3")
            self.assertTrue(all(x is not None for x in (ferr, hdl, ldl, crp, vitd)))
            if ferr["value"] is not None or ferr["status"] != "pending_or_empty_current" or "1.44" not in ferr["previous_values_quarantined"]:
                prev_leaks += 1
            self.assertEqual((hdl["value"], ldl["value"]), (1.48, 3.1))
            self.assertEqual((crp["comparator"], crp["value"]), ("<", 0.5))
            self.assertEqual((vitd["comparator"], vitd["value"]), (">", 250.0))
            for r in parsed["rows"]:
                b = r["bbox"]
                if not (b["page"] >= 1 and all(math.isfinite(b[k]) for k in ("x0", "y0", "x1", "y1")) and b["x1"] >= b["x0"] and b["y1"] >= b["y0"]):
                    bad_bbox += 1
        self.assertEqual((prev_leaks, date_leaks, bad_bbox), (0, 0, 0))
        # Two distinct collected dates -> fail-closed date_needs_owner_choice=True
        amb = [_w("Взятие:", 30, 40), _w("10.11.2026", 80, 40), _w("Забор:", 170, 40), _w("11.11.2026", 220, 40),
               _w("Исследование", 30, 90), _w("Результат", 210, 90), _w("Ферритин", 30, 115), _w("42", 210, 115)]
        ap = parse_lab_table_2d(amb)
        self.assertIsNone(ap["collected_date"]); self.assertTrue(ap["date_needs_owner_choice"])
        # P1-1: Combined 'Результат <date> | Результат <date>' separates current vs previous; duplicate undated fails closed.
        dr = [_w("Исследование", 30, 90), _w("Результат", 180, 90), _w("15.11.2026", 232, 90),
              _w("Результат", 310, 90), _w("01.08.2026", 362, 90), _w("Ед.изм.", 440, 90),
              _w("Ферритин", 30, 120), _w("1.44", 350, 120), _w("нг/мл", 440, 120)]
        dp = parse_lab_table_2d(dr)
        self.assertEqual(len(dp["rows"]), 1)
        self.assertEqual((dp["rows"][0]["value"], dp["rows"][0]["status"]), (None, "pending_or_empty_current"))
        self.assertIn("1.44", dp["rows"][0]["previous_values_quarantined"])
        du = [_w("Исследование", 30, 90), _w("Результат", 180, 90), _w("Результат", 280, 90), _w("Ферритин", 30, 120), _w("1.44", 280, 120)]
        self.assertEqual(parse_lab_table_2d(du)["rows"], [])

    def test_extract_pdf_words_bbox_security_and_namespaces(self) -> None:
        def _fake_popen(payload: bytes):
            r_fd, w_fd = os.pipe(); os.write(w_fd, payload); os.close(w_fd)
            class _P:
                def __init__(self) -> None: self.stdout = os.fdopen(r_fd, "rb"); self.killed = False
                def kill(self) -> None: self.killed = True
                def wait(self, timeout: float | None = None) -> int: return -9 if self.killed else 0
            return _P()
        with tempfile.TemporaryDirectory() as td:
            pdf = Path(td) / "lab.pdf"; pdf.write_bytes(b"%PDF-1.4\n%%EOF")
            sym = Path(td) / "link.pdf"; os.symlink(pdf, sym)
            self.assertEqual((extract_pdf_words_bbox(sym), extract_pdf_words_bbox(pdf, pdftotext_bin="/tmp/evil_pdftotext")), ([], []))
            self.assertEqual((extract_pdf_words_bbox(pdf, timeout_sec=True), extract_pdf_words_bbox(pdf, max_output_bytes=True)), ([], []))
            xhtml_ns = b'<html xmlns="http://www.w3.org/1999/xhtml"><body><doc><page><flow><block><line><word xMin="10" yMin="20" xMax="40" yMax="30">TSH</word></line></block></flow></page></doc></body></html>'
            xhtml_poppler = b'<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">' + xhtml_ns
            xhtml_no_ns = b'<doc><page><word xMin="5" yMin="6" xMax="25" yMax="16">1.8</word></page></doc>'
            doctype_xml = b'<!DOCTYPE foo [<!ENTITY xxe "bad">]><doc><page><word xMin="1" yMin="1" xMax="2" yMax="2">&xxe;</word></page></doc>'
            with mock.patch("yamir_core.lab_table2d._resolve_allowed_bin", return_value="/usr/bin/pdftotext"):
                for payload, exp_len in ((xhtml_ns, 1), (xhtml_poppler, 1), (xhtml_no_ns, 1), (doctype_xml, 0)):
                    with mock.patch("subprocess.Popen", side_effect=lambda *a, p=payload, **k: _fake_popen(p)):
                        self.assertEqual(len(extract_pdf_words_bbox(pdf)), exp_len)
                with mock.patch("subprocess.Popen", side_effect=lambda *a, **k: _fake_popen(xhtml_ns)):
                    self.assertEqual(extract_pdf_words_bbox(pdf, max_output_bytes=16), [])

    def test_exp4a_pico_search_and_router(self) -> None:
        findings, edges, passports, targets, negatives = _build_pico_corpus()
        self.assertEqual((len(targets), len(negatives)), (52, 20))
        hits = edge_ok = 0
        for q, expected_id in targets:
            res = search_pico_graph(q, findings=findings, edges=edges, passports=passports, top_k=3)
            self.assertTrue(res["not_a_diagnosis"])
            if res["verdict"] == "matched" and any(m["id"] == expected_id for m in res["matches"][:3]): hits += 1
            if {"contradicts", "qualifies"}.issubset({e["edge_type"] for e in res["contradicting_or_qualifying"]}) and res["passport_notes"]: edge_ok += 1
        self.assertGreaterEqual(hits, 50); self.assertEqual(edge_ok, 52)
        abstained = 0
        for nq in negatives:
            res = search_pico_graph(nq, findings=findings, edges=edges, passports=passports)
            self.assertTrue(res["not_a_diagnosis"])
            if res["verdict"] == "abstain_no_applicable_evidence": abstained += 1
        self.assertGreaterEqual(abstained, 18)
        self.assertEqual(search_pico_graph("лучший сорт кофе для эспрессо машины", findings=findings, edges=edges, passports=passports)["verdict"], "abstain_no_applicable_evidence")
        self.assertEqual(route_epistemic_query("завтрашний тёплый фронт")["route"], "environment_forecast")
        self.assertEqual(route_epistemic_query("сколько REM в light_rem?", passports=passports)["personal_data_status"], "passport_blocked")
        self.assertEqual(route_epistemic_query("вечерний PVT реакция", available_measurements={"pvt": {"times_of_day": ["morning"]}}, passports=passports)["personal_data_status"], "no_measurement")

    def test_w1_b1_two_date_metadata_does_not_hijack_header(self) -> None:
        amb = [
            _w("Взятие:", 30, 40), _w("10.11.2026", 80, 40), _w("Забор:", 170, 40), _w("11.11.2026", 220, 40),
            _w("Исследование", 30, 90), _w("Результат", 210, 90),
            _w("Ферритин", 30, 115), _w("42", 210, 115),
        ]
        ap = parse_lab_table_2d(amb)
        self.assertIsNone(ap["collected_date"])
        self.assertTrue(ap["date_needs_owner_choice"])
        self.assertEqual({c["date"] for c in ap["date_candidates"] if c["role"] == "collected"}, {"2026-11-10", "2026-11-11"})
        self.assertIn("COL_ANALYTE_NAME", ap["columns_detected"])
        self.assertIn("COL_RESULT_CURRENT", ap["columns_detected"])
        self.assertNotIn("COL_RESULT_PREVIOUS", ap["columns_detected"])
        self.assertEqual(len(ap["rows"]), 1)
        self.assertEqual((ap["rows"][0]["raw_name"], ap["rows"][0]["value"], ap["rows"][0]["status"]), ("Ферритин", 42.0, "parsed"))

        single_collected = [
            _w("Взятие:", 30, 40), _w("10.11.2026", 80, 40), _w("Печать:", 170, 40), _w("12.11.2026", 220, 40),
            _w("Исследование", 30, 90), _w("Результат", 210, 90),
            _w("Ферритин", 30, 115), _w("42", 210, 115),
        ]
        sp = parse_lab_table_2d(single_collected)
        self.assertEqual(sp["collected_date"], "2026-11-10")
        self.assertFalse(sp["date_needs_owner_choice"])
        self.assertIn("COL_ANALYTE_NAME", sp["columns_detected"])
        self.assertIn("COL_RESULT_CURRENT", sp["columns_detected"])
        self.assertEqual(len(sp["rows"]), 1)
        self.assertEqual(sp["rows"][0]["value"], 42.0)

    def test_w1_b1_previous_result_multiword_header_not_split(self) -> None:
        for prev_tokens in (
            ("Предыдущий", "результат"),
            ("Пред.", "результат"),
            ("Previous", "result"),
            ("Прошлый", "результат"),
        ):
            with self.subTest(prev_header=" ".join(prev_tokens)):
                x0 = 200.0
                p0 = _w(prev_tokens[0], x0, 90)
                p1 = _w(prev_tokens[1], p0["x1"] + 6.0, 90)
                words = [
                    _w("Исследование", 30, 90),
                    p0, p1,
                    _w("Результат", p1["x1"] + 45.0, 90),
                    _w("Ферритин", 30, 120),
                    _w("15.2", x0 + 25.0, 120),
                    _w("48.7", p1["x1"] + 50.0, 120),
                ]
                parsed = parse_lab_table_2d(words)
                self.assertIn("COL_RESULT_PREVIOUS", parsed["columns_detected"])
                self.assertIn("COL_RESULT_CURRENT", parsed["columns_detected"])
                self.assertEqual(len(parsed["rows"]), 1)
                row = parsed["rows"][0]
                self.assertEqual((row["value"], row["status"]), (48.7, "parsed"))
                self.assertEqual(row["previous_values_quarantined"], ["15.2"])

    def test_w1_b1_three_line_wrapped_analyte_accumulates(self) -> None:
        words = [
            _w("Исследование", 30, 90), _w("Результат", 230, 90), _w("Ед.изм.", 310, 90),
            _w("Витамин", 30, 120),
            _w("D", 30, 134),
            _w("25-OH", 30, 148),
            _w("общий", 30, 162), _w("85.5", 230, 162), _w("нмоль/л", 310, 162),
        ]
        parsed = parse_lab_table_2d(words)
        self.assertEqual(len(parsed["rows"]), 1)
        row = parsed["rows"][0]
        self.assertEqual(row["raw_name"], "Витамин D 25-OH общий")
        self.assertEqual((row["value"], row["status"], row["loinc_code"]), (85.5, "parsed", "1989-3"))
        self.assertEqual((row["bbox"]["y0"], row["bbox"]["y1"]), (120.0, 172.0))

    def test_w1_b1_page_two_table_preserves_page_one_date(self) -> None:
        words = [
            _w("ИНВИТРО", 30, 20, page=1),
            _w("Дата", 30, 45, page=1), _w("взятия:", 65, 45, page=1), _w("05.11.2026", 120, 45, page=1),
            _w("Дата", 30, 65, page=1), _w("рождения:", 65, 65, page=1), _w("14.03.1988", 130, 65, page=1),
            _w("Пациент:", 30, 85, page=1), _w("Иванов", 90, 85, page=1),
            _w("Дата", 30, 30, page=2), _w("печати:", 65, 30, page=2), _w("07.11.2026", 120, 30, page=2),
            _w("Исследование", 30, 80, page=2), _w("Результат", 210, 80, page=2),
            _w("Ферритин", 30, 110, page=2), _w("63", 210, 110, page=2),
        ]
        parsed = parse_lab_table_2d(words)
        self.assertEqual(parsed["collected_date"], "2026-11-05")
        self.assertFalse(parsed["date_needs_owner_choice"])
        self.assertFalse(any(c["date"] == "1988-03-14" for c in parsed["date_candidates"]))
        self.assertTrue(any(c["date"] == "2026-11-07" and c["role"] == "print" for c in parsed["date_candidates"]))
        self.assertEqual(len(parsed["rows"]), 1)
        self.assertEqual((parsed["rows"][0]["value"], parsed["rows"][0]["bbox"]["page"]), (63.0, 2))

    def test_w1_b3_passport_blocked_queries_yo_normalization(self) -> None:
        findings = [
            {
                "id": "f-light-sleep",
                "title": "Легкий сон",
                "outcome_construct_id": "sleep_staging",
                "abstract_original": "Исследование про лёгкий сон и фазы сна.",
            }
        ]
        passports = [
            {
                "construct_id": "sleep_staging",
                "blocked_queries": ["лёгкий сон"],
                "limitations": "Wearable cannot reliably isolate light sleep",
            }
        ]
        for query in ("лёгкий сон", "легкий сон"):
            with self.subTest(query=query):
                res = search_pico_graph(query, findings=findings, passports=passports)
                self.assertEqual(res["personal_data_status"], "passport_blocked")
                self.assertEqual(res["verdict"], "abstain_no_applicable_evidence")

    def test_w1_b3_passport_construct_and_cannot_separate_yo_normalization(self) -> None:
        findings = [
            {
                "id": "f-intake",
                "title": "Приём и лёгкий сон",
                "outcome_construct_id": "приём",
                "abstract_original": "Приём пищи и лёгкий сон.",
            }
        ]
        passports = [
            {
                "construct_id": "приём",
                "cannot_separate": ["лёгкий"],
                "limitations": "Cannot separate intake effect from light sleep",
            }
        ]
        for query in ("прием легкий", "приём лёгкий"):
            with self.subTest(query=query):
                res = search_pico_graph(query, findings=findings, passports=passports)
                self.assertEqual(res["personal_data_status"], "passport_blocked")
                self.assertEqual(res["verdict"], "abstain_no_applicable_evidence")

    def test_w1_b3_passport_notes_yo_normalization_for_matched_finding(self) -> None:
        findings = [
            {
                "id": "f-priem",
                "title": "Приём добавки",
                "outcome_construct_id": "приём",
                "abstract_original": "Исследование про приём добавки утром.",
            }
        ]
        passports = [
            {
                "construct_id": "прием",
                "limitations": "Verify intake timing",
            }
        ]
        res = search_pico_graph("приём добавки", findings=findings, passports=passports)
        self.assertEqual(res["verdict"], "matched")
        self.assertIn("[прием] Verify intake timing", res["passport_notes"])


if __name__ == "__main__":
    unittest.main()
