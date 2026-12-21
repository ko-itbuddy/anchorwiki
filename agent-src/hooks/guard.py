"""Cross-agent PreToolUse guard hook for Claude Code, Codex CLI, and Antigravity (agy).

Blocks:
1. Direct writes to `kb/**/dumps`, store files (`kb.db*`, `.state/jsonstore.json`),
   and `packs/*/migrations/*` (already-applied migrations).
2. Reads of the narrow §10.3 secret file list (`.env*` except `.env.example`,
   `*.pem`, `*.key`, `*.p12`, `*.jks`, `*.keystore`, `id_rsa*`, `id_ed25519*`,
   `.netrc`, `.npmrc`, `.pypirc`, and filenames containing `secret` or `credential`).

Fails closed on unparsable input.
Output contract:
- claude / codex: print deny JSON on stdout + reason on stderr + exit 2 on block; exit 0 on allow.
- agy: ALWAYS exit 0 with strict JSON `{"decision":"deny","reason":...}` or `{"decision":"allow"}`.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

_WRITE_TOOLS = frozenset(
    {
        "Write",
        "Edit",
        "MultiEdit",
        "NotebookEdit",
        "write_file",
        "edit_file",
        "apply_patch",
        "replace",
    }
)
_READ_TOOLS = frozenset(
    {
        "Read",
        "Grep",
        "Glob",
        "read_file",
        "view_file",
        "grep_search",
        "glob",
        "read_many_files",
    }
)
_SHELL_TOOLS = frozenset({"Bash", "run_command", "shell", "exec_command", "run_shell_command"})

_PROTECTED_WRITE_RE = re.compile(
    r"(?:^|/)(?:dumps/[^/\s'\";]+|kb\.db[^\s'\";]*|\.state/jsonstore\.json|packs/[^/\s'\";]+/migrations/[^/\s'\";]+)$"
)
_PROTECTED_WRITE_IN_CMD_RE = re.compile(
    r"(?:^|[\s/'\"=])(?:(?:[^\s'\";]*/)?dumps/|kb\.db[^\s'\";]*|\.state/jsonstore\.json|packs/[^/\s'\";]+/migrations/[^\s'\";]+)"
)
_SHELL_WRITE_OP_RE = re.compile(
    r"(?:>>?|\btee\b|\bsed\s+-i|\bcp\b|\bmv\b|\brm\b|\btruncate\b|\binstall\b)"
)
_SHELL_READ_OP_RE = re.compile(
    r"(?:\bcat\b|\bhead\b|\btail\b|\bless\b|\bmore\b|\bgrep\b|\brg\b|\bsed\s+-n|\bawk\b)"
)

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\.env(?!\.example$)", re.IGNORECASE),
    re.compile(r"\.pem$", re.IGNORECASE),
    re.compile(r"\.key$", re.IGNORECASE),
    re.compile(r"\.p12$", re.IGNORECASE),
    re.compile(r"\.jks$", re.IGNORECASE),
    re.compile(r"\.keystore$", re.IGNORECASE),
    re.compile(r"^id_rsa", re.IGNORECASE),
    re.compile(r"^id_ed25519", re.IGNORECASE),
    re.compile(r"^\.netrc$", re.IGNORECASE),
    re.compile(r"^\.npmrc$", re.IGNORECASE),
    re.compile(r"^\.pypirc$", re.IGNORECASE),
    re.compile(r"secret", re.IGNORECASE),
    re.compile(r"credential", re.IGNORECASE),
)

_GATEWAY_CMD_RE = re.compile(
    r"\buv\s+run\s+(?:--[^\s]+\s+)*(?:\.\./)?scripts/(?:init|add_source|fetch|ingest|extract|record|review|promote|migrate|build|check|query|cache|eval|project|pack|refresh|design_unit|connect|reader|collab|skill_share|sync|answer|install|security_audit)\.py\b"
)


def _basename(path: str) -> str:
    norm = path.replace("\\", "/")
    return norm.rsplit("/", 1)[-1]


def _is_secret_path(path: str) -> str | None:
    clean = path.strip().strip("'\"")
    if not clean:
        return None
    base = _basename(clean)
    if base.lower() == ".env.example":
        return None
    for pat in _SECRET_PATTERNS:
        if pat.search(base):
            return f"reading secret file is blocked: {base}"
    return None


def _is_protected_write_path(path: str) -> str | None:
    norm = path.replace("\\", "/").strip().strip("'\"")
    if "/dumps/" in norm or norm.startswith("dumps/") or norm.endswith("/dumps"):
        return f"direct write to KB dumps is blocked: {norm}"
    if _PROTECTED_WRITE_RE.search(norm):
        return f"direct write to protected KB path is blocked: {norm}"
    return None


def _extract_tokens(command: str) -> list[str]:
    return re.findall(r"""(?:'[^']*'|"[^"]*"|\S+)""", command)


def _evaluate(tool_name: str, tool_input: dict[str, Any]) -> str | None:
    # File path candidates across Claude, Codex, and Antigravity.
    path_keys = ("file_path", "path", "Path", "TargetFile", "notebook_path", "dir_path", "pattern")
    target_paths = [
        str(tool_input[k]) for k in path_keys if k in tool_input and tool_input[k]
    ]

    if tool_name in _WRITE_TOOLS:
        for p in target_paths:
            reason = _is_protected_write_path(p)
            if reason:
                return reason
            sec = _is_secret_path(p)
            if sec:
                return sec
        patch_text = str(tool_input.get("patch", ""))
        if patch_text:
            for line in patch_text.splitlines():
                if line.startswith(("*** Update File:", "*** Add File:", "*** Delete File:")):
                    pp = line.split(":", 1)[1].strip()
                    reason = _is_protected_write_path(pp)
                    if reason:
                        return reason
        return None

    if tool_name in _READ_TOOLS:
        for p in target_paths:
            sec = _is_secret_path(p)
            if sec:
                return sec
        return None

    if tool_name in _SHELL_TOOLS:
        cmd = str(
            tool_input.get("command")
            or tool_input.get("CommandLine")
            or tool_input.get("cmd")
            or ""
        )
        if not cmd:
            return None
        # Allow legitimate gateway invocations as long as they do not chain secret reads or shell redirects to dumps.
        has_write_op = bool(_SHELL_WRITE_OP_RE.search(cmd))
        has_read_op = bool(_SHELL_READ_OP_RE.search(cmd))
        is_gateway = bool(_GATEWAY_CMD_RE.search(cmd))

        if has_read_op:
            tokens = _extract_tokens(cmd)
            prev_clean = ""
            for tok in tokens:
                clean_tok = tok.strip().strip("'\"")
                # Skip negated exclusion globs (e.g. `rg foo -g '!.env*'`, `--glob=!.env*`)
                # and values passed to `--exclude` / `--exclude-dir`.
                if (
                    clean_tok.startswith("!")
                    or re.match(r"^--(?:glob|exclude|exclude-dir)=!", clean_tok)
                    or clean_tok.startswith(("--exclude=", "--exclude-dir="))
                    or prev_clean in ("--exclude", "--exclude-dir")
                ):
                    prev_clean = clean_tok
                    continue
                sec = _is_secret_path(tok)
                if sec:
                    return sec
                prev_clean = clean_tok
        # Also block obvious secret file targets even without classic reader verb.
        if not is_gateway:
            for tok in _extract_tokens(cmd):
                if tok.startswith("-"):
                    continue
                if re.search(r"(?:^|/)\.env(?!\.example$)", tok, re.IGNORECASE) and (
                    has_read_op or has_write_op
                ):
                    return f"accessing .env file is blocked: {tok}"

        if has_write_op and _PROTECTED_WRITE_IN_CMD_RE.search(cmd):
            return "shell write to KB dumps, store file, or applied migrations is blocked; use gateway scripts"
        return None

    return None


def _normalize_input(agent: str, data: Any) -> tuple[str, dict[str, Any]]:
    if not isinstance(data, dict):
        raise ValueError("hook input must be a JSON object")
    if agent == "agy":
        tc = data.get("toolCall")
        if not isinstance(tc, dict):
            raise ValueError("agy input missing toolCall object")
        name = str(tc.get("name", ""))
        args = tc.get("args")
        if not isinstance(args, dict):
            args = {}
        return name, args
    name = str(data.get("tool_name", ""))
    inp = data.get("tool_input")
    if not name or not isinstance(inp, dict):
        raise ValueError("hook input missing tool_name or tool_input")
    return name, inp


def _emit(agent: str, decision: str, reason: str = "") -> int:
    if agent in ("agy", "gemini"):
        payload: dict[str, str] = {"decision": decision}
        if reason:
            payload["reason"] = reason
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
        sys.stdout.flush()
        return 0
    if decision == "deny":
        payload_cc = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
        sys.stdout.write(json.dumps(payload_cc, ensure_ascii=False, separators=(",", ":")) + "\n")
        sys.stdout.flush()
        sys.stderr.write(reason + "\n")
        sys.stderr.flush()
        return 2
    return 0


def _parse_agent(argv: list[str]) -> str:
    agent = "claude"
    i = 0
    while i < len(argv):
        if argv[i] == "--agent" and i + 1 < len(argv):
            agent = argv[i + 1].strip().lower()
            i += 2
        elif argv[i].startswith("--agent="):
            agent = argv[i].split("=", 1)[1].strip().lower()
            i += 1
        else:
            i += 1
    return agent if agent in ("claude", "codex", "agy", "gemini") else "claude"


def main(argv: list[str] | None = None) -> int:
    agent = _parse_agent(sys.argv[1:] if argv is None else argv)
    try:
        raw = sys.stdin.buffer.read().decode("utf-8")
        if not raw.strip():
            return _emit(agent, "deny", "guard hook: empty input (fail-closed)")
        data = json.loads(raw)
        tool_name, tool_input = _normalize_input(agent, data)
        deny_reason = _evaluate(tool_name, tool_input)
        if deny_reason:
            return _emit(agent, "deny", deny_reason)
        return _emit(agent, "allow")
    except BaseException as exc:  # noqa: BLE001
        return _emit(agent, "deny", f"guard hook error (fail-closed): {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
