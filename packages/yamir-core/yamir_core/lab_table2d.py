"""2D geometric PDF lab table parser (MIT stdlib, zero third-party deps, zero cloud calls)."""
from __future__ import annotations

from datetime import date
import math, os, re, selectors, stat, subprocess, time
from pathlib import Path
from typing import Any, Mapping, Sequence
import xml.etree.ElementTree as ET

_ALLOWED_PDFTOTEXT_BINS = ("/usr/bin/pdftotext", "/opt/homebrew/bin/pdftotext", "/usr/local/bin/pdftotext")
_TRUSTED_BIN_PREFIXES = ("/usr/bin/", "/opt/homebrew/Cellar/poppler/", "/usr/local/Cellar/poppler/", "/opt/homebrew/bin/", "/usr/local/bin/")
MAX_BBOX_XML_BYTES = 8 * 1024 * 1024
_XHTML_NS = "http://www.w3.org/1999/xhtml"
_POPPLER_DOCTYPE_RE = re.compile(
    r'^\s*<!DOCTYPE\s+html\s+PUBLIC\s+"-//W3C//DTD XHTML 1\.0 Transitional//EN"\s+"http://www\.w3\.org/TR/xhtml1/DTD/xhtml1-transitional\.dtd">\s*'
)
_UNSAFE_XML_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.I)
_ISO_DATE_RE = re.compile(r"\b(20\d{2}|19\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b")
_RU_DATE_RE = re.compile(r"\b(0[1-9]|[12]\d|3[01])\.(0[1-9]|1[0-2])\.(20\d{2}|19\d{2})\b")
_VAL_RE = re.compile(r"^\s*(?:[↑↓*HL]\s*)?(<=|>=|<|>|=)?\s*(\d+(?:\.\d+)?)\s*(?:[↑↓*HL]\s*)?$")
_PENDING_RE = re.compile(r"^(?:в\s+работе|отмен\w*|не\s+вып\w*|н/д|pending|n/?a|[—–\-]+)$", re.I)
_SKIP_ROW_RE = re.compile(r"(?:стр\.?\s*\d+\s*из\s*\d+|подпись|врач\s|выполнил:|страница\s+\d+)", re.I)
_DATE_ROLE_RES = (
    ("birth", re.compile(r"рождени|д\.?\s*р\.?|д/р|\bdob\b|\bborn\b|\bbirth\b", re.I)),
    ("collected", re.compile(r"взяти|сбор|биоматериал|забор|дата\s+анализа|collected|sample", re.I)),
    ("print", re.compile(r"печат|выдач|готов|выполн|валидац|отч[её]т|printed|issued|report", re.I)),
)
_HEADER_ROLE_RES = (
    ("COL_REF_RANGE", r"референс|интервал|норм|reference|\bref\b"),
    ("COL_RESULT_PREVIOUS", r"предыдущ|динамик|истори|прошл|previous|prior|\bprev\b|\bпред\.?(?=\s|$)"),
    ("COL_ANALYTE_NAME", r"исследован|показател|наименован|параметр|analyte"),
    ("COL_UNIT", r"\bед\.?\b|изм|единиц|\bunit"),
    ("COL_FLAG", r"флаг|отклон|flag"),
    ("COL_RESULT_CURRENT", r"результат|значени|текущ|result|current"),
)
_LAB_PATTERNS = (
    (r"инвитро|invitro", "Инвитро"), (r"хеликс|helix", "Хеликс"), (r"гемотест|gemotest", "Гемотест"),
    (r"ситилаб|citilab", "Ситилаб"), (r"\bkdl\b|\bкдл\b", "KDL"), (r"\bcmd\b", "CMD"),
)
_BUILTIN_LOINC = {
    "ferritin": "2276-4", "vitamin_d": "1989-3", "vitamin_d_25oh": "1989-3", "glucose": "1558-6", "fasting_glucose": "1558-6", "insulin": "20448-7", "fasting_insulin": "20448-7",
    "tsh": "3016-3", "hdl": "2085-9", "hdl_cholesterol": "2085-9", "ldl": "13457-7", "ldl_cholesterol": "13457-7", "total_cholesterol": "2093-3", "triglycerides": "2571-8",
    "hba1c": "4548-4", "hematocrit": "4544-3", "hct": "4544-3", "hs_crp": "30522-7", "crp": "30522-7", "alt": "1742-6", "ast": "1920-8", "hemoglobin": "718-7",
}
_BUILTIN_ALIASES = {
    "ferritin": ("ферритин", "ferritin"), "vitamin_d": ("витамин d", "витамин д", "25-oh", "25(oh)d", "vitamin d"), "glucose": ("глюкоза натощак", "глюкоза", "fasting glucose", "blood glucose", "glucose"),
    "insulin": ("инсулин натощак", "инсулин", "fasting insulin", "insulin"), "tsh": ("тиреотропный гормон", "ттг", "tsh"), "hdl": ("холестерин лпвп", "холестерин-лпвп", "лпвп", "hdl-c", "hdl cholesterol", "hdl"),
    "ldl": ("холестерин лпнп", "холестерин-лпнп", "лпнп", "ldl-c", "ldl cholesterol", "ldl"), "total_cholesterol": ("общий холестерин", "холестерин общий", "total cholesterol", "холестерин"),
    "triglycerides": ("триглицериды", "triglycerides"), "hba1c": ("гликированный гемоглобин", "hba1c", "a1c"), "hematocrit": ("гематокрит", "hematocrit", "hct"),
    "hs_crp": ("с-реактивный белок", "hs-crp", "hscrp", "срб", "crp"), "alt": ("аланинаминотрансфераза", "алт", "алат", "alt"), "ast": ("аспартатаминотрансфераза", "аст", "асат", "ast"), "hemoglobin": ("гемоглобин", "hemoglobin", "hgb"),
}


def _resolve_allowed_bin(pdftotext_bin: str | None) -> str | None:
    for cand in ((pdftotext_bin,) if pdftotext_bin is not None else _ALLOWED_PDFTOTEXT_BINS):
        if cand not in _ALLOWED_PDFTOTEXT_BINS: continue
        try:
            p = Path(cand); st = os.lstat(p)
            if stat.S_ISREG(st.st_mode): return cand
            if stat.S_ISLNK(st.st_mode):
                resolved = str(p.resolve(strict=True))
                if stat.S_ISREG(os.stat(resolved).st_mode) and resolved.startswith(_TRUSTED_BIN_PREFIXES) and os.path.basename(resolved) == "pdftotext":
                    return resolved
        except OSError:
            continue
    return None

def _strip_xhtml_tag(tag: str) -> str:
    return tag if not tag.startswith("{") else (tag[1:].split("}", 1)[1] if tag[1:].split("}", 1)[0] == _XHTML_NS else "")

def _run_pdftotext_bounded(bin_path: str, pdf_path: Path, timeout_sec: float, max_output_bytes: int) -> bytes | None:
    deadline = time.monotonic() + float(timeout_sec)
    proc = subprocess.Popen([bin_path, "-bbox-layout", str(pdf_path), "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, shell=False)
    buf, sel = bytearray(), selectors.DefaultSelector()
    try:
        if proc.stdout is None: proc.kill(); proc.wait(timeout=2.0); return None
        fd = proc.stdout.fileno(); os.set_blocking(fd, False); sel.register(fd, selectors.EVENT_READ)
        while True:
            if (rem := deadline - time.monotonic()) <= 0 or not sel.select(rem):
                proc.kill(); proc.wait(timeout=2.0); return None
            if not (chunk := os.read(fd, min(65536, max_output_bytes + 1 - len(buf)))): break
            buf.extend(chunk)
            if len(buf) > max_output_bytes: proc.kill(); proc.wait(timeout=2.0); return None
        return bytes(buf) if proc.wait(timeout=max(0.0, deadline - time.monotonic())) == 0 and buf else None
    except (OSError, subprocess.SubprocessError, TimeoutError):
        proc.kill(); proc.wait(timeout=2.0); return None
    finally:
        sel.close()
        if proc.stdout is not None: proc.stdout.close()

def extract_pdf_words_bbox(
    pdf_path: Path, *, pdftotext_bin: str | None = None, timeout_sec: float = 15.0, max_output_bytes: int = MAX_BBOX_XML_BYTES
) -> list[dict[str, Any]]:
    """Run allowlisted `pdftotext -bbox-layout` (`shell=False`, bounded streaming) and parse XHTML word boxes."""
    if isinstance(timeout_sec, bool) or not isinstance(timeout_sec, (int, float)) or not math.isfinite(timeout_sec) or timeout_sec <= 0: return []
    if isinstance(max_output_bytes, bool) or not isinstance(max_output_bytes, int) or max_output_bytes <= 0: return []
    p = Path(pdf_path)
    try:
        if p.is_symlink() or not stat.S_ISREG(os.lstat(p).st_mode): return []
    except OSError:
        return []
    if not (bin_path := _resolve_allowed_bin(pdftotext_bin)): return []
    try:
        if not (raw := _run_pdftotext_bounded(bin_path, p, float(timeout_sec), max_output_bytes)): return []
        xml_text = _POPPLER_DOCTYPE_RE.sub("", raw.decode("utf-8"), count=1)
        if _UNSAFE_XML_RE.search(xml_text): return []
        root = ET.fromstring(xml_text)
    except (OSError, subprocess.SubprocessError, TimeoutError, UnicodeDecodeError, ET.ParseError):
        return []
    words: list[dict[str, Any]] = []; page_num = 0
    for elem in root.iter():
        if _strip_xhtml_tag(elem.tag) != "page": continue
        page_num += 1
        for child in elem.iter():
            if _strip_xhtml_tag(child.tag) != "word" or not (txt := (child.text or "").strip()): continue
            try: x0, y0, x1, y1 = (float(child.attrib[k]) for k in ("xMin", "yMin", "xMax", "yMax"))
            except (KeyError, ValueError, TypeError): continue
            if all(math.isfinite(v) for v in (x0, y0, x1, y1)) and x1 >= x0 and y1 >= y0:
                words.append({"page": page_num, "x0": x0, "y0": y0, "x1": x1, "y1": y1, "text": txt})
    return words


def _extract_dates(text: str) -> list[tuple[int, str, str]]:
    found = []
    for rx, order in ((_ISO_DATE_RE, (1, 2, 3)), (_RU_DATE_RE, (3, 2, 1))):
        for m in rx.finditer(text):
            try: found.append((m.start(), m.group(0), date(*(int(m.group(i)) for i in order)).isoformat()))
            except ValueError: continue
    return sorted(found, key=lambda item: item[0])

def _cluster_rows(words: Sequence[dict[str, Any]], y_tol: float = 5.0) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for w in sorted(words, key=lambda w: ((w["y0"] + w["y1"]) * 0.5, w["x0"])):
        ym = (w["y0"] + w["y1"]) * 0.5
        if rows and abs(ym - rows[-1]["y_mid"]) <= y_tol:
            r = rows[-1]; r["words"].append(w); r["y0"] = min(r["y0"], w["y0"]); r["y1"] = max(r["y1"], w["y1"]); r["y_mid"] = (r["y0"] + r["y1"]) * 0.5
        else: rows.append({"y0": w["y0"], "y1": w["y1"], "y_mid": ym, "words": [w]})
    for r in rows: r["words"].sort(key=lambda w: w["x0"])
    return rows


def _header_roles(text: str) -> list[str]:
    norm = text.lower().replace("ё", "е")
    return [rl for rl, pat in _HEADER_ROLE_RES if re.search(pat, norm)]


def _build_columns(row_words: Sequence[dict[str, Any]], max_x: float) -> dict[str, tuple[float, float]] | None:
    cells: list[dict[str, Any]] = []
    for w in row_words:
        w_roles = _header_roles(w["text"])
        w_is_role = bool(w_roles)
        prev_roles = _header_roles(cells[-1]["text"]) if cells else []
        merge_prev_result = (
            bool(cells)
            and (w["x0"] - cells[-1]["x1"]) <= 16.0
            and not _extract_dates(w["text"])
            and not _extract_dates(cells[-1]["text"])
            and prev_roles == ["COL_RESULT_PREVIOUS"]
            and w_roles == ["COL_RESULT_CURRENT"]
        )
        if merge_prev_result or (
            cells and (w["x0"] - cells[-1]["x1"]) <= 12.0 and not w_is_role and not _extract_dates(w["text"]) and not _extract_dates(cells[-1]["text"])
        ):
            c = cells[-1]; c["text"] += f" {w['text']}"; c["x1"] = max(c["x1"], w["x1"]); c["cx"] = (c["x0"] + c["x1"]) * 0.5
        else:
            cells.append({"text": w["text"], "x0": w["x0"], "x1": w["x1"], "cx": (w["x0"] + w["x1"]) * 0.5})
    assigned: list[tuple[str, dict[str, Any]]] = []; dated: list[tuple[str, dict[str, Any]]] = []; used: dict[str, int] = {}; dup_cur = 0
    for i, cell in enumerate(cells):
        role = next((rl for rl, pat in _HEADER_ROLE_RES if re.search(pat, cell["text"].lower().replace("ё", "е"))), None)
        if (ds := _extract_dates(cell["text"])):
            dcell = dict(cell)
            if i > 0 and (cells[i - 1]["x1"] <= cell["x0"] + 2.0) and (cell["x0"] - cells[i - 1]["x1"]) <= 24.0:
                if next((rl for rl, pat in _HEADER_ROLE_RES if re.search(pat, cells[i - 1]["text"].lower().replace("ё", "е"))), None) in ("COL_RESULT_CURRENT", "COL_RESULT_PREVIOUS"):
                    dcell["x0"] = min(dcell["x0"], cells[i - 1]["x0"]); dcell["cx"] = (dcell["x0"] + dcell["x1"]) * 0.5
            dated.append((ds[0][2], dcell)); continue
        if role == "COL_RESULT_CURRENT": dup_cur += 1
        if role is not None:
            if role == "COL_RESULT_PREVIOUS" and role in used: role = f"COL_RESULT_PREVIOUS_{used['COL_RESULT_PREVIOUS']}"; used["COL_RESULT_PREVIOUS"] += 1
            elif role in used: continue
            else: used[role] = 1
            assigned.append((role, cell))
    if len({d for d, _ in dated}) >= 2:
        assigned = [(r, c) for r, c in assigned if r != "COL_RESULT_CURRENT" and not r.startswith("COL_RESULT_PREVIOUS")]
        dated.sort(key=lambda item: item[0], reverse=True)
        assigned += [("COL_RESULT_CURRENT", dated[0][1])] + [(("COL_RESULT_PREVIOUS" if i == 0 else f"COL_RESULT_PREVIOUS_{i}"), dc) for i, (_, dc) in enumerate(dated[1:])]
    elif dup_cur >= 2 and "COL_RESULT_PREVIOUS" not in used:
        return None  # Fail closed on ambiguous duplicate result columns without >=2 distinct dates.
    if len(assigned) < 2: return None
    if not any(r in ("COL_ANALYTE_NAME", "COL_UNIT", "COL_REF_RANGE") for r, _ in assigned):
        return None
    assigned.sort(key=lambda item: item[1]["cx"])
    bounds = [0.0] + [round((assigned[i][1]["x1"] + assigned[i + 1][1]["x0"]) * 0.5 if assigned[i + 1][1]["x0"] >= assigned[i][1]["x1"]
                             else (assigned[i][1]["cx"] + assigned[i + 1][1]["cx"]) * 0.5, 2) for i in range(len(assigned) - 1)] + [round(max(max_x + 10.0, assigned[-1][1]["x1"] + 100.0), 2)]
    return {role: (bounds[i], bounds[i + 1]) for i, (role, _) in enumerate(assigned)}

def _build_loinc_aliases(marker_specs: Mapping[str, Any] | None) -> list[tuple[str, str]]:
    pairs = {(al.lower().replace("ё", "е"), _BUILTIN_LOINC[k]) for k, als in _BUILTIN_ALIASES.items() if k in _BUILTIN_LOINC for al in als}
    for key, spec in (marker_specs or {}).items():
        if not (loinc := _BUILTIN_LOINC.get(str(key))): continue
        disp = spec.get("display_ru") if isinstance(spec, Mapping) else getattr(spec, "display_ru", "")
        als = spec.get("aliases", ()) if isinstance(spec, Mapping) else getattr(spec, "aliases", ())
        pairs.update((c, loinc) for cand in (str(key), str(disp or ""), *(str(a) for a in als)) if len(c := cand.lower().replace("ё", "е").strip()) >= 2)
    return sorted(pairs, key=lambda item: len(item[0]), reverse=True)

def _match_loinc(name: str, aliases: Sequence[tuple[str, str]]) -> str | None:
    low = name.lower().replace("ё", "е")
    return next((loinc for al, loinc in aliases if re.search(rf"(?<![a-zа-я0-9]){re.escape(al)}(?![a-zа-я0-9])", low)), None)

def _extract_header_dates(header_rows: Sequence[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]], bool]:
    candidates, seen, collected = [], set(), set()
    for row in header_rows:
        line = " ".join(w["text"] for w in row["words"])
        for start, raw_tok, iso in _extract_dates(line):
            left, best_role, best_pos = line[:start], "unknown", -1
            for role, rx in _DATE_ROLE_RES:
                for m in rx.finditer(left):
                    if m.end() > best_pos: best_pos, best_role = m.end(), role
            if best_role == "birth": continue  # Strict quarantine: birth dates never enter collected_date or date_candidates.
            if best_role == "collected": collected.add(iso)
            if (best_role, iso) not in seen: seen.add((best_role, iso)); candidates.append({"date": iso, "raw": raw_tok, "role": best_role})
    return (next(iter(collected)), candidates, False) if len(collected) == 1 else (None, candidates, True)

def _union_bbox(b1: dict[str, Any], b2: dict[str, Any]) -> dict[str, Any]:
    return {"page": b1["page"], "x0": round(min(b1["x0"], b2["x0"]), 2), "y0": round(min(b1["y0"], b2["y0"]), 2), "x1": round(max(b1["x1"], b2["x1"]), 2), "y1": round(max(b1["y1"], b2["y1"]), 2)}


def parse_lab_table_2d(words: Sequence[Mapping[str, Any]], *, marker_specs: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Parse 2D word boxes into lab rows with quarantined previous values and separated header dates."""
    clean: list[dict[str, Any]] = []
    for w in words:
        if not isinstance(w, Mapping) or not (txt := str(w.get("text") or "").strip()):
            continue
        try:
            page, x0, y0, x1, y1 = int(w["page"]), float(w["x0"]), float(w["y0"]), float(w["x1"]), float(w["y1"])
        except (KeyError, ValueError, TypeError):
            continue
        if page >= 1 and all(math.isfinite(v) for v in (x0, y0, x1, y1)) and x1 >= x0 and y1 >= y0:
            clean.append({"page": page, "x0": x0, "y0": y0, "x1": x1, "y1": y1, "text": txt})
    if not clean:
        return {"collected_date": None, "date_candidates": [], "date_needs_owner_choice": True, "lab_name": None,
                "columns_detected": {}, "rows": [], "not_a_diagnosis": True}
    full_low = " ".join(w["text"] for w in clean).lower()
    lab_name = next((label for pat, label in _LAB_PATTERNS if re.search(pat, full_low)), None)
    aliases, by_page = _build_loinc_aliases(marker_specs), {}
    for w in clean:
        by_page.setdefault(w["page"], []).append(w)
    columns_detected: dict[str, tuple[float, float]] = {}
    header_dates_rows, rows_out = [], []
    for page_num in sorted(by_page):
        pwords = by_page[page_num]
        max_x, prows = max(w["x1"] for w in pwords), _cluster_rows(pwords)
        hdr_idx, page_cols = next(((i, c) for i, r in enumerate(prows) if (c := _build_columns(r["words"], max_x)) is not None), (None, None))
        if page_cols is not None:
            if not columns_detected:
                header_dates_rows.extend(prows[:hdr_idx])
                columns_detected = page_cols
            data_rows = prows[hdr_idx + 1 :]
        elif columns_detected:
            page_cols, data_rows = columns_detected, prows
        else:
            header_dates_rows.extend(prows)
            continue
        pending_prefix: dict[str, Any] | None = None
        for r in data_rows:
            line_txt = " ".join(w["text"] for w in r["words"]).strip()
            if not line_txt or _SKIP_ROW_RE.search(line_txt) or _build_columns(r["words"], max_x) is not None:
                continue
            buckets: dict[str, list[str]] = {}
            for w in r["words"]:
                cx = (w["x0"] + w["x1"]) * 0.5
                role = next((rl for rl, (a, b) in page_cols.items() if a <= cx <= b), None) or min(page_cols, key=lambda rl: min(abs(cx - page_cols[rl][0]), abs(cx - page_cols[rl][1])))
                buckets.setdefault(role, []).append(w["text"])
            bbox = {"page": page_num, "x0": round(min(w["x0"] for w in r["words"]), 2), "y0": round(min(w["y0"] for w in r["words"]), 2),
                    "x1": round(max(w["x1"] for w in r["words"]), 2), "y1": round(max(w["y1"] for w in r["words"]), 2)}
            analyte_txt = " ".join(buckets.get("COL_ANALYTE_NAME", [])).strip()
            if analyte_txt and not {k for k, v in buckets.items() if k != "COL_ANALYTE_NAME" and v}:
                prev = rows_out[-1] if rows_out and rows_out[-1]["bbox"]["page"] == page_num else None
                if pending_prefix is not None and 0.0 <= (bbox["y0"] - pending_prefix["bbox"]["y1"]) <= 16.0:
                    pending_prefix = {
                        "text": f"{pending_prefix['text']} {analyte_txt}".strip(),
                        "bbox": _union_bbox(pending_prefix["bbox"], bbox),
                    }
                elif prev is not None and 0.0 <= (bbox["y0"] - prev["bbox"]["y1"]) <= 16.0:
                    prev["raw_name"] = f"{prev['raw_name']} {analyte_txt}".strip()
                    prev["bbox"] = _union_bbox(prev["bbox"], bbox)
                    prev["loinc_code"] = _match_loinc(prev["raw_name"], aliases) or prev["loinc_code"]
                else:
                    pending_prefix = {"text": analyte_txt, "bbox": bbox}
                continue
            if pending_prefix is not None and 0.0 <= (bbox["y0"] - pending_prefix["bbox"]["y1"]) <= 16.0:
                analyte_txt = f"{pending_prefix['text']} {analyte_txt}".strip(); bbox = _union_bbox(pending_prefix["bbox"], bbox)
            pending_prefix = None
            cur_txt, unit_txt, ref_txt = (" ".join(buckets.get(c, [])).strip() for c in ("COL_RESULT_CURRENT", "COL_UNIT", "COL_REF_RANGE"))
            prev_vals = [" ".join(v).strip() for k, v in sorted(buckets.items()) if k.startswith("COL_RESULT_PREVIOUS") and " ".join(v).strip()]
            loinc = _match_loinc(analyte_txt, aliases) if analyte_txt else None
            if not (cur_txt or prev_vals or unit_txt or ref_txt or loinc):
                continue
            if not cur_txt or _PENDING_RE.match(cur_txt):
                val, comp, status = None, None, "pending_or_empty_current"
            elif (m := _VAL_RE.match(cur_txt.replace("≤", "<=").replace("≥", ">=").replace(",", "."))) and math.isfinite(fval := float(m.group(2))):
                val, comp, status = fval, (m.group(1) or "="), "parsed"
            else:
                val, comp, status = None, None, "ambiguous_row"
            rows_out.append({"raw_name": analyte_txt, "value": val, "comparator": comp, "unit": unit_txt, "ref_range": ref_txt,
                             "previous_values_quarantined": prev_vals, "status": status, "loinc_code": loinc, "bbox": bbox})
    cdate, dcands, needs_choice = _extract_header_dates(header_dates_rows)
    return {"collected_date": cdate, "date_candidates": dcands, "date_needs_owner_choice": needs_choice,
            "lab_name": lab_name, "columns_detected": columns_detected, "rows": rows_out, "not_a_diagnosis": True}
