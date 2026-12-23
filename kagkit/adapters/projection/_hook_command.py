"""Shell commands that start the repository's hook scripts, whatever folder the session is in.

Which guard decides. Claude Code runs a hook in the session's current folder, which a `cd` moves into other
repositories; one of them could bring its own `agent-src/hooks/guard.py`. The scripts are therefore found from
the folder the session was started in: `CLAUDE_PROJECT_DIR` stays there after a `cd`
(https://code.claude.com/docs/en/hooks), `GEMINI_PROJECT_DIR` names the project root
(https://geminicli.com/docs/hooks). From there `git rev-parse --show-cdup` prints the way up to the repository
root ("" at the root and outside a repository). A variable that is unset, relative or names no folder does not
count; then the current folder does. Codex documents no such variable (https://learn.chatgpt.com/docs/hooks):
the session's folder counts, and a guard found there decides.

What the current folder can not change. `--project` keeps uv from reading its project files, and `python -I`
keeps Python from importing its files through a relative or empty entry of PYTHONPATH.

What blocks. Only exit code 2 blocks a tool call: 127 (no uv) and 1 (a crash) let it through. Every ending of
the guard except 0 becomes 2, and so does a guard or a uv that is not found.

One line for two shells. Claude Code and Gemini CLI have one command for all systems, and sh and PowerShell 5.1
share no way to write "otherwise". `_both` puts the two scripts into one line: sh reads the text after the first
`#` of the backticks as a comment that ends with them, and stops at `exit`; for PowerShell the backtick makes
that `#` a plain character, and all up to `#>` is a comment. The scripts must not contain `#`.
Codex has a key of its own for Windows and starts cmd.exe there. cmd.exe looks for a program in the current
folder first, so powershell.exe is named by its full path.
"""

from __future__ import annotations

_START_FOLDER = {"claude": "CLAUDE_PROJECT_DIR", "gemini": "GEMINI_PROJECT_DIR"}
_LOST = "AnchorWiki guard blocked the call: uv or agent-src/hooks/guard.py was not found. Install uv, or start a new session in the AnchorWiki folder."


def _posix(script: str, agent: str, *, blocks: bool) -> str:
    go = ""
    if name := _START_FOLDER.get(agent):
        go = f'd="${{{name}:-}}"; case "$d" in (/*|[A-Za-z]:*) cd "$d" 2>/dev/null;; esac; '
    root = f'r="$({go}echo "$(pwd)/$(git rev-parse --show-cdup 2>/dev/null)")"; s="$r/agent-src/hooks/{script}"; '
    run = f'uv run --project "$r" python -I "$s" --agent {agent}'
    if not blocks:
        return f"{root}{run}; exit 0"
    found = f'command -v uv >/dev/null && [ -f "$s" ] || {{ echo "{_LOST}" >&2; exit 2; }}; '
    return f"{root}{found}{run} || exit 2; exit 0"


def _powershell(script: str, agent: str, *, blocks: bool) -> str:
    """No `$`: inside Codex's double quotes an outer PowerShell would expand it. No `"`: Windows drops them."""
    start = "(Get-Location).ProviderPath"
    go = ""
    if name := _START_FOLDER.get(agent):
        value = f"[string][Environment]::GetEnvironmentVariable('{name}')"
        go = f"if (({value} -match '^([A-Za-z]:|[\\\\/])[\\\\/]') -and (Test-Path -LiteralPath ({value}))) {{ Set-Location -LiteralPath ({value}) }}; "
    root = f"({start} + '/' + (git rev-parse --show-cdup))"
    path = f"({root} + '/agent-src/hooks/{script}')"
    run = f"uv run --project {root} python -I {path} --agent {agent}"
    if not blocks:
        return f"{go}{run}; exit 0"
    lost = f"if (-not (Get-Command uv -ErrorAction SilentlyContinue) -or -not (Test-Path -LiteralPath {path})) {{ [Console]::Error.WriteLine('{_LOST}'); exit 2 }}; "
    return f"{go}{lost}{run}; if ((Get-Variable LASTEXITCODE -ValueOnly) -ne 0) {{ exit 2 }}; exit 0"


def _both(posix: str, powershell: str) -> str:
    assert "#" not in posix + powershell
    return f"echo `# <#` >/dev/null; {posix} #> | Out-Null; {powershell}"


def _command(script: str, agent: str, *, blocks: bool) -> str:
    posix = _posix(script, agent, blocks=blocks)
    return _both(posix, _powershell(script, agent, blocks=blocks)) if agent in _START_FOLDER else posix


def _command_windows(script: str, agent: str, *, blocks: bool) -> str:
    shell = r"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
    return f'{shell} -NoProfile -Command "{_powershell(script, agent, blocks=blocks)}"'


def plugin_guard_command(agent: str, root: str) -> str:
    """The guard for a session in any folder, from the folder of the plugin; `root` is what the program puts there.

    It ends with 0 whatever happens, because the decision stands in the JSON: uv itself ends with 2 when it cannot
    open its cache, and that would block every call; Gemini CLI blocks when a hook cannot start at all. Python is
    named, or uv would take the version and the settings that the folder of the session asks for.
    """
    ask = f'-I "{root}/agent-src/hooks/guard.py" --plugin --agent {agent}'
    uv = "uv run --no-project --no-config --no-python-downloads --python"
    posix = f"{uv} '>=3.8' python {ask} 2>/dev/null || python3 {ask} 2>/dev/null; exit 0"
    # What PowerShell hands to a program with `$input` is the input of the hook.
    call = ask.replace('"', "'")
    windows = f"$said = $input | & uv run --no-project --no-config --no-python-downloads --python 3 python {call} 2>$null; if ($said) {{ [Console]::Out.WriteLine($said) }}; exit 0"
    return _both(posix, windows) if agent in _START_FOLDER else posix


def guard_command(agent: str) -> str:
    return _command("guard.py", agent, blocks=True)


def hint_command(agent: str) -> str:
    """Always exits 0: 2 would block the user's message."""
    return _command("skill_hint.py", agent, blocks=False)


def guard_command_windows(agent: str) -> str:
    return _command_windows("guard.py", agent, blocks=True)


def hint_command_windows(agent: str) -> str:
    return _command_windows("skill_hint.py", agent, blocks=False)
