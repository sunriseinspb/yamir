"""Pure stdlib Yamir Research Engine: R-01Q N-of-1 trials, external science, and decision memory (ADR-009, Wave 3).

Epistemic & safety invariants (canon: `R-01Q`, `02 YAMIR Product Vision`):
- Strictly stdlib (zero third-party deps).
- Question -> External Science (Europe PMC/PubMed) -> Prospective N-of-1 Plan -> Separate Action/Outcome ->
  Honest Review (`insufficient`, `no_clear_difference`, `tentative_difference`, `not_comparable`, `stopped_by_owner`).
- `planned` != `performed` != `outcome_observed`; `skipped` NEVER becomes `0`.
- External evidence grade (`C1`..`C5`) and personal support (`C1`..`C3` cap) are strictly separated.
- Decision memory compares `expected_outcome` vs `actual_outcome` while preserving counterfactual humility
  (unchosen alternatives remain unknown).
- Red-flag symptoms short-circuit immediately to `RED_FLAG_GUIDANCE`; never diagnoses or prescribes.
- Read-only queries use `mode=ro` + `PRAGMA query_only=ON`; writes use `BEGIN IMMEDIATE` + `0600`.
"""

from __future__ import annotations

import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
from statistics import median
import sys
from typing import Any, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .muse_tracker import _ensure_private_dir
from .types import ValidationError, normalize_iso_utc, utc_now_iso
from .yamir_environment import validate_civil_date_str
from .yamir_probe import (
    RED_FLAG_GUIDANCE,
    detect_text_red_flags,
    validate_safe_health_db_path,
)
from .yamir_runtime_config import is_blocked_by_privacy_barrier

RESEARCH_CONTRACT_ID = "yamir.personal-question-loop/1"
MAX_HTTP_RESPONSE_BYTES = 1024 * 1024  # 1 MiB cap for external literature responses
MAX_LITERATURE_RESULTS = 10
MAX_ABSTRACT_CHARS = 16_000
PREVIEW_CHARS = 500
MAX_OUTBOUND_QUERY_TERMS = 16
MAX_OUTBOUND_QUERY_CHARS = 240

TRIAL_STATUSES: tuple[str, ...] = ("active", "completed", "stopped_by_owner")
PLANNED_ARMS: tuple[str, ...] = ("action", "comparison", "unplanned")
EXECUTION_STATUSES: tuple[str, ...] = ("planned", "performed", "partial", "skipped", "not_comparable")
DECISION_OUTCOME_STATUSES: tuple[str, ...] = ("pending", "matched", "partial", "unexpected", "unknown")
APPLICABILITY_LEVELS: tuple[str, ...] = ("high", "moderate", "uncertain", "low")
CANONICAL_DESIGN_LABELS: tuple[str, ...] = (
    "systematic_review_or_meta",
    "randomized_controlled_trial",
    "observational_or_cohort",
    "narrative_review_or_other",
)

EXTERNAL_EVIDENCE_DISCLAIMER = (
    "Тип публикации и размер выборки описывают внешнее исследование, но не определяют "
    "автоматически личную вероятность эффекта; применимость проверяется отдельным личным экспериментом."
)
COUNTERFACTUAL_DISCLAIMER = (
    "Исход невыбранного варианта остаётся неизвестным; память о решениях помогает "
    "уточнять собственное планирование, а не выдумывать альтернативную историю."
)

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{2,63}$")
_SAFE_EXT_ID_RE = re.compile(r"[^A-Za-z0-9:._/-]+")
_SCRIPT_STYLE_RE = re.compile(
    r"<(?:script|style)[^>]*>.*?</(?:script|style)>",
    re.IGNORECASE | re.DOTALL,
)
# Preserve scientific comparisons like "p < 0.05" or "Threshold > 2" while stripping real markup/boundary tags.
_HTML_TAG_RE = re.compile(r"<(?:/?[A-Za-z]|[!?])[^<>]*>")
_CTRL_CHARS_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]"
)
_WS_RE = re.compile(r"\s+")
_CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", re.IGNORECASE)
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_HANDLE_RE = re.compile(r"@[A-Za-z0-9_]{2,}")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{6,}\d)(?!\w)")
_DATE_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?|"
    r"\d{1,2}\s+(?:январ\w*|феврал\w*|март\w*|апрел\w*|ма[йя]|июн\w*|июл\w*|август\w*|"
    r"сентябр\w*|октябр\w*|ноябр\w*|декабр\w*)(?:\s+\d{4})?|"
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"\s+\d{1,2}(?:,?\s+\d{4})?|\d{1,2}\s+(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|"
    r"apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|"
    r"nov(?:ember)?|dec(?:ember)?)(?:\s+\d{4})?)\b",
    re.IGNORECASE,
)
_TIME_RE = re.compile(r"(?:(?<=\s)|^)(?:в|at)?\s*\b\d{1,2}:\d{2}(?::\d{2})?\b", re.IGNORECASE)
_PERSON_INTRO_RU_RE = re.compile(
    r"\b(?:меня\s+зовут|встреч\w*\s+с|созвон\w*\s+с|разговор\w*\s+с|"
    r"с\s+врачом|доктор\w*|коллег\w*|пациент\w*)\s+"
    r"(?:[А-ЯЁA-Z][а-яёa-z-]{1,24})(?:\s+[А-ЯЁA-Z][а-яёa-z-]{1,24})?",
    re.IGNORECASE,
)
_PERSON_INTRO_EN_RE = re.compile(
    r"\b(?:my\s+name\s+is|meeting\s+with|call\s+with|with\s+dr\.?|doctor|patient)\s+"
    r"([A-Z][a-z]{1,24})(?:\s+([A-Z][a-z]{1,24}))?",
    re.IGNORECASE,
)
_ASCII_TITLE_PAIR_RE = re.compile(r"\b([A-Z][a-z]{1,20})\s+([A-Z][a-z]{1,20})\b")
_BIOMEDICAL_MEASURE_NUM_RE = re.compile(
    r"\b\d+(?:[.,/]\d+)?\s*(?:%|ms|мс|bpm|уд/мин|мм\s*рт\.?\s*ст\.?|mmhg|mg|мг|кг|kg|°c|ppm|lux|люкс)?(?!\w)",
    re.IGNORECASE,
)
_PROTECTED_BIOMED_TOKEN_RE = re.compile(
    r"\b(?:spo[2₂]|co[2₂]|vo[2₂]|omega-3|b12|d3|n-of-1|hs-crp)\b",
    re.IGNORECASE,
)
_ASCII_SCI_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9-]{1,31}")

_BIOMEDICAL_TITLE_ALLOWLIST: frozenset[str] = frozenset(
    {
        "randomized", "controlled", "trial", "systematic", "review", "meta", "analysis",
        "heart", "rate", "sleep", "blood", "pressure", "glucose", "oxygen", "carbon",
        "dioxide", "reactive", "protein", "circadian", "cognitive", "vitamin", "melatonin",
        "caffeine", "autonomic", "wearable", "optical", "pulse", "oximetry", "cochrane",
        "pubmed", "europe", "pmc", "micro", "breaks", "evening", "warm", "light", "commentary",
    }
)
_OUTBOUND_STOPWORDS: frozenset[str] = frozenset(
    {
        "i", "me", "my", "mine", "myself", "we", "our", "you", "your", "he", "she", "they",
        "am", "is", "are", "was", "were", "had", "have", "has", "did", "do", "does",
        "felt", "feel", "feeling", "yesterday", "today", "tomorrow", "tonight", "last",
        "night", "morning", "afternoon", "took", "drank", "ate", "slept", "woke",
        "work", "office", "call", "meeting", "name", "hello", "please", "thanks",
        "about", "with", "from", "that", "this", "the", "and", "for", "in", "on", "of",
        "to", "at", "after", "before", "during", "because", "when", "what", "how", "why",
        "should", "could", "would", "can", "will", "very", "bad", "good", "really",
        "just", "got", "get", "still", "been",
    }
)

# Canonical 12 RU->EN rules from Reports/yamir-extensions-01/query_kit/query_terms.py.
CANONICAL_QUERY_TERM_RULES: tuple[tuple[str, str], ...] = (
    (r"\bвср\b|вариабельност\w* (?:пульса|сердечного ритма)", "HRV heart rate variability"),
    (r"дыша\w* по таймеру|дыхани\w* по (?:таймеру|метроному)|зада\w* темп\w* дыхани\w*", "paced breathing"),
    (r"сатурац\w*|насыщени\w* крови кислородом|spo[2₂]", "SpO2 pulse oximetry oxygen saturation"),
    (r"\bесть раньше\b|время при[её]ма пищи|калори\w* (?:съедать|до обеда)|ранн\w* (?:ужин|завтрак)", "meal timing earlier calorie distribution"),
    (r"сколько раз в минуту я дышу|частот\w* дыхани\w*", "wearable respiratory rate"),
    (r"\bлюкс\w*|внутренн\w* час\w*|циркадн\w* (?:действие|воздействие|ритм\w*|свет\w*)", "circadian light melanopic illuminance"),
    (r"пульс\w*.*(?:рук|движе)|оптическ\w* датчик\w* сердцебиени\w*", "wrist heart rate photoplethysmography motion artifact"),
    (r"\bс-реактивн\w*|hs-?crp\b", "C-reactive protein within-person variability"),
    (r"температур\w* (?:внутри|тела)|нагрел\w* запясть\w*", "skin temperature core body temperature"),
    (r"бесманжетн\w*|без манжет\w*", "cuffless blood pressure validation"),
    (r"фаз\w* сна|глубок\w* сон|стади\w* сна", "sleep staging polysomnography"),
    (r"сахар по сенсору|тканев\w* глюкоз\w*", "continuous glucose monitoring interstitial blood glucose"),
)

EXTENDED_BIOMEDICAL_TERM_RULES: tuple[tuple[str, str], ...] = (
    (r"кофеин\w*", "caffeine sleep"),
    (r"мелатонин\w*", "melatonin circadian sleep"),
    (r"бессонниц\w*|засыпани\w*|долго засыпа\w*", "insomnia sleep onset latency"),
    (r"длительност\w* сна|качеств\w* сна|архитектур\w* сна|\bсон\b|\bсна\b", "sleep duration quality architecture"),
    (r"\bээг\b|электроэнцефалограм\w*", "EEG electroencephalography"),
    (r"углекисл\w* газ\w*|проветривани\w*|воздух\w* в спальн\w*|\bco[2₂]\b", "indoor CO2 ventilation cognitive"),
    (r"автономн\w* восстановлени\w*|восстановлени\w* стресс\w*|вегетативн\w*", "autonomic recovery stress"),
    (r"пульс\w* в покое|частот\w* сердечн\w*", "resting heart rate"),
    (r"артериальн\w* давлени\w*|давлени\w* крови", "blood pressure"),
    (r"физическ\w* активност\w*|шаг\w* в день|тренировочн\w* нагрузк\w*", "physical activity steps training load"),
    (r"магни[йяю]\w*", "magnesium"),
    (r"витамин\w*\s*[dд]\b", "vitamin D"),
    (r"омег\w*[-\s]*3", "omega-3 fatty acids"),
    (r"когнитивн\w*|внимани\w*|микропауз\w*|коротк\w* перерыв\w*", "cognitive performance attention recovery breaks"),
    (r"светов\w* режим\w*|вечерн\w* свет\w*|ярк\w* свет\w*|освещени\w*", "light exposure circadian"),
    (r"дневн\w* сон|коротк\w* дремот\w*", "daytime nap"),
    (r"алкогол\w*.*сон|алкогол\w*.*сна", "alcohol sleep"),
    (r"дыхательн\w* упражнени\w*|медленн\w* дыхани\w*", "paced breathing exercise"),
)

QUERY_TERM_RULES: tuple[tuple[str, str], ...] = (
    CANONICAL_QUERY_TERM_RULES + EXTENDED_BIOMEDICAL_TERM_RULES
)


def match_query_terms(text: str, *, include_extended: bool = True) -> list[str]:
    """Return matched English biomedical query expansions (offline, zero-LLM)."""
    if not isinstance(text, str) or not text:
        return []
    rules = QUERY_TERM_RULES if include_extended else CANONICAL_QUERY_TERM_RULES
    out: list[str] = []
    seen: set[str] = set()
    for pattern, expansion in rules:
        if re.search(pattern, text, re.IGNORECASE) and expansion not in seen:
            seen.add(expansion)
            out.append(expansion)
    return out


def expand_query_terms(text: str, *, include_extended: bool = True) -> str:
    """Non-destructively append English biomedical expansions for local retrieval."""
    extras = match_query_terms(text, include_extended=include_extended)
    return text if not extras else f"{text} ({', '.join(extras)})"


def _scrub_title_case_pair(match: re.Match[str]) -> str:
    w1, w2 = match.group(1), match.group(2)
    if w1.lower() in _BIOMEDICAL_TITLE_ALLOWLIST or w2.lower() in _BIOMEDICAL_TITLE_ALLOWLIST:
        return match.group(0)
    return " "


def build_external_literature_query(raw_query: str) -> dict[str, Any]:
    """Filter and expand a user query into a PII-free English biomedical Europe PMC query."""
    clean_query = _clean_text(raw_query, field="query", max_len=300)
    if is_blocked_by_privacy_barrier(clean_query):
        return {
            "ok": False,
            "error": "privacy_barrier_blocked",
            "outbound_query": "",
            "expanded_terms": [],
            "stripped_personal_context": True,
        }

    scrubbed = clean_query
    stripped_personal = False
    for pattern in (_URL_RE, _EMAIL_RE, _HANDLE_RE, _PHONE_RE, _DATE_RE, _TIME_RE):
        updated = pattern.sub(" ", scrubbed)
        if updated != scrubbed:
            stripped_personal = True
            scrubbed = updated
    for pattern in (_PERSON_INTRO_RU_RE, _PERSON_INTRO_EN_RE):
        updated = pattern.sub(" ", scrubbed)
        if updated != scrubbed:
            stripped_personal = True
            scrubbed = updated

    if _CYRILLIC_RE.search(scrubbed):
        stripped_personal = True

    expanded_terms = match_query_terms(scrubbed, include_extended=True)

    # Protect biomedical alphanumeric tokens (SpO2, CO2, omega-3, hs-CRP, etc.) before stripping numbers.
    protected: dict[str, str] = {}

    def _protect(m: re.Match[str]) -> str:
        tok = m.group(0).replace("₂", "2")
        key = f"BIOMEDTOK{len(protected)}X"
        protected[key] = tok
        return key

    no_pair = _ASCII_TITLE_PAIR_RE.sub(_scrub_title_case_pair, scrubbed)
    if no_pair != scrubbed:
        stripped_personal = True
    token_source = _PROTECTED_BIOMED_TOKEN_RE.sub(_protect, no_pair)
    no_nums = _BIOMEDICAL_MEASURE_NUM_RE.sub(" ", token_source)
    if no_nums != token_source:
        stripped_personal = True
    for key, val in protected.items():
        no_nums = no_nums.replace(key, val)

    # Also allow standalone "D" right after "vitamin".
    safe_tokens: list[str] = []
    seen_lower: set[str] = set()

    def _push_token(tok: str) -> None:
        norm = tok.strip().strip("-")
        low = norm.lower()
        if not norm or low in seen_lower or _CYRILLIC_RE.search(norm):
            return
        seen_lower.add(low)
        safe_tokens.append(norm)

    vit_d_matches = re.findall(r"\bvitamin\s+([dD]\d?)\b", no_nums)
    for m in _ASCII_SCI_TOKEN_RE.finditer(no_nums):
        tok = m.group(0)
        low = tok.lower()
        if low in _OUTBOUND_STOPWORDS:
            stripped_personal = True
            continue
        _push_token(tok)
    for d_tok in vit_d_matches:
        _push_token(d_tok.upper())

    for phrase in expanded_terms:
        for word in phrase.split():
            if not _CYRILLIC_RE.search(word):
                _push_token(word)

    # Build bounded outbound query strictly without Cyrillic or personal context.
    final_tokens: list[str] = []
    total_len = 0
    for tok in safe_tokens:
        if len(final_tokens) >= MAX_OUTBOUND_QUERY_TERMS:
            break
        add_len = len(tok) + (1 if final_tokens else 0)
        if total_len + add_len > MAX_OUTBOUND_QUERY_CHARS:
            break
        final_tokens.append(tok)
        total_len += add_len

    outbound = " ".join(final_tokens).strip()
    if not outbound or _CYRILLIC_RE.search(outbound):
        return {
            "ok": False,
            "error": "no_safe_scientific_terms",
            "outbound_query": "",
            "expanded_terms": expanded_terms,
            "stripped_personal_context": True,
        }

    return {
        "ok": True,
        "error": None,
        "outbound_query": outbound,
        "expanded_terms": expanded_terms,
        "stripped_personal_context": stripped_personal,
    }


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _sanitize_external_text(raw: Any, *, max_len: int = 300) -> str:
    """Strip HTML/scripts and control/bidi chars while keeping numeric `<`/`>` comparisons."""
    if not isinstance(raw, str):
        return ""
    text = raw
    for _ in range(2):
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    text = _CTRL_CHARS_RE.sub("", text)
    text = _SCRIPT_STYLE_RE.sub(" ", text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = _WS_RE.sub(" ", text).strip()
    if max_len > 0 and len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text


def bounded_abstract(text: str, limit: int) -> str:
    """Keep the end (often Results/Conclusions) and mark an omitted middle."""
    if len(text) <= limit:
        return text
    head = limit // 3
    marker = " […] "
    return text[:head] + marker + text[-(limit - head - len(marker)) :]


def _abstract_fields(raw: Any, source: str, *, incomplete: bool = False) -> dict[str, Any]:
    text = _sanitize_external_text(raw, max_len=0)
    if not text:
        return {
            "abstract_excerpt": None,
            "abstract_original": None,
            "abstract_status": "missing",
            "abstract_source_db": None,
        }
    truncated = incomplete or len(text) > MAX_ABSTRACT_CHARS
    return {
        "abstract_excerpt": _sanitize_external_text(text, max_len=PREVIEW_CHARS),
        "abstract_original": bounded_abstract(text, MAX_ABSTRACT_CHARS),
        "abstract_status": "truncated" if truncated else "available",
        "abstract_source_db": _sanitize_external_text(source, max_len=32) or None,
    }


def _normalized_citation_abstract(item: Mapping[str, Any]) -> dict[str, Any]:
    src = str(item.get("abstract_source_db") or item.get("source_db") or "europe_pmc")
    fields = _abstract_fields(
        item.get("abstract_original"),
        src,
        incomplete=(item.get("abstract_status") == "truncated"),
    )
    if not fields["abstract_original"] and item.get("abstract_excerpt"):
        excerpt = _sanitize_external_text(item.get("abstract_excerpt"), max_len=PREVIEW_CHARS) or None
        if excerpt:
            fields["abstract_excerpt"] = excerpt
            fields["abstract_status"] = "excerpt_only"
            fields["abstract_source_db"] = _sanitize_external_text(
                str(item.get("abstract_source_db") or item.get("source_db") or ""),
                max_len=32,
            ) or None
    return fields


def _sanitize_external_id(pmid: str, doi: str, fallback_id: str) -> str:
    clean_pmid = _CTRL_CHARS_RE.sub("", pmid).strip()
    clean_doi = _CTRL_CHARS_RE.sub("", doi).strip()
    clean_fb = _CTRL_CHARS_RE.sub("", fallback_id).strip()
    if clean_pmid.isdigit():
        raw = f"PMID:{clean_pmid}"
    elif clean_doi:
        raw = f"DOI:{clean_doi}"
    elif clean_fb:
        raw = f"EXT:{clean_fb}"
    else:
        raw = "EXT:unknown"
    safe = _SAFE_EXT_ID_RE.sub("_", raw).strip("_")[:64]
    return safe or "EXT:unknown"


def _clean_text(value: Any, *, field: str, max_len: int, required: bool = True) -> str:
    if not isinstance(value, str):
        if required:
            raise ValidationError(f"{field} must be a non-empty string")
        return ""
    cleaned = value.strip()
    if required and not cleaned:
        raise ValidationError(f"{field} must not be empty or whitespace-only")
    if "\x00" in cleaned:
        raise ValidationError(f"{field} must not contain NUL bytes")
    if len(cleaned) > max_len:
        raise ValidationError(f"{field} exceeds maximum length ({max_len})")
    return cleaned


def _clean_optional_text(value: Any, *, field: str, max_len: int) -> str | None:
    if value is None:
        return None
    cleaned = _clean_text(value, field=field, max_len=max_len, required=False)
    return cleaned or None


def _validate_id(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value.strip()):
        raise ValidationError(f"{field} must match ^[a-z0-9][a-z0-9_-]{{2,63}}$")
    return value.strip()


def _safe_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed):
        return None
    return parsed


def _ensure_research_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS research_trials (
            trial_id TEXT PRIMARY KEY,
            contract_id TEXT NOT NULL,
            question TEXT NOT NULL,
            why_it_matters TEXT NOT NULL,
            planned_action TEXT NOT NULL,
            comparison_condition TEXT NOT NULL,
            primary_outcome_definition TEXT NOT NULL,
            duration_days INTEGER NOT NULL,
            min_eligible_cases INTEGER NOT NULL,
            min_per_arm INTEGER NOT NULL,
            stop_rule TEXT NOT NULL,
            confounders_json TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            closed_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS research_trial_cases (
            case_id TEXT PRIMARY KEY,
            trial_id TEXT NOT NULL,
            case_date TEXT NOT NULL,
            planned_arm TEXT NOT NULL,
            execution_status TEXT NOT NULL,
            outcome_observed INTEGER NOT NULL,
            outcome_score REAL,
            outcome_note TEXT,
            confounders_note TEXT,
            event_time_at TEXT NOT NULL,
            available_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(trial_id, case_date)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_rtc_trial_date ON research_trial_cases(trial_id, case_date)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS research_literature (
            citation_id TEXT PRIMARY KEY,
            trial_id TEXT,
            query_text TEXT NOT NULL,
            source_db TEXT NOT NULL,
            external_id TEXT NOT NULL,
            title TEXT NOT NULL,
            journal TEXT,
            pub_year INTEGER,
            design_label TEXT NOT NULL,
            external_evidence_level TEXT NOT NULL,
            applicability TEXT NOT NULL,
            limitations TEXT NOT NULL,
            abstract_excerpt TEXT,
            abstract_original TEXT,
            abstract_status TEXT,
            abstract_source_db TEXT,
            url TEXT,
            saved_at TEXT NOT NULL
        )
        """
    )
    existing_lit_cols = {
        str(r[1]) for r in conn.execute("PRAGMA table_info(research_literature)").fetchall()
    }
    missing_lit_cols = [
        (col_name, col_ddl)
        for col_name, col_ddl in (
            ("abstract_original", "TEXT"),
            ("abstract_status", "TEXT"),
            ("abstract_source_db", "TEXT"),
        )
        if col_name not in existing_lit_cols
    ]
    if missing_lit_cols:
        started_tx = not conn.in_transaction
        try:
            if started_tx:
                conn.execute("BEGIN IMMEDIATE")
            for col_name, col_ddl in missing_lit_cols:
                try:
                    conn.execute(f"ALTER TABLE research_literature ADD COLUMN {col_name} {col_ddl}")
                except sqlite3.OperationalError as exc:
                    if "duplicate column name" not in str(exc).lower():
                        raise
            if started_tx:
                conn.execute("COMMIT")
        except Exception:
            if started_tx and conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_rlit_trial ON research_literature(trial_id, saved_at)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS research_decisions (
            decision_id TEXT PRIMARY KEY,
            trial_id TEXT,
            decision_date TEXT NOT NULL,
            decision_text TEXT NOT NULL,
            options_considered_json TEXT NOT NULL,
            expected_outcome TEXT NOT NULL,
            review_after_date TEXT,
            outcome_status TEXT NOT NULL,
            actual_outcome TEXT,
            reflection TEXT,
            created_at TEXT NOT NULL,
            reviewed_at TEXT
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_rdec_status ON research_decisions(outcome_status, created_at)"
    )


def _open_rw_research_db(live_db_path: Path | str) -> tuple[sqlite3.Connection, Path]:
    resolved = validate_safe_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    _ensure_research_schema(conn)
    return conn, resolved


def _open_ro_research_db(live_db_path: Path | str | None) -> sqlite3.Connection | None:
    if live_db_path is None:
        return None
    resolved = validate_safe_health_db_path(live_db_path)
    if not resolved.is_file():
        return None
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def _chmod_0600_best_effort(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (name,),
        ).fetchone()
        is not None
    )


def _read_bounded_response(resp: Any, *, max_bytes: int = MAX_HTTP_RESPONSE_BYTES) -> bytes:
    try:
        raw = resp.read(max_bytes + 1)
    except TypeError:
        raw = resp.read()
    if len(raw) > max_bytes:
        raise ValueError("HTTP response exceeded maximum byte limit")
    return raw


def _grade_publication_design(title: str, pub_types: Sequence[str]) -> tuple[str, str, str]:
    """Deterministically grade external study design (`C2`..`C5`) strictly from pubTypes and title.

    Never scans abstract prose, preventing commentaries/narrative reviews that merely mention
    earlier meta-analyses or RCTs from being over-graded.
    """
    pub_types_joined = " ".join(p.lower() for p in pub_types)
    title_low = title.lower()
    combined = f"{pub_types_joined} {title_low}"
    if any(k in combined for k in ("systematic review", "meta-analysis", "meta analysis", "cochrane")):
        return (
            "systematic_review_or_meta",
            "C5",
            "Высокий уровень дизайна на уровне популяции; индивидуальная реакция всё равно требует проверки.",
        )
    if any(
        k in combined
        for k in (
            "randomized controlled trial",
            "randomised controlled trial",
            "randomized trial",
            "crossover trial",
        )
    ):
        return (
            "randomized_controlled_trial",
            "C4",
            "Контролируемое испытание; проверьте совпадение выборки, дозы/протокола и длительности с вашими условиями.",
        )
    if any(
        k in combined
        for k in ("cohort", "observational", "cross-sectional", "longitudinal", "prospective study")
    ):
        return (
            "observational_or_cohort",
            "C3",
            "Наблюдательная работа: возможны неучтённые смешивающие факторы (confounders), причинность не доказана.",
        )
    return (
        "narrative_review_or_other",
        "C2",
        "Обзорная, пилотная или предварительная публикация; подходит для формулировки гипотезы, а не вывода.",
    )


def search_external_literature(
    query: str,
    *,
    limit: int = 5,
    opener: Any | None = None,
    timeout: float = 6.0,
) -> dict[str, Any]:
    """Search Europe PMC / PubMed open scientific literature with deterministic design grading (stdlib)."""
    clean_query = _clean_text(query, field="query", max_len=300)
    if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= MAX_LITERATURE_RESULTS):
        raise ValidationError(f"limit must be an integer between 1 and {MAX_LITERATURE_RESULTS}")

    built_query = build_external_literature_query(clean_query)
    if not built_query["ok"]:
        return {
            "ok": False,
            "source_db": "europe_pmc",
            "query": clean_query,
            "outbound_query": "",
            "expanded_terms": built_query["expanded_terms"],
            "stripped_personal_context": built_query["stripped_personal_context"],
            "error": built_query["error"],
            "results": [],
            "not_a_diagnosis": True,
            "disclaimer": EXTERNAL_EVIDENCE_DISCLAIMER,
        }

    outbound_query = built_query["outbound_query"]
    params = urlencode(
        {
            "query": outbound_query,
            "format": "json",
            "resultType": "core",
            "pageSize": limit,
            "sort": "CITED desc",
        }
    )
    url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?{params}"
    req = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "yamir-research/1.0",
        },
        method="GET",
    )
    http_opener = opener if opener is not None else build_opener(_NoRedirect())
    try:
        with http_opener.open(req, timeout=timeout) as resp:
            if resp.status != 200:
                return {
                    "ok": False,
                    "source_db": "europe_pmc",
                    "query": clean_query,
                    "outbound_query": outbound_query,
                    "expanded_terms": built_query["expanded_terms"],
                    "stripped_personal_context": built_query["stripped_personal_context"],
                    "error": f"http_{resp.status}",
                    "results": [],
                    "not_a_diagnosis": True,
                    "disclaimer": EXTERNAL_EVIDENCE_DISCLAIMER,
                }
            decoded = json.loads(_read_bounded_response(resp).decode("utf-8"))
    except (
        HTTPError,
        URLError,
        TimeoutError,
        OSError,
        ValueError,
        RecursionError,
        json.JSONDecodeError,
        UnicodeDecodeError,
    ) as exc:
        return {
            "ok": False,
            "source_db": "europe_pmc",
            "query": clean_query,
            "outbound_query": outbound_query,
            "expanded_terms": built_query["expanded_terms"],
            "stripped_personal_context": built_query["stripped_personal_context"],
            "error": type(exc).__name__,
            "results": [],
            "not_a_diagnosis": True,
            "disclaimer": EXTERNAL_EVIDENCE_DISCLAIMER,
        }

    hit_count = 0
    if isinstance(decoded, Mapping):
        try:
            hit_count = max(0, int(decoded.get("hitCount") or 0))
        except (TypeError, ValueError):
            hit_count = 0

    raw_results = (
        decoded.get("resultList", {}).get("result", [])
        if isinstance(decoded, Mapping) and isinstance(decoded.get("resultList"), Mapping)
        else []
    )
    if not isinstance(raw_results, list):
        raw_results = []

    items: list[dict[str, Any]] = []
    for entry in raw_results[:limit]:
        if not isinstance(entry, Mapping):
            continue
        title = _sanitize_external_text(entry.get("title"), max_len=300)
        if not title:
            continue
        pmid_raw = str(entry.get("pmid") or "").strip()
        doi_raw = _CTRL_CHARS_RE.sub("", str(entry.get("doi") or "")).strip()
        fallback_raw = str(entry.get("id") or "")
        ext_id = _sanitize_external_id(pmid_raw, doi_raw, fallback_raw)

        journal_info = entry.get("journalInfo") if isinstance(entry.get("journalInfo"), Mapping) else {}
        journal_obj = journal_info.get("journal") if isinstance(journal_info.get("journal"), Mapping) else {}
        journal = _sanitize_external_text(
            entry.get("journalTitle") or journal_obj.get("title") or "",
            max_len=120,
        ) or None

        pub_year: int | None = None
        pub_year_raw = entry.get("pubYear")
        try:
            if pub_year_raw is not None:
                yr = int(str(pub_year_raw).strip()[:4])
                if 1900 <= yr <= 2100:
                    pub_year = yr
        except (TypeError, ValueError):
            pub_year = None

        pub_type_list_raw = entry.get("pubTypeList", {})
        pub_types: list[str] = []
        if isinstance(pub_type_list_raw, Mapping) and isinstance(pub_type_list_raw.get("pubType"), list):
            pub_types = [
                _sanitize_external_text(x, max_len=80)
                for x in pub_type_list_raw["pubType"]
                if isinstance(x, str)
            ]

        abstract_info = _abstract_fields(entry.get("abstractText"), "europe_pmc")
        cited_by = 0
        try:
            raw_cited = entry.get("citedByCount")
            if raw_cited is not None and not isinstance(raw_cited, bool):
                cited_by = max(0, int(str(raw_cited).strip()))
        except (TypeError, ValueError):
            cited_by = 0

        design_label, ext_level, limitations = _grade_publication_design(title, pub_types)
        paper_url: str | None = None
        if pmid_raw.isdigit() and len(pmid_raw) <= 20:
            paper_url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid_raw}/"
        elif doi_raw and not any(c.isspace() for c in doi_raw) and len(doi_raw) <= 260:
            paper_url = f"https://doi.org/{doi_raw}"[:300]

        items.append(
            {
                "source_db": "europe_pmc",
                "external_id": ext_id,
                "title": title,
                "journal": journal,
                "pub_year": pub_year,
                "cited_by_count": cited_by,
                "design_label": design_label,
                "external_evidence_level": ext_level,
                "applicability": "uncertain",
                "limitations": limitations,
                **abstract_info,
                "url": paper_url,
            }
        )

    return {
        "ok": True,
        "source_db": "europe_pmc",
        "query": clean_query,
        "outbound_query": outbound_query,
        "expanded_terms": built_query["expanded_terms"],
        "stripped_personal_context": built_query["stripped_personal_context"],
        "total_hits": hit_count,
        "returned": len(items),
        "results": items,
        "not_a_diagnosis": True,
        "disclaimer": EXTERNAL_EVIDENCE_DISCLAIMER,
    }


def save_literature_citations(
    live_db_path: Path | str,
    *,
    query_text: str,
    citations: Sequence[Mapping[str, Any]],
    trial_id: str | None = None,
) -> dict[str, Any]:
    """Persist curated external literature citations into `research_literature`."""
    clean_query = _clean_text(query_text, field="query_text", max_len=300)
    clean_trial_id = _validate_id(trial_id, field="trial_id") if trial_id is not None else None
    now_iso = utc_now_iso()

    conn, resolved = _open_rw_research_db(live_db_path)
    saved = 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        if clean_trial_id is not None:
            row = conn.execute(
                "SELECT 1 FROM research_trials WHERE trial_id = ?",
                (clean_trial_id,),
            ).fetchone()
            if row is None:
                raise ValidationError(f"Unknown trial_id: {clean_trial_id!r}")

        for item in citations[:MAX_LITERATURE_RESULTS]:
            if not isinstance(item, Mapping):
                continue
            ext_id = _SAFE_EXT_ID_RE.sub(
                "_", _clean_text(item.get("external_id"), field="external_id", max_len=64)
            )[:64] or "EXT:unknown"
            title = _clean_text(item.get("title"), field="title", max_len=300)
            raw_design = str(item.get("design_label") or "narrative_review_or_other").strip()
            design_label = raw_design if raw_design in CANONICAL_DESIGN_LABELS else "narrative_review_or_other"
            ext_level = str(item.get("external_evidence_level") or "C2").strip().upper()
            if ext_level not in ("C1", "C2", "C3", "C4", "C5"):
                ext_level = "C2"
            applicability = str(item.get("applicability") or "uncertain").strip().lower()
            if applicability not in APPLICABILITY_LEVELS:
                applicability = "uncertain"
            limitations = _clean_text(
                item.get("limitations") or EXTERNAL_EVIDENCE_DISCLAIMER,
                field="limitations",
                max_len=500,
            )
            citation_id = "cit-" + hashlib.sha256(
                f"{clean_trial_id or 'global'}|{ext_id}".encode("utf-8")
            ).hexdigest()[:16]
            pub_year = item.get("pub_year")
            pub_year_int = (
                int(pub_year)
                if not isinstance(pub_year, bool) and isinstance(pub_year, int) and 1900 <= pub_year <= 2100
                else None
            )
            abs_fields = _normalized_citation_abstract(item)
            conn.execute(
                """
                INSERT OR REPLACE INTO research_literature (
                    citation_id, trial_id, query_text, source_db, external_id,
                    title, journal, pub_year, design_label, external_evidence_level,
                    applicability, limitations, abstract_excerpt, abstract_original,
                    abstract_status, abstract_source_db, url, saved_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    citation_id,
                    clean_trial_id,
                    clean_query,
                    str(item.get("source_db") or "europe_pmc")[:32],
                    ext_id,
                    title,
                    _clean_optional_text(item.get("journal"), field="journal", max_len=120),
                    pub_year_int,
                    design_label,
                    ext_level,
                    applicability,
                    limitations,
                    abs_fields["abstract_excerpt"],
                    abs_fields["abstract_original"],
                    abs_fields["abstract_status"],
                    abs_fields["abstract_source_db"],
                    _clean_optional_text(item.get("url"), field="url", max_len=300),
                    now_iso,
                ),
            )
            saved += 1
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)
    return {"ok": True, "saved": saved, "trial_id": clean_trial_id}


def get_research_literature_abstract_ro(
    live_db_path: Path | str,
    identifier: str,
) -> dict[str, Any] | None:
    """Single-citation read-only abstract lookup (`mode=ro`, no symlink, no excerpt promotion)."""
    clean_id = _clean_text(identifier, field="identifier", max_len=128)
    raw = Path(str(live_db_path)).expanduser()
    if raw.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved = validate_safe_health_db_path(live_db_path)
    if resolved.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    if not resolved.is_file():
        return None
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        if not _table_exists(conn, "research_literature"):
            return None
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(research_literature)").fetchall()}
        if not {"citation_id", "external_id"}.issubset(cols):
            return None
        fields = [
            k
            for k in (
                "citation_id",
                "external_id",
                "source_db",
                "abstract_excerpt",
                "abstract_original",
                "abstract_status",
                "abstract_source_db",
                "url",
            )
            if k in cols
        ]
        order_col = "saved_at DESC" if "saved_at" in cols else "citation_id DESC"
        row = conn.execute(
            f"SELECT {', '.join(fields)} FROM research_literature "
            f"WHERE citation_id = ? OR external_id = ? ORDER BY {order_col} LIMIT 1",
            (clean_id, clean_id),
        ).fetchone()
        if row is None:
            return None
        data = dict(row)
        abs_fields = _normalized_citation_abstract(data)
        return {
            "citation_id": data.get("citation_id"),
            "external_id": data.get("external_id"),
            **abs_fields,
            "url": data.get("url"),
        }
    finally:
        conn.close()


def create_research_trial(
    live_db_path: Path | str,
    *,
    question: str,
    why_it_matters: str,
    planned_action: str,
    comparison_condition: str,
    primary_outcome_definition: str,
    duration_days: int = 7,
    min_eligible_cases: int = 6,
    min_per_arm: int = 2,
    stop_rule: str = "Остановить без вывода в любой момент, если нагрузка отметок выше пользы.",
    confounders: Sequence[str] | None = None,
    trial_id: str | None = None,
    replay_if_unchanged: bool = False,
) -> dict[str, Any]:
    """Pre-register a prospective R-01Q N-of-1 research trial before collecting outcomes."""
    clean_q = _clean_text(question, field="question", max_len=400)
    clean_why = _clean_text(why_it_matters, field="why_it_matters", max_len=400)
    clean_action = _clean_text(planned_action, field="planned_action", max_len=400)
    clean_comp = _clean_text(comparison_condition, field="comparison_condition", max_len=400)
    clean_outcome = _clean_text(primary_outcome_definition, field="primary_outcome_definition", max_len=400)
    clean_stop = _clean_text(stop_rule, field="stop_rule", max_len=400)

    clean_confounders: list[str] = []
    if confounders is not None:
        if isinstance(confounders, (str, bytes)):
            raise ValidationError("confounders must be a list of strings")
        for item in list(confounders)[:20]:
            clean_confounders.append(_clean_text(item, field="confounder", max_len=120))

    # Scan ALL free-text fields for acute medical red flags before creating trial
    combined_scan = " ".join(
        [clean_q, clean_why, clean_action, clean_comp, clean_outcome, clean_stop, *clean_confounders]
    )
    red_flags = detect_text_red_flags(combined_scan)
    if red_flags:
        return {
            "ok": False,
            "red_flag": True,
            "red_flags": red_flags,
            "red_flag_guidance": RED_FLAG_GUIDANCE,
            "not_a_diagnosis": True,
        }

    if isinstance(duration_days, bool) or not isinstance(duration_days, int) or not (3 <= duration_days <= 90):
        raise ValidationError("duration_days must be an integer between 3 and 90")
    if isinstance(min_eligible_cases, bool) or not isinstance(min_eligible_cases, int) or not (2 <= min_eligible_cases <= 60):
        raise ValidationError("min_eligible_cases must be an integer between 2 and 60")
    if isinstance(min_per_arm, bool) or not isinstance(min_per_arm, int) or not (1 <= min_per_arm <= 30):
        raise ValidationError("min_per_arm must be an integer between 1 and 30")

    now_iso = utc_now_iso()
    eff_trial_id = (
        _validate_id(trial_id, field="trial_id")
        if trial_id is not None
        else "trial-" + hashlib.sha256(f"{clean_q}|{now_iso}".encode("utf-8")).hexdigest()[:12]
    )

    conn, resolved = _open_rw_research_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        def persisted_trial():
            return conn.execute(
                """SELECT question, why_it_matters, planned_action, comparison_condition, primary_outcome_definition,
                          duration_days, min_eligible_cases, min_per_arm, stop_rule, confounders_json, status, created_at
                   FROM research_trials WHERE trial_id = ?""", (eff_trial_id,)
            ).fetchone()

        expected = (clean_q, clean_why, clean_action, clean_comp, clean_outcome, duration_days,
                    min_eligible_cases, min_per_arm, clean_stop, json.dumps(clean_confounders, ensure_ascii=False))
        existing = persisted_trial()
        if existing is not None:
            if (trial_id is not None and replay_if_unchanged and tuple(existing)[:10] == expected
                    and existing["status"] == "active"):
                conn.execute("COMMIT")
                return {
                    "ok": True, "trial_id": eff_trial_id, "contract_id": RESEARCH_CONTRACT_ID,
                    "deduplicated": True, "not_a_diagnosis": True,
                    "confounders": clean_confounders,
                    **{k: existing[k] for k in existing.keys() if k != "confounders_json"},
                }
            raise ValidationError(f"trial_id already exists: {eff_trial_id!r}")
        conn.execute(
            """
            INSERT INTO research_trials (
                trial_id, contract_id, question, why_it_matters,
                planned_action, comparison_condition, primary_outcome_definition,
                duration_days, min_eligible_cases, min_per_arm, stop_rule,
                confounders_json, status, created_at, closed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, NULL)
            """,
            (
                eff_trial_id,
                RESEARCH_CONTRACT_ID,
                clean_q,
                clean_why,
                clean_action,
                clean_comp,
                clean_outcome,
                duration_days,
                min_eligible_cases,
                min_per_arm,
                clean_stop,
                json.dumps(clean_confounders, ensure_ascii=False),
                now_iso,
            ),
        )
        saved = persisted_trial()
        if saved is None or tuple(saved) != (*expected, "active", now_iso):
            raise ValidationError("Trial was not saved")
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)

    return {
        "ok": True,
        "contract_id": RESEARCH_CONTRACT_ID,
        "trial_id": eff_trial_id,
        "status": "active",
        "question": clean_q,
        "planned_action": clean_action,
        "comparison_condition": clean_comp,
        "primary_outcome_definition": clean_outcome,
        "duration_days": duration_days,
        "min_eligible_cases": min_eligible_cases,
        "min_per_arm": min_per_arm,
        "stop_rule": clean_stop,
        "confounders": clean_confounders,
        "created_at": now_iso,
        "not_a_diagnosis": True,
    }


def stop_research_trial(
    live_db_path: Path | str,
    *,
    trial_id: str,
    status: str = "stopped_by_owner",
) -> dict[str, Any]:
    """Close or stop a research trial cleanly (honoring owner's stop rule without forcing a conclusion)."""
    clean_id = _validate_id(trial_id, field="trial_id")
    if status not in ("completed", "stopped_by_owner"):
        raise ValidationError("Closing status must be 'completed' or 'stopped_by_owner'")
    now_iso = utc_now_iso()
    conn, resolved = _open_rw_research_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "UPDATE research_trials SET status = ?, closed_at = ? WHERE trial_id = ?",
            (status, now_iso, clean_id),
        )
        if cur.rowcount == 0:
            raise ValidationError(f"Unknown trial_id: {clean_id!r}")
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)
    return {"ok": True, "trial_id": clean_id, "status": status, "closed_at": now_iso}


def log_trial_case(
    live_db_path: Path | str,
    *,
    trial_id: str,
    case_date: str,
    planned_arm: str,
    execution_status: str,
    outcome_score: float | None = None,
    outcome_note: str | None = None,
    confounders_note: str | None = None,
    event_time_at: str | None = None,
) -> dict[str, Any]:
    """Record one separated R-01Q case (`planned` != `performed` != `outcome_observed`; `skipped` != 0)."""
    clean_id = _validate_id(trial_id, field="trial_id")
    valid_date = validate_civil_date_str(case_date).isoformat()
    if planned_arm not in PLANNED_ARMS:
        raise ValidationError(f"planned_arm must be one of {PLANNED_ARMS}")
    if execution_status not in EXECUTION_STATUSES:
        raise ValidationError(f"execution_status must be one of {EXECUTION_STATUSES}")

    score_val: float | None = None
    if outcome_score is not None:
        parsed_score = _safe_float(outcome_score)
        if parsed_score is None or not (1.0 <= parsed_score <= 5.0):
            raise ValidationError("outcome_score must be a finite number between 1.0 and 5.0")
        score_val = round(parsed_score, 2)

    clean_note = _clean_optional_text(outcome_note, field="outcome_note", max_len=1000)
    clean_conf = _clean_optional_text(confounders_note, field="confounders_note", max_len=500)

    red_flags = detect_text_red_flags(f"{clean_note or ''} {clean_conf or ''}")
    if red_flags:
        return {
            "ok": False,
            "red_flag": True,
            "red_flags": red_flags,
            "red_flag_guidance": RED_FLAG_GUIDANCE,
            "not_a_diagnosis": True,
        }

    # Invariant: a purely `planned` case cannot claim an observed outcome (neither score nor outcome note)
    if execution_status == "planned" and (score_val is not None or clean_note is not None):
        raise ValidationError("Cannot attach outcome_score or outcome_note while execution_status is 'planned'")
    # Invariant: `skipped` must never store a score or be encoded as 0
    if execution_status == "skipped" and score_val is not None:
        raise ValidationError("Cannot attach outcome_score when execution_status is 'skipped'")

    outcome_observed = 1 if (score_val is not None or clean_note is not None) else 0
    now_iso = utc_now_iso()
    event_iso = normalize_iso_utc(event_time_at, "event_time_at") if event_time_at else now_iso
    case_id = "case-" + hashlib.sha256(f"{clean_id}|{valid_date}".encode("utf-8")).hexdigest()[:16]

    conn, resolved = _open_rw_research_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        trial = conn.execute("SELECT status FROM research_trials WHERE trial_id = ?", (clean_id,)).fetchone()
        if trial is None:
            raise ValidationError(f"Unknown trial_id: {clean_id!r}")
        if trial["status"] != "active":
            raise ValidationError(f"Cannot log case on non-active trial (status={trial['status']!r})")

        # A checkmark from the daily plan or an older Muse session cannot move an
        # existing observation between arms or renew its timestamp. Check under the write lock.
        if execution_status == "performed" and score_val is None:
            previous = conn.execute(
                "SELECT execution_status, planned_arm, outcome_score FROM research_trial_cases "
                "WHERE trial_id=? AND case_date=?", (clean_id, valid_date)
            ).fetchone()
            if previous and (previous["outcome_score"] is not None
                             or previous["planned_arm"] != planned_arm
                             or previous["execution_status"] not in ("planned", "performed")):
                raise ValidationError("За этот день уже есть отметка. Она сохранена без изменений.")

        if execution_status in ("planned", "skipped"):
            conn.execute(
                """
                INSERT INTO research_trial_cases (
                    case_id, trial_id, case_date, planned_arm, execution_status,
                    outcome_observed, outcome_score, outcome_note, confounders_note,
                    event_time_at, available_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?)
                ON CONFLICT(trial_id, case_date) DO UPDATE SET
                    planned_arm = excluded.planned_arm,
                    execution_status = excluded.execution_status,
                    outcome_observed = excluded.outcome_observed,
                    outcome_score = NULL,
                    outcome_note = excluded.outcome_note,
                    confounders_note = COALESCE(excluded.confounders_note, research_trial_cases.confounders_note),
                    available_at = excluded.available_at,
                    updated_at = excluded.updated_at
                """,
                (
                    case_id,
                    clean_id,
                    valid_date,
                    planned_arm,
                    execution_status,
                    outcome_observed,
                    clean_note,
                    clean_conf,
                    event_iso,
                    now_iso,
                    now_iso,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO research_trial_cases (
                    case_id, trial_id, case_date, planned_arm, execution_status,
                    outcome_observed, outcome_score, outcome_note, confounders_note,
                    event_time_at, available_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trial_id, case_date) DO UPDATE SET
                    planned_arm = excluded.planned_arm,
                    execution_status = excluded.execution_status,
                    outcome_observed = MAX(research_trial_cases.outcome_observed, excluded.outcome_observed),
                    outcome_score = COALESCE(excluded.outcome_score, research_trial_cases.outcome_score),
                    outcome_note = COALESCE(excluded.outcome_note, research_trial_cases.outcome_note),
                    confounders_note = COALESCE(excluded.confounders_note, research_trial_cases.confounders_note),
                    available_at = excluded.available_at,
                    updated_at = excluded.updated_at
                """,
                (
                    case_id,
                    clean_id,
                    valid_date,
                    planned_arm,
                    execution_status,
                    outcome_observed,
                    score_val,
                    clean_note,
                    clean_conf,
                    event_iso,
                    now_iso,
                    now_iso,
                ),
            )

        persisted = conn.execute(
            """
            SELECT case_id, trial_id, case_date, planned_arm, execution_status,
                   outcome_observed, outcome_score, event_time_at, available_at
            FROM research_trial_cases
            WHERE trial_id = ? AND case_date = ?
            """,
            (clean_id, valid_date),
        ).fetchone()
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)

    assert persisted is not None
    return {
        "ok": True,
        "case_id": str(persisted["case_id"]),
        "trial_id": str(persisted["trial_id"]),
        "case_date": str(persisted["case_date"]),
        "planned_arm": str(persisted["planned_arm"]),
        "execution_status": str(persisted["execution_status"]),
        "outcome_observed": bool(persisted["outcome_observed"]),
        "outcome_score": _safe_float(persisted["outcome_score"]),
        "event_time_at": str(persisted["event_time_at"]),
        "available_at": str(persisted["available_at"]),
        "not_a_diagnosis": True,
    }


def _count_ab_switches(arms: Sequence[str]) -> int:
    switches = 0
    prev: str | None = None
    for arm in arms:
        if prev is not None and arm != prev:
            switches += 1
        prev = arm
    return switches


def read_lab_annotations(live_db_path: Path | str) -> dict[str, Any]:
    """Optional owner-only editorial notes, scoped to this DB, never part of static assets."""
    db = validate_safe_health_db_path(live_db_path)
    if not db.is_file():
        return {}
    try:
        fd = os.open(str(db) + ".lab.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                return {}
            raw = stream.read(131073)
        data = json.loads(raw) if len(raw) <= 131072 else None
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) and data.get("schema") == 1 else {}


def _import_n1_statespace() -> Any | None:
    try:
        from yamir_core.n1_statespace import evaluate_n1_statespace
    except ImportError:
        core_pkg = Path(__file__).resolve().parent.parent / "packages" / "yamir-core"
        if core_pkg.is_dir() and str(core_pkg) not in sys.path:
            sys.path.insert(0, str(core_pkg))
        try:
            from yamir_core.n1_statespace import evaluate_n1_statespace
        except ImportError:
            return None
    return evaluate_n1_statespace


def review_research_trial(live_db_path: Path | str, *, trial_id: str) -> dict[str, Any]:
    """Read-only honest R-01Q review with ABAB confidence cap (`C1`..`C3`) and typed verdict."""
    clean_id = _validate_id(trial_id, field="trial_id")
    conn = _open_ro_research_db(live_db_path)
    if conn is None:
        raise ValidationError("Research database does not exist yet")
    try:
        if not _table_exists(conn, "research_trials"):
            raise ValidationError(f"Unknown trial_id: {clean_id!r}")
        trial = conn.execute("SELECT * FROM research_trials WHERE trial_id = ?", (clean_id,)).fetchone()
        if trial is None:
            raise ValidationError(f"Unknown trial_id: {clean_id!r}")
        cases = (
            conn.execute(
                "SELECT * FROM research_trial_cases WHERE trial_id = ? ORDER BY case_date ASC",
                (clean_id,),
            ).fetchall()
            if _table_exists(conn, "research_trial_cases")
            else []
        )
        lit_rows = (
            conn.execute(
                "SELECT citation_id, external_id, title, design_label, external_evidence_level, applicability, limitations "
                "FROM research_literature WHERE trial_id = ? ORDER BY saved_at DESC LIMIT 10",
                (clean_id,),
            ).fetchall()
            if _table_exists(conn, "research_literature")
            else []
        )
    finally:
        conn.close()

    action_scores: list[float] = []
    comparison_scores: list[float] = []
    arm_sequence: list[str] = []
    skipped_count = 0
    planned_only_count = 0
    not_comparable_count = 0
    missing_outcome_count = 0
    # Never infer the provenance of a score from its value alone. A later owner edit
    # invalidates the exclusion, even if the owner expressly chooses the same score.
    unverified = read_lab_annotations(live_db_path).get("unverified_fours")
    if not isinstance(unverified, dict):
        unverified = {}

    ss_cases: list[dict[str, Any]] = []
    for c in cases:
        status = str(c["execution_status"])
        arm = str(c["planned_arm"])
        score = _safe_float(c["outcome_score"])
        if score == 4 and unverified.get(c["case_id"]) == c["updated_at"]:
            score = None
        ss_cases.append(
            {
                "case_date": str(c["case_date"]),
                "planned_arm": arm,
                "execution_status": status,
                "outcome_score": score,
            }
        )
        if status == "skipped":
            skipped_count += 1
            continue
        if status == "planned":
            planned_only_count += 1
            continue
        if status in ("not_comparable", "partial"):
            # Symmetric across both arms: partial adherence is counted separately, never polluting clean A vs B
            not_comparable_count += 1
            continue
        if score is None:
            missing_outcome_count += 1
            continue
        if arm == "action" and status == "performed":
            action_scores.append(score)
            arm_sequence.append("action")
        elif arm == "comparison" and status == "performed":
            comparison_scores.append(score)
            arm_sequence.append("comparison")
        else:
            not_comparable_count += 1

    eligible_scored = len(action_scores) + len(comparison_scores)
    switches = _count_ab_switches(arm_sequence)
    min_eligible = int(trial["min_eligible_cases"])
    min_arm = int(trial["min_per_arm"])

    median_action = round(float(median(action_scores)), 2) if action_scores else None
    median_comparison = round(float(median(comparison_scores)), 2) if comparison_scores else None
    delta = (
        round(median_action - median_comparison, 2)
        if median_action is not None and median_comparison is not None
        else None
    )

    personal_confidence = "C1"
    next_move_kind = "silence"
    if trial["status"] == "stopped_by_owner":
        verdict = "stopped_by_owner"
        summary_ru = "Исследование закрыто владельцем без вывода — это нормальный исход по правилу остановки."
    elif not_comparable_count > eligible_scored and eligible_scored > 0:
        verdict = "not_comparable"
        summary_ru = "Слишком много несопоставимых случаев; условия дней заметно различались."
        next_move_kind = "principle"
    elif eligible_scored < min_eligible or len(action_scores) < min_arm or len(comparison_scores) < min_arm:
        verdict = "insufficient"
        summary_ru = (
            f"Пока недостаточно сопоставимых случаев с исходом "
            f"(действие: {len(action_scores)}/{min_arm}, сравнение: {len(comparison_scores)}/{min_arm}, "
            f"всего: {eligible_scored}/{min_eligible}). Вывод делать рано."
        )
        next_move_kind = "silence" if len(cases) == 0 else "principle"
    elif delta is not None and abs(delta) < 0.5:
        verdict = "no_clear_difference"
        personal_confidence = "C2"
        summary_ru = (
            f"Устойчивого различия пока не видно (медиана с действием {median_action} "
            f"против сравнения {median_comparison}, разница {delta:+.2f})."
        )
        next_move_kind = "principle"
    else:
        verdict = "tentative_difference"
        if len(action_scores) >= 5 and len(comparison_scores) >= 5 and switches >= 2:
            personal_confidence = "C3"
        else:
            personal_confidence = "C2"
        direction = "выше" if (delta or 0.0) > 0 else "ниже"
        summary_ru = (
            f"Заметно предварительное различие ({personal_confidence}): медиана исхода с действием "
            f"({median_action}) {direction}, чем в сравнении ({median_comparison}, {delta:+.2f}). "
            f"Это не доказательство причинности — стоит решить, продолжать ли эксперимент или изменить план."
        )
        next_move_kind = "challenge"

    ss_fn = _import_n1_statespace()
    state_space_res = (
        ss_fn(ss_cases, min_eligible_cases=min_eligible, min_per_arm=min_arm)
        if ss_fn is not None
        else None
    )
    if state_space_res is not None and trial["status"] == "stopped_by_owner":
        state_space_res = {
            **state_space_res,
            "verdict": "stopped_by_owner",
            "suppressed_by_owner_stop": True,
        }

    return {
        "contract_id": RESEARCH_CONTRACT_ID,
        "trial_id": clean_id,
        "status": trial["status"],
        "question": trial["question"],
        "planned_action": trial["planned_action"],
        "comparison_condition": trial["comparison_condition"],
        "primary_outcome_definition": trial["primary_outcome_definition"],
        "counts": {
            "total_cases_logged": len(cases),
            "eligible_scored_cases": eligible_scored,
            "action_scored": len(action_scores),
            "comparison_scored": len(comparison_scores),
            "ab_switches": switches,
            "skipped_count": skipped_count,
            "planned_only_count": planned_only_count,
            "not_comparable_count": not_comparable_count,
            "missing_outcome_count": missing_outcome_count,
        },
        "thresholds": {
            "min_eligible_cases": min_eligible,
            "min_per_arm": min_arm,
            "duration_days": int(trial["duration_days"]),
        },
        "metrics": {
            "median_action": median_action,
            "median_comparison": median_comparison,
            "delta_action_minus_comparison": delta,
        },
        "verdict": verdict,
        "personal_evidence_level": personal_confidence,
        "state_space": state_space_res,
        "external_literature_count": len(lit_rows),
        "external_literature": [dict(r) for r in lit_rows],
        "summary_ru": summary_ru,
        "next_move_kind": next_move_kind,
        "owner_choices": ["continue", "adjust_plan", "complete", "stop_without_conclusion"],
        "not_a_diagnosis": True,
        "caveats": [
            "План, выполненное действие и наблюдаемый исход учитываются раздельно; пропуск никогда не равен нулю.",
            "Личная N-of-1 проверка ограничена уровнем C1–C3 и не доказывает универсальную причинность.",
            EXTERNAL_EVIDENCE_DISCLAIMER,
        ],
    }


def record_decision(
    live_db_path: Path | str,
    *,
    decision_date: str,
    decision_text: str,
    options_considered: Sequence[str],
    expected_outcome: str,
    review_after_date: str | None = None,
    trial_id: str | None = None,
    decision_id: str | None = None,
) -> dict[str, Any]:
    """Record a decision-memory entry (expected outcome before knowing actual result)."""
    valid_date = validate_civil_date_str(decision_date).isoformat()
    clean_dec = _clean_text(decision_text, field="decision_text", max_len=500)
    clean_exp = _clean_text(expected_outcome, field="expected_outcome", max_len=500)
    valid_review = validate_civil_date_str(review_after_date).isoformat() if review_after_date else None
    clean_trial = _validate_id(trial_id, field="trial_id") if trial_id is not None else None

    if isinstance(options_considered, (str, bytes)) or not isinstance(options_considered, Sequence) or len(options_considered) == 0:
        raise ValidationError("options_considered must be a non-empty list of strings")
    clean_options = [_clean_text(o, field="option", max_len=200) for o in list(options_considered)[:10]]

    # Red-flag short-circuit across all free-text fields before writing
    red_flags = detect_text_red_flags(" ".join([clean_dec, clean_exp, *clean_options]))
    if red_flags:
        return {
            "ok": False,
            "red_flag": True,
            "red_flags": red_flags,
            "red_flag_guidance": RED_FLAG_GUIDANCE,
            "not_a_diagnosis": True,
        }

    now_iso = utc_now_iso()
    eff_id = (
        _validate_id(decision_id, field="decision_id")
        if decision_id is not None
        else "dec-" + hashlib.sha256(f"{valid_date}|{clean_dec}|{now_iso}".encode("utf-8")).hexdigest()[:12]
    )

    conn, resolved = _open_rw_research_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        dup = conn.execute(
            "SELECT 1 FROM research_decisions WHERE decision_id = ?",
            (eff_id,),
        ).fetchone()
        if dup is not None:
            raise ValidationError(f"decision_id already exists: {eff_id!r}")
        if clean_trial is not None:
            exists = conn.execute("SELECT 1 FROM research_trials WHERE trial_id = ?", (clean_trial,)).fetchone()
            if exists is None:
                raise ValidationError(f"Unknown trial_id: {clean_trial!r}")
        conn.execute(
            """
            INSERT INTO research_decisions (
                decision_id, trial_id, decision_date, decision_text,
                options_considered_json, expected_outcome, review_after_date,
                outcome_status, actual_outcome, reflection, created_at, reviewed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', NULL, NULL, ?, NULL)
            """,
            (
                eff_id,
                clean_trial,
                valid_date,
                clean_dec,
                json.dumps(clean_options, ensure_ascii=False),
                clean_exp,
                valid_review,
                now_iso,
            ),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)

    return {
        "ok": True,
        "decision_id": eff_id,
        "decision_date": valid_date,
        "outcome_status": "pending",
        "review_after_date": valid_review,
        "created_at": now_iso,
        "caveat": COUNTERFACTUAL_DISCLAIMER,
    }


def resolve_decision(
    live_db_path: Path | str,
    *,
    decision_id: str,
    outcome_status: str,
    actual_outcome: str,
    reflection: str | None = None,
) -> dict[str, Any]:
    """Close a decision-memory entry with observed actual outcome and reflection."""
    clean_id = _validate_id(decision_id, field="decision_id")
    if outcome_status not in ("matched", "partial", "unexpected", "unknown"):
        raise ValidationError("outcome_status must be one of ('matched', 'partial', 'unexpected', 'unknown')")
    clean_actual = _clean_text(actual_outcome, field="actual_outcome", max_len=1000)
    clean_refl = _clean_optional_text(reflection, field="reflection", max_len=1000)

    red_flags = detect_text_red_flags(f"{clean_actual} {clean_refl or ''}")
    if red_flags:
        return {
            "ok": False,
            "red_flag": True,
            "red_flags": red_flags,
            "red_flag_guidance": RED_FLAG_GUIDANCE,
            "not_a_diagnosis": True,
        }

    now_iso = utc_now_iso()
    conn, resolved = _open_rw_research_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            """
            UPDATE research_decisions
            SET outcome_status = ?, actual_outcome = ?, reflection = ?, reviewed_at = ?
            WHERE decision_id = ?
            """,
            (outcome_status, clean_actual, clean_refl, now_iso, clean_id),
        )
        if cur.rowcount == 0:
            raise ValidationError(f"Unknown decision_id: {clean_id!r}")
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)

    return {
        "ok": True,
        "decision_id": clean_id,
        "outcome_status": outcome_status,
        "reviewed_at": now_iso,
        "caveat": COUNTERFACTUAL_DISCLAIMER,
    }


def get_research_overview(
    live_db_path: Path | str | None,
    *,
    target_date: str,
) -> dict[str, Any]:
    """Strictly read-only overview of active R-01Q trials, recent literature, and pending decisions."""
    ref_date = validate_civil_date_str(target_date).isoformat()
    conn = _open_ro_research_db(live_db_path)
    if conn is None:
        return {
            "contract_id": RESEARCH_CONTRACT_ID,
            "target_date": ref_date,
            "generated_at": utc_now_iso(),
            "active_trials": [],
            "recent_decisions": [],
            "recent_literature": [],
            "not_a_diagnosis": True,
            "caveats": [
                "Личные исследования ещё не запущены — можно начать с одного простого вопроса без ожидания 30-дневной нормы.",
                COUNTERFACTUAL_DISCLAIMER,
            ],
        }

    active_trials: list[dict[str, Any]] = []
    recent_decisions: list[dict[str, Any]] = []
    recent_literature: list[dict[str, Any]] = []
    try:
        if _table_exists(conn, "research_trials"):
            trial_rows = conn.execute(
                "SELECT * FROM research_trials WHERE status = 'active' ORDER BY created_at DESC LIMIT 5"
            ).fetchall()
            for tr in trial_rows:
                t_id = str(tr["trial_id"])
                today_case = (
                    conn.execute(
                        "SELECT execution_status, planned_arm, outcome_observed, outcome_score "
                        "FROM research_trial_cases WHERE trial_id = ? AND case_date = ?",
                        (t_id, ref_date),
                    ).fetchone()
                    if _table_exists(conn, "research_trial_cases")
                    else None
                )
                case_count = (
                    int(
                        conn.execute(
                            "SELECT COUNT(*) FROM research_trial_cases WHERE trial_id = ?",
                            (t_id,),
                        ).fetchone()[0]
                    )
                    if _table_exists(conn, "research_trial_cases")
                    else 0
                )
                active_trials.append(
                    {
                        "trial_id": t_id,
                        "question": tr["question"],
                        "planned_action": tr["planned_action"],
                        "comparison_condition": tr["comparison_condition"],
                        "primary_outcome_definition": tr["primary_outcome_definition"],
                        "duration_days": int(tr["duration_days"]),
                        "cases_logged": case_count,
                        "today_logged": today_case is not None,
                        "today_status": dict(today_case) if today_case is not None else None,
                    }
                )

        if _table_exists(conn, "research_decisions"):
            dec_rows = conn.execute(
                """
                SELECT decision_id, trial_id, decision_date, decision_text,
                       expected_outcome, review_after_date, outcome_status, actual_outcome
                FROM research_decisions
                ORDER BY CASE WHEN outcome_status = 'pending' THEN 0 ELSE 1 END, created_at DESC
                LIMIT 5
                """
            ).fetchall()
            recent_decisions = [dict(r) for r in dec_rows]

        if _table_exists(conn, "research_literature"):
            lit_rows = conn.execute(
                """
                SELECT citation_id, trial_id, external_id, title, journal, pub_year,
                       design_label, external_evidence_level, applicability, limitations, url
                FROM research_literature
                ORDER BY saved_at DESC
                LIMIT 5
                """
            ).fetchall()
            recent_literature = [dict(r) for r in lit_rows]
    finally:
        conn.close()

    return {
        "contract_id": RESEARCH_CONTRACT_ID,
        "target_date": ref_date,
        "generated_at": utc_now_iso(),
        "active_trials": active_trials,
        "recent_decisions": recent_decisions,
        "recent_literature": recent_literature,
        "not_a_diagnosis": True,
        "caveats": [
            "Ямир разделяет план, выполненное действие и исход; пропуск никогда не считается нулём.",
            EXTERNAL_EVIDENCE_DISCLAIMER,
            COUNTERFACTUAL_DISCLAIMER,
        ],
    }
