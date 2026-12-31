"""Pre/Post tool activity tracker for Gungye Wiki commands and `kb-*` subagents.

Standalone Python >= 3.8 module: zero `re`, zero network, zero subprocesses, fail-open exit 0.
Never stores raw shell commands, questions, or agent prompts; only verb, short KB label, and timing.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

EVENTS = ("claude", "codex", "gemini", "agy")
_SHELL_TOOLS = frozenset({
    "Bash", "PowerShell", "run_command", "exec_command", "shell", "local_shell", "run_shell_command",
})
_AGENT_TOOLS = frozenset({"Agent", "Task", "spawn_agent", "invoke_subagent", "invoke_agent"})
_KB_AGENTS = frozenset({"kb-reader", "kb-finder", "kb-part-reader", "kb-writer", "kb-reviewer"})
_ACTION_LABELS = {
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
_SHELL_VERBS = frozenset(name for name in _ACTION_LABELS if not name.startswith("kb-"))
_MAX_PENDING_LINES = 5
_MAX_KB_CHARS = 32
_MAX_MATCH_AGE_S = 10.0


def _cache_root() -> Path:
    base = os.environ.get("GUNGYE_WIKI_CACHE_DIR")
    return (Path(base) if base else Path.home() / ".cache" / "gungye-wiki") / "activity"


def _safe_id(raw: Any) -> str:
    text = str(raw or "").strip()
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in text)
    return cleaned[:80]


def _clean_token(text: str) -> str:
    safe = "".join(ch for ch in text if ch.isprintable() and ch not in "\r\n\t")
    return safe.strip()[:_MAX_KB_CHARS]


def _short_kb(raw_kb: str) -> str:
    cleaned = raw_kb.strip().strip("'\"")
    if not cleaned:
        return ""
    if cleaned.startswith("@"):
        return _clean_token(cleaned)
    norm = cleaned.replace("\\", "/").rstrip("/")
    parts = [part for part in norm.split("/") if part]
    if not parts:
        return ""
    base = parts[-2] if len(parts) >= 2 and parts[-1].lower() == "kb" else parts[-1]
    return _clean_token(base)


def _basename(token: str) -> str:
    return token.strip().strip("'\"").replace("\\", "/").rsplit("/", 1)[-1].lower()


def _format_elapsed(ms: int) -> str:
    clamped = max(0, int(ms))
    if clamped < 60_000:
        return f"{clamped / 1000:.1f}s"
    total_s = clamped // 1000
    return f"{total_s // 60}m{total_s % 60}s"


def _format_line(verb: str, kb: str, *, elapsed_ms: int | None, ok: bool) -> str:
    label = _ACTION_LABELS.get(verb.lower(), "작업 실행")
    detail = " ".join(part for part in (verb.strip(), _short_kb(kb)) if part)
    head = f"Gungye Wiki · {label}"
    if detail:
        head = f"{head} ({detail})"
    status = "완료" if ok else "실패"
    took = f" · {_format_elapsed(elapsed_ms)}" if elapsed_ms is not None else ""
    return f"{head} · {status}{took}"


def _write_json(path: Path, data: Any) -> None:
    try:
        act_dir = _cache_root()
        cache_root = act_dir.parent
        cache_root.parent.mkdir(parents=True, exist_ok=True)
        for folder in (cache_root, act_dir, path.parent):
            folder.mkdir(mode=0o700, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{time.monotonic_ns()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        os.replace(tmp, path)
    except OSError:
        return


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None


def _tokens(command: str) -> list[str]:
    try:
        return shlex.split(command, posix=True)
    except ValueError:
        return command.split()


def _extract_kb(tokens: Sequence[str]) -> str:
    for idx, tok in enumerate(tokens):
        if tok == "--kb" and idx + 1 < len(tokens):
            return _short_kb(tokens[idx + 1])
        if tok.startswith("--kb="):
            return _short_kb(tok[5:])
    return ""


def _is_gungye_wiki_script(norm: str, cwd: str) -> bool:
    low = norm.lower()
    if "gungye-wiki" in low or "gungye-wiki" in low:
        return True
    base = Path(cwd) if cwd else Path.cwd()
    return any((place / "gungye_wiki" / "__init__.py").is_file() for place in (base, *base.parents))


def _detect_shell_verb(command: str, cwd: str = "") -> tuple[str, str] | None:
    tokens = _tokens(command)
    kb = _extract_kb(tokens)
    for idx, tok in enumerate(tokens):
        norm = tok.strip().strip("'\"").replace("\\", "/")
        base = _basename(norm)
        if base in ("gye", "gye.cmd", "gye.py"):
            after = tokens[idx + 1].strip("'\"").lower() if idx + 1 < len(tokens) else ""
            if after in _SHELL_VERBS:
                return after, kb
            continue
        if base.endswith(".py") and ("/scripts/" in norm or norm.startswith("scripts/")):
            stem = base[:-3]
            if stem in _SHELL_VERBS and _is_gungye_wiki_script(norm, cwd):
                return stem, kb
        if norm.startswith("scripts.") and len(norm) > 8:
            stem = norm[8:].lower()
            if stem in _SHELL_VERBS and _is_gungye_wiki_script(norm, cwd):
                return stem, kb
    return None


def _detect_agent_role(tool_input: Mapping[str, Any]) -> str | None:
    for key in ("subagent_type", "agent_type", "agent_name", "TypeName", "Role"):
        val = str(tool_input.get(key) or "").strip()
        if not val:
            continue
        short = val.rsplit(":", 1)[-1].lower()
        if short in _KB_AGENTS:
            return short
    return None


def _unpack_call(agent: str, data: Mapping[str, Any]) -> tuple[str, dict[str, Any], str]:
    if agent == "agy":
        tc = data.get("toolCall")
        if not isinstance(tc, dict):
            return "", {}, ""
        args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
        return str(tc.get("name") or ""), args, _safe_id(tc.get("id"))
    name = str(data.get("tool_name") or "")
    inp = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    call_id = _safe_id(data.get("tool_use_id") or data.get("call_id"))
    return name, inp, call_id


def _detect_action(agent: str, data: Mapping[str, Any]) -> tuple[str, str, str] | None:
    name, inp, call_id = _unpack_call(agent, data)
    if name in _SHELL_TOOLS:
        cmd = str(inp.get("command") or inp.get("CommandLine") or "")
        cwd = str(inp.get("Cwd") or inp.get("cwd") or data.get("cwd") or "")
        found = _detect_shell_verb(cmd, cwd) if cmd else None
        if found is None:
            return None
        return found[0], found[1], call_id
    if name in _AGENT_TOOLS:
        role = _detect_agent_role(inp)
        if role is None:
            return None
        return role, "", call_id
    return None


def _failed(data: Mapping[str, Any]) -> bool:
    if data.get("error"):
        return True
    resp = data.get("tool_response")
    if isinstance(resp, dict):
        if resp.get("is_error") is True or resp.get("error"):
            return True
        code = resp.get("exit_code")
        if isinstance(code, int) and code != 0:
            return True
    return False


def _in_a_clone(folder: str) -> bool:
    here = Path(folder)
    return any((place / "agent-src" / "hooks" / "activity.py").is_file() for place in (here, *here.parents))


def _maintainer_skills(folder: str, agent: str) -> Path | None:
    here = Path(folder)
    for place in (here, *here.parents):
        if (place / "agent-src/contributor").is_dir() and (place / "agent-src/hooks/activity.py").is_file():
            return place / (".agents" if agent in ("codex", "agy") else f".{agent}") / "skills"
    return None


def _maintainer_reminder(agent: str, data: Mapping[str, Any]) -> str:
    """Short post-command reminder for commits, merges, PRs, issues, and release checks inside an Gungye Wiki clone."""
    name, inp, _ = _unpack_call(agent, data)
    if name not in _SHELL_TOOLS:
        return ""
    cwd = str(inp.get("Cwd") or inp.get("cwd") or data.get("cwd") or Path.cwd())
    skills = _maintainer_skills(cwd, agent)
    if skills is None:
        return ""
    cmd = str(inp.get("command") or inp.get("CommandLine") or "")
    tokens = _tokens(cmd)
    if not tokens:
        return ""
    lowered = [_basename(t) for t in tokens]
    for idx, base in enumerate(lowered):
        nxt = lowered[idx + 1] if idx + 1 < len(lowered) else ""
        if base == "git" and nxt in ("commit", "merge") and (skills / "who-does-what/SKILL.md").is_file():
            return (
                "Gungye Wiki (clone): check hexagonal imports, dead code, `scripts/project.py --check`, "
                "and linked GitHub issues / Project #7 (`who-does-what`)."
            )
        if base == "gh" and nxt in ("pr", "issue") and (skills / "who-does-what/SKILL.md").is_file():
            return (
                "Gungye Wiki (clone): keep Project #7 (`Gungye Wiki 현황판`) status and milestone aligned (`who-does-what`)."
            )
        if base == "check_release.py" and all((skills / name / "SKILL.md").is_file() for name in ("release", "publish")):
            return (
                "Gungye Wiki (clone): verify all `release`/`publish` gate records before tagging or publishing."
            )
    return ""


def note_start(agent: str, data: Mapping[str, Any]) -> None:
    """Record the start of an Gungye Wiki command or `kb-*` subagent (called fail-open by guards)."""
    action = _detect_action(agent, data)
    if action is None:
        return
    verb, kb, call_id = action
    root = _cache_root()
    started_at = time.time()
    entry = {
        "state": "running",
        "verb": verb,
        "label": _ACTION_LABELS.get(verb.lower(), "작업 실행"),
        "kb": kb,
        "started_at": started_at,
    }
    if call_id:
        _write_json(root / "calls" / f"{call_id}.json", entry)
    _write_json(root / "current.json", entry)


def _push_agy_line(conversation_id: str, line: str) -> None:
    cid = _safe_id(conversation_id)
    if not cid:
        return
    path = _cache_root() / f"agy-{cid}.json"
    existing = _read_json(path)
    lines = [str(item) for item in existing if isinstance(item, str)] if isinstance(existing, list) else []
    lines.append(line)
    _write_json(path, lines[-_MAX_PENDING_LINES:])


def pop_agy_lines(conversation_id: str) -> list[str]:
    """Atomically drain queued Gungye Wiki activity lines for an `agy` conversation."""
    cid = _safe_id(conversation_id)
    if not cid:
        return []
    path = _cache_root() / f"agy-{cid}.json"
    if not path.is_file():
        return []
    claimed = path.with_name(f".{path.name}.{os.getpid()}.{time.monotonic_ns()}.pop")
    try:
        os.replace(path, claimed)
    except OSError:
        return []
    raw = _read_json(claimed)
    try:
        claimed.unlink(missing_ok=True)
    except OSError:
        pass
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw if isinstance(item, str) and item.strip()]


def _resolve_completion(agent: str, data: Mapping[str, Any]) -> tuple[str, str, int | None, bool] | None:
    _, _, call_id = _unpack_call(agent, data)
    root = _cache_root()
    start_rec: dict[str, Any] | None = None
    if call_id:
        call_path = root / "calls" / f"{call_id}.json"
        if call_path.is_file():
            loaded = _read_json(call_path)
            if isinstance(loaded, dict):
                start_rec = loaded
            try:
                call_path.unlink(missing_ok=True)
            except OSError:
                pass
    action = _detect_action(agent, data)
    if start_rec is None and action is None:
        return None
    verb = str((start_rec or {}).get("verb") or (action[0] if action else ""))
    kb = str((start_rec or {}).get("kb") or (action[1] if action else ""))
    now = time.time()
    elapsed_ms: int | None = None
    ok = not _failed(data)
    current = _read_json(root / "current.json")
    if isinstance(current, dict) and current.get("verb") == verb and str(current.get("kb") or "") == kb:
        finished_at = current.get("finished_at")
        started_floor = float(start_rec["started_at"]) if start_rec is not None and isinstance(start_rec.get("started_at"), (int, float)) else None
        if (
            isinstance(finished_at, (int, float))
            and abs(now - float(finished_at)) <= _MAX_MATCH_AGE_S
            and (started_floor is None or float(finished_at) >= started_floor)
            and isinstance(current.get("elapsed_ms"), (int, float))
        ):
            elapsed_ms = int(current["elapsed_ms"])
            if current.get("ok") is False:
                ok = False
    if elapsed_ms is None and start_rec is not None and isinstance(start_rec.get("started_at"), (int, float)):
        elapsed_ms = int(max(0.0, now - float(start_rec["started_at"])) * 1000)
    if verb:
        _write_json(
            root / "current.json",
            {
                "state": "done" if ok else "failed",
                "verb": verb,
                "label": _ACTION_LABELS.get(verb.lower(), "작업 실행"),
                "kb": kb,
                "finished_at": now,
                "elapsed_ms": elapsed_ms if elapsed_ms is not None else 0,
                "ok": ok,
            },
        )
    return verb, kb, elapsed_ms, ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Emit Gungye Wiki PostToolUse activity and elapsed time.")
    parser.add_argument("--agent", choices=list(EVENTS), default="claude")
    parser.add_argument("--plugin", action="store_true", help="started by the plugin, for a session in any folder")
    parser.add_argument("--folder", default="", help="where that session is, when the message does not say it")
    args = parser.parse_args(argv)
    noop = "{}\n" if args.agent == "agy" else ""
    try:
        raw = sys.stdin.buffer.read()
        data = json.loads(raw.decode("utf-8")) if raw.strip() else {}
        if not isinstance(data, dict):
            sys.stdout.write(noop)
            return 0
        if args.plugin and _in_a_clone(str(data.get("cwd") or args.folder or Path.cwd())):
            sys.stdout.write(noop)
            return 0
        done = _resolve_completion(args.agent, data)
        reminder = "" if args.plugin else _maintainer_reminder(args.agent, data)
        if done is None and not reminder:
            sys.stdout.write(noop)
            return 0
        lines: list[str] = []
        if done is not None:
            verb, kb, elapsed_ms, ok = done
            lines.append(_format_line(verb, kb, elapsed_ms=elapsed_ms, ok=ok))
        if reminder:
            lines.append(reminder)
        if args.agent == "agy":
            for item in lines:
                _push_agy_line(str(data.get("conversationId") or ""), item)
            sys.stdout.write("{}\n")
        else:
            payload: dict[str, object] = {"systemMessage": "\n".join(lines)}
            if reminder:
                payload["hookSpecificOutput"] = {"hookEventName": "PostToolUse", "additionalContext": reminder}
            sys.stdout.buffer.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
    except Exception:  # noqa: BLE001 - an activity notice must never break a session
        sys.stdout.write(noop)
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
