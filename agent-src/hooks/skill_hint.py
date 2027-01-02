"""Prompt hook for Claude Code, Codex CLI, Gemini CLI and Antigravity: name the skill that fits the user's words.

Reads the hook JSON on stdin, looks the prompt up in `agent-src/triggers.toml` and prints one
line of context naming at most one skill. A second line, only when the log skill is available, says that
the message looks like a correction, so that a lesson is stored at once. Matching lessons are shown once per conversation.
It never blocks: any failure ends in exit 0 and no output.
`scripts/project.py` registers it for each of them, in the clone and in the plugin (`--plugin`).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tomllib
import unicodedata
from fnmatch import fnmatch
from pathlib import Path

AGENT_SRC = Path(__file__).resolve().parents[1]
MAX_PROMPT = 2000  # longer messages are briefs or pasted text, not ordinary talk
CORRECTION_SIGNS = 300  # people say at the start that something is wrong; further on stand logs and quotes
# Words of somebody who sets right what was just done. A bare "아니" or "wrong" is in too many other sentences.
_CORRECTION = re.compile(
    r"^아니(?:야|지|거든|라고|라니까)?(?=[\s,.!~…])(?!\W+(?:괜찮|됐|아직|필요))|^아닌데|^땡"
    r"|(?:그게|그거|그건|이게|이거|이건|그 뜻이|그 말이|그런 뜻이|라는 게|하라는 게) 아니(?:라(?!면)|야(?!\s*\?)|고|잖|지(?!\s*\?)|었)"
    r"|왜 (?:또|자꾸|계속|아직도|맘대로|마음대로)(?!.{0,20}[는은]지)|또 (?:같은 (?:오류|에러|실수|문제|말)|틀|그러|그랬|깨졌|실패(?!.{0,3}다고)|안 [되돼])"
    r"|잘못 ?(?:했|됐(?!을)|이해|알아|알았|짚|봤|썼|넣었|고쳤|만들었|읽었)"
    r"|틀렸(?!을|다면|는지|나\b)|(?:말했|그랬|했|랬)잖아|(?:라|다|자)니까(?:[\s,.!?~]|$)|라고 했(?:는데|지)|아직도 안|실수(?:를)? (?:또 )?했(?:어|네|잖)|엉뚱한"
    r"|(?:시킨|부탁한|말한) 적|내 말은|하면 안 되지|왜 .{0,15}(?:지웠|바꿨|건드|없앴)"
    r"|^(?:no|nope|nah)\b(?! (?:problem|worries|need|thanks|rush|idea|one|more|matter|longer|changes?|further)\b)"
    r"|(?<!if )\b(?:that|this|it)(?:'s| is| was) (?:wrong|incorrect|not (?:right|correct|what|how|it\b))|\b(?:that|this) isn't (?:right|correct|what|how|it\b)"
    r"|\bnot what i (?:asked|meant|wanted|said)|\bi (?:told you|already (?:said|told)|asked (?:you )?for|said)\b"
    r"|(?<!if )\byou (?:forgot|missed|misunderstood|misread|broke|ignored|got (?:it|that|this) wrong|should(?:n't| not) have|keep )"
    r"|\bwhy (?:did you (?:delete|remove|change|touch|break|skip|ignore|stop)|(?:do|are) you (?:still|always))\b|(?<!is it )\bstill (?:broken|failing|fails|wrong|not working)|\b(?:same|this) (?:error|mistake|problem|bug) again"
    r"|\bdon't do (?:that|this)|^wrong\b|\bstop (?:doing|adding|changing)")
EVENTS = {"claude": "UserPromptSubmit", "codex": "UserPromptSubmit", "gemini": "BeforeAgent", "agy": "PreInvocation"}


def load_table(root: Path = AGENT_SRC) -> dict[str, dict[str, list[str]]]:
    return tomllib.loads((root / "triggers.toml").read_text(encoding="utf-8"))


def disabled_skills(root: Path = AGENT_SRC) -> list[str]:
    path = root.parent / ".skillignore"
    if not path.is_file():
        return []
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def _occurs(word: str, text: str) -> bool:
    if not word.isascii():
        return word in text
    stem = word.removesuffix("*")
    end = "" if word.endswith("*") else r"(?![a-z0-9_])"
    return re.search(rf"(?<![a-z0-9_]){re.escape(stem)}{end}", text) is not None


def pick_skill(prompt: str, table: dict[str, dict[str, list[str]]], disabled: list[str] | None = None) -> str | None:
    text = prompt.strip().lower()
    if not text or text.startswith("/") or len(text) > MAX_PROMPT:
        return None
    best, best_words = None, 0
    for skill, row in table.items():
        if any(fnmatch(skill, pattern) for pattern in disabled or []):
            continue
        for entry in row["match"]:
            words = entry.lower().split()
            if len(words) > best_words and all(_occurs(word, text) for word in words):
                best, best_words = skill, len(words)
    return best


def looks_like_a_correction(prompt: str) -> bool:
    text = unicodedata.normalize("NFC", prompt.strip()).lower().replace("\N{RIGHT SINGLE QUOTATION MARK}", "'")
    return len(text) <= MAX_PROMPT and _CORRECTION.search(text[:CORRECTION_SIGNS]) is not None


def has_a_work_log() -> bool:
    """`gye log init` leaves this file; see gungye_wiki/adapters/own_log.py, which this hook does not load."""
    base = os.environ.get("GUNGYE_WIKI_CONFIG_DIR")
    return ((Path(base) if base else Path.home() / ".config" / "gungye-wiki") / "work-log.toml").is_file()


def in_a_clone(folder: str) -> bool:
    """There the hook of the clone names the skill already."""
    here = Path(folder)
    return any((place / "agent-src" / "hooks" / "skill_hint.py").is_file() for place in (here, *here.parents))


_CLONE_SKILL_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("who-does-what", ("현황판", "마일스톤", "프로젝트 보드", "project #7", "project board", "milestone")),
    ("plan-release", ("plan a release", "릴리스 계획", "릴리즈 계획")),
    ("newcomer-trial", ("newcomer trial", "신규 사용자 시험")),
    ("release", ("릴리즈", "릴리스", "release note", "release gate", "tag v")),
    ("publish", ("푸시 감사", "공개 점검", "security_audit", "check_release", "publish")),
    ("change", ("헥사곤", "죽은 코드", "데드 코드", "dead code", "hexagonal")),
    ("contribute", ("pr 올", "pr 열", "ready_for_pr", "open pr", "open a pr", "submit pr")),
)


def pick_clone_skill(prompt: str, skills_dir: Path) -> str | None:
    """Return the first matching contributor or maintainer skill installed for this CLI."""
    text = prompt.strip().lower()
    if not text or text.startswith("/") or len(text) > MAX_PROMPT:
        return None
    for skill, words in _CLONE_SKILL_WORDS:
        if any(word in text for word in words) and (skills_dir / skill / "SKILL.md").is_file():
            return skill
    return None


def render(
    agent: str,
    skill: str | None,
    plugin: bool = False,
    corrects: bool = False,
    user_lines: list[str] | None = None,
    clone_skill: str | None = None,
    lessons: str = "",
) -> str:
    whose = " of the plugin gungye-wiki" if plugin else ""
    hints = [f"Gungye Wiki: if this message is about the knowledge base or its sources, use the `{skill}` skill{whose}."] if skill else []
    if clone_skill:
        hints.append(
            f"Gungye Wiki (clone): use the `{clone_skill}` skill installed in this clone."
        )
    if corrects:
        hints.append(f"Gungye Wiki: if this message corrects your work, store the lesson now, unasked: `log` skill{whose}, \"Learn at once\".")
    if lessons:
        hints.append(lessons)
    message = "\n".join(hints)
    if agent == "agy":
        step: dict[str, object] = {"systemMessage": message}
        if user_lines:
            step["metadata"] = {"user_markdown": "\n".join(user_lines)}
        return json.dumps({"injectSteps": [{"systemMessage": step}]}, ensure_ascii=False)
    output = {"hookEventName": EVENTS[agent], "additionalContext": message}
    return json.dumps({"hookSpecificOutput": output}, ensure_ascii=False)


def _pop_agy_activity(data: dict[str, object]) -> list[str]:
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        from activity import pop_agy_lines

        return pop_agy_lines(str(data.get("conversationId") or ""))
    except Exception:  # noqa: BLE001
        return []


def _prompt_lessons(prompt: str, data: dict[str, object], folder: str, agent: str) -> str:
    before = sys.dont_write_bytecode
    sys.path.insert(0, str(AGENT_SRC / "hooks"))
    try:
        sys.dont_write_bytecode = True
        from lesson_support import lesson_use_case, session_id

        return lesson_use_case().lessons_for_prompt(prompt, folder, session_id(data), agent=agent, helper=str(data.get("agent_id") or ""))
    except Exception:  # noqa: BLE001
        return ""
    finally:
        sys.dont_write_bytecode = before
        sys.path.pop(0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Name the skill that fits a prompt.")
    parser.add_argument("--agent", choices=list(EVENTS), default="claude")
    parser.add_argument("--plugin", action="store_true", help="started by the plugin, for a session in any folder")
    parser.add_argument("--folder", default="", help="where that session is, when the message does not say it")
    args = parser.parse_args(argv)
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if not isinstance(data, dict):
            return 0
        session_folder = str(data.get("cwd") or args.folder or Path.cwd())
        if args.plugin and in_a_clone(session_folder):
            return 0
        if args.agent == "agy":
            activity_lines = _pop_agy_activity(data)
            if data.get("invocationNum", 0) != 0:
                if activity_lines:
                    sys.stdout.buffer.write((render("agy", None, args.plugin, False, activity_lines) + "\n").encode("utf-8"))
                return 0
            prompt = str(data.get("lastUserInput") or data.get("prompt") or "")
        else:
            activity_lines = []
            prompt = str(data.get("prompt", ""))
        disabled = disabled_skills()
        skill = pick_skill(prompt, load_table(), disabled)
        clone_skill = None
        log_ok = args.plugin
        if not args.plugin:
            folder = ".agents" if args.agent in ("codex", "agy") else f".{args.agent}"
            skills_dir = AGENT_SRC.parent / folder / "skills"
            log_ok = (skills_dir / "log" / "SKILL.md").is_file()
            if skill and not (skills_dir / skill / "SKILL.md").is_file():
                skill = None
            if skill is None and (AGENT_SRC / "contributor").is_dir():
                clone_skill = pick_clone_skill(prompt, skills_dir)
        corrects = log_ok and looks_like_a_correction(prompt) and not any(fnmatch("log", pattern) for pattern in disabled)
        lessons = _prompt_lessons(prompt, data, session_folder, args.agent)
        if skill or clone_skill or corrects or activity_lines or lessons:
            output = render(args.agent, skill, args.plugin, corrects, activity_lines, clone_skill, lessons)
            sys.stdout.buffer.write((output + "\n").encode("utf-8"))
    except Exception:  # noqa: BLE001 - a hint must never stop the user's message
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
