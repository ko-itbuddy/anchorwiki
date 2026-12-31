"""Data exchanged with the native review window."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

AI_SESSION_VARS = ("CLAUDECODE", "CODEX_SANDBOX", "HARNESS_TEAM_PROJECT", "HARNESS_TEAM_ROLE", "ANTIGRAVITY_CLI", "CI")
HUMAN_ONLY = (
    "검토 창은 사람이 터미널과 화면에서 직접 열어야 합니다. "
    "A person must open the review window from an interactive terminal with a display."
)


class HumanSessionRequired(PermissionError):
    """The review window requires an interactive human session."""


def require_human(env: Mapping[str, str], *, stdin_tty: bool, display: bool) -> None:
    if not stdin_tty or not display or any(key.upper() in AI_SESSION_VARS for key in env):
        raise HumanSessionRequired(HUMAN_ONLY)


@dataclass(frozen=True)
class Excerpt:
    source: str
    text: str = ""
    old_text: str | None = None
    current_text: str | None = None
    changed: bool = False


@dataclass(frozen=True)
class WindowItem:
    row_key: str
    row_sha256: str
    next_round: int
    statement: str
    evidence: tuple[Excerpt, ...]
    evidence_ok: bool

    def has_displayable_evidence(self) -> bool:
        return self.evidence_ok and bool(self.evidence) and all(
            piece.text.strip() and not piece.changed for piece in self.evidence
        )


@dataclass(frozen=True)
class WindowVerdict:
    row_key: str
    row_sha256: str
    verdict: str
    reason: str


def validate_verdicts(
    raw: object, queue: Sequence[WindowItem], env: Mapping[str, str], *, stdin_tty: bool, display: bool,
) -> list[WindowVerdict]:
    require_human(env, stdin_tty=stdin_tty, display=display)
    if not isinstance(raw, list):
        raise ValueError("검토 결과는 목록이어야 합니다.")
    by_key = {item.row_key: item for item in queue}
    decisions: list[WindowVerdict] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict) or entry.keys() != {"row_key", "row_sha256", "verdict", "reason"}:
            raise ValueError("검토 결과의 필드가 올바르지 않습니다.")
        key, sha, verdict, reason = (entry[field] for field in ("row_key", "row_sha256", "verdict", "reason"))
        if not isinstance(key, str) or key in seen or (item := by_key.get(key)) is None or sha != item.row_sha256:
            raise ValueError("중복된 항목이 있거나 검토 결과가 대기열과 일치하지 않습니다.")
        if verdict not in ("pass", "refuted") or not isinstance(reason, str) or not reason.strip():
            raise ValueError("판정과 사유를 확인해 주세요.")
        if verdict == "pass" and not item.has_displayable_evidence():
            raise ValueError("확인 가능한 현재 근거가 모두 있어야 맞음으로 판정할 수 있습니다.")
        seen.add(key)
        decisions.append(WindowVerdict(key, item.row_sha256, verdict, reason.strip()))
    return decisions
