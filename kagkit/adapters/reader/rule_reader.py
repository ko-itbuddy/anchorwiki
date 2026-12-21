"""Zero-LLM deterministic rule-based reader adapter implementing ReaderPort."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{2,}|[가-힣]{2,}")
_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "있는",
        "하는",
        "한다",
        "합니다",
        "그리고",
        "대한",
        "통해",
        "위해",
        "경우",
        "에서",
        "으로",
    }
)


class RuleReaderAdapter:
    name = "rule"
    model = "deterministic-v1"

    def read_document(
        self, title: str, text: str, *, image_bytes: bytes | None = None
    ) -> dict[str, Any]:
        lines = [ln.strip().lstrip("#").strip() for ln in text.splitlines() if ln.strip()]
        summary = lines[0][:200] if lines else title.strip()
        counts: Counter[str] = Counter()
        for tok in _WORD_RE.findall(f"{title} {text}"):
            low = tok.lower()
            if low not in _STOPWORDS:
                counts[low] += 1
        keywords = [w for w, _ in counts.most_common(8)]
        return {
            "backend": self.name,
            "model": self.model,
            "summary": summary,
            "keywords": keywords,
        }
