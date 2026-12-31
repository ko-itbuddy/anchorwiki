"""Opt-in, zero-API-key post-update repair via an explicitly named local AI CLI.

The opt-in switch lives exclusively on this computer (`settings_dir() / "auto-repair.toml"`),
never in a git-tracked file such as `kb.toml`. There is no vendor fallback: the user names
`claude` explicitly when turning it on (`codex` stays deferred from `--repair` because
`--add-dir` grants write access outside the gateway, while `--sandbox read-only` blocks
`gye` writes). The child process runs in a fixed Gungye Wiki folder (`work_dir`) with
`--permission-mode dontAsk`, path-scoped read tools limited to the wiki and its registered
local source folders, and its own process group so timeouts kill the whole tree.
`ask_readonly_json` separately supports `codex` (`--sandbox read-only --skip-git-repo-check --ephemeral`
with zero `--add-dir`) and `agy` (`--sandbox`) in an empty temp dir for pre-masked JSON
keyword choosing and review only. Recursion is blocked by `GUNGYE_WIKI_REPAIR_RUNNING=1`.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.reader.config import load_models_config
from gungye_wiki.adapters.system.on_path import on_path
from gungye_wiki.adapters.system.processes import end_with_children, own_group
from gungye_wiki.adapters.vcs.trust import make_settings_dir, settings_dir
from gungye_wiki.domain.shell_words import quoted

_CONFIG_NAME = "auto-repair.toml"
_RUNNING_ENV = "GUNGYE_WIKI_REPAIR_RUNNING"
_SAFE_CLI_ENV_UPPER: frozenset[str] = frozenset({
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "TMPDIR",
    "TEMP",
    "TMP",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "TERM",
    "COLORTERM",
    "NO_COLOR",
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
    "XDG_DATA_HOME",
    "XDG_RUNTIME_DIR",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "NODE_EXTRA_CA_CERTS",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "ALL_PROXY",
    # Windows OS & user profile variables required for child CLIs to locate config/temp/system DLLs.
    "SYSTEMROOT",
    "WINDIR",
    "SYSTEMDRIVE",
    "COMSPEC",
    "PATHEXT",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "COMMONPROGRAMFILES",
    "COMMONPROGRAMFILES(X86)",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "OS",
})
_CLI_EXTRA_ENV_UPPER: dict[str, frozenset[str]] = {
    "codex": frozenset({"CODEX_HOME"}),
    "claude": frozenset({"CLAUDE_CONFIG_DIR"}),
}


def _minimal_cli_env(cli: str) -> dict[str, str]:
    """Return a minimal allowlisted environment for child AI CLIs so secret vars never leak."""
    allowed = _SAFE_CLI_ENV_UPPER | _CLI_EXTRA_ENV_UPPER.get(cli, frozenset())
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env["PYTHONUTF8"] = "1"
    env[_RUNNING_ENV] = "1"
    return env
# Only CLIs that can be strictly bound to path-scoped reads and `gye` gateway commands without bypass flags.
# `codex` is excluded from `--repair` (`--add-dir` is writable; `--sandbox read-only` blocks `gye` writes).
VALID_CLIS: tuple[str, ...] = ("claude",)
# Read-only JSON chooser/reviewer CLIs allowed for automated keyword mapping (never spawns claude).
WORD_AUTO_CLIS: tuple[str, ...] = ("codex", "agy")

_CLAUDE_TOOLS = "Read,Grep,Glob,Bash,Agent"
_CLAUDE_ALLOWED_BASH: tuple[str, ...] = (
    "Bash(gye review *)",
    "Bash(gye record *)",
    "Bash(gye map *)",
    "Bash(gye words *)",
    "Bash(gye promote *)",
    "Bash(gye build *)",
    "Bash(gye cache prune *)",
    "Bash(gye check *)",
    "Bash(uv run scripts/review.py *)",
    "Bash(uv run scripts/record.py *)",
    "Bash(uv run scripts/map.py *)",
    "Bash(uv run scripts/words.py *)",
    "Bash(uv run scripts/promote.py *)",
    "Bash(uv run scripts/build.py *)",
    "Bash(uv run scripts/cache.py prune *)",
    "Bash(uv run scripts/check.py *)",
)


def _path_rule(tool: str, root: Path | str) -> str:
    """Format a Claude Code permission rule scoped strictly below `root`."""
    norm = Path(root).resolve().as_posix().strip("/")
    return f"{tool}(//{norm}/**)"


def _claude_allowed_tools(kb_dir: Path, source_roots: Sequence[Path | str] = ()) -> str:
    roots: list[Path] = []
    seen: set[str] = set()
    for raw in (kb_dir, *source_roots):
        resolved = Path(raw).resolve()
        key = str(resolved)
        if key not in seen:
            seen.add(key)
            roots.append(resolved)
    rules: list[str] = []
    for tool in ("Read", "Grep", "Glob"):
        for root in roots:
            rules.append(_path_rule(tool, root))
    rules.append("Agent")
    rules.extend(_CLAUDE_ALLOWED_BASH)
    return ",".join(rules)

# (argv, stdin_text, env, cwd, timeout_seconds) -> (returncode, stdout, stderr)
Runner = Callable[[list[str], str, dict[str, str], str, int], tuple[int, str, str]]


@dataclass(frozen=True)
class AutoRepairConfig:
    path: str
    cli: str
    model: str = ""


@dataclass(frozen=True)
class AutoRepairResult:
    ran: bool
    ok: bool
    cli: str = ""
    model: str = ""
    exit_code: int = 0
    timed_out: bool = False
    note: str = ""


def _config_path() -> Path:
    return settings_dir() / _CONFIG_NAME


def _toml_str(value: str) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)


def _read_entries() -> list[AutoRepairConfig]:
    path = _config_path()
    if not path.exists():
        return []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    if "wikis" not in data:
        return []
    entries = data["wikis"]
    if not isinstance(entries, list):
        raise ValueError(f"invalid {path}: 'wikis' must be a list")
    out: list[AutoRepairConfig] = []
    for idx, item in enumerate(entries, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"invalid {path}: entry {idx} must be a table")
        if item.get("enabled") is not True:
            continue
        raw_path = item.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ValueError(f"invalid {path}: entry {idx} is missing 'path'")
        cli = str(item.get("cli") or "").strip().lower()
        if cli not in VALID_CLIS:
            raise ValueError(
                f"invalid {path}: entry {idx} must name cli in ({', '.join(VALID_CLIS)}); got {cli!r}"
            )
        model = str(item.get("model") or "").strip()
        out.append(AutoRepairConfig(str(Path(raw_path).resolve()), cli, model))
    return out


def _write_entries(entries: list[AutoRepairConfig]) -> None:
    make_settings_dir()
    target = _config_path()
    blocks: list[str] = []
    for entry in sorted(entries, key=lambda e: e.path):
        lines = [
            "[[wikis]]",
            f"path = {_toml_str(entry.path)}",
            "enabled = true",
            f"cli = {_toml_str(entry.cli)}",
        ]
        if entry.model:
            lines.append(f"model = {_toml_str(entry.model)}")
        blocks.append("\n".join(lines) + "\n")
    fd, tmp_name = tempfile.mkstemp(prefix=".auto-repair-", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(blocks))
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def list_auto_repair() -> list[AutoRepairConfig]:
    return sorted(_read_entries(), key=lambda e: e.path)


def auto_repair_config(kb_dir: Path | str) -> AutoRepairConfig | None:
    key = str(Path(kb_dir).resolve())
    return next((e for e in _read_entries() if e.path == key), None)


def is_auto_repair_enabled(kb_dir: Path | str) -> bool:
    return auto_repair_config(kb_dir) is not None


def set_auto_repair(kb_dir: Path | str, enabled: bool, *, cli: str = "", model: str = "") -> None:
    key = str(Path(kb_dir).resolve())
    current = [e for e in _read_entries() if e.path != key]
    if enabled:
        chosen = cli.strip().lower()
        if chosen not in VALID_CLIS:
            raise ValueError(f"unsupported cli {cli!r}; explicitly name one of: {', '.join(VALID_CLIS)}")
        current.append(AutoRepairConfig(key, chosen, model.strip()))
    _write_entries(current)


def _mid_tier_model(cli: str, repo_root: Path | None) -> str:
    cfg = load_models_config(repo_root)
    if cli == "claude":
        plugin_cfg = cfg.get("claude_plugin") or {}
        return str(plugin_cfg.get("fast_model") or cfg.get("claude", {}).get("strong_model") or "sonnet")
    if cli == "codex":
        codex_cfg = cfg.get("codex") or {}
        return str(codex_cfg.get("default_model") or codex_cfg.get("fast_model") or "gpt-5.4")
    if cli == "agy":
        agy_cfg = cfg.get("agy") or {}
        return str(agy_cfg.get("fast_model") or agy_cfg.get("default_model") or "flash")
    raise ValueError(f"unsupported cli {cli!r}; expected one of: {', '.join((*VALID_CLIS, *WORD_AUTO_CLIS))}")


def _resolve_cli(cli: str, *, allowed: tuple[str, ...] = VALID_CLIS) -> str | None:
    if cli not in allowed:
        raise ValueError(f"unsupported cli {cli!r}; explicitly name one of: {', '.join(allowed)}")
    return cli if on_path(cli) is not None else None


def _build_command(
    cli: str,
    model: str,
    prompt: str,
    work_dir: Path,
    kb_dir: Path,
    source_roots: Sequence[Path | str] = (),
) -> tuple[list[str], str]:
    del work_dir
    if cli == "claude":
        return [
            "claude",
            "-p",
            "--model",
            model,
            "--permission-mode",
            "dontAsk",
            "--tools",
            _CLAUDE_TOOLS,
            "--allowedTools",
            _claude_allowed_tools(kb_dir, source_roots),
        ], prompt
    raise ValueError(f"unsupported cli {cli!r}; only {', '.join(VALID_CLIS)} is supported")


def _extract_json(text: str) -> Any:
    """Parse JSON from plain stdout or a fenced ```json ... ``` block in one linear pass."""
    stripped = text.strip()
    if not stripped:
        raise ValueError("empty response")
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    fence = stripped.find("```")
    while fence != -1:
        newline = stripped.find("\n", fence + 3)
        end = stripped.find("```", newline + 1) if newline != -1 else -1
        if end == -1:
            break
        block = stripped[newline + 1:end].strip()
        if block:
            try:
                return json.loads(block)
            except json.JSONDecodeError:
                pass
        fence = stripped.find("```", end + 3)
    for opener, closer in (("{", "}"), ("[", "]")):
        start = stripped.find(opener)
        stop = stripped.rfind(closer)
        if start != -1 and stop > start:
            try:
                return json.loads(stripped[start:stop + 1])
            except json.JSONDecodeError:
                pass
    raise ValueError("response did not contain valid JSON")


def ask_readonly_json(
    cli: str,
    prompt: str,
    *,
    model: str = "",
    repo_root: Path | None = None,
    runner: Runner | None = None,
    timeout: int = 180,
) -> Any:
    """Run a read-only `codex` or `agy` CLI in an empty temp dir with masked JSON prompt only."""
    chosen_cli = cli.strip().lower()
    if _resolve_cli(chosen_cli, allowed=WORD_AUTO_CLIS) is None:
        raise RuntimeError(f"CLI {chosen_cli!r} is not on PATH")
    work_dir = (repo_root or Path(__file__).resolve().parents[2]).resolve()
    explicit_model = model.strip()
    child_env = _minimal_cli_env(chosen_cli)
    run = runner or _default_runner
    with tempfile.TemporaryDirectory(prefix="gungye-wiki-ro-") as empty_dir:
        if chosen_cli == "codex":
            argv = [
                "codex",
                "exec",
                "--sandbox",
                "read-only",
                "--skip-git-repo-check",
                "--ephemeral",
                *(["-m", explicit_model] if explicit_model else []),
                "-C",
                empty_dir,
                "-",
            ]
            stdin_text = prompt
        else:
            chosen_model = explicit_model or _mid_tier_model(chosen_cli, work_dir)
            argv = ["agy", "--sandbox", "--model", chosen_model, "-p", prompt]
            stdin_text = ""
        rc, out, err = run(argv, stdin_text, child_env, empty_dir, timeout)
    if rc != 0:
        detail = " ".join((err or out).split())[:300]
        raise RuntimeError(f"{chosen_cli} exited {rc}: {detail}")
    return _extract_json(out)


def _default_runner(argv: list[str], stdin_text: str, env: dict[str, str], cwd: str, timeout: int) -> tuple[int, str, str]:
    exe = on_path(argv[0])
    if exe is None:
        return 127, "", f"{argv[0]} is not on PATH"
    try:
        proc = subprocess.Popen(
            [exe, *argv[1:]],
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            **own_group(),
        )
    except OSError as exc:
        return 127, "", str(exc)
    try:
        out_b, err_b = proc.communicate(input=stdin_text.encode("utf-8"), timeout=timeout)
        return proc.returncode, out_b.decode("utf-8", errors="replace"), err_b.decode("utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        end_with_children(proc)
        return 124, "", f"{argv[0]} timed out after {timeout} s (process group ended)"


def build_repair_prompt(kb_dir: Path, *, stale: int, fillable_gaps: int, waiting_words: int = 0) -> str:
    kb_resolved = str(kb_dir.resolve())
    kb_q = quoted(kb_resolved)
    lines = [
        f"Repair ONLY the Gungye Wiki knowledge base at {kb_q}. Use gateway commands (`gye`) only; never edit dumps directly.",
        f"Pending counts from `gye update`: stale_evidence={stale}, fillable_map_gaps={fillable_gaps}, waiting_words={waiting_words}.",
    ]
    if stale > 0:
        lines.append(
            f"1. Run gye review changed --kb {kb_q}. Compare `then` and `now` for each row. "
            "Repair `still_true`, `says_something_else`, and `stands_elsewhere` rows with `gye record` using real cited evidence. "
            "NEVER run `gye delete` on `no_longer_true` rows and do not guess when `then` is empty or ambiguous."
        )
    if fillable_gaps > 0:
        lines.append(
            f"2. Run gye map --kb {kb_q} --gaps --fillable. Fill only gaps whose target is decided by cited code lines; "
            "leave ambiguous or unsupported gaps open."
        )
    if waiting_words > 0:
        lines.append(
            f"3. Run gye words --kb {kb_q} --ask FIRST. It sends words to the Jev API ONLY when this user enabled "
            "`keyword-chooser.toml` and `TYPESAFE_API_KEY` and the wiki allows it (private wikis stay out of Jev unless the user enabled it). "
            "When output says `Jev off` or leftovers remain (`left > 0`), fall back to `kb-reader` (`haiku`) and `kb-writer` (`sonnet`) "
            f"to produce `choices`/`new`, save outside the KB, run gye words --kb {kb_q} --answers <file>, "
            "and verify new words via independent `kb-reviewer` + `gye words --judge`."
        )
    lines.extend([
        "4. Independently review and promote modified rows via `kb-reviewer` (`gye review` / `gye promote`). "
        "NEVER promote your own edits directly and NEVER pass `--by-person`.",
        f"5. Run gye build --kb {kb_q}, gye cache prune --kb {kb_q}, and gye check --kb {kb_q}.",
        "6. Print a concise summary of repaired rows, promoted rows, keyword updates, and any deletion or person-only items left untouched.",
    ])
    return "\n".join(lines)


def run_auto_repair(
    kb_dir: Path | str,
    *,
    stale: int,
    fillable_gaps: int,
    waiting_words: int = 0,
    cli: str,
    model: str = "",
    source_roots: Sequence[Path | str] = (),
    repo_root: Path | None = None,
    runner: Runner | None = None,
    timeout: int = 300,
) -> AutoRepairResult:
    """Invoke the explicitly named local CLI in a fixed Gungye Wiki folder when repair work remains."""
    chosen_cli = cli.strip().lower()
    if chosen_cli not in VALID_CLIS:
        raise ValueError(f"unsupported cli {cli!r}; explicitly name one of: {', '.join(VALID_CLIS)}")
    if os.environ.get(_RUNNING_ENV) == "1":
        return AutoRepairResult(ran=False, ok=True, note="auto-repair skipped: already inside a repair run")
    if stale <= 0 and fillable_gaps <= 0 and waiting_words <= 0:
        return AutoRepairResult(ran=False, ok=True, note="nothing to repair")
    chosen = _resolve_cli(chosen_cli)
    if chosen is None:
        return AutoRepairResult(ran=False, ok=False, note=f"auto-repair skipped: CLI {chosen_cli!r} is not on PATH (no fallback)")
    work_dir = (repo_root or Path(__file__).resolve().parents[2]).resolve()
    kb_resolved = Path(kb_dir).resolve()
    chosen_model = model.strip() or _mid_tier_model(chosen, work_dir)
    prompt = build_repair_prompt(kb_resolved, stale=stale, fillable_gaps=fillable_gaps, waiting_words=waiting_words)
    child_env = _minimal_cli_env(chosen)
    run = runner or _default_runner
    argv, stdin_text = _build_command(chosen, chosen_model, prompt, work_dir, kb_resolved, source_roots)
    rc, out, err = run(argv, stdin_text, child_env, str(work_dir), timeout)
    detail = " ".join((err if rc != 0 else out).split())[:300]
    return AutoRepairResult(
        ran=True,
        ok=rc == 0,
        cli=chosen,
        model=chosen_model,
        exit_code=rc,
        timed_out=rc == 124,
        note=detail or ("done" if rc == 0 else f"exit {rc}"),
    )


__all__ = [
    "AutoRepairConfig",
    "AutoRepairResult",
    "VALID_CLIS",
    "WORD_AUTO_CLIS",
    "ask_readonly_json",
    "auto_repair_config",
    "build_repair_prompt",
    "is_auto_repair_enabled",
    "list_auto_repair",
    "run_auto_repair",
    "set_auto_repair",
]
