"""Pure formatting and action metadata for Gungye Wiki plugin attachment, live activity, and elapsed time.

Zero IO, zero subprocesses, zero regular expressions.
"""

from __future__ import annotations

from collections.abc import Sequence

ACTION_LABELS: dict[str, str] = {
    "answer": "질문 조회",
    "ask": "질문 조회",
    "query": "질문 조회",
    "update": "원본 동기화",
    "fetch": "원본 동기화",
    "ingest": "원본 동기화",
    "extract": "원본 동기화",
    "map": "코드 지도 추출",
    "ddl": "코드 지도 추출",
    "check": "무결성 검사",
    "record": "지식 기록",
    "delete": "지식 기록",
    "split": "지식 기록",
    "move_wiki": "지식 기록",
    "import_items": "지식 기록",
    "clear_old_text": "지식 기록",
    "review": "근거 검토",
    "promote": "근거 검토",
    "words": "키워드 매핑",
    "build": "저장소 빌드",
    "migrate": "저장소 빌드",
    "log": "작업·교훈 기록",
    "init": "위키 설정",
    "peers": "위키 설정",
    "default": "위키 설정",
    "clone": "위키 설정",
    "pack": "위키 설정",
    "doctor": "환경 점검",
    "self": "환경 점검",
    "list": "환경 점검",
    "install": "환경 점검",
    "uninstall": "환경 점검",
    "setup": "환경 점검",
    "kb-reader": "위키 탐색 에이전트",
    "kb-finder": "위키 탐색 에이전트",
    "kb-part-reader": "위키 탐색 에이전트",
    "kb-writer": "위키 기록 에이전트",
    "kb-reviewer": "독립 검증 에이전트",
}

MAX_LABEL_CHARS = 32


def format_elapsed(ms: int) -> str:
    """Format elapsed milliseconds concisely: `0.4s`, `12.3s`, or `1m23s`."""
    clamped = max(0, int(ms))
    if clamped < 60_000:
        return f"{clamped / 1000:.1f}s"
    total_s = clamped // 1000
    return f"{total_s // 60}m{total_s % 60}s"


def _clean_token(text: str) -> str:
    safe = "".join(ch for ch in text if ch.isprintable() and ch not in "\r\n\t")
    return safe.strip()[:MAX_LABEL_CHARS]


def short_kb_label(raw_kb: str | None) -> str:
    """Short, path-safe KB display label (`@name` or folder basename, never a full path)."""
    if not raw_kb:
        return ""
    cleaned = raw_kb.strip().strip("'\"")
    if not cleaned:
        return ""
    if cleaned.startswith("@"):
        return _clean_token(cleaned)
    norm = cleaned.replace("\\", "/").rstrip("/")
    if not norm:
        return ""
    parts = [part for part in norm.split("/") if part]
    if not parts:
        return ""
    base = parts[-2] if len(parts) >= 2 and parts[-1].lower() == "kb" else parts[-1]
    return _clean_token(base)


def extract_kb_arg(argv: Sequence[str]) -> str:
    """Extract a short KB label from `--kb <val>` or `--kb=<val>` in CLI arguments."""
    idx = 0
    size = len(argv)
    while idx < size:
        token = str(argv[idx])
        if token == "--kb" and idx + 1 < size:
            return short_kb_label(str(argv[idx + 1]))
        if token.startswith("--kb="):
            return short_kb_label(token[5:])
        idx += 1
    return ""


def action_label(verb: str) -> str:
    """Korean display label for a known Gungye Wiki verb or subagent."""
    return ACTION_LABELS.get(verb.strip().lower(), "작업 실행")


def format_ready_line(version: str, wiki_count: int, default_kb: str, jev_on: bool) -> str:
    """Single-line session attachment banner (mirroring JAO's ready line)."""
    if wiki_count > 0 and default_kb:
        clean_default = short_kb_label(default_kb).lstrip("@")
        wiki_part = f"위키 {wiki_count}개 (기본 @{clean_default})" if clean_default else f"위키 {wiki_count}개"
    elif wiki_count > 0:
        wiki_part = f"위키 {wiki_count}개"
    else:
        wiki_part = "등록된 위키 없음"
    jev_part = "켜짐" if jev_on else "꺼짐"
    return f"Gungye Wiki {version} · 연결됨 · {wiki_part} · Jev {jev_part}"


def format_activity_line(
    verb: str,
    kb_label: str = "",
    *,
    elapsed_ms: int | None = None,
    ok: bool = True,
    running: bool = False,
) -> str:
    """Single-line live activity or completion notice with elapsed time."""
    label = action_label(verb)
    detail_parts = [part for part in (verb.strip(), short_kb_label(kb_label)) if part]
    detail = " ".join(detail_parts)
    head = f"Gungye Wiki ● {label}" if running else f"Gungye Wiki · {label}"
    if detail:
        head = f"{head} ({detail})"
    status = "실행 중" if running else ("완료" if ok else "실패")
    took = f" · {format_elapsed(elapsed_ms)}" if elapsed_ms is not None else ""
    return f"{head} · {status}{took}"
