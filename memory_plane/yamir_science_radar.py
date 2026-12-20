"""Pure stdlib Yamir Scientific Radar: zero-LLM discovery of verified science (C3-C4) vs emerging pilots (C2).

Design & safety invariants (ADR-009, Wave 3):
- Strictly Python stdlib (`no_agent`, 0 LLM tokens).
- Outbound HTTP uses strict host allowlist (`www.ebi.ac.uk`, `api.biorxiv.org`, `api.openalex.org`),
  `_NoRedirect`, explicit timeout, and `1 MiB` bounded response cap.
- All external titles, abstracts, journals, and URLs are treated as untrusted external content:
  HTML/script tags, control/bidi chars, and markdown injections are stripped/escaped before persistence
  and digest rendering.
- Honest two-bucket epistemic classification:
  - `verified_science` (`C3`-`C4`): peer-reviewed systematic reviews, meta-analyses, RCTs, and large cohorts.
  - `emerging_pilot` (`C2`): preprints (bioRxiv/medRxiv/etc.), pilot/feasibility studies, mechanistic/early signals.
- Never diagnoses or prescribes (`not_a_diagnosis=True`, includes `EXTERNAL_EVIDENCE_DISCLAIMER`).
- Persists deduplicated items in `health_live.db` (`science_radar_items`, WAL mode, `BEGIN IMMEDIATE`, `0600`)
  and tracks `digest_sent_at` so items are not repeated across digests.
- Generates Russian Markdown digests written atomically as `0600` (`0700` dirs) and returns content-clean
  metadata-only summaries suitable for stdout/journald.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import html
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from typing import Any, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .muse_tracker import _ensure_private_dir
from .types import ValidationError, utc_now_iso
from .yamir_activity import log_yamir_activity
from .yamir_probe import validate_safe_health_db_path
from .yamir_research import EXTERNAL_EVIDENCE_DISCLAIMER

MAX_HTTP_RESPONSE_BYTES = 1024 * 1024  # 1 MiB response cap
MAX_RESULTS_PER_SOURCE = 20
DEFAULT_LOOKBACK_DAYS = 14
MAX_TOPICS = 20
MAX_OPENALEX_ABSTRACT_POSITIONS = 2000
MAX_ABSTRACT_CHARS = 16_000
PREVIEW_CHARS = 500

BUCKET_VERIFIED_SCIENCE = "verified_science"
BUCKET_EMERGING_PILOT = "emerging_pilot"

ALLOWED_RADAR_HOSTS: frozenset[str] = frozenset(
    {
        "www.ebi.ac.uk",
        "eutils.ncbi.nlm.nih.gov",
        "api.biorxiv.org",
        "api.openalex.org",
    }
)

DEFAULT_RADAR_TOPICS: tuple[str, ...] = (
    "sleep architecture heart rate variability",
    "circadian light exposure melatonin sleep",
    "indoor CO2 cognitive performance sleep",
    "wearable EEG sleep staging",
    "autonomic recovery HRV stress",
)

_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "into",
        "over",
        "under",
        "study",
        "effect",
        "effects",
        "using",
        "human",
        "adults",
        "of",
        "in",
        "on",
        "to",
        "at",
        "by",
        "or",
        "as",
        "an",
        "a",
    }
)

_SCRIPT_STYLE_RE = re.compile(
    r"<(?:script|style)[^>]*>.*?</(?:script|style)>",
    re.IGNORECASE | re.DOTALL,
)
# A comparison such as "p < 0.05 ... score > 2" is scientific text.
# Only a markup opener can begin a tag, including the prompt's boundary tags.
_HTML_TAG_RE = re.compile(r"<(?:/?[A-Za-z]|[!?])[^<>]*>")
_CTRL_AND_BIDI_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]"
)
_WS_RE = re.compile(r"\s+")
_TOKEN_RE = re.compile(r"[a-z0-9]{2,}", re.IGNORECASE)
_SAFE_EXT_ID_RE = re.compile(r"[^A-Za-z0-9:._/-]+")
_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_ISO_DATE_PREFIX_RE = re.compile(r"^([0-9]{4}-[0-9]{2}-[0-9]{2})")

_PREPRINT_JOURNAL_MARKERS: tuple[str, ...] = (
    "biorxiv",
    "medrxiv",
    "arxiv",
    "research square",
    "ssrn",
    "preprints.org",
    "authorea",
    "osf preprints",
    "psyarxiv",
    "chemrxiv",
)

_PILOT_OR_EARLY_MARKERS: tuple[str, ...] = (
    "pilot study",
    "pilot trial",
    "pilot randomized",
    "pilot randomised",
    "feasibility study",
    "feasibility trial",
    "feasibility",
    "preliminary study",
    "preliminary findings",
    "preliminary",
    "proof-of-concept",
    "proof of concept",
    "case report",
    "case series",
    "study protocol",
    "trial protocol",
    "editorial",
    "commentary",
    "letter to the editor",
    "erratum",
    "corrigendum",
    "retracted",
    "in vitro",
    "in mice",
    "mouse model",
    "murine",
    "rat model",
    "rodent",
    "animal model",
    "zebrafish",
    "drosophila",
)

_META_REVIEW_MARKERS: tuple[str, ...] = (
    "systematic review",
    "meta-analysis",
    "meta analysis",
    "cochrane",
    "umbrella review",
)

_RCT_MARKERS: tuple[str, ...] = (
    "randomized controlled trial",
    "randomised controlled trial",
    "randomized clinical trial",
    "randomised clinical trial",
    "randomized trial",
    "randomised trial",
    "crossover trial",
    "double-blind placebo-controlled",
)

_COHORT_MARKERS: tuple[str, ...] = (
    "prospective cohort",
    "cohort study",
    "birth cohort",
    "population-based cohort",
    "population-based study",
    "longitudinal cohort",
    "longitudinal study",
    "uk biobank",
    "biobank cohort",
    "multicenter cohort",
    "multi-center cohort",
    "cohort",
    "clinical trial",
)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_CGNAT_NET = ipaddress.IPv4Network((0x64400000, 10))


def _is_non_global_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _is_non_global_ip(ip.ipv4_mapped)
    if isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT_NET:
        return True
    return (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_radar_url(raw_url: str) -> str:
    """Enforce HTTPS-only strict host allowlist for outbound scientific radar calls."""
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ValidationError("Radar URL must be a non-empty string")
    cleaned = raw_url.strip()
    if any(ord(c) <= 32 or ord(c) >= 127 for c in cleaned):
        raise ValidationError("Radar URL must contain printable ASCII characters only")
    if "\\" in cleaned:
        raise ValidationError("Radar URL must not contain backslashes")
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValidationError("Radar URL must use HTTPS with an explicit host")
    if parsed.username or parsed.password or parsed.fragment:
        raise ValidationError("Radar URL must not contain userinfo or fragments")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValidationError("Radar URL contains an invalid port") from exc
    if port not in (None, 443):
        raise ValidationError(f"Radar URL port must be 443 (default HTTPS), got {port!r}")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_RADAR_HOSTS:
        raise ValidationError(f"Host is not in ALLOWED_RADAR_HOSTS: {host!r}")
    return cleaned


def sanitize_external_text(raw: Any, *, max_len: int = 300) -> str:
    """Strip HTML/scripts, control/bidi characters, and newlines from untrusted external text."""
    if not isinstance(raw, str):
        return ""
    text = raw
    for _ in range(2):
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    text = _CTRL_AND_BIDI_RE.sub("", text)
    text = _SCRIPT_STYLE_RE.sub(" ", text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = text.replace("`", "").replace("|", "/")
    text = _WS_RE.sub(" ", text).strip()
    if max_len > 0 and len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text


def _escape_markdown_inline(text: str) -> str:
    """Neutralize markdown link/HTML metacharacters when rendering untrusted external text."""
    safe = sanitize_external_text(text, max_len=len(text) + 10)
    safe = (
        safe.replace("\\", "")
        .replace("[", "(")
        .replace("]", ")")
        .replace("<", "")
        .replace(">", "")
    )
    return safe


def _sanitize_paper_url(raw_url: Any) -> str | None:
    if not isinstance(raw_url, str):
        return None
    cleaned = _CTRL_AND_BIDI_RE.sub("", raw_url).strip()
    if not cleaned or len(cleaned) > 300:
        return None
    if any(c.isspace() or c in "<>()\"'`" for c in cleaned):
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or not parsed.hostname:
        return None
    if parsed.username or parsed.password:
        return None
    try:
        _ = parsed.port
    except ValueError:
        return None
    host = parsed.hostname.lower().rstrip(".")
    host_bare = host.strip("[]")
    if (
        not host_bare
        or host_bare == "localhost"
        or host_bare.endswith(".localhost")
        or host_bare.endswith(".local")
        or host_bare.endswith(".internal")
        or "%" in host_bare
    ):
        return None
    try:
        ip = ipaddress.ip_address(host_bare.split("%", 1)[0])
    except ValueError:
        ip = None
    if ip is not None and _is_non_global_ip(ip):
        return None
    return cleaned


def _normalize_doi(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = _CTRL_AND_BIDI_RE.sub("", raw).strip()
    if not cleaned:
        return None
    cleaned = _DOI_PREFIX_RE.sub("", cleaned).strip().rstrip(".").lower()
    if not cleaned.startswith("10.") or "/" not in cleaned or any(c.isspace() for c in cleaned):
        return None
    if len(cleaned) > 180:
        return None
    return cleaned


def _normalize_pmid(raw: Any) -> str | None:
    if raw is None or isinstance(raw, bool):
        return None
    cleaned = _CTRL_AND_BIDI_RE.sub("", str(raw)).strip()
    if cleaned.isdigit() and 1 <= len(cleaned) <= 20:
        return cleaned
    return None


def _canonical_external_id(
    *,
    source_db: str,
    pmid: str | None,
    doi: str | None,
    fallback_id: str | None,
    title: str,
) -> str:
    if doi:
        raw = f"DOI:{doi}"
    elif pmid:
        raw = f"PMID:{pmid}"
    elif fallback_id and fallback_id.strip():
        clean_fb = _CTRL_AND_BIDI_RE.sub("", fallback_id).strip()
        raw = f"{source_db.upper()}:{clean_fb}"
    else:
        digest = hashlib.sha256(title.lower().encode("utf-8")).hexdigest()[:24]
        raw = f"HASH:{digest}"
    safe = _SAFE_EXT_ID_RE.sub("_", raw).strip("_")[:180]
    return safe or "EXT:unknown"


def _parse_pub_year(raw_year: Any, raw_date: Any = None) -> int | None:
    for candidate in (raw_year, raw_date):
        if candidate is None or isinstance(candidate, bool):
            continue
        text = str(candidate).strip()
        if len(text) >= 4 and text[:4].isdigit():
            yr = int(text[:4])
            if 1900 <= yr <= 2100:
                return yr
    return None


def _parse_iso_date_prefix(raw_date: Any) -> str | None:
    if not isinstance(raw_date, str):
        return None
    match = _ISO_DATE_PREFIX_RE.match(raw_date.strip())
    return match.group(1) if match else None


def _read_bounded_response(resp: Any, *, max_bytes: int = MAX_HTTP_RESPONSE_BYTES) -> bytes:
    try:
        raw = resp.read(max_bytes + 1)
    except TypeError:
        raw = resp.read()
    if len(raw) > max_bytes:
        raise ValueError("HTTP response exceeded maximum byte limit")
    return raw


def _fetch_json(
    url: str,
    *,
    opener: Any | None = None,
    timeout: float = 8.0,
    max_bytes: int = MAX_HTTP_RESPONSE_BYTES,
) -> tuple[bool, Any | None, str | None]:
    validated_url = validate_radar_url(url)
    req = Request(
        validated_url,
        headers={
            "Accept": "application/json",
            "User-Agent": "yamir-science-radar/1.0",
        },
        method="GET",
    )
    http_opener = opener if opener is not None else build_opener(_NoRedirect())
    try:
        with http_opener.open(req, timeout=timeout) as resp:
            status = int(getattr(resp, "status", 200))
            if status != 200:
                return False, None, f"http_{status}"
            raw_bytes = _read_bounded_response(resp, max_bytes=max_bytes)
            decoded = json.loads(raw_bytes.decode("utf-8"))
            return True, decoded, None
    except HTTPError as exc:
        return False, None, f"http_{exc.code}"
    except (
        URLError,
        http.client.HTTPException,
        TimeoutError,
        OSError,
        ValueError,
        RecursionError,
        json.JSONDecodeError,
        UnicodeDecodeError,
    ) as exc:
        return False, None, type(exc).__name__


def bounded_abstract(text: str, limit: int) -> str:
    """Keep the end (often Results/Conclusions) and mark an omitted middle."""
    if len(text) <= limit:
        return text
    head = limit // 3
    marker = " […] "
    return text[:head] + marker + text[-(limit - head - len(marker)):]


def _abstract_fields(raw: Any, source: str, *, incomplete: bool = False) -> dict[str, Any]:
    text = sanitize_external_text(raw, max_len=0)
    if not text:
        return {"abstract_excerpt": None, "abstract_original": None, "abstract_status": "missing",
                "abstract_source_db": None}
    truncated = incomplete or len(text) > MAX_ABSTRACT_CHARS
    return {"abstract_excerpt": sanitize_external_text(text, max_len=PREVIEW_CHARS),
            "abstract_original": bounded_abstract(text, MAX_ABSTRACT_CHARS),
            "abstract_status": "truncated" if truncated else "available",
            "abstract_source_db": sanitize_external_text(source, max_len=32)}


def _openalex_fields(inverted_index: Any, fallback_abstract: Any = None) -> dict[str, Any]:
    if isinstance(inverted_index, Mapping) and inverted_index:
        words: dict[int, str] = {}
        incomplete = False
        for word, positions in inverted_index.items():
            if not isinstance(word, str) or not isinstance(positions, list):
                incomplete = True
                continue
            for pos in positions:
                if (type(pos) is not int or not 0 <= pos < MAX_OPENALEX_ABSTRACT_POSITIONS
                        or pos in words or len(word) > 512):
                    incomplete = True
                    continue
                words[pos] = word
        if words:
            incomplete |= max(words) + 1 != len(words)
            if not incomplete or not isinstance(fallback_abstract, str) or not fallback_abstract.strip():
                return _abstract_fields(" ".join(words[k] for k in sorted(words)), "openalex",
                                        incomplete=incomplete)
    return _abstract_fields(fallback_abstract, "openalex")


def classify_radar_item(
    *,
    source_db: str,
    title: str,
    pub_types: Sequence[str] = (),
    journal: str | None = None,
    work_type: str | None = None,
) -> tuple[str, str, str, str]:
    """Classify a scientific item honestly into `verified_science` (C3-C4) or `emerging_pilot` (C2).

    Returns `(bucket, evidence_level, design_label, limitations)`.
    Strict rules:
    - Never scans abstract prose (prevents commentary/narrative over-grading).
    - Preprints (`biorxiv`, `preprint` types/venues) and pilot/feasibility/animal studies ALWAYS
      land in `emerging_pilot` (`C2`).
    """
    src_low = str(source_db or "").strip().lower()
    title_low = str(title or "").strip().lower()
    journal_low = str(journal or "").strip().lower()
    work_type_low = str(work_type or "").strip().lower()
    pub_types_low = " ".join(str(p).strip().lower() for p in pub_types if isinstance(p, str))
    combined = f"{pub_types_low} {work_type_low} {title_low}"

    # 1. Fail-closed preprint guard
    is_preprint = (
        src_low == "biorxiv"
        or "preprint" in work_type_low
        or "preprint" in pub_types_low
        or any(marker in journal_low for marker in _PREPRINT_JOURNAL_MARKERS)
    )
    if is_preprint:
        return (
            BUCKET_EMERGING_PILOT,
            "C2",
            "preprint",
            "Препринт без рецензирования (peer review): рассматривать только как ранний сигнал или идею для наблюдения.",
        )

    # 2. Fail-closed pilot / small / commentary / animal guard
    if any(marker in combined for marker in _PILOT_OR_EARLY_MARKERS):
        return (
            BUCKET_EMERGING_PILOT,
            "C2",
            "pilot_or_early_signal",
            "Пилотная, предварительная, доклиническая или обзорная работа: недостаточно для вывода, пригодно лишь для формулировки вопроса.",
        )

    # 3. Verified science (C3-C4): peer-reviewed reviews, RCTs, and cohorts
    if any(marker in combined for marker in _META_REVIEW_MARKERS):
        return (
            BUCKET_VERIFIED_SCIENCE,
            "C4",
            "systematic_review_or_meta",
            "Систематический обзор / метаанализ описывает популяционный эффект; индивидуальная применимость проверяется отдельно.",
        )

    if any(marker in combined for marker in _RCT_MARKERS):
        return (
            BUCKET_VERIFIED_SCIENCE,
            "C4",
            "randomized_controlled_trial",
            "Рандомизированное контролируемое испытание; важно сверить выборку, длительность и протокол с личным контекстом.",
        )

    if any(marker in combined for marker in _COHORT_MARKERS):
        return (
            BUCKET_VERIFIED_SCIENCE,
            "C3",
            "peer_reviewed_cohort",
            "Рецензируемое когортное/проспективное исследование: возможны неучтённые смешивающие факторы (confounders).",
        )

    # 4. Default: emerging pilot / early signal (C2)
    return (
        BUCKET_EMERGING_PILOT,
        "C2",
        "observational_or_early_signal",
        "Ранний наблюдательный, механистический или обзорный сигнал: подходит для гипотезы, но не для прямых выводов.",
    )


def _suggest_r01q_trial(title: str, topic: str, bucket: str) -> str | None:
    """Generate an optional, non-prescriptive R-01Q self-observation trial idea (0 LLM tokens)."""
    if bucket != BUCKET_VERIFIED_SCIENCE:
        return None
    text = f"{title} {topic}".lower()
    if any(k in text for k in ("co2", "ventilation", "indoor air", "air quality")):
        return (
            "Идея личного эксперимента R-01Q (опционально): 7–14 ночей сравнить проветривание спальни до CO₂ < 800 ppm "
            "против обычного режима, фиксируя выполнение и субъективную бодрость утром раздельно."
        )
    if any(k in text for k in ("circadian", "light", "melatonin", "blue light", "illuminance")):
        return (
            "Идея личного эксперимента R-01Q (опционально): 10–14 вечеров сравнить приглушённый тёплый свет после 21:00 "
            "против обычного освещения, раздельно отмечая выполнение и время засыпания / качество утра."
        )
    if any(k in text for k in ("hrv", "heart rate variability", "vagal", "breathing", "autonomic", "recovery")):
        return (
            "Идея личного эксперимента R-01Q (опционально): 10–14 дней сравнить короткую вечернюю паузу восстановления "
            "против обычного дня, оценивая утреннее самочувствие и тренд HRV без самодиагностики."
        )
    if any(k in text for k in ("sleep", "eeg", "slow wave", "insomnia", "bedtime", "napping")):
        return (
            "Идея личного эксперимента R-01Q (опционально): 7–14 ночей проверить одно стабильное изменение вечернего режима сна "
            "с явным условием сравнения и правом остановить эксперимент в любой момент."
        )
    return None


def _topic_keywords(topic: str) -> list[str]:
    tokens = [tok.lower() for tok in _TOKEN_RE.findall(topic)]
    filtered = [tok for tok in tokens if tok not in _STOPWORDS]
    return filtered or tokens


def fetch_pubmed_items(
    topic: str,
    *,
    max_results: int = 5,
    opener: Any | None = None,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Fetch peer-reviewed PubMed items via NCBI E-utilities (esearch + esummary, pure stdlib)."""
    clean_topic = sanitize_external_text(topic, max_len=200)
    if not clean_topic:
        raise ValidationError("topic must be a non-empty string")
    if isinstance(max_results, bool) or not isinstance(max_results, int):
        raise ValidationError("max_results must be an integer")
    limit = max(1, min(max_results, MAX_RESULTS_PER_SOURCE))

    search_params = urlencode(
        {
            "db": "pubmed",
            "term": clean_topic,
            "retmode": "json",
            "retmax": limit,
            "sort": "pub date",
        }
    )
    search_url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?{search_params}"
    ok, search_decoded, err = _fetch_json(search_url, opener=opener, timeout=timeout)
    if not ok:
        return {"ok": False, "source_db": "pubmed", "error": err, "items": []}

    id_list = (
        search_decoded.get("esearchresult", {}).get("idlist", [])
        if isinstance(search_decoded, Mapping) and isinstance(search_decoded.get("esearchresult"), Mapping)
        else []
    )
    pmids = [p for p in (_normalize_pmid(raw) for raw in (id_list if isinstance(id_list, list) else [])) if p][:limit]
    if not pmids:
        return {"ok": True, "source_db": "pubmed", "error": None, "items": []}

    summary_params = urlencode(
        {
            "db": "pubmed",
            "id": ",".join(pmids),
            "retmode": "json",
        }
    )
    summary_url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?{summary_params}"
    ok2, summary_decoded, err2 = _fetch_json(summary_url, opener=opener, timeout=timeout)
    if not ok2:
        return {"ok": False, "source_db": "pubmed", "error": err2, "items": []}

    result_map = summary_decoded.get("result") if isinstance(summary_decoded, Mapping) else None
    if not isinstance(result_map, Mapping):
        return {"ok": True, "source_db": "pubmed", "error": None, "items": []}

    items: list[dict[str, Any]] = []
    for pmid in pmids:
        entry = result_map.get(pmid)
        if not isinstance(entry, Mapping):
            continue
        title = sanitize_external_text(entry.get("title"), max_len=300)
        if not title:
            continue

        doi: str | None = None
        article_ids = entry.get("articleids")
        if isinstance(article_ids, list):
            for aid in article_ids:
                if isinstance(aid, Mapping) and str(aid.get("idtype") or "").lower() == "doi":
                    doi = _normalize_doi(aid.get("value"))
                    if doi:
                        break

        ext_id = _canonical_external_id(
            source_db="pubmed",
            pmid=pmid,
            doi=doi,
            fallback_id=pmid,
            title=title,
        )
        journal = sanitize_external_text(
            entry.get("fulljournalname") or entry.get("source") or "",
            max_len=120,
        ) or None
        raw_pubdate = str(entry.get("sortpubdate") or entry.get("pubdate") or "").replace("/", "-")
        pub_date = _parse_iso_date_prefix(raw_pubdate)
        pub_year = _parse_pub_year(entry.get("pubdate"), pub_date)

        pub_types: list[str] = []
        raw_pt = entry.get("pubtype")
        if isinstance(raw_pt, list):
            pub_types = [
                sanitize_external_text(p, max_len=80)
                for p in raw_pt
                if isinstance(p, str) and p.strip()
            ]

        bucket, ev_level, design_label, limitations = classify_radar_item(
            source_db="pubmed",
            title=title,
            pub_types=pub_types,
            journal=journal,
        )
        paper_url = _sanitize_paper_url(f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/")

        items.append(
            {
                "external_id": ext_id,
                "doi": doi,
                "pmid": pmid,
                "source_db": "pubmed",
                "topic": clean_topic,
                "title": title,
                "journal": journal,
                "pub_year": pub_year,
                "published_date": pub_date,
                "cited_by_count": 0,
                "bucket": bucket,
                "design_label": design_label,
                "evidence_level": ev_level,
                "limitations": limitations,
                **_abstract_fields(None, "pubmed"),
                "url": paper_url,
                "trial_suggestion": _suggest_r01q_trial(title, clean_topic, bucket),
                "not_a_diagnosis": True,
                "untrusted_external_content": True,
            }
        )

    return {"ok": True, "source_db": "pubmed", "error": None, "items": items}


def fetch_europe_pmc_items(
    topic: str,
    *,
    max_results: int = 5,
    opener: Any | None = None,
    timeout: float = 8.0,
) -> dict[str, Any]:
    clean_topic = sanitize_external_text(topic, max_len=200)
    if not clean_topic:
        raise ValidationError("topic must be a non-empty string")
    if isinstance(max_results, bool) or not isinstance(max_results, int):
        raise ValidationError("max_results must be an integer")
    limit = max(1, min(max_results, MAX_RESULTS_PER_SOURCE))

    params = urlencode(
        {
            "query": clean_topic,
            "format": "json",
            "resultType": "core",
            "pageSize": limit,
            "sort": "P_PDATE_D desc",
        }
    )
    url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?{params}"
    ok, decoded, err = _fetch_json(url, opener=opener, timeout=timeout)
    if not ok:
        # Automatic fallback to fast NCBI PubMed E-utilities when Europe PMC times out / fails.
        pm_res = fetch_pubmed_items(clean_topic, max_results=limit, opener=opener, timeout=timeout)
        if pm_res.get("ok"):
            return {
                "ok": True,
                "source_db": "pubmed",
                "fallback_from": "europe_pmc",
                "error": None,
                "items": pm_res["items"],
            }
        return {"ok": False, "source_db": "europe_pmc", "error": err, "items": []}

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
        title = sanitize_external_text(entry.get("title"), max_len=300)
        if not title:
            continue
        pmid = _normalize_pmid(entry.get("pmid"))
        doi = _normalize_doi(entry.get("doi"))
        ext_id = _canonical_external_id(
            source_db="europe_pmc",
            pmid=pmid,
            doi=doi,
            fallback_id=str(entry.get("id") or ""),
            title=title,
        )

        journal_info = entry.get("journalInfo") if isinstance(entry.get("journalInfo"), Mapping) else {}
        journal_obj = journal_info.get("journal") if isinstance(journal_info.get("journal"), Mapping) else {}
        journal = sanitize_external_text(
            entry.get("journalTitle") or journal_obj.get("title") or "",
            max_len=120,
        ) or None

        pub_date = _parse_iso_date_prefix(entry.get("firstPublicationDate"))
        pub_year = _parse_pub_year(entry.get("pubYear"), pub_date)

        pub_type_raw = entry.get("pubTypeList")
        pub_types: list[str] = []
        if isinstance(pub_type_raw, Mapping) and isinstance(pub_type_raw.get("pubType"), list):
            pub_types = [
                sanitize_external_text(p, max_len=80)
                for p in pub_type_raw["pubType"]
                if isinstance(p, str) and p.strip()
            ]

        cited_by = 0
        try:
            raw_cited = entry.get("citedByCount")
            if raw_cited is not None and not isinstance(raw_cited, bool):
                cited_by = max(0, int(str(raw_cited).strip()))
        except (TypeError, ValueError):
            cited_by = 0

        abstract = _abstract_fields(entry.get("abstractText"), "europe_pmc")

        bucket, ev_level, design_label, limitations = classify_radar_item(
            source_db="europe_pmc",
            title=title,
            pub_types=pub_types,
            journal=journal,
        )

        paper_url: str | None = None
        if pmid:
            paper_url = _sanitize_paper_url(f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/")
        elif doi:
            paper_url = _sanitize_paper_url(f"https://doi.org/{doi}")

        items.append(
            {
                "external_id": ext_id,
                "doi": doi,
                "pmid": pmid,
                "source_db": "europe_pmc",
                "topic": clean_topic,
                "title": title,
                "journal": journal,
                "pub_year": pub_year,
                "published_date": pub_date,
                "cited_by_count": cited_by,
                "bucket": bucket,
                "design_label": design_label,
                "evidence_level": ev_level,
                "limitations": limitations,
                **abstract,
                "url": paper_url,
                "trial_suggestion": _suggest_r01q_trial(title, clean_topic, bucket),
                "not_a_diagnosis": True,
                "untrusted_external_content": True,
            }
        )

    return {"ok": True, "source_db": "europe_pmc", "error": None, "items": items}


def _extract_biorxiv_items_for_topic(
    collection: Sequence[Any],
    *,
    clean_topic: str,
    limit: int,
) -> list[dict[str, Any]]:
    keywords = _topic_keywords(clean_topic)
    scored: list[tuple[int, str, dict[str, Any]]] = []

    for entry in collection:
        if not isinstance(entry, Mapping):
            continue
        title = sanitize_external_text(entry.get("title"), max_len=300)
        if not title:
            continue
        abstract = _abstract_fields(entry.get("abstract"), "biorxiv")
        category = sanitize_external_text(entry.get("category") or "", max_len=80)
        haystack = f"{title} {abstract['abstract_excerpt'] or ''} {category}".lower()

        if keywords:
            matches = sum(1 for kw in keywords if kw in haystack)
            if matches == 0:
                continue
        else:
            matches = 1

        doi = _normalize_doi(entry.get("doi"))
        ext_id = _canonical_external_id(
            source_db="biorxiv",
            pmid=None,
            doi=doi,
            fallback_id=str(entry.get("doi") or ""),
            title=title,
        )
        pub_date = _parse_iso_date_prefix(entry.get("date"))
        pub_year = _parse_pub_year(None, pub_date)
        journal = f"bioRxiv ({category})" if category else "bioRxiv"

        bucket, ev_level, design_label, limitations = classify_radar_item(
            source_db="biorxiv",
            title=title,
            pub_types=("preprint",),
            journal=journal,
            work_type="preprint",
        )
        paper_url = _sanitize_paper_url(f"https://doi.org/{doi}") if doi else None

        scored.append(
            (
                matches,
                pub_date or "",
                {
                    "external_id": ext_id,
                    "doi": doi,
                    "pmid": None,
                    "source_db": "biorxiv",
                    "topic": clean_topic,
                    "title": title,
                    "journal": journal,
                    "pub_year": pub_year,
                    "published_date": pub_date,
                    "cited_by_count": 0,
                    "bucket": bucket,
                    "design_label": design_label,
                    "evidence_level": ev_level,
                    "limitations": limitations,
                    **abstract,
                    "url": paper_url,
                    "trial_suggestion": None,
                    "not_a_diagnosis": True,
                    "untrusted_external_content": True,
                },
            )
        )

    scored.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
    return [item for _, _, item in scored[:limit]]


def fetch_biorxiv_items(
    topic: str,
    *,
    max_results: int = 5,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    as_of_date: date | None = None,
    opener: Any | None = None,
    timeout: float = 8.0,
) -> dict[str, Any]:
    clean_topic = sanitize_external_text(topic, max_len=200)
    if not clean_topic:
        raise ValidationError("topic must be a non-empty string")
    limit = max(1, min(int(max_results), MAX_RESULTS_PER_SOURCE))
    days = max(1, min(int(lookback_days), 90))
    end_dt = as_of_date or datetime.now(timezone.utc).date()
    start_dt = end_dt - timedelta(days=days)

    url = f"https://api.biorxiv.org/details/biorxiv/{start_dt.isoformat()}/{end_dt.isoformat()}/0"
    ok, decoded, err = _fetch_json(url, opener=opener, timeout=timeout)
    if not ok:
        return {"ok": False, "source_db": "biorxiv", "error": err, "items": []}

    collection = decoded.get("collection", []) if isinstance(decoded, Mapping) else []
    if not isinstance(collection, list):
        collection = []

    items = _extract_biorxiv_items_for_topic(collection, clean_topic=clean_topic, limit=limit)
    return {"ok": True, "source_db": "biorxiv", "error": None, "items": items}


def fetch_openalex_items(
    topic: str,
    *,
    max_results: int = 5,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    as_of_date: date | None = None,
    opener: Any | None = None,
    timeout: float = 8.0,
) -> dict[str, Any]:
    clean_topic = sanitize_external_text(topic, max_len=200)
    if not clean_topic:
        raise ValidationError("topic must be a non-empty string")
    limit = max(1, min(int(max_results), MAX_RESULTS_PER_SOURCE))
    days = max(1, min(int(lookback_days), 365))
    end_dt = as_of_date or datetime.now(timezone.utc).date()
    start_dt = end_dt - timedelta(days=days)

    params = urlencode(
        {
            "search": clean_topic,
            "filter": f"from_publication_date:{start_dt.isoformat()}",
            "sort": "publication_date:desc",
            "per-page": limit,
        }
    )
    url = f"https://api.openalex.org/works?{params}"
    ok, decoded, err = _fetch_json(url, opener=opener, timeout=timeout)
    if not ok:
        return {"ok": False, "source_db": "openalex", "error": err, "items": []}

    raw_results = decoded.get("results", []) if isinstance(decoded, Mapping) else []
    if not isinstance(raw_results, list):
        raw_results = []

    items: list[dict[str, Any]] = []
    for entry in raw_results[:limit]:
        if not isinstance(entry, Mapping):
            continue
        title = sanitize_external_text(entry.get("title") or entry.get("display_name"), max_len=300)
        if not title:
            continue

        ids_map = entry.get("ids") if isinstance(entry.get("ids"), Mapping) else {}
        doi = _normalize_doi(entry.get("doi") or ids_map.get("doi"))
        pmid_raw = ids_map.get("pmid")
        if isinstance(pmid_raw, str) and "/" in pmid_raw:
            pmid_raw = pmid_raw.rstrip("/").rsplit("/", 1)[-1]
        pmid = _normalize_pmid(pmid_raw)

        raw_oa_id = str(entry.get("id") or "")
        oa_short_id = raw_oa_id.rstrip("/").rsplit("/", 1)[-1] if raw_oa_id else ""
        ext_id = _canonical_external_id(
            source_db="openalex",
            pmid=pmid,
            doi=doi,
            fallback_id=oa_short_id,
            title=title,
        )

        primary_loc = entry.get("primary_location") if isinstance(entry.get("primary_location"), Mapping) else {}
        src_info = primary_loc.get("source") if isinstance(primary_loc.get("source"), Mapping) else {}
        journal = sanitize_external_text(src_info.get("display_name") or "", max_len=120) or None

        work_type = sanitize_external_text(entry.get("type") or "", max_len=60)
        pub_types: list[str] = [work_type] if work_type else []
        if str(src_info.get("type") or "").strip().lower() == "repository":
            pub_types.append("preprint")

        pub_date = _parse_iso_date_prefix(entry.get("publication_date"))
        pub_year = _parse_pub_year(entry.get("publication_year"), pub_date)

        cited_by = 0
        try:
            raw_cited = entry.get("cited_by_count")
            if raw_cited is not None and not isinstance(raw_cited, bool):
                cited_by = max(0, int(raw_cited))
        except (TypeError, ValueError):
            cited_by = 0

        abstract = _openalex_fields(
            entry.get("abstract_inverted_index"),
            fallback_abstract=entry.get("abstract"),
        )

        bucket, ev_level, design_label, limitations = classify_radar_item(
            source_db="openalex",
            title=title,
            pub_types=pub_types,
            journal=journal,
            work_type=work_type,
        )

        paper_url: str | None = None
        if doi:
            paper_url = _sanitize_paper_url(f"https://doi.org/{doi}")
        elif pmid:
            paper_url = _sanitize_paper_url(f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/")
        else:
            paper_url = _sanitize_paper_url(primary_loc.get("landing_page_url") or raw_oa_id)

        items.append(
            {
                "external_id": ext_id,
                "doi": doi,
                "pmid": pmid,
                "source_db": "openalex",
                "topic": clean_topic,
                "title": title,
                "journal": journal,
                "pub_year": pub_year,
                "published_date": pub_date,
                "cited_by_count": cited_by,
                "bucket": bucket,
                "design_label": design_label,
                "evidence_level": ev_level,
                "limitations": limitations,
                **abstract,
                "url": paper_url,
                "trial_suggestion": _suggest_r01q_trial(title, clean_topic, bucket),
                "not_a_diagnosis": True,
                "untrusted_external_content": True,
            }
        )

    return {"ok": True, "source_db": "openalex", "error": None, "items": items}


def _ensure_radar_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS science_radar_items (
            external_id TEXT PRIMARY KEY,
            doi TEXT,
            pmid TEXT,
            source_db TEXT NOT NULL,
            topic TEXT NOT NULL,
            title TEXT NOT NULL,
            journal TEXT,
            pub_year INTEGER,
            published_date TEXT,
            cited_by_count INTEGER NOT NULL DEFAULT 0,
            bucket TEXT NOT NULL,
            design_label TEXT NOT NULL,
            evidence_level TEXT NOT NULL,
            limitations TEXT NOT NULL,
            abstract_excerpt TEXT,
            url TEXT,
            trial_suggestion TEXT,
            not_a_diagnosis INTEGER NOT NULL DEFAULT 1,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            digest_sent_at TEXT,
            title_ru TEXT,
            summary_ru TEXT,
            digest_ru_json TEXT,
            translation_status TEXT NOT NULL DEFAULT 'pending',
            translated_at TEXT,
            translator_model TEXT,
            personal_digest_json TEXT,
            personal_digest_at TEXT,
            personal_digest_model TEXT
        )
        """
    )
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing_cols = {
            str(r[1]) for r in conn.execute("PRAGMA table_info(science_radar_items)").fetchall()
        }
        for col_name, col_ddl in (
            ("abstract_original", "TEXT"),
            ("abstract_status", "TEXT"),
            ("abstract_source_db", "TEXT"),
            ("title_ru", "TEXT"),
            ("summary_ru", "TEXT"),
            ("digest_ru_json", "TEXT"),
            ("translation_status", "TEXT NOT NULL DEFAULT 'pending'"),
            ("translated_at", "TEXT"),
            ("translator_model", "TEXT"),
            ("personal_digest_json", "TEXT"),
            ("personal_digest_at", "TEXT"),
            ("personal_digest_model", "TEXT"),
        ):
            if col_name not in existing_cols:
                try:
                    conn.execute(f"ALTER TABLE science_radar_items ADD COLUMN {col_name} {col_ddl}")
                except sqlite3.OperationalError as exc:
                    if "duplicate column name" not in str(exc).lower():
                        raise
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise

    conn.execute("CREATE INDEX IF NOT EXISTS idx_sri_doi ON science_radar_items(doi)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sri_pmid ON science_radar_items(pmid)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sri_unsent ON science_radar_items(digest_sent_at, bucket, first_seen_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sri_translation ON science_radar_items(translation_status, first_seen_at DESC)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS science_radar_runs (
            run_id TEXT PRIMARY KEY,
            started_at TEXT NOT NULL,
            finished_at TEXT NOT NULL,
            status TEXT NOT NULL,
            fetched_total INTEGER NOT NULL DEFAULT 0,
            inserted_new INTEGER NOT NULL DEFAULT 0,
            source_errors_json TEXT,
            next_scheduled_hint_ru TEXT
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_srr_finished ON science_radar_runs(finished_at DESC)"
    )


def _chmod_0600_best_effort(path: Path) -> None:
    for candidate in (path, Path(f"{path}-wal"), Path(f"{path}-shm")):
        try:
            if candidate.exists() and not candidate.is_symlink():
                os.chmod(candidate, 0o600)
        except OSError:
            pass


def _open_rw_radar_db(live_db_path: Path | str) -> tuple[sqlite3.Connection, Path]:
    raw_path = Path(str(live_db_path)).expanduser()
    if raw_path.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved = validate_safe_health_db_path(live_db_path)
    if resolved.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    _ensure_private_dir(resolved.parent)
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    _ensure_radar_schema(conn)
    return conn, resolved


def _load_existing_keys_ro(live_db_path: Path | str) -> tuple[set[str], set[str], set[str]]:
    raw = Path(live_db_path).expanduser()
    if raw.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved = validate_safe_health_db_path(live_db_path)
    if resolved.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    if not resolved.is_file():
        return set(), set(), set()
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    try:
        conn.execute("PRAGMA query_only=ON")
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='science_radar_items'"
        ).fetchone()
        if not exists:
            return set(), set(), set()
        ext_ids: set[str] = set()
        dois: set[str] = set()
        pmids: set[str] = set()
        for ext_id, doi, pmid in conn.execute(
            "SELECT external_id, doi, pmid FROM science_radar_items"
        ).fetchall():
            if ext_id:
                ext_ids.add(str(ext_id))
            if doi:
                dois.add(str(doi))
            if pmid:
                pmids.add(str(pmid))
        return ext_ids, dois, pmids
    finally:
        conn.close()


def _normalized_abstract(item: Mapping[str, Any]) -> dict[str, Any]:
    fields = _abstract_fields(item.get("abstract_original"),
                              item.get("abstract_source_db") or item.get("source_db") or "",
                              incomplete=item.get("abstract_status") == "truncated")
    if not fields["abstract_original"] and item.get("abstract_excerpt"):
        fields["abstract_excerpt"] = sanitize_external_text(item["abstract_excerpt"], max_len=PREVIEW_CHARS) or None
        if fields["abstract_excerpt"]:
            fields["abstract_status"] = "excerpt_only"
    return fields


def _abstract_rank(item: Mapping[str, Any]) -> tuple[int, int]:
    text = item.get("abstract_original")
    return (2 if item.get("abstract_status") == "available" else 1, len(text)) if text else (
        0, len(item.get("abstract_excerpt") or ""))


def _compatible_paper_ids(*papers: Mapping[str, Any]) -> bool:
    return all(len({p[k] for p in papers if p.get(k)}) <= 1 for k in ("doi", "pmid"))


def _deduplicate_batch(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    # A later result can join two earlier results (one DOI-only and one PMID-only).
    seen: dict[tuple[str, str], int] = {}
    aliases: dict[int, set[tuple[str, str]]] = {}
    unique: dict[int, dict[str, Any]] = {}
    for i, raw in enumerate(items):
        if not str(raw.get("external_id") or "").strip():
            continue
        candidate = {**raw, **_normalized_abstract(raw), "doi": _normalize_doi(raw.get("doi")),
                     "pmid": _normalize_pmid(raw.get("pmid"))}
        keys = {(k, str(candidate[k]).strip()) for k in ("external_id", "doi", "pmid") if candidate.get(k)}
        matches = sorted({seen[k] for k in keys if k in seen})
        if not matches:
            unique[i] = candidate
            aliases[i] = keys
            for key in keys:
                seen[key] = i
            continue
        first = matches[0]
        item = unique[first]
        if not _compatible_paper_ids(candidate, *(unique[j] for j in matches)):
            # Never transfer an abstract or alias across contradictory identifiers.
            continue
        others = [unique.pop(j) for j in matches[1:]]
        for other in others + [candidate]:
            for k in ("doi", "pmid"):
                item[k] = item[k] or other[k]
            if _abstract_rank(other) > _abstract_rank(item):
                for k in ("abstract_excerpt", "abstract_original", "abstract_status", "abstract_source_db"):
                    item[k] = other[k]
        for j in matches[1:]:
            keys.update(aliases.pop(j))
        aliases[first].update(keys)
        for key in keys:
            seen[key] = first
    return list(unique.values())


def get_radar_abstract_ro(live_db_path: Path | str, external_id: str) -> dict[str, Any] | None:
    """Single-paper local read. A legacy excerpt is never promoted to an original."""
    from .yamir_activity import validate_no_symlink_health_db_path
    resolved = validate_no_symlink_health_db_path(live_db_path)
    if not resolved.is_file():
        return None
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(science_radar_items)")}
        if not {"abstract_excerpt", "external_id"} <= cols:
            return None
        fields = [k for k in ("abstract_excerpt", "abstract_original", "abstract_status", "abstract_source_db",
                              "source_db", "url") if k in cols]
        row = conn.execute(f"SELECT {', '.join(fields)} FROM science_radar_items WHERE external_id = ?",
                           (external_id,)).fetchone()
        if row is None:
            return None
        data = dict(row)
        return {**_normalized_abstract(data), "url": _sanitize_paper_url(data.get("url"))}
    finally:
        conn.close()


def persist_radar_items(
    live_db_path: Path | str,
    items: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Persist deduplicated radar items into `science_radar_items` in `health_live.db`."""
    now_iso = utc_now_iso()
    deduped_batch = _deduplicate_batch(items)
    conn, resolved = _open_rw_radar_db(live_db_path)
    inserted = 0
    enriched = 0
    deduplicated = len(items) - len(deduped_batch)
    inserted_ids: list[str] = []

    try:
        conn.execute("BEGIN IMMEDIATE")
        for item in deduped_batch:
            ext_id = str(item["external_id"])
            doi = item.get("doi")
            pmid = item.get("pmid")

            matches = conn.execute(
                """
                SELECT external_id, doi, pmid, abstract_excerpt, abstract_original, abstract_status
                FROM science_radar_items
                WHERE external_id = ?
                   OR (? IS NOT NULL AND doi = ?)
                   OR (? IS NOT NULL AND pmid = ?)
                LIMIT 2
                """,
                (ext_id, doi, doi, pmid, pmid),
            ).fetchall()

            if matches:
                existing = dict(matches[0])
                if len(matches) > 1 or not _compatible_paper_ids(item, existing):
                    # Ambiguous legacy rows require a separate reconciliation.
                    deduplicated += 1
                    continue
                if _abstract_rank(item) > _abstract_rank(existing):
                    conn.execute(
                        """UPDATE science_radar_items
                           SET abstract_excerpt=?, abstract_original=?, abstract_status=?, abstract_source_db=?,
                               translation_status='pending'
                           WHERE external_id=?""",
                        (item["abstract_excerpt"], item["abstract_original"], item["abstract_status"],
                         item["abstract_source_db"], existing["external_id"]),
                    )
                    enriched += 1
                conn.execute(
                    """UPDATE science_radar_items SET last_seen_at = ?,
                       doi = COALESCE(NULLIF(doi, ''), ?), pmid = COALESCE(NULLIF(pmid, ''), ?)
                       WHERE external_id = ?""",
                    (now_iso, doi, pmid, existing["external_id"]),
                )
                deduplicated += 1
                continue

            conn.execute(
                """
                INSERT INTO science_radar_items (
                    external_id, doi, pmid, source_db, topic, title, journal,
                    pub_year, published_date, cited_by_count, bucket, design_label,
                    evidence_level, limitations, abstract_excerpt, abstract_original,
                    abstract_status, abstract_source_db, url, trial_suggestion,
                    not_a_diagnosis, first_seen_at, last_seen_at, digest_sent_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, NULL)
                """,
                (
                    ext_id,
                    doi,
                    pmid,
                    str(item.get("source_db") or "unknown")[:32],
                    sanitize_external_text(item.get("topic") or "", max_len=200),
                    sanitize_external_text(item.get("title") or "", max_len=300),
                    sanitize_external_text(item.get("journal") or "", max_len=120) or None,
                    item.get("pub_year"),
                    item.get("published_date"),
                    int(item.get("cited_by_count") or 0),
                    str(item.get("bucket") or BUCKET_EMERGING_PILOT),
                    str(item.get("design_label") or "observational_or_early_signal")[:64],
                    str(item.get("evidence_level") or "C2")[:8],
                    sanitize_external_text(item.get("limitations") or EXTERNAL_EVIDENCE_DISCLAIMER, max_len=400),
                    item["abstract_excerpt"], item["abstract_original"],
                    item["abstract_status"], item["abstract_source_db"],
                    _sanitize_paper_url(item.get("url")),
                    sanitize_external_text(item.get("trial_suggestion") or "", max_len=400) or None,
                    now_iso,
                    now_iso,
                ),
            )
            inserted += 1
            inserted_ids.append(ext_id)
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved)
        conn.close()
    _chmod_0600_best_effort(resolved)

    return {
        "ok": True,
        "inserted": inserted,
        "abstracts_enriched": enriched,
        "deduplicated": deduplicated,
        "inserted_ids": inserted_ids,
        "live_db": str(resolved),
    }


def _fetch_unsent_items(live_db_path: Path | str) -> list[dict[str, Any]]:
    raw = Path(live_db_path).expanduser()
    if raw.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved = validate_safe_health_db_path(live_db_path)
    if resolved.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    if not resolved.is_file():
        return []
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='science_radar_items'"
        ).fetchone()
        if not exists:
            return []
        rows = conn.execute(
            """
            SELECT external_id, doi, pmid, source_db, topic, title, journal,
                   pub_year, published_date, cited_by_count, bucket, design_label,
                   evidence_level, limitations, abstract_excerpt, url, trial_suggestion,
                   first_seen_at
            FROM science_radar_items
            WHERE digest_sent_at IS NULL
            ORDER BY
                CASE bucket WHEN 'verified_science' THEN 0 ELSE 1 END,
                CASE evidence_level WHEN 'C4' THEN 0 WHEN 'C3' THEN 1 ELSE 2 END,
                COALESCE(published_date, '') DESC,
                cited_by_count DESC,
                external_id ASC
            """
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def _mark_items_digest_sent(
    live_db_path: Path | str,
    external_ids: Sequence[str],
    *,
    sent_at: str,
) -> int:
    if not external_ids:
        return 0
    conn, resolved = _open_rw_radar_db(live_db_path)
    updated = 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        for ext_id in external_ids:
            cur = conn.execute(
                "UPDATE science_radar_items SET digest_sent_at = ? WHERE external_id = ? AND digest_sent_at IS NULL",
                (sent_at, ext_id),
            )
            updated += int(cur.rowcount or 0)
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved)
        conn.close()
    _chmod_0600_best_effort(resolved)
    return updated


def render_science_digest_markdown(
    items: Sequence[Mapping[str, Any]],
    *,
    generated_at: str | None = None,
    topics: Sequence[str] = (),
) -> str:
    """Render a Russian Markdown digest separated into Verified Science (C3-C4) and Emerging Pilots (C2)."""
    ts = generated_at or utc_now_iso()
    date_label = ts[:10]
    verified = [i for i in items if i.get("bucket") == BUCKET_VERIFIED_SCIENCE]
    emerging = [i for i in items if i.get("bucket") != BUCKET_VERIFIED_SCIENCE]

    lines: list[str] = [
        f"# Научный радар Ямира — дайджест ({date_label})",
        "",
        f"- Сформировано (UTC): `{ts}`",
        f"- Проверено наукой (C3–C4): **{len(verified)}**",
        f"- Новаторские пилоты (C2): **{len(emerging)}**",
    ]
    if topics:
        safe_topics = ", ".join(_escape_markdown_inline(str(t)) for t in topics)
        lines.append(f"- Темы сканирования: {safe_topics}")

    lines.extend(
        [
            "",
            f"> **Дисклеймер (`not_a_diagnosis: true`):** {EXTERNAL_EVIDENCE_DISCLAIMER}",
            "> **Граница недоверенного текста:** заголовки и выдержки ниже получены из внешних открытых научных API "
            "(Europe PMC, bioRxiv, OpenAlex); это справочные данные, а не медицинские назначения и не инструкции.",
            "",
            "## Проверено наукой (C3–C4)",
            "",
        ]
    )

    def _append_item_block(bucket_items: Sequence[Mapping[str, Any]], empty_msg: str) -> None:
        if not bucket_items:
            lines.append(f"_{empty_msg}_")
            lines.append("")
            return
        for idx, item in enumerate(bucket_items, start=1):
            safe_title = _escape_markdown_inline(str(item.get("title") or "Без заголовка"))
            ev_level = _escape_markdown_inline(str(item.get("evidence_level") or "C2"))
            src = _escape_markdown_inline(str(item.get("source_db") or "external"))
            journal = _escape_markdown_inline(str(item.get("journal") or "источник не указан"))
            pub_date = _escape_markdown_inline(
                str(item.get("published_date") or item.get("pub_year") or "дата не указана")
            )
            ext_id = _escape_markdown_inline(str(item.get("external_id") or ""))
            limitations = _escape_markdown_inline(str(item.get("limitations") or ""))
            excerpt = _escape_markdown_inline(str(item.get("abstract_excerpt") or ""))
            url = _sanitize_paper_url(item.get("url"))

            lines.append(f"### {idx}. [{ev_level}] «{safe_title}»")
            lines.append(f"- Источник: `{src}` · `{journal}` · `{pub_date}` · ID: `{ext_id}`")
            if url:
                lines.append(f"- Ссылка: {url}")
            if excerpt:
                lines.append(f"- Выдержка (внешний текст): «{excerpt}»")
            if limitations:
                lines.append(f"- Ограничения: {limitations}")
            lines.append("")

    _append_item_block(
        verified,
        "За этот цикл новых рецензируемых метаанализов, РКИ или крупных когорт (C3–C4) не найдено.",
    )

    lines.extend(
        [
            "## Новаторские пилоты (C2)",
            "",
        ]
    )
    _append_item_block(
        emerging,
        "За этот цикл новых препринтов или пилотных сигналов (C2) не найдено.",
    )

    trial_ideas: list[tuple[str, str]] = []
    seen_ideas: set[str] = set()
    for item in verified:
        idea = item.get("trial_suggestion")
        if isinstance(idea, str) and idea.strip() and idea not in seen_ideas:
            seen_ideas.add(idea)
            trial_ideas.append((_escape_markdown_inline(str(item.get("title") or "")), _escape_markdown_inline(idea)))

    if trial_ideas:
        lines.extend(
            [
                "## Опциональные идеи для личных экспериментов R-01Q",
                "",
                "_Ни одна идея ниже не является назначением. Если решишь проверять, фиксируй план, "
                "выполнение и исход раздельно (`planned != performed != outcome_observed`)._",
                "",
            ]
        )
        for title_ref, idea_text in trial_ideas:
            lines.append(f"- По публикации «{title_ref}»: {idea_text}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _atomic_write_text_0600(path: Path, content: str) -> None:
    if path.is_symlink():
        raise ValidationError("Digest output path must not be a symlink")
    _ensure_private_dir(path.parent)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, 0o600)
        if path.is_symlink():
            raise ValidationError("Digest output path became a symlink")
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def write_science_digest_file(
    digest_dir: Path | str,
    markdown: str,
    *,
    generated_at: str | None = None,
) -> Path:
    """Atomically write the Russian Markdown digest as `0600` inside a `0700` directory."""
    raw_dir = Path(str(digest_dir)).expanduser()
    if raw_dir.is_symlink():
        raise ValidationError("digest_dir must not be a symlink")
    resolved_dir = validate_safe_health_db_path(digest_dir)
    if resolved_dir.is_symlink():
        raise ValidationError("digest_dir must not be a symlink")
    _ensure_private_dir(resolved_dir)

    ts = generated_at or utc_now_iso()
    date_part = ts[:10]
    candidate = resolved_dir / f"yamir-science-radar-{date_part}.md"
    if candidate.exists():
        compact_time = ts[11:19].replace(":", "")
        candidate = resolved_dir / f"yamir-science-radar-{date_part}-{compact_time}.md"
        counter = 1
        while candidate.exists():
            candidate = resolved_dir / f"yamir-science-radar-{date_part}-{compact_time}-{counter}.md"
            counter += 1

    _atomic_write_text_0600(candidate, markdown)
    return candidate


def compute_next_radar_schedule_ru(now_utc: datetime | None = None, *, tz_offset_minutes: int = 180) -> str:
    """Compute human-readable next scheduled Mon/Thu 09:30 local run string."""
    tz = timezone(timedelta(minutes=int(tz_offset_minutes)))
    loc = (now_utc or datetime.now(timezone.utc)).astimezone(tz)
    # Monday = 0, Thursday = 3
    wd_names = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
    for add_d in range(0, 8):
        cand_date = loc.date() + timedelta(days=add_d)
        if cand_date.weekday() not in (0, 3):
            continue
        cand_dt = datetime(cand_date.year, cand_date.month, cand_date.day, 9, 30, tzinfo=tz)
        if cand_dt > loc:
            return f"{wd_names[cand_date.weekday()]} {cand_date.strftime('%d.%m')} · 09:30"
    return "Пн / Чт · 09:30"


def _record_radar_run(
    live_db_path: Path | str,
    *,
    started_at: str,
    finished_at: str,
    status: str,
    fetched_total: int,
    inserted_new: int,
    source_errors_count: Mapping[str, int],
) -> str:
    run_id = "radrun-" + hashlib.sha256(f"{started_at}|{finished_at}|{inserted_new}".encode("utf-8")).hexdigest()[:14]
    next_hint = compute_next_radar_schedule_ru()
    conn, resolved = _open_rw_radar_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT OR REPLACE INTO science_radar_runs (
                run_id, started_at, finished_at, status,
                fetched_total, inserted_new, source_errors_json, next_scheduled_hint_ru
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                started_at,
                finished_at,
                status,
                int(fetched_total),
                int(inserted_new),
                json.dumps(dict(source_errors_count), ensure_ascii=False, sort_keys=True),
                next_hint,
            ),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved)
        conn.close()
    _chmod_0600_best_effort(resolved)
    return run_id


def get_radar_runs_status_ro(
    live_db_path: Path | str | None,
    *,
    now_utc: datetime | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Read-only telemetry for Anti-Silent UI radar status bar in «Лаборатория»."""
    eff_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    next_ru = compute_next_radar_schedule_ru(eff_now, tz_offset_minutes=tz_offset_minutes)
    default_out: dict[str, Any] = {
        "has_run_history": False,
        "last_run": None,
        "runs_recent": [],
        "next_scheduled_ru": next_ru,
        "schedule_ru": "Пн и Чт · 09:30 (перевод Mac Ollama по будням 09:35)",
        "total_live_items": 0,
        "inserted_7d": 0,
        "untranslated_count": 0,
        "translated_count": 0,
        "personal_digest_count": 0,
        "translated_new_count": 0,
        "saved_count": 0,
        "status_line_ru": f"Обход радара ещё не фиксировался · след. запуск {next_ru}",
    }
    if live_db_path is None:
        return default_out
    if Path(str(live_db_path)).expanduser().is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved = validate_safe_health_db_path(live_db_path)
    if resolved.is_symlink() or not resolved.is_file():
        return default_out
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        tables = {
            str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        runs_recent: list[dict[str, Any]] = []
        if "science_radar_runs" in tables:
            for r in conn.execute(
                """
                SELECT run_id, started_at, finished_at, status,
                       fetched_total, inserted_new, source_errors_json, next_scheduled_hint_ru
                FROM science_radar_runs
                ORDER BY finished_at DESC
                LIMIT 6
                """
            ).fetchall():
                try:
                    se = json.loads(str(r["source_errors_json"] or "{}"))
                except ValueError:
                    se = {}
                runs_recent.append(
                    {
                        "run_id": str(r["run_id"]),
                        "started_at": str(r["started_at"]),
                        "finished_at": str(r["finished_at"]),
                        "status": str(r["status"]),
                        "fetched_total": int(r["fetched_total"] or 0),
                        "inserted_new": int(r["inserted_new"] or 0),
                        "source_errors_count": se if isinstance(se, dict) else {},
                    }
                )
        total_live = 0
        inserted_7d = 0
        untranslated = 0
        translated = 0
        personal_cnt = 0
        translated_new = 0
        saved_cnt = 0
        if "science_radar_items" in tables:
            cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(science_radar_items)").fetchall()}
            cutoff_7d = (eff_now - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            total_live = int(conn.execute("SELECT COUNT(*) FROM science_radar_items").fetchone()[0])
            inserted_7d = int(
                conn.execute("SELECT COUNT(*) FROM science_radar_items WHERE first_seen_at >= ?", (cutoff_7d,)).fetchone()[0]
            )
            has_tr_cols = {"translation_status", "title_ru"}.issubset(cols)
            if has_tr_cols:
                translated = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM science_radar_items WHERE translation_status = 'translated_local' AND title_ru IS NOT NULL"
                    ).fetchone()[0]
                )
                untranslated = max(0, total_live - translated)
            else:
                untranslated = total_live
            if "personal_digest_json" in cols:
                personal_cnt = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM science_radar_items WHERE personal_digest_json IS NOT NULL AND personal_digest_json != ''"
                    ).fetchone()[0]
                )
            if "yamir_radar_triage" in tables:
                saved_cnt = int(
                    conn.execute("SELECT COUNT(*) FROM yamir_radar_triage WHERE status = 'saved'").fetchone()[0]
                )
                if has_tr_cols:
                    translated_new = int(
                        conn.execute(
                            """
                            SELECT COUNT(*) FROM science_radar_items s
                            LEFT JOIN yamir_radar_triage t ON t.item_id = s.external_id
                            WHERE s.translation_status = 'translated_local'
                              AND s.title_ru IS NOT NULL
                              AND (t.status IS NULL OR t.status = 'new')
                            """
                        ).fetchone()[0]
                    )
            elif has_tr_cols:
                translated_new = translated

        last_run = runs_recent[0] if runs_recent else None
        if last_run:
            st_ru = "ОК" if last_run["status"] == "ok" else ("частично" if last_run["status"] == "partial" else "ошибка")
            status_line = (
                f"Последний обход: {last_run['finished_at'][:16].replace('T', ' ')} UTC ({st_ru}, +{last_run['inserted_new']} новых) · "
                f"Переведено: {translated}/{total_live} · Новых к разбору: {translated_new} · След.: {next_ru}"
            )
        else:
            status_line = (
                f"В базе {total_live} статей (переведено {translated}/{total_live}, к разбору: {translated_new}) · след. обход {next_ru}"
            )

        return {
            **default_out,
            "has_run_history": last_run is not None,
            "last_run": last_run,
            "runs_recent": runs_recent,
            "total_live_items": total_live,
            "inserted_7d": inserted_7d,
            "untranslated_count": untranslated,
            "translated_count": translated,
            "personal_digest_count": personal_cnt,
            "translated_new_count": translated_new,
            "saved_count": saved_cnt,
            "status_line_ru": status_line,
        }
    except sqlite3.Error:
        return default_out
    finally:
        conn.close()


def run_science_radar(
    *,
    live_db_path: Path | str,
    topics: Sequence[str] | None = None,
    digest_dir: Path | str | None = None,
    max_per_source: int = 5,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    dry_run: bool = False,
    as_of_date: date | None = None,
    opener: Any | None = None,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Run one zero-LLM Yamir Scientific Radar sweep across Europe PMC, OpenAlex, and bioRxiv.

    Returns content-clean operational metadata only (counts, statuses, digest path — never raw abstracts).
    """
    if isinstance(max_per_source, bool) or not isinstance(max_per_source, int) or not (1 <= max_per_source <= MAX_RESULTS_PER_SOURCE):
        raise ValidationError(f"max_per_source must be an integer between 1 and {MAX_RESULTS_PER_SOURCE}")
    if isinstance(lookback_days, bool) or not isinstance(lookback_days, int) or not (1 <= lookback_days <= 90):
        raise ValidationError("lookback_days must be an integer between 1 and 90")

    raw_topics = list(topics) if topics else list(DEFAULT_RADAR_TOPICS)
    clean_topics: list[str] = []
    for raw in raw_topics[:MAX_TOPICS]:
        cleaned = sanitize_external_text(raw, max_len=200)
        if cleaned and cleaned not in clean_topics:
            clean_topics.append(cleaned)
    if not clean_topics:
        raise ValidationError("At least one non-empty topic is required")

    if Path(str(live_db_path)).expanduser().is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved_db = validate_safe_health_db_path(live_db_path)
    if digest_dir is not None and Path(str(digest_dir)).expanduser().is_symlink():
        raise ValidationError("digest_dir must not be a symlink")
    resolved_digest_dir = validate_safe_health_db_path(digest_dir) if digest_dir is not None else None

    started_at_iso = utc_now_iso()
    fetched_items: list[dict[str, Any]] = []
    fetched_by_source: dict[str, int] = {"europe_pmc": 0, "openalex": 0, "biorxiv": 0}
    source_errors: dict[str, list[str]] = {"europe_pmc": [], "openalex": [], "biorxiv": []}
    source_succeeded: dict[str, bool] = {"europe_pmc": False, "openalex": False, "biorxiv": False}

    # Order: peer-reviewed sources first (Europe PMC, OpenAlex), then preprints (bioRxiv fetched once per sweep)
    for topic in clean_topics:
        epmc = fetch_europe_pmc_items(topic, max_results=max_per_source, opener=opener, timeout=timeout)
        if epmc["ok"]:
            source_succeeded["europe_pmc"] = True
            fetched_by_source["europe_pmc"] += len(epmc["items"])
            fetched_items.extend(epmc["items"])
        elif epmc["error"]:
            source_errors["europe_pmc"].append(str(epmc["error"]))

        oa = fetch_openalex_items(
            topic,
            max_results=max_per_source,
            lookback_days=lookback_days,
            as_of_date=as_of_date,
            opener=opener,
            timeout=timeout,
        )
        if oa["ok"]:
            source_succeeded["openalex"] = True
            fetched_by_source["openalex"] += len(oa["items"])
            fetched_items.extend(oa["items"])
        elif oa["error"]:
            source_errors["openalex"].append(str(oa["error"]))

    end_dt = as_of_date or datetime.now(timezone.utc).date()
    start_dt = end_dt - timedelta(days=lookback_days)
    biorxiv_url = f"https://api.biorxiv.org/details/biorxiv/{start_dt.isoformat()}/{end_dt.isoformat()}/0"
    brx_ok, brx_decoded, brx_err = _fetch_json(biorxiv_url, opener=opener, timeout=timeout)
    if brx_ok:
        source_succeeded["biorxiv"] = True
        collection = brx_decoded.get("collection", []) if isinstance(brx_decoded, Mapping) else []
        if not isinstance(collection, list):
            collection = []
        for topic in clean_topics:
            brx_items = _extract_biorxiv_items_for_topic(
                collection,
                clean_topic=topic,
                limit=max_per_source,
            )
            fetched_by_source["biorxiv"] += len(brx_items)
            fetched_items.extend(brx_items)
    elif brx_err:
        source_errors["biorxiv"].append(str(brx_err))

    now_iso = utc_now_iso()
    deduped_batch = _deduplicate_batch(fetched_items)
    digest_path_str: str | None = None
    digest_items_count = 0
    verified_in_digest = 0
    emerging_in_digest = 0

    if dry_run:
        existing_ext, existing_doi, existing_pmid = _load_existing_keys_ro(resolved_db)
        would_insert = [
            item
            for item in deduped_batch
            if item["external_id"] not in existing_ext
            and not (item.get("doi") and item["doi"] in existing_doi)
            and not (item.get("pmid") and item["pmid"] in existing_pmid)
        ]
        inserted_count = len(would_insert)
        deduplicated_count = len(fetched_items) - inserted_count
        digest_items_count = len(would_insert)
        verified_in_digest = sum(1 for i in would_insert if i.get("bucket") == BUCKET_VERIFIED_SCIENCE)
        emerging_in_digest = sum(1 for i in would_insert if i.get("bucket") != BUCKET_VERIFIED_SCIENCE)
    else:
        persist_res = persist_radar_items(resolved_db, fetched_items)
        inserted_count = int(persist_res["inserted"])
        deduplicated_count = int(persist_res["deduplicated"])
        unsent = _fetch_unsent_items(resolved_db)
        digest_items_count = len(unsent)
        verified_in_digest = sum(1 for i in unsent if i.get("bucket") == BUCKET_VERIFIED_SCIENCE)
        emerging_in_digest = sum(1 for i in unsent if i.get("bucket") != BUCKET_VERIFIED_SCIENCE)

        if resolved_digest_dir is not None and unsent:
            markdown = render_science_digest_markdown(
                unsent,
                generated_at=now_iso,
                topics=clean_topics,
            )
            written_path = write_science_digest_file(
                resolved_digest_dir,
                markdown,
                generated_at=now_iso,
            )
            digest_path_str = str(written_path)
            _mark_items_digest_sent(
                resolved_db,
                [str(item["external_id"]) for item in unsent],
                sent_at=now_iso,
            )

    sources_succeeded = sum(1 for ok_flag in source_succeeded.values() if ok_flag)
    errors_count_map = {src: len(errs) for src, errs in source_errors.items()}
    run_status = "ok" if (sources_succeeded == 3) else ("partial" if sources_succeeded > 0 else "error")
    run_id: str | None = None
    if not dry_run:
        run_id = _record_radar_run(
            resolved_db,
            started_at=started_at_iso,
            finished_at=now_iso,
            status=run_status,
            fetched_total=len(fetched_items),
            inserted_new=inserted_count,
            source_errors_count=errors_count_map,
        )
        try:
            title_ru = (
                f"Обход научного радара: найдено +{inserted_count} новых статей"
                if inserted_count > 0
                else "Обход научного радара прошёл · новых публикаций нет"
            )
            log_yamir_activity(
                resolved_db,
                event_kind="radar_fetch",
                status=run_status,
                title_ru=title_ru,
                detail_ru=f"Проверено {len(fetched_items)} работ · след. обход {compute_next_radar_schedule_ru()}",
                count_new=inserted_count,
                deep_link="yamir://lab?tab=radar&filter=new",
                event_id=f"act-{run_id}",
            )
        except Exception:
            pass

    return {
        "ok": sources_succeeded > 0,
        "run_id": run_id,
        "run_status": run_status,
        "generated_at": now_iso,
        "dry_run": bool(dry_run),
        "topics_count": len(clean_topics),
        "fetched_total": len(fetched_items),
        "fetched_by_source": fetched_by_source,
        "inserted": inserted_count,
        "abstracts_enriched": 0 if dry_run else persist_res["abstracts_enriched"],
        "deduplicated": deduplicated_count,
        "digest_items_count": digest_items_count,
        "verified_science_count": verified_in_digest,
        "emerging_pilot_count": emerging_in_digest,
        "digest_path": digest_path_str,
        "source_errors_count": errors_count_map,
        "not_a_diagnosis": True,
        "disclaimer": EXTERNAL_EVIDENCE_DISCLAIMER,
    }
