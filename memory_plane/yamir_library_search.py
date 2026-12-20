"""Read-only Yamir Library loader and unified zero-LLM FTS5 science search contour.

Strictly Python stdlib (`no_agent`, 0 LLM tokens, zero personal path literals):
- Reads only verified cards from allowlisted `03_evidence/findings/FND-*.md`,
  `03_evidence/sources/SRC-*.md`, and `05_measurement/MES-*.md` without mutating files.
- Joins with `science_radar_items` opened strictly read-only (`mode=ro`, `query_only=ON`).
- Expands Russian queries to English biomedical terms via `yamir_research.match_query_terms`
  (canonical `query_terms.py` dictionary + biomedical extensions) for unified SQLite FTS5 ranking.
- Treats external radar records as untrusted data (`untrusted_external_content=True`).
- Never diagnoses, prescribes, or marks retrieved candidates as verified answers.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
from typing import Any, Mapping, Sequence

from .muse_tracker import _ensure_private_dir
from .types import ValidationError, utc_now_iso
from .yamir_probe import validate_safe_health_db_path
from .yamir_research import (
    EXTERNAL_EVIDENCE_DISCLAIMER,
    PREVIEW_CHARS,
    match_query_terms,
)
from .yamir_runtime_config import get_yamir_host_profile, is_blocked_by_privacy_barrier

MAX_CARD_BYTES = 256 * 1024
MAX_BODY_CHARS = 16_000
MAX_SEARCH_LIMIT = 50

SOURCE_KINDS: tuple[str, ...] = (
    "evidence_finding",
    "evidence_source",
    "measurement_passport",
    "science_radar",
)

VERIFIED_FINDING_STATUSES: frozenset[str] = frozenset(
    {"checked", "verified", "reviewed", "canonical", "approved"}
)
VERIFIED_SOURCE_STATUSES: frozenset[str] = frozenset(
    {"reviewed", "checked", "verified", "canonical", "approved"}
)
VERIFIED_MEASUREMENT_STATUSES: frozenset[str] = frozenset(
    {"candidate", "validated", "checked", "reviewed", "canonical", "approved", "active"}
)
BLOCKED_STATUSES: frozenset[str] = frozenset(
    {"draft", "archived", "superseded", "rejected", "deprecated"}
)
BLOCKED_AUTHORITIES: frozenset[str] = frozenset({"superseded", "archived"})

_LIBRARY_SPECS: tuple[tuple[str, str, str, frozenset[str]], ...] = (
    ("03_evidence/findings", "FND-*.md", "evidence_finding", VERIFIED_FINDING_STATUSES),
    ("03_evidence/sources", "SRC-*.md", "evidence_source", VERIFIED_SOURCE_STATUSES),
    ("05_measurement", "MES-*.md", "measurement_passport", VERIFIED_MEASUREMENT_STATUSES),
)

_TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9]+")
_CYRILLIC_WORD_RE = re.compile(r"^[а-я0-9]+$")
_WS_RE = re.compile(r"\s+")
_H1_RE = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)
_BULLET_RE = re.compile(r"^-\s+\*\*([A-Za-z][A-Za-z0-9 _-]{1,40}):\*\*\s*(.*)$")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_TITLE_ID_PREFIX_RE = re.compile(r"^(?:FND|SRC|MES)-\d{4}-\d{4}\s*[—–-]\s*|^(?:Паспорт метрики:\s*)?", re.IGNORECASE)

_QUERY_STOPWORDS: frozenset[str] = frozenset(
    {
        "как", "что", "где", "когда", "почему", "зачем", "какой", "какая", "какие",
        "или", "для", "при", "под", "над", "без", "про", "это", "эти", "мой", "моя",
        "мои", "мне", "меня", "себя", "есть", "был", "была", "были", "быть", "все",
        "еще", "уже", "чем", "чтобы", "если", "пока", "влияет", "сравнение", "оценивали",
        "измеряли", "сколько", "the", "and", "for", "with", "from", "that", "this",
        "are", "was", "were", "can", "how", "what", "why", "when", "where", "does",
        "did", "not", "or", "in", "on", "to", "of", "by", "as", "an", "is",
    }
)


def _norm_yo(text: str) -> str:
    return text.replace("ё", "е").replace("Ё", "Е")


def _clean_excerpt(text: str, *, max_len: int = PREVIEW_CHARS) -> str:
    compact = _WS_RE.sub(" ", text).strip()
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 1].rstrip() + "…"


def _chmod_0600_best_effort(path: Path) -> None:
    for candidate in (path, Path(f"{path}-wal"), Path(f"{path}-shm")):
        try:
            if candidate.exists() and not candidate.is_symlink():
                os.chmod(candidate, 0o600)
        except OSError:
            pass


def _read_regular_utf8_no_symlink(path: Path, *, max_bytes: int = MAX_CARD_BYTES) -> str:
    if path.is_symlink():
        raise ValidationError("symlink_not_allowed")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(str(path), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValidationError("not_regular_file")
        if st.st_size > max_bytes:
            raise ValidationError("file_too_large")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 8192)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValidationError("file_too_large")
            chunks.append(chunk)
    finally:
        os.close(fd)
    return b"".join(chunks).decode("utf-8")


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    end_idx: int | None = None
    for idx in range(1, min(len(lines), 80)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, text

    meta: dict[str, Any] = {}
    for line in lines[1:end_idx]:
        raw = line.strip()
        if not raw or raw.startswith("#") or ":" not in raw:
            continue
        key, val_raw = raw.split(":", 1)
        key = key.strip().lower()
        val = val_raw.strip()
        if val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            meta[key] = [x.strip().strip("'\"") for x in inner.split(",") if x.strip()] if inner else []
        elif val.lower() in ("true", "false"):
            meta[key] = val.lower() == "true"
        else:
            meta[key] = val.strip("'\"")
    body = "\n".join(lines[end_idx + 1 :])
    return meta, body


def _parse_markdown_bullets(body: str) -> dict[str, str]:
    out: dict[str, str] = {}
    current_key: str | None = None
    for line in body.splitlines():
        m = _BULLET_RE.match(line)
        if m:
            current_key = m.group(1).strip().lower()
            out[current_key] = m.group(2).strip()
            continue
        if current_key and line.startswith(("  ", "\t")) and not line.lstrip().startswith(("-", "#", "*")):
            cont = line.strip()
            if cont:
                out[current_key] = f"{out[current_key]} {cont}".strip()
            continue
        if not line.strip() or line.startswith(("#", "- ")):
            current_key = None
    return out


def _extract_link_url(raw: str | None) -> str | None:
    if not raw:
        return None
    m = _MD_LINK_RE.search(raw)
    if m:
        return m.group(2).strip()
    stripped = raw.strip()
    if stripped.startswith(("https://", "http://")):
        return stripped.split()[0]
    return None


def _doc_content_hash(doc: Mapping[str, Any]) -> str:
    parts = [
        str(doc.get("doc_id") or ""),
        str(doc.get("source_kind") or ""),
        str(doc.get("record_id") or ""),
        str(doc.get("status") or ""),
        str(doc.get("title") or ""),
        str(doc.get("title_alt") or ""),
        str(doc.get("constructs") or ""),
        str(doc.get("body_text") or ""),
        str(doc.get("url") or ""),
    ]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:24]


def _make_empty_counts() -> dict[str, int]:
    return {k: 0 for k in SOURCE_KINDS}


_PACKAGED_PUBLIC_LIBRARY: Path = Path(__file__).resolve().parent / "yamir_public_library"


def resolve_default_yamir_library_root() -> Path | None:
    """Resolve Yamir Library path from `YAMIR_LIBRARY_ROOT`, user profile, or packaged starter library."""
    env_raw = os.environ.get("YAMIR_LIBRARY_ROOT", "").strip()
    if env_raw:
        cand = Path(env_raw).expanduser()
        if cand.is_symlink():
            raise ValidationError("YAMIR_LIBRARY_ROOT must not be a symlink")
        resolved = validate_safe_health_db_path(cand)
        if resolved.is_symlink():
            raise ValidationError("YAMIR_LIBRARY_ROOT must not be a symlink")
        return resolved if resolved.is_dir() else None

    muse_root = get_yamir_host_profile().default_muse_raw_root
    candidates: list[Path] = []
    if isinstance(muse_root, Path):
        if os.environ.get("YAMIR_PUBLIC_PROFILE") == "1":
            candidates.append(muse_root.parent / "library")
        else:
            candidates.append(muse_root.parent.parent / "Workspace" / "Yamir Library")
            candidates.append(muse_root.parent / "library")

    for cand in candidates:
        try:
            if cand.is_symlink() or not cand.is_dir():
                continue
            resolved = validate_safe_health_db_path(cand)
            if resolved.is_symlink() or not resolved.is_dir():
                continue
            return resolved
        except ValidationError:
            continue

    if not _PACKAGED_PUBLIC_LIBRARY.is_symlink() and _PACKAGED_PUBLIC_LIBRARY.is_dir():
        return _PACKAGED_PUBLIC_LIBRARY
    return None


def load_yamir_library_cards(library_root: Path | str | None = None) -> dict[str, Any]:
    """Read-only loader for verified `03_evidence/` and `05_measurement/` Yamir Library cards."""
    counts = _make_empty_counts()
    skipped: list[dict[str, str]] = []
    documents: list[dict[str, Any]] = []

    if library_root is None:
        resolved_root = resolve_default_yamir_library_root()
        if resolved_root is None:
            return {
                "ok": True,
                "available": False,
                "library_root": None,
                "documents": [],
                "counts_by_kind": counts,
                "skipped": skipped,
            }
    else:
        raw_root = Path(str(library_root)).expanduser()
        if raw_root.is_symlink():
            raise ValidationError("library_root must not be a symlink")
        if raw_root.resolve(strict=False) == _PACKAGED_PUBLIC_LIBRARY:
            resolved_root = _PACKAGED_PUBLIC_LIBRARY
        else:
            resolved_root = validate_safe_health_db_path(raw_root)
        if resolved_root.is_symlink():
            raise ValidationError("library_root must not be a symlink")
        if not resolved_root.is_dir():
            return {
                "ok": True,
                "available": False,
                "library_root": str(resolved_root),
                "documents": [],
                "counts_by_kind": counts,
                "skipped": skipped,
            }

    for rel_dir, pattern, source_kind, allowed_statuses in _LIBRARY_SPECS:
        subdir = resolved_root / rel_dir
        if subdir.is_symlink():
            skipped.append({"path": rel_dir, "reason": "symlink_dir"})
            continue
        if not subdir.is_dir():
            continue
        for card_path in sorted(subdir.glob(pattern)):
            rel_name = f"{rel_dir}/{card_path.name}"
            if card_path.is_symlink():
                skipped.append({"path": rel_name, "reason": "symlink_file"})
                continue
            try:
                raw_text = _read_regular_utf8_no_symlink(card_path)
            except (OSError, UnicodeDecodeError, ValidationError) as exc:
                skipped.append({"path": rel_name, "reason": str(exc)[:60] or type(exc).__name__})
                continue

            if is_blocked_by_privacy_barrier(raw_text):
                skipped.append({"path": rel_name, "reason": "privacy_barrier"})
                continue

            meta, body = _parse_frontmatter(raw_text)
            authority = str(meta.get("authority") or "").strip().lower()
            if authority in BLOCKED_AUTHORITIES:
                skipped.append({"path": rel_name, "reason": f"authority:{authority}"})
                continue
            if meta.get("ai_index") is False:
                skipped.append({"path": rel_name, "reason": "ai_index_false"})
                continue

            bullets = _parse_markdown_bullets(body)
            status = str(meta.get("status") or bullets.get("status") or "").strip().lower()
            if status in BLOCKED_STATUSES or status not in allowed_statuses:
                skipped.append({"path": rel_name, "reason": f"status:{status or 'missing'}"})
                continue

            record_id = str(meta.get("id") or card_path.stem).strip()
            h1_match = _H1_RE.search(body)
            raw_title = h1_match.group(1).strip() if h1_match else record_id
            title = _TITLE_ID_PREFIX_RE.sub("", raw_title).strip() or raw_title

            construct_parts: list[str] = []
            if meta.get("construct"):
                construct_parts.append(str(meta["construct"]))
            if bullets.get("constructs"):
                construct_parts.append(bullets["constructs"])
            if bullets.get("type"):
                construct_parts.append(bullets["type"])
            constructs = "; ".join(p.strip() for p in construct_parts if p and p.strip())

            title_alt = (
                bullets.get("citation")
                or bullets.get("limitations")
                or bullets.get("scope")
                or (str(meta.get("construct") or "") if source_kind == "measurement_passport" else "")
            )
            url = _extract_link_url(bullets.get("doi")) or _extract_link_url(bullets.get("pmid"))
            excerpt_seed = bullets.get("statement") or bullets.get("citation") or _WS_RE.sub(" ", body).strip()
            body_text = body.strip()[:MAX_BODY_CHARS]

            doc: dict[str, Any] = {
                "doc_id": f"library:{record_id}",
                "record_id": record_id,
                "source_kind": source_kind,
                "source_db": "yamir_library",
                "status": status,
                "evidence_level": None,
                "title": title[:300],
                "title_alt": title_alt[:400],
                "constructs": constructs[:500],
                "snippet_excerpt": _clean_excerpt(excerpt_seed),
                "body_text": body_text,
                "url": url,
                "source_ref": rel_name,
                "untrusted_external_content": False,
            }
            doc["content_hash"] = _doc_content_hash(doc)
            documents.append(doc)
            counts[source_kind] += 1

    return {
        "ok": True,
        "available": True,
        "library_root": str(resolved_root),
        "documents": documents,
        "counts_by_kind": counts,
        "skipped": skipped,
    }


def load_science_radar_documents_ro(live_db_path: Path | str | None) -> list[dict[str, Any]]:
    """Read-only loader for `science_radar_items` (`mode=ro`, `query_only=ON`, legacy-schema safe)."""
    if live_db_path is None:
        return []
    raw = Path(str(live_db_path)).expanduser()
    if raw.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved = validate_safe_health_db_path(raw)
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
        if exists is None:
            return []
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(science_radar_items)").fetchall()}
        if "external_id" not in cols:
            return []
        wanted = [
            c
            for c in (
                "external_id",
                "source_db",
                "topic",
                "title",
                "title_ru",
                "journal",
                "evidence_level",
                "design_label",
                "limitations",
                "summary_ru",
                "abstract_excerpt",
                "abstract_original",
                "url",
            )
            if c in cols
        ]
        rows = conn.execute(f"SELECT {', '.join(wanted)} FROM science_radar_items").fetchall()
    finally:
        conn.close()

    docs: list[dict[str, Any]] = []
    for row in rows:
        data = dict(row)
        ext_id = str(data.get("external_id") or "").strip()
        if not ext_id:
            continue
        title_en = str(data.get("title") or "").strip()
        title_ru = str(data.get("title_ru") or "").strip()
        display_title = title_ru or title_en or ext_id
        title_alt = title_en if title_ru else ""
        topic = str(data.get("topic") or "").strip()
        summary_ru = str(data.get("summary_ru") or "").strip()
        abs_full = str(data.get("abstract_original") or data.get("abstract_excerpt") or "").strip()
        limitations = str(data.get("limitations") or "").strip()
        journal = str(data.get("journal") or "").strip()

        body_parts = [p for p in (title_ru, title_en, topic, journal, summary_ru, abs_full, limitations) if p]
        body_text = "\n".join(body_parts)[:MAX_BODY_CHARS]
        snippet_seed = summary_ru or str(data.get("abstract_excerpt") or abs_full)

        doc: dict[str, Any] = {
            "doc_id": f"radar:{ext_id}",
            "record_id": ext_id,
            "source_kind": "science_radar",
            "source_db": str(data.get("source_db") or "science_radar")[:32],
            "status": "indexed",
            "evidence_level": str(data.get("evidence_level") or "")[:16] or None,
            "title": display_title[:300],
            "title_alt": title_alt[:400],
            "constructs": topic[:500],
            "snippet_excerpt": _clean_excerpt(snippet_seed),
            "body_text": body_text,
            "url": str(data.get("url") or "").strip() or None,
            "source_ref": f"science_radar_items:{ext_id}",
            "untrusted_external_content": True,
        }
        doc["content_hash"] = _doc_content_hash(doc)
        docs.append(doc)
    return docs


def _ensure_unified_fts_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS unified_science_docs (
            doc_id TEXT PRIMARY KEY,
            record_id TEXT NOT NULL,
            source_kind TEXT NOT NULL,
            source_db TEXT NOT NULL,
            status TEXT NOT NULL,
            evidence_level TEXT,
            title TEXT NOT NULL,
            title_alt TEXT NOT NULL,
            constructs TEXT NOT NULL,
            snippet_excerpt TEXT NOT NULL,
            url TEXT,
            source_ref TEXT NOT NULL,
            untrusted_external_content INTEGER NOT NULL DEFAULT 0,
            content_hash TEXT NOT NULL,
            indexed_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS unified_science_fts USING fts5(
            doc_id UNINDEXED,
            record_id,
            title,
            title_alt,
            constructs,
            body_text,
            tokenize='unicode61 remove_diacritics 2'
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_usd_kind ON unified_science_docs(source_kind, record_id)"
    )


def _insert_doc_into_conn(conn: sqlite3.Connection, doc: Mapping[str, Any], *, indexed_at: str) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO unified_science_docs (
            doc_id, record_id, source_kind, source_db, status, evidence_level,
            title, title_alt, constructs, snippet_excerpt, url, source_ref,
            untrusted_external_content, content_hash, indexed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            doc["doc_id"],
            doc["record_id"],
            doc["source_kind"],
            doc["source_db"],
            doc["status"],
            doc.get("evidence_level"),
            doc["title"],
            doc.get("title_alt") or "",
            doc.get("constructs") or "",
            doc.get("snippet_excerpt") or "",
            doc.get("url"),
            doc.get("source_ref") or doc["doc_id"],
            1 if doc.get("untrusted_external_content") else 0,
            doc["content_hash"],
            indexed_at,
        ),
    )
    conn.execute("DELETE FROM unified_science_fts WHERE doc_id = ?", (doc["doc_id"],))
    conn.execute(
        """
        INSERT INTO unified_science_fts (doc_id, record_id, title, title_alt, constructs, body_text)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            doc["doc_id"],
            _norm_yo(str(doc["record_id"])),
            _norm_yo(str(doc["title"])),
            _norm_yo(str(doc.get("title_alt") or "")),
            _norm_yo(str(doc.get("constructs") or "")),
            _norm_yo(str(doc.get("body_text") or "")),
        ),
    )


def sync_unified_science_index(
    index_db_path: Path | str,
    *,
    live_db_path: Path | str | None = None,
    library_root: Path | str | None = None,
) -> dict[str, Any]:
    """Synchronize verified Yamir Library cards and `science_radar_items` into a local FTS5 index."""
    raw_idx = Path(str(index_db_path)).expanduser()
    if raw_idx.is_symlink():
        raise ValidationError("index_db_path must not be a symlink")
    resolved_idx = validate_safe_health_db_path(raw_idx)
    if resolved_idx.is_symlink():
        raise ValidationError("index_db_path must not be a symlink")

    lib_res = load_yamir_library_cards(library_root)
    radar_docs = load_science_radar_documents_ro(live_db_path)
    all_docs: list[dict[str, Any]] = [*lib_res["documents"], *radar_docs]
    counts = _make_empty_counts()
    for d in all_docs:
        counts[d["source_kind"]] = counts.get(d["source_kind"], 0) + 1

    incoming_by_id = {d["doc_id"]: d for d in all_docs}
    now_iso = utc_now_iso()

    _ensure_private_dir(resolved_idx.parent)
    conn = sqlite3.connect(str(resolved_idx), timeout=5.0, isolation_level=None)
    inserted_or_updated = 0
    unchanged = 0
    removed = 0
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
        _ensure_unified_fts_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        existing_hashes = {
            str(r[0]): str(r[1])
            for r in conn.execute("SELECT doc_id, content_hash FROM unified_science_docs").fetchall()
        }
        for doc_id, doc in incoming_by_id.items():
            if existing_hashes.get(doc_id) == doc["content_hash"]:
                unchanged += 1
                continue
            _insert_doc_into_conn(conn, doc, indexed_at=now_iso)
            inserted_or_updated += 1
        stale_ids = [did for did in existing_hashes if did not in incoming_by_id]
        for stale_id in stale_ids:
            conn.execute("DELETE FROM unified_science_docs WHERE doc_id = ?", (stale_id,))
            conn.execute("DELETE FROM unified_science_fts WHERE doc_id = ?", (stale_id,))
            removed += 1
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved_idx)
        conn.close()
    _chmod_0600_best_effort(resolved_idx)

    return {
        "ok": True,
        "total_docs": len(incoming_by_id),
        "inserted_or_updated": inserted_or_updated,
        "unchanged": unchanged,
        "removed": removed,
        "counts_by_kind": counts,
        "skipped_library_files": len(lib_res["skipped"]),
        "library_available": bool(lib_res["available"]),
        "index_db": str(resolved_idx),
    }


def _safe_fts_terms(raw_text: str) -> list[str]:
    terms: list[str] = []
    seen: set[str] = set()
    for tok in _TOKEN_RE.findall(_norm_yo(raw_text).lower()):
        if len(tok) < 2 or tok in _QUERY_STOPWORDS or tok in seen:
            continue
        seen.add(tok)
        terms.append(tok)
    return terms


def _token_to_fts_clause(tok: str) -> str:
    if len(tok) >= 6 and _CYRILLIC_WORD_RE.fullmatch(tok):
        stem = tok[:-2]
        return f'("{tok}" OR "{stem}"*)'
    return f'"{tok}"'


def _build_fts5_query_spec(query: str) -> dict[str, Any]:
    """Build a safe, quoted FTS5 query using offline RU->EN biomedical expansion."""
    expanded = match_query_terms(query, include_extended=True)
    raw_terms = _safe_fts_terms(query)
    expansion_groups: list[list[str]] = []
    for phrase in expanded:
        group = _safe_fts_terms(phrase)
        if group:
            expansion_groups.append(group)

    concept_clauses: list[str] = []
    all_unique_terms: list[str] = []
    seen_terms: set[str] = set()

    for tok in raw_terms[:16]:
        if tok not in seen_terms:
            seen_terms.add(tok)
            all_unique_terms.append(tok)
        concept_clauses.append(_token_to_fts_clause(tok))

    for group in expansion_groups[:8]:
        for tok in group[:8]:
            if tok not in seen_terms:
                seen_terms.add(tok)
                all_unique_terms.append(tok)
            concept_clauses.append(_token_to_fts_clause(tok))

    match_expr = " OR ".join(dict.fromkeys(concept_clauses))
    return {
        "match_expr": match_expr,
        "expanded_terms": expanded,
        "raw_terms": raw_terms,
        "expansion_groups": expansion_groups,
        "all_terms": all_unique_terms,
    }


def _row_concept_coverage(row: Mapping[str, Any], spec: Mapping[str, Any]) -> int:
    hay = _norm_yo(
        " ".join(
            str(row.get(k) or "")
            for k in ("record_id", "title", "title_alt", "constructs", "snippet_excerpt")
        )
    ).lower()
    score = 0
    for tok in spec["raw_terms"]:
        stem = tok[:-2] if len(tok) >= 6 and _CYRILLIC_WORD_RE.fullmatch(tok) else tok
        if stem in hay:
            score += 2
    for group in spec["expansion_groups"]:
        if any(tok in hay for tok in group):
            score += 3
    return score


def _query_fts_connection(
    conn: sqlite3.Connection,
    spec: Mapping[str, Any],
    *,
    allowed_kinds: tuple[str, ...] | None,
    limit: int,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    counts = _make_empty_counts()
    for r in conn.execute(
        "SELECT source_kind, COUNT(*) FROM unified_science_docs GROUP BY source_kind"
    ).fetchall():
        kind = str(r[0])
        counts[kind] = int(r[1])

    if not spec["match_expr"]:
        return [], counts

    params: list[Any] = [spec["match_expr"]]
    kind_filter_sql = ""
    if allowed_kinds:
        placeholders = ", ".join("?" for _ in allowed_kinds)
        kind_filter_sql = f" AND d.source_kind IN ({placeholders})"
        params.extend(allowed_kinds)
    fetch_limit = max(limit * 4, 25)
    params.append(fetch_limit)

    rows = conn.execute(
        f"""
        SELECT d.doc_id, d.record_id, d.source_kind, d.source_db, d.status,
               d.evidence_level, d.title, d.title_alt, d.constructs,
               d.snippet_excerpt, d.url, d.source_ref, d.untrusted_external_content,
               bm25(unified_science_fts, 0.0, 2.0, 5.0, 4.0, 3.0, 1.0) AS rank_score
        FROM unified_science_fts
        JOIN unified_science_docs d ON d.doc_id = unified_science_fts.doc_id
        WHERE unified_science_fts MATCH ?{kind_filter_sql}
        ORDER BY rank_score ASC
        LIMIT ?
        """,
        tuple(params),
    ).fetchall()

    ranked: list[tuple[int, float, str, dict[str, Any]]] = []
    for r in rows:
        item = dict(r)
        bm25_val = float(item.pop("rank_score") or 0.0)
        coverage = _row_concept_coverage(item, spec)
        item["untrusted_external_content"] = bool(item["untrusted_external_content"])
        item["score"] = round(-bm25_val + coverage, 4)
        ranked.append((coverage, bm25_val, str(item["doc_id"]), item))

    ranked.sort(key=lambda t: (-t[0], t[1], t[2]))
    return [t[3] for t in ranked[:limit]], counts


def _import_pico_router() -> Any | None:
    try:
        from yamir_core.pico_search import route_epistemic_query
    except ImportError:
        core_pkg = Path(__file__).resolve().parent.parent / "packages" / "yamir-core"
        if core_pkg.is_dir() and str(core_pkg) not in sys.path:
            sys.path.insert(0, str(core_pkg))
        try:
            from yamir_core.pico_search import route_epistemic_query
        except ImportError:
            return None
    return route_epistemic_query


def _epistemic_meta(clean_query: str, hits: Sequence[Any]) -> dict[str, Any]:
    er: dict[str, Any] | None = None
    router = _import_pico_router()
    if router is not None:
        try:
            res = router(clean_query)
            if isinstance(res, dict):
                er = res
        except Exception:
            er = None
    abstain = bool(
        (not hits)
        or (
            isinstance(er, dict)
            and (
                er.get("route") in ("environment_forecast", "personal_measurement")
                or er.get("personal_data_status") == "passport_blocked"
            )
        )
    )
    return {"epistemic_route": er, "abstain_recommended": abstain}


def search_unified_science_contour(
    query: str,
    *,
    index_db_path: Path | str | None = None,
    live_db_path: Path | str | None = None,
    library_root: Path | str | None = None,
    source_kinds: Sequence[str] | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Zero-LLM FTS5 search over verified Yamir Library cards and `science_radar_items`."""
    if not isinstance(query, str) or not query.strip():
        raise ValidationError("query must be a non-empty string")
    clean_query = query.strip()
    if "\x00" in clean_query or len(clean_query) > 500:
        raise ValidationError("query must not contain NUL bytes or exceed 500 characters")
    if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= MAX_SEARCH_LIMIT):
        raise ValidationError(f"limit must be an integer between 1 and {MAX_SEARCH_LIMIT}")

    allowed_kinds: tuple[str, ...] | None = None
    if source_kinds is not None:
        if isinstance(source_kinds, (str, bytes)):
            raise ValidationError("source_kinds must be a sequence of strings")
        validated_kinds: list[str] = []
        for k in source_kinds:
            ks = str(k).strip()
            if ks not in SOURCE_KINDS:
                raise ValidationError(f"Unknown source_kind: {ks!r}")
            if ks not in validated_kinds:
                validated_kinds.append(ks)
        allowed_kinds = tuple(validated_kinds) if validated_kinds else None

    spec = _build_fts5_query_spec(clean_query)
    if index_db_path is not None:
        raw_idx = Path(str(index_db_path)).expanduser()
        if raw_idx.is_symlink():
            raise ValidationError("index_db_path must not be a symlink")
        resolved_idx = validate_safe_health_db_path(raw_idx)
        if resolved_idx.is_symlink():
            raise ValidationError("index_db_path must not be a symlink")
        if not resolved_idx.is_file():
            return {
                "ok": True,
                "status": "no_match",
                "mode": "fts5_zero_llm",
                "index_available": False,
                "expanded_terms": spec["expanded_terms"],
                "hits": [],
                "counts_by_kind": _make_empty_counts(),
                "answer_verified": False,
                "not_a_diagnosis": True,
                "disclaimer": EXTERNAL_EVIDENCE_DISCLAIMER,
                **_epistemic_meta(clean_query, ()),
            }
        conn = sqlite3.connect(f"{resolved_idx.as_uri()}?mode=ro", uri=True, timeout=3.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA query_only=ON")
            has_tbl = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='unified_science_docs'"
            ).fetchone()
            if has_tbl is None:
                return {
                    "ok": True,
                    "status": "no_match",
                    "mode": "fts5_zero_llm",
                    "index_available": False,
                    "expanded_terms": spec["expanded_terms"],
                    "hits": [],
                    "counts_by_kind": _make_empty_counts(),
                    "answer_verified": False,
                    "not_a_diagnosis": True,
                    "disclaimer": EXTERNAL_EVIDENCE_DISCLAIMER,
                    **_epistemic_meta(clean_query, ()),
                }
            hits, counts = _query_fts_connection(conn, spec, allowed_kinds=allowed_kinds, limit=limit)
        finally:
            conn.close()
    else:
        lib_res = load_yamir_library_cards(library_root)
        radar_docs = load_science_radar_documents_ro(live_db_path)
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        try:
            _ensure_unified_fts_schema(conn)
            now_iso = utc_now_iso()
            for doc in (*lib_res["documents"], *radar_docs):
                _insert_doc_into_conn(conn, doc, indexed_at=now_iso)
            hits, counts = _query_fts_connection(conn, spec, allowed_kinds=allowed_kinds, limit=limit)
        finally:
            conn.close()

    return {
        "ok": True,
        "status": "candidates" if hits else "no_match",
        "mode": "fts5_zero_llm",
        "index_available": True,
        "expanded_terms": spec["expanded_terms"],
        "hits": hits,
        "counts_by_kind": counts,
        "answer_verified": False,
        "not_a_diagnosis": True,
        "disclaimer": EXTERNAL_EVIDENCE_DISCLAIMER,
        **_epistemic_meta(clean_query, hits),
    }
