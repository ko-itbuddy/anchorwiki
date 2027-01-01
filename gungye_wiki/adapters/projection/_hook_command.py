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
_POWERSHELL = r"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
_LOST = "Gungye Wiki guard blocked the call: uv or agent-src/hooks/guard.py was not found. Install uv, or start a new session in the Gungye Wiki folder."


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
    run = f"uv run --project {root} python -I -X utf8 {path} --agent {agent}"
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
    return f'{_POWERSHELL} -NoProfile -Command "{_powershell(script, agent, blocks=blocks)}"'


# What each program puts in the place of the folder of the plugin. Claude Code and Codex read one file and set one
# variable; for a PowerShell command Claude Code turns the first form into a name that single quotes do not open, so
# there the variable is asked for. Gemini CLI writes the folder itself into the command.
_PLUGIN_ROOT = {
    "claude": ("${CLAUDE_PLUGIN_ROOT}", "([Environment]::GetEnvironmentVariable('CLAUDE_PLUGIN_ROOT') + '/agent-src/hooks/{}')"),
    "codex": ("${PLUGIN_ROOT}", "([Environment]::GetEnvironmentVariable('PLUGIN_ROOT') + '/agent-src/hooks/{}')"),
    "gemini": ("${extensionPath}", "'${{extensionPath}}/agent-src/hooks/{}'"),
}
_UV = "uv run --no-project --no-config --no-python-downloads --python"
PLUGIN_GUARD, PLUGIN_HINT, PLUGIN_SESSION, PLUGIN_ACTIVITY = (
    ("guard.py", "3.8"), ("skill_hint.py", "3.11"), ("session_start.py", "3.11"), ("activity.py", "3.8"),
)  # with the oldest Python that runs it


def _plugin_posix(hook: tuple[str, str], agent: str) -> str:
    script, oldest = hook
    root = _PLUGIN_ROOT[agent][0]
    ask = f'-I "{root}/agent-src/hooks/{script}" --plugin --agent {agent} --folder "$session_folder"'
    uv = f"{_UV} '>={oldest}' python {ask} 2>/dev/null"
    python = f"python3 {ask} 2>/dev/null"
    run = f"{uv} || {python}"
    if agent == "codex":
        # Find an interpreter before the hook consumes stdin or emits a block decision.
        find = f"uv python find --no-project --no-config --no-python-downloads '>={oldest}' 2>/dev/null"
        run = f'if interpreter="$({find})"; then "$interpreter" {ask} 2>/dev/null; else {python}; fi'
    return f'session_folder="$PWD"; cd "{root}/agent-src/hooks" 2>/dev/null && {{ {run}; }}; exit 0'


def _plugin_powershell(hook: tuple[str, str], agent: str) -> str:
    (script, oldest), place = hook, _PLUGIN_ROOT[agent][1].format
    ask = f"-I -X utf8 {place(script)} --plugin --agent {agent} --folder (Get-Variable session_folder -ValueOnly)"
    run = (
        f"if (Get-Command uv -ErrorAction SilentlyContinue) {{ {_UV} '>={oldest}' python {ask} }} "
        f"elseif (Get-Command py -ErrorAction SilentlyContinue) {{ py -3 {ask} }} "
        f"elseif (Get-Command python -ErrorAction SilentlyContinue) {{ python {ask} }}"
    )
    enter = f"Set-Variable session_folder (Get-Location).ProviderPath; if (Test-Path -LiteralPath {place('')}) {{ Set-Location -LiteralPath {place('')}"
    return f"{enter}; {run} }}; exit 0"


def plugin_command(hook: tuple[str, str], agent: str) -> str:
    """A hook of the plugin, for a session in any folder.

    It ends with 0 whatever happens, because the decision stands in the JSON: uv itself ends with 2 when it cannot
    open its cache, and that would block every call; Gemini CLI blocks when a hook cannot start at all.

    It goes into the folder of the plugin before it starts anything. The folder of the session may be a stranger's,
    and uv starts the Python of a `.venv` in it or above it to ask for its version, also with `--no-project` and
    before `python -I` counts; a `python3` or `uv` that a version manager put in the PATH reads files there too.
    The hook is told where the session is, for a message that does not say it.
    """
    posix = _plugin_posix(hook, agent)
    return posix if agent == "codex" else _both(posix, _plugin_powershell(hook, agent))


def plugin_command_windows(hook: tuple[str, str], agent: str = "claude") -> str:
    """For Codex, which starts cmd.exe."""
    return f'{_POWERSHELL} -NoProfile -Command "{_plugin_powershell(hook, agent)}"'


def plugin_command_agy(hook: tuple[str, str] = PLUGIN_GUARD) -> str:
    """Antigravity starts it in the folder of the plugin, with sh or cmd.exe, so there is nothing in it that only one
    of them reads. Any other ending than 0 lets the call go on (https://antigravity.google/docs/hooks.md)."""
    ask = f"-I agent-src/hooks/{hook[0]} --plugin --agent agy"
    return f"{_UV} 3 python {ask} || python3 {ask} || py -3 {ask}"


def agy_clone_command(script: str) -> str:
    """Antigravity clone command run from `.agents/` in either sh or cmd.exe."""
    ask = f"-I ../agent-src/hooks/{script} --agent agy"
    return f"uv run --project .. python {ask} || python3 {ask} || py -3 {ask}"


def guard_command(agent: str) -> str:
    return _command("guard.py", agent, blocks=True)


def hint_command(agent: str) -> str:
    """Always exits 0: 2 would block the user's message."""
    return _command("skill_hint.py", agent, blocks=False)


def session_command(agent: str) -> str:
    """Always exits 0: a start notice must never block a session."""
    return _command("session_start.py", agent, blocks=False)


def activity_command(agent: str) -> str:
    """Always exits 0: an activity notice must never block a tool call."""
    return _command("activity.py", agent, blocks=False)


def guard_command_windows(agent: str) -> str:
    return _command_windows("guard.py", agent, blocks=True)


def hint_command_windows(agent: str) -> str:
    return _command_windows("skill_hint.py", agent, blocks=False)


def session_command_windows(agent: str) -> str:
    return _command_windows("session_start.py", agent, blocks=False)


def activity_command_windows(agent: str) -> str:
    return _command_windows("activity.py", agent, blocks=False)
