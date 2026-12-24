"""Deterministic epistemic router and PICO graph search with 3-gate Abstain Gate (MIT stdlib)."""
from __future__ import annotations

from collections import Counter
import math
import re
from typing import Any, Mapping, Sequence

# 12 proven RU->EN rules from yamir-extensions-01/query_kit/query_terms.py + W1 additions.
_EXPANSION_RULES: tuple[tuple[str, str], ...] = (
    (r"\bвср\b|вариабельност\w* (?:пульса|сердечного ритма)|\bhrv\b", "HRV heart rate variability"),
    (r"дыша\w* по таймеру|дыхани\w* по (?:таймеру|метроному)|зада\w* темп\w* дыхани\w*", "paced breathing"),
    (r"сатурац\w*|пульсоксиметр\w*|насыщени\w* крови кислородом|spo[2₂]", "SpO2 pulse oximetry oxygen saturation"),
    (r"\bесть раньше\b|время при[её]ма пищи|калори\w* (?:съедать|до обеда)|ранн\w* (?:ужин|завтрак)", "meal timing earlier calorie distribution"),
    (r"сколько раз в минуту я дышу|частот\w* дыхани\w*", "wearable respiratory rate"),
    (r"\bлюкс\w*|внутренн\w* час\w*|циркадн\w* (?:действие|воздействие)", "circadian light melanopic illuminance"),
    (r"пульс\w*.*(?:рук|движе)|оптическ\w* датчик\w* сердцебиени\w*", "wrist heart rate photoplethysmography motion artifact"),
    (r"\bс-реактивн\w*|hs-?crp\b|\bсрб\b", "C-reactive protein within-person variability"),
    (r"температур\w* (?:внутри|тела)|нагрел\w* запясть\w*", "skin temperature core body temperature"),
    (r"бесманжетн\w*|без манжет\w*", "cuffless blood pressure validation"),
    (r"фаз\w* сна|глубок\w* сон|стади\w* сна", "sleep staging polysomnography"),
    (r"сахар по сенсору|тканев\w* глюкоз\w*|\bcgm\b", "continuous glucose monitoring interstitial blood glucose"),
    (r"\blight_rem\b|\brem\b|фаз\w* быстр\w* сн\w*|быстр\w* сон", "REM sleep rapid eye movement polysomnography"),
    (r"\bpvt\b|реакци\w*|бдительност\w*|психомоторн\w*", "psychomotor vigilance test PVT reaction time alertness"),
    (r"кофеин\w*|\bcaffeine\b|кофе\b(?=.{0,24}(?:сон|сн[аеу]|вечер|утр|латентн|глубин|бодр|тревог|пульс|доза|выведен|аденозин))", "caffeine adenosine sleep latency"),
    (r"барометр\w*|атмосферн\w* давлени\w*|давлени\w* воздух|т[её]пл\w* фронт|холодн\w* фронт", "barometric pressure weather front"),
    (r"ферритин\w*|дефицит\w* желез\w*|запас\w* желез\w*", "ferritin iron stores fatigue"),
    (r"витамин\w* d|витамин\w* д|25-?oh", "vitamin D 25-hydroxyvitamin D"),
    (r"гликирован\w*|hba1c", "HbA1c glycated hemoglobin"),
    (r"инсулин\w*|homa", "fasting insulin HOMA-IR insulin resistance"),
    (r"\bттг\b|тиреотропн\w*|\btsh\b", "TSH thyroid stimulating hormone"),
)

_CONSTRUCT_RULES: tuple[tuple[str, str], ...] = (
    ("light_rem", r"\blight_rem\b"), ("rem", r"\brem\b|быстр\w*\s+сон|фаз\w*\s+быстр\w*\s+сн"),
    ("sleep_staging", r"фаз\w*\s+сна|глубок\w*\s+сон|стади\w*\s+сна|sleep staging|полисомнограф"),
    ("pvt", r"\bpvt\b|психомоторн\w*|скорост\w*\s+реакци|время\s+реакци|бдительност"),
    ("hrv", r"\bвср\b|\bhrv\b|вариабельност\w*\s+(?:пульса|сердеч)"), ("paced_breathing", r"дыша\w*\s+по\s+таймеру|дыхани\w*\s+по\s+(?:таймеру|метроному)|paced breathing"),
    ("spo2", r"сатурац|пульсоксиметр|spo[2₂]|насыщени\w*\s+крови\s+кислород"), ("meal_timing", r"есть\s+раньше|время\s+при[её]ма\s+пищи|ранн\w*\s+(?:ужин|завтрак)|калори\w*\s+(?:съедать|до\s+обеда)|meal timing"),
    ("respiratory_rate", r"частот\w*\s+дыхани|сколько\s+раз\s+в\s+минуту\s+я\s+дышу|respiratory rate"), ("circadian_light", r"\bлюкс\w*|циркадн\w*|внутренн\w*\s+час\w*|melanopic|circadian light"),
    ("wrist_ppg", r"пульс\w*.*(?:рук|движе)|оптическ\w*\s+датчик|photoplethysmography|\bppg\b"), ("hs_crp", r"с-реактивн|hs-?crp|\bсрб\b|c-reactive"),
    ("skin_temp", r"температур\w*\s+(?:внутри|тела|кожи)|нагрел\w*\s+запясть|skin temperature"), ("cuffless_bp", r"бесманжетн|без\s+манжет|cuffless"),
    ("cgm", r"сахар\s+по\s+сенсору|тканев\w*\s+глюкоз|\bcgm\b|continuous glucose"), ("caffeine", r"кофеин|caffeine|кофе\b(?=.{0,24}(?:сон|сн[аеу]|вечер|утр|латентн|глубин|бодр|тревог|пульс|доза|выведен|аденозин))"),
    ("barometric_pressure", r"барометр|атмосферн\w*\s+давлени|т[её]пл\w*\s+фронт|холодн\w*\s+фронт|погодн\w*\s+фронт"),
    ("ferritin", r"ферритин|запас\w*\s+желез|дефицит\w*\s+желез|ferritin"), ("vitamin_d", r"витамин\w*\s+[dд]|25-?oh"), ("hba1c", r"гликирован|hba1c"), ("insulin", r"инсулин|homa"), ("tsh", r"\bттг\b|тиреотропн|\btsh\b"),
)

_FORECAST_RE = re.compile(r"завтра\w*|послезавтра|прогноз\w*\s+погод|т[её]пл\w*\s+фронт|холодн\w*\s+фронт|погодн\w*\s+фронт|будет\s+дождь|осадк\w*\s+завтра|погода\s+на\s+недел|tomorrow|weather\s+forecast", re.IGNORECASE)
_PERSONAL_RE = re.compile(r"\b(?:мой|моя|мо[иё]|моих|моим|у\s+меня|мне|на\s+моих|по\s+моим|вчера|сегодня\s+утром|сегодня\s+вечером|вечерн\w*|утренн\w*|утром|вечером|сколько\s+rem|показал[аио]?\s+у\s+меня|мои\s+замер|мой\s+замер)\b", re.IGNORECASE)
_EXTERNAL_RE = re.compile(r"исследован|мета-?анализ|доказательн|что\s+говорит\s+наука|влияет\s+ли|связан\w*\s+ли|помогает\s+ли|точность|валидац|механизм|рандомизирован|когорт|по\s+литературе|научн|\brct\b|meta-?analysis|evidence|studies|study|validation|pubmed|эффективност|риск", re.IGNORECASE)
_STOPWORDS = frozenset({"и", "в", "во", "на", "по", "к", "ко", "с", "со", "у", "о", "об", "от", "до", "за", "из", "для", "при", "ли", "не", "ни", "но", "а", "что", "как", "где", "когда", "это", "или", "бы", "же", "то", "да", "нет", "мой", "моя", "мои", "меня", "мне", "сколько", "есть", "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "does", "can", "how", "what", "when", "into", "about", "within", "between", "during", "after", "before", "not", "yes", "but", "our", "your", "their", "have", "has"})
_TOKEN_RE = re.compile(r"[a-zа-яё0-9]+(?:[-_][a-zа-яё0-9]+)*", re.IGNORECASE)
_CYR_RE = re.compile(r"^[а-яё]+$")


def _stem(tok: str) -> str:
    t = tok.lower().replace("ё", "е")
    if _CYR_RE.match(t) and len(t) >= 6: return t[:5]
    if t.isascii() and t.isalpha() and len(t) >= 6:
        for suf in ("ing", "tion", "ies", "ed", "es", "s"):
            if t.endswith(suf) and len(t) - len(suf) >= 4: return t[: -len(suf)]
    return t

def _tokenize(text: str) -> list[str]:
    out: list[str] = []
    for raw in _TOKEN_RE.findall((text or "").lower().replace("ё", "е")):
        if len(raw) < 2 or raw in _STOPWORDS: continue
        out.append(_stem(raw))
        if "-" in raw or "_" in raw: out.extend(_stem(p) for p in re.split(r"[-_]", raw) if len(p) >= 2 and p not in _STOPWORDS)
    return out


def _word_in(needle: str, hay: str) -> bool:
    return bool(re.search(rf"(?<![a-zа-я0-9_]){re.escape(needle)}(?![a-zа-я0-9_])", hay))

def _passport_check(q_low: str, constructs: Sequence[str], passports: Sequence[Mapping[str, Any]]) -> tuple[bool, list[str]]:
    blocked, warnings, cset = False, [], set(constructs)
    for pp in passports:
        if not isinstance(pp, Mapping): continue
        pcid = str(pp.get("construct_id") or pp.get("metric_id") or pp.get("id") or "").strip().lower().replace("ё", "е")
        prefix = f"[{pcid}] " if pcid else ""
        lims_raw = pp.get("limitations")
        lims = [lims_raw.strip()] if isinstance(lims_raw, str) and lims_raw.strip() else [str(x).strip() for x in (lims_raw or ()) if str(x).strip()]
        hit_block = False
        for bq in (str(x).strip().lower().replace("ё", "е") for x in (pp.get("blocked_queries") or ()) if str(x).strip()):
            if _word_in(bq, q_low) or bq in cset: hit_block = True; warnings.append(f"{prefix}blocked_query:{bq}")
        if pcid and (_word_in(pcid, q_low) or pcid in cset):
            for sep in (str(x).strip().lower().replace("ё", "е") for x in (pp.get("cannot_separate") or ()) if str(x).strip()):
                if _word_in(sep, q_low) or sep in cset: hit_block = True; warnings.append(f"{prefix}cannot_separate:{sep}")
            if not hit_block and lims: warnings.append(f"{prefix}{'; '.join(lims)}")
        if hit_block:
            blocked = True
            if lims: warnings.append(f"{prefix}{'; '.join(lims)}")
    return blocked, list(dict.fromkeys(warnings))


def route_epistemic_query(
    query: str, *, available_measurements: Mapping[str, Any] | None = None, passports: Sequence[Mapping[str, Any]] = ()
) -> dict[str, Any]:
    """Deterministic Step-0 epistemic router before retrieval."""
    q = (query or "").strip()
    q_low = q.lower().replace("ё", "е")
    constructs = [cid for cid, pat in _CONSTRUCT_RULES if re.search(pat, q, re.IGNORECASE)]
    forecast_hit, personal_hit, external_hit = bool(_FORECAST_RE.search(q_low)), bool(_PERSONAL_RE.search(q_low)), bool(_EXTERNAL_RE.search(q_low))
    route = "environment_forecast" if forecast_hit else ("mixed" if personal_hit and external_hit else ("personal_measurement" if personal_hit else "external_evidence"))
    blocked, warnings = _passport_check(q_low, constructs, passports)
    if blocked:
        personal_status = "passport_blocked"
    elif available_measurements is None:
        personal_status = "no_measurement"
    else:
        avail_norm = {str(k).lower().replace("ё", "е"): v for k, v in available_measurements.items()}
        want_ev = bool(re.search(r"вечер\w*|на\s+ночь|перед\s+сном|evening", q_low))
        want_mo = bool(re.search(r"утром|утренн\w*|morning", q_low))
        found_any = False
        for cid in constructs:
            val = avail_norm.get(cid)
            if not val:
                continue
            raw_tod = (val.get("times_of_day") or val.get("periods") or val.get("time_of_day") or ()) if isinstance(val, Mapping) else (val if isinstance(val, (list, tuple, set)) else ())
            tod = [raw_tod.lower()] if isinstance(raw_tod, str) else [str(x).lower() for x in raw_tod]
            if tod and ((want_ev and "evening" not in tod) or (want_mo and "morning" not in tod)):
                warnings.append(f"[{cid}] missing requested time_of_day (only {','.join(tod)})")
                continue
            found_any = True
        personal_status = "available" if found_any else "no_measurement"
    return {"route": route, "personal_data_status": personal_status, "passport_warnings": list(dict.fromkeys(warnings)),
            "requested_constructs": constructs, "not_a_diagnosis": True}


def _finding_id(item: Mapping[str, Any]) -> str:
    return str(item.get("id") or item.get("finding_id") or item.get("claim_id") or "").strip()

def _bm25_norm(q_tokens: Sequence[str], doc_tf: Counter[str], doc_len: int, avg_dl: float, idf: Mapping[str, float]) -> tuple[float, int]:
    uniq = list(dict.fromkeys(q_tokens))
    if not uniq or doc_len == 0: return 0.0, 0
    k1, b, raw_score, max_score, overlap = 1.2, 0.75, 0.0, 0.0, 0
    denom_len = k1 * (1.0 - b + b * (doc_len / max(avg_dl, 1.0)))
    for t in uniq:
        w = idf.get(t, 1.0); max_score += w
        if (tf := doc_tf.get(t, 0)) > 0: overlap += 1; raw_score += w * (tf * (k1 + 1.0)) / (tf + denom_len)
    return raw_score / max(max_score, 1e-9), overlap


def search_pico_graph(
    query: str, *, findings: Sequence[Mapping[str, Any]], edges: Sequence[Mapping[str, Any]] = (),
    passports: Sequence[Mapping[str, Any]] = (), synonym_dict: Mapping[str, Sequence[str]] | None = None,
    min_score: float = 0.22, top_k: int = 5,
) -> dict[str, Any]:
    """Hybrid BM25 + RU<->EN search over full `abstract_original`/PICO findings with 3-gate abstain."""
    route_info = route_epistemic_query(query, passports=passports)
    q_low = (query or "").lower().replace("ё", "е")
    extras = [extra for pat, extra in _EXPANSION_RULES if re.search(pat, query, re.IGNORECASE)]
    for k, vals in (synonym_dict or {}).items():
        if (kl := str(k).lower().replace("ё", "е").strip()) and kl in q_low:
            extras.extend(str(v).strip() for v in vals if str(v).strip())
    expanded_terms = list(dict.fromkeys(extras))
    base_res = {"verdict": "abstain_no_applicable_evidence", "matches": [], "contradicting_or_qualifying": [],
                "passport_notes": list(route_info["passport_warnings"]), "expanded_terms": expanded_terms,
                "route": route_info["route"], "personal_data_status": route_info["personal_data_status"], "not_a_diagnosis": True}
    # Gate 1: weather/forecast or passport-blocked queries abstain immediately.
    if route_info["route"] == "environment_forecast" or route_info["personal_data_status"] == "passport_blocked" or not findings:
        return base_res
    orig_toks, exp_toks = _tokenize(query), _tokenize(" ".join(expanded_terms))
    if not orig_toks and not exp_toks:
        return base_res
    fields = ("title", "abstract_original", "text", "population", "intervention", "comparator", "outcome_construct_id", "outcome", "construct_id", "limitations")
    docs = [_tokenize(" ".join(str(f.get(k)) for k in fields if f.get(k)) + " " + " ".join(str(x) for x in (f.get("keywords") or ()))) for f in findings]
    tfs, n_docs = [Counter(d) for d in docs], len(docs)
    avg_dl = sum(len(d) for d in docs) / max(n_docs, 1)
    df: Counter[str] = Counter()
    for tf in tfs:
        df.update(tf.keys())
    idf = {t: math.log((n_docs - c + 0.5) / (c + 0.5) + 1.0) for t, c in df.items()}
    q_constructs = set(route_info["requested_constructs"])
    scored: list[dict[str, Any]] = []
    for idx, f in enumerate(findings):
        s_orig, ov_orig = _bm25_norm(orig_toks, tfs[idx], len(docs[idx]), avg_dl, idf)
        s_exp, ov_exp = _bm25_norm(exp_toks, tfs[idx], len(docs[idx]), avg_dl, idf) if exp_toks else (0.0, 0)
        if (overlap := ov_orig + ov_exp) == 0:
            continue
        score = max(s_orig, s_exp) + 0.15 * min(s_orig, s_exp)
        f_cid = str(f.get("outcome_construct_id") or f.get("construct_id") or "").strip().lower().replace("ё", "е")
        indirect_warn: str | None = None
        if q_constructs and f_cid:
            if f_cid in q_constructs:
                score += 0.20
            else:
                ov_ratio = max(ov_orig / max(len(set(orig_toks)), 1), (ov_exp / max(len(set(exp_toks)), 1)) if exp_toks else 0.0)
                if ov_ratio < 0.35:
                    continue
                indirect_warn = f"Indirect outcome construct: {f_cid} (requested: {', '.join(sorted(q_constructs))})"
        # Gate 2: relevance score threshold.
        if (score := round(min(score, 1.0), 4)) < min_score:
            continue
        entry = {**dict(f), "score": score, "lexical_overlap": overlap}
        if indirect_warn:
            entry["indirect_outcome_warning"] = indirect_warn
        scored.append(entry)
    if not scored:
        return base_res
    scored.sort(key=lambda item: (-item["score"], _finding_id(item)))
    matches = scored[: max(1, int(top_k))]
    # Mandatory 1-hop edge expansion for contradicts / qualifies.
    matched_ids = {_finding_id(m) for m in matches if _finding_id(m)}
    by_id = {_finding_id(f): dict(f) for f in findings if _finding_id(f)}
    cq_out, seen_edges = [], set()
    for e in edges:
        if not isinstance(e, Mapping):
            continue
        rel = str(e.get("type") or e.get("relation") or e.get("kind") or "").strip().lower()
        src = str(e.get("from") or e.get("source") or e.get("src") or "").strip()
        dst = str(e.get("to") or e.get("target") or e.get("dst") or "").strip()
        if rel not in ("contradicts", "qualifies") or (src not in matched_ids and dst not in matched_ids) or (rel, src, dst) in seen_edges:
            continue
        seen_edges.add((rel, src, dst))
        peer_id = dst if src in matched_ids else src
        cq_out.append({"edge_type": rel, "from": src, "to": dst, "peer_id": peer_id, "note": str(e.get("note") or e.get("reason") or ""), "finding": by_id.get(peer_id)})
    notes = list(route_info["passport_warnings"])
    rel_cids = q_constructs | {str(m.get(k) or "").strip().lower().replace("ё", "е") for m in matches for k in ("outcome_construct_id", "construct_id") if m.get(k)}
    for pp in passports:
        if isinstance(pp, Mapping) and (pcid := str(pp.get("construct_id") or pp.get("metric_id") or pp.get("id") or "").strip().lower().replace("ё", "е")) in rel_cids:
            lims = pp.get("limitations")
            if (lim_txt := lims if isinstance(lims, str) else "; ".join(str(x) for x in (lims or ()))):
                notes.append(f"[{pcid}] {lim_txt}")
    return {"verdict": "matched", "matches": matches, "contradicting_or_qualifying": cq_out,
            "passport_notes": list(dict.fromkeys(notes)), "expanded_terms": expanded_terms,
            "route": route_info["route"], "personal_data_status": route_info["personal_data_status"], "not_a_diagnosis": True}
