"""Curated prompts library and safe read-only extractor from Personal notes."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Sequence

from ..config import EXPERIMENTS_DIR, SAFE_NOTES_ROOTS

FORBIDDEN_DIR_NAMES = {
    "private",
    ".git",
    ".obsidian",
    ".trash",
    "node_modules",
    "__pycache__",
}


def _clean_line(line: str) -> str:
    text = re.sub(r"^[\s#>*\-•\d\.)\]]+", "", line).strip()
    text = re.sub(r"\[\[([^\|\]]+\|)?([^\]]+)\]\]", r"\2", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def suggest_recent_insights(
    roots: Sequence[Path] = SAFE_NOTES_ROOTS, limit: int = 3
) -> List[Dict[str, str]]:
    """Safely inspect recent Personal markdown files for open questions/insights."""
    candidates: List[tuple[float, Path]] = []
    for root in roots:
        if not root.exists():
            continue
        for md in root.rglob("*.md"):
            if any(part.startswith(".") or part in FORBIDDEN_DIR_NAMES for part in md.parts):
                continue
            try:
                candidates.append((md.stat().st_mtime, md))
            except OSError:
                continue

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    picked: List[Dict[str, str]] = []
    seen_texts = set()

    for _, md in candidates[:20]:
        if len(picked) >= limit:
            break
        try:
            content = md.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        # Strip YAML frontmatter
        if content.startswith("---"):
            parts = content.split("---", 2)
            if len(parts) == 3:
                content = parts[2]

        lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
        # Prefer explicit open questions first, then concise headings/insights
        question_lines = [ln for ln in lines if "?" in ln and 20 <= len(ln) <= 180]
        chosen_raw = question_lines[0] if question_lines else None

        if chosen_raw is None:
            for ln in lines:
                lower = ln.lower()
                if any(
                    k in lower
                    for k in ("вопрос", "гипотез", "инсайт", "решен", "важно", "идея")
                ) and 20 <= len(ln) <= 180:
                    chosen_raw = ln
                    break

        if chosen_raw is None:
            continue

        clean = _clean_line(chosen_raw)
        if len(clean) < 18 or clean.lower() in seen_texts:
            continue
        seen_texts.add(clean.lower())
        prompt_text = (
            clean
            if clean.endswith("?")
            else f"Подумай спокойно над этой заметкой из {md.stem}: {clean}"
        )
        picked.append(
            {
                "id": f"note_{len(picked) + 1}",
                "source": f"Заметка: {md.stem}",
                "text": prompt_text,
            }
        )

    return picked


class PromptLibrary:
    """Manages starter prompts, user prompts, and note-based suggestions."""

    def __init__(self, prompts_file: Path = EXPERIMENTS_DIR / "prompts.json") -> None:
        self.prompts_file = Path(prompts_file)

    def load_curated(self) -> List[Dict[str, str]]:
        if not self.prompts_file.is_file():
            return []
        try:
            data = json.loads(self.prompts_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
        return []

    def suggest_three(self, roots: Sequence[Path] = SAFE_NOTES_ROOTS) -> List[Dict[str, str]]:
        from_notes = suggest_recent_insights(roots=roots, limit=3)
        curated = self.load_curated()
        result: List[Dict[str, str]] = list(from_notes)
        seen = {item["text"].lower() for item in result}
        for item in curated:
            if len(result) >= 3:
                break
            if item.get("text", "").lower() not in seen:
                result.append(item)
                seen.add(item["text"].lower())
        return result[:3]
