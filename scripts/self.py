"""CLI: uv run scripts/self.py ...   (short: gye self ...) — the program itself, when install.sh installed it.

  gye self                  the version, its folder, and whether it updates by itself
  gye self update           installs the latest published version, and syncs AI tool plugins
  gye self update --no-plugins   updates only the CLI without syncing AI tool plugins
  gye self plugins [--dry-run] [--all] [--only-installed] [--yes]   installs or syncs AI tool plugins, instructions, and skills
  gye self auto on|off      lets it do that by itself; off until you turn it on in a terminal
  gye self uninstall [--dry-run] [--all] [--cache] [--lsp] [--config] [--no-plugins] [--yes]
                            removes the program, `gye`, and AI tool plugins/settings (never KBs, work logs, or GitHub repos)

An update runs the file install.sh of the version you have: it takes a published release only, compares the SHA-256
of the archive with the file SHA256SUMS of that release, and stops on any difference. The new version gets a folder of
its own, and `gye` is changed only while no `gye` command runs. When the new version does not start, `gye` stays as it was.
The version before is kept, older ones are deleted.
By itself it looks once a day, after a command has ended and without holding it up, and the next command says in one
line what was done. A version with another first number (1.x to 2.x) is only told; you install it with `gye self update`.
Knowledge bases, settings and language servers are never moved, changed or deleted by any of this.
Exit codes: 0 = done, or nothing to do, 1 = it could not be done, and the reason is shown, 2 = wrong words.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("self")  # before an import that such a Python cannot do

from gungye_wiki import __version__  # noqa: E402
from gungye_wiki.adapters import installation  # noqa: E402
from gungye_wiki.adapters.activity_log import read_current  # noqa: E402
from gungye_wiki.adapters.system.home_place import command_file, usual_data_folder  # noqa: E402
from gungye_wiki.domain.activity import format_activity_line  # noqa: E402
from gungye_wiki.adapters.plugin_sync import PluginSyncResult, sync_installed_plugins  # noqa: E402
from gungye_wiki.adapters.program import installed_plugins, kind_of, legacy_installed_plugins, program_line, shim_target  # noqa: E402
from gungye_wiki.adapters.uninstall import UninstallOutcome, clean_shared_settings, collect_extras, listed_kb_paths, manual_rm, remove_kb_hooks, remove_legacy_shim  # noqa: E402
from gungye_wiki.adapters.projection.plugin_proj import REPO_URL  # noqa: E402
from gungye_wiki.adapters.system.kind import windows_shells  # noqa: E402
from gungye_wiki.adapters.system.on_path import on_path  # noqa: E402
from gungye_wiki.adapters.vcs.push_hook import refresh_owned_hooks  # noqa: E402
from gungye_wiki.adapters.vcs.trust import shown  # noqa: E402
from gungye_wiki.domain.told import one_line  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from scripts._terminal import somebody_sees, somebody_there  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

_BUSY = "another `gye` command is running, and nothing is changed under it. Run this again when it has ended."


class _Stopped(Exception):
    """The message says why, and what is as it was."""


def _ps_args(args: tuple[str, ...]) -> list[str]:
    translated: list[str] = []
    idx = 0
    while idx < len(args):
        token = args[idx]
        if token == "--latest":
            translated.append("-Latest")
        elif token == "--unpack-only":
            translated.append("-UnpackOnly")
        elif installation.number(token) is not None:
            translated.extend(["-Version", token])
        else:
            translated.append(token)
        idx += 1
    return translated


def _install(home: Path, *args: str) -> str:
    """Runs install.ps1 on Windows or install.sh on POSIX and gives what it printed."""
    if windows_shells():
        shell = on_path("pwsh") or on_path("powershell.exe") or on_path("powershell")
        if not shell:
            raise _Stopped("no PowerShell executable was found in PATH. Nothing was changed.")
        cmd = [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "install.ps1"), *_ps_args(args)]
        env = {**os.environ, "GUNGYE_WIKI_HOME": str(home.parent), "GUNGYE_WIKI_SKIP_PLUGINS": "1"}
    else:
        sh = on_path("sh")
        if not sh:
            raise _Stopped("no program `sh` was found in PATH. Nothing was changed.")
        cmd = [sh, str(ROOT / "install.sh"), *args]
        env = {**os.environ, "GUNGYE_WIKI_HOME": str(home.parent), "GUNGYE_WIKI_SKIP_PLUGINS": "1"}
    done = subprocess.run(
        cmd, cwd=home, env=env,
        stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace", check=False,
    )
    if done.returncode:
        script = "install.ps1" if windows_shells() else "install.sh"
        raise _Stopped(done.stderr.strip() or f"{script} ended with {done.returncode}")
    return done.stdout.strip()


def _delete_version(folder: Path) -> str:
    """What to say when it stays, "" when it is deleted."""
    try:
        own = installation.not_shipped(folder)
    except OSError as error:
        return f"{folder} was left: {error}"
    if own:
        return f"{folder} was left, because it holds files that did not come with the program: {', '.join(own[:3])}{' ...' if own[3:] else ''}"
    shutil.rmtree(folder)
    return ""


def _drifted_plugins(target_version: str) -> list[str]:
    here = ROOT.resolve()
    return [f"{tool} ({ver} in {one_line(shown(path, 400))})" for tool, path, ver in installed_plugins() if path != here and ver != target_version]


def _format_plugin_results(results: list[PluginSyncResult]) -> list[str]:
    lines: list[str] = []
    changed = False
    for item in results:
        if item.status == "installed":
            changed = True
            lines.append(f"ok plugin {item.tool}: installed")
        elif item.status == "updated":
            changed = True
            lines.append(f"ok plugin {item.tool}: updated from {item.version}")
        elif item.status == "removed":
            changed = True
            lines.append(f"ok removed legacy {item.tool}")
        elif item.status == "manual":
            detail = f" ({item.detail})" if item.detail else ""
            ver_part = f" ({item.version})" if item.version else " (not installed)"
            lines.append(f"note plugin {item.tool}{ver_part}{detail}:")
            lines.extend(f"  {cmd}" for cmd in item.commands)
        else:
            ver_part = f" ({item.version})" if item.version else ""
            lines.append(f"FAIL plugin {item.tool}{ver_part}: {item.detail}")
            lines.extend(f"  {cmd}" for cmd in item.commands)
    if changed:
        lines.append("note: restart each changed AI tool to load the new instructions and skills.")
    return lines


def _plugins(
    source_root: Path,
    target_version: str,
    *,
    dry_run: bool,
    include_matching: bool,
    only_installed: bool = False,
    yes: bool = False,
) -> int:
    interactive = yes or (somebody_there() and somebody_sees())
    results = sync_installed_plugins(
        source_root,
        target_version=target_version,
        dry_run=dry_run,
        interactive=interactive,
        include_matching=include_matching,
        install_missing=not only_installed,
    )
    if not results:
        print(f"ok all detected plugins match {target_version} (or none are installed)")
        return 0
    for line in _format_plugin_results(results):
        print(line)
    return 1 if any(item.status == "failed" for item in results) else 0


def _update(home: Path, automatic: bool, *, sync_plugins: bool = True) -> str:
    with installation.only_one_update(home) as alone:
        if not alone:
            raise _Stopped("another update is running.")
        if automatic:
            if not installation.auto_is_on(home):
                return ""
            installation.checked_now(home)  # before the network is asked: without one, it is tried once a day too
        latest = _install(home, "--latest")
        new, now = installation.number(latest), installation.number(ROOT.name)
        if new is None or now is None:
            raise _Stopped(f"{latest!r} is not a version. Nothing was changed.")
        if new <= now:
            return "" if automatic else f"Gungye Wiki {ROOT.name} is the latest: the highest published version is {latest}."
        if automatic and new[0] != now[0]:
            return f"Gungye Wiki {latest} is out. It is not installed by itself, because the first number of the version changes. To install it: gye self update"
        _install(home, "--unpack-only", latest)
        with installation.no_command_runs(home, wait=60 if automatic else 0) as free:
            if not free:
                raise _Stopped(_BUSY)
            if automatic and not installation.auto_is_on(home):
                return ""
            _install(home, latest)
            kept = [ROOT.name, latest]
            left = [_delete_version(f) for f in sorted((home / "versions").iterdir()) if f.name not in kept and installation.number(f.name)]
        said = f"Gungye Wiki was updated from {ROOT.name} to {latest}. What is new: {REPO_URL}/releases/tag/v{latest}"
        extra = []
        try:
            if refreshed := refresh_owned_hooks(listed_kb_paths(), home / "versions" / latest):
                extra.append(f"ok refreshed pre-push hook in {len(refreshed)} wiki(s)")
        except (OSError, ValueError) as exc:
            extra.append(f"note could not refresh pre-push hooks: {exc}")
        if not automatic and sync_plugins:
            extra.extend(_format_plugin_results(sync_installed_plugins(
                home / "versions" / latest,
                target_version=latest,
                interactive=True,
                install_missing=True,
            )))
        elif drifted := _drifted_plugins(latest):
            extra.append(f"note plugins on other versions: {', '.join(drifted)}; run: gye self plugins")
        return "\n".join([said, *extra, *filter(None, left)])


def _update_by_itself(home: Path) -> int:
    """Nobody sees this process: the next command says what it did."""
    try:
        said, code = _update(home, automatic=True), 0
    except (_Stopped, OSError) as error:
        said, code = f"Gungye Wiki {ROOT.name} did not update by itself: {error}", 1
    if said and said != installation.last_update(home):  # the same news is told once
        installation.tell_later(home, said)
    return code


def _auto(home: Path, on: bool) -> int:
    if on and not (somebody_there() and somebody_sees()):
        print("FAIL only a person turns this on, in a terminal window: gye self auto on", file=sys.stderr)
        return 1
    installation.set_auto(home, on)
    if on:
        print("ok Gungye Wiki now updates by itself, at most once a day, after a command has ended. To stop it: gye self auto off")
        print("It installs what is published at " + REPO_URL + "/releases without asking you again.")
        print("The SHA-256 shows that a download is as it was published; it does not prove who published it.")
    else:
        print("ok Gungye Wiki does not update by itself")
    return 0


def _print_uninstall(outcomes: list[UninstallOutcome], *, preserved: list[str]) -> None:
    for item in outcomes:
        prefix = {"dry-run": "would remove", "removed": "ok deleted", "skipped": "skip", "failed": "FAIL"}[item.status]
        suffix = f" ({item.detail})" if item.detail else ""
        print(f"{prefix} {item.kind}: {item.label}{suffix}")
        for cmd in item.manual:
            print(f"  manual: {cmd}")
    if preserved:
        print(f"Left as they are: {', '.join(preserved)}.")
    print("Preserved (never deleted): your knowledge bases (KBs), work logs, and GitHub repositories.")


def _uninstall_program_and_shim(home: Path, *, dry_run: bool) -> tuple[list[UninstallOutcome], list[str]]:
    outcomes: list[UninstallOutcome] = []
    left: list[str] = []
    shim = command_file(windows_shells())
    target = shim_target(shim)
    if dry_run:
        if target and Path(target).is_relative_to(home / "versions"):
            outcomes.append(UninstallOutcome("shim", str(shim), "dry-run"))
        for f in sorted((home / "versions").iterdir()) if (home / "versions").is_dir() else ():
            outcomes.append(UninstallOutcome("program", str(f), "dry-run"))
        return outcomes, left
    with installation.only_one_update(home) as alone, installation.no_command_runs(home, wait=0) as free:
        if not alone or not free:
            raise _Stopped(_BUSY)
        if target and Path(target).is_relative_to(home / "versions"):
            shim.unlink()
            outcomes.append(UninstallOutcome("shim", str(shim), "removed"))
        if (home / "versions").is_dir():
            left = [_delete_version(f) for f in sorted((home / "versions").iterdir())]
    if not any(left):
        shutil.rmtree(home)
        outcomes.append(UninstallOutcome("program", str(home), "removed"))
        if home.parent.exists() and not any(home.parent.iterdir()):
            home.parent.rmdir()
    else:
        for line in filter(None, left):
            outcomes.append(UninstallOutcome("program", line, "failed", manual=(manual_rm(home),)))
    return outcomes, left


def _uninstall(
    home: Path | None,
    *,
    dry_run: bool = False,
    plugins: bool = True,
    cache: bool = False,
    lsp: bool = False,
    config: bool = False,
    yes: bool = False,
) -> int:
    if (config) and not dry_run and not yes:
        if not (somebody_there() and somebody_sees()):
            print("FAIL removing local config requires confirmation: preview with --dry-run, then run in a terminal or pass --yes", file=sys.stderr)
            return 1
        answer = input("Proceed with uninstall including local config? [y/N]: ").strip().lower()
        if answer not in ("y", "yes"):
            print("Aborted; nothing was changed.")
            return 1
    outcomes = remove_kb_hooks(ROOT, dry_run=dry_run)
    if any(item.status == "failed" for item in outcomes):
        _print_uninstall(outcomes, preserved=["program and settings"])
        return 1
    if home is not None and home.exists():
        prog_outcomes, _ = _uninstall_program_and_shim(home, dry_run=dry_run)
        outcomes.extend(prog_outcomes)
    if retired := remove_legacy_shim(dry_run=dry_run):
        outcomes.append(retired)
    outcomes.extend(collect_extras(dry_run=dry_run, plugins=plugins, cache=cache, lsp=lsp, config=config))
    preserved: list[str] = []
    if not config:
        preserved.append("settings in ~/.config/gungye-wiki")
    if not cache:
        preserved.append("cache and parsers in ~/.cache/gungye-wiki")
    if not lsp:
        preserved.append(f"language servers in {home.parent if home is not None else usual_data_folder()}")
    _print_uninstall(outcomes, preserved=preserved)
    return 1 if any(item.status == "failed" for item in outcomes) else 0


def _status(home: Path) -> int:
    print(program_line(ROOT))
    print(f"folder: {one_line(shown(ROOT.resolve(), 400))}")
    print(f"updates by itself: {'on   (stop it: gye self auto off)' if installation.auto_is_on(home) else 'off   (turn it on: gye self auto on)'}")
    if last := installation.last_update(home):
        print(f"last time it did something by itself: {last}")
    if drifted := _drifted_plugins(__version__):
        print(f"note plugins on other versions: {', '.join(drifted)}; run: gye self plugins")
    if current := read_current():
        verb = str(current.get("verb") or "")
        if verb:
            elapsed = current.get("elapsed_ms")
            print("last activity: " + format_activity_line(
                verb,
                str(current.get("kb") or ""),
                elapsed_ms=int(elapsed) if isinstance(elapsed, (int, float)) else None,
                ok=current.get("ok") is not False,
                running=current.get("state") == "running",
            ))
    return 0


def _has_uninstall_targets(args: argparse.Namespace) -> bool:
    if args.dry_run or args.all or args.cache or args.lsp or args.config or remove_legacy_shim(dry_run=True) is not None:
        return True
    return not args.no_plugins and bool(
        legacy_installed_plugins() or clean_shared_settings(dry_run=True, home_dir=None, legacy_only=True)
    )


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gye self", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    verbs = parser.add_subparsers(dest="verb")
    p_update = verbs.add_parser("update")
    p_update.add_argument("--automatic", action="store_true", help=argparse.SUPPRESS)
    p_update.add_argument("--no-plugins", action="store_true", help="update only the CLI without syncing AI tool plugins")
    p_plugins = verbs.add_parser("plugins")
    p_plugins.add_argument("--dry-run", action="store_true", help="print sync commands without running them")
    p_plugins.add_argument("--all", dest="include_matching", action="store_true", help="include plugins already on this version")
    p_plugins.add_argument("--only-installed", action="store_true", help="update only already-installed plugins; do not install into newly detected AI CLIs")
    p_plugins.add_argument("--yes", action="store_true", help="apply plugin installs/updates even without an interactive terminal")
    verbs.add_parser("auto").add_argument("state", choices=("on", "off"))
    p_un = verbs.add_parser("uninstall")
    p_un.add_argument("--dry-run", action="store_true", help="show what would be removed without deleting anything")
    p_un.add_argument("--all", action="store_true", help="also remove cache/parsers, LSP servers, and local config (never KBs)")
    p_un.add_argument("--cache", action="store_true", help="also remove cache and parser packages")
    p_un.add_argument("--lsp", action="store_true", help="also remove Gungye Wiki-installed language servers")
    p_un.add_argument("--config", action="store_true", help="also remove local settings (~/.config/gungye-wiki)")
    p_un.add_argument("--no-plugins", action="store_true", help="keep AI tool plugins and shared settings entries")
    p_un.add_argument("--yes", action="store_true", help="skip interactive confirmation prompt")
    args = parser.parse_args(argv)
    if args.verb == "plugins":
        source_root, target_version = ROOT, __version__
        if (
            kind_of(ROOT) == "plugin"
            and (installed := installation.installed_home())
            and (target := installation.latest_version_dir(installed))
        ):
            target_num = installation.number(target.name)
            here_num = installation.number(__version__)
            if target_num is not None and (here_num is None or target_num > here_num):
                source_root, target_version = target, target.name
        extra_kw = {k: True for k, v in (("only_installed", args.only_installed), ("yes", args.yes)) if v}
        return _plugins(
            source_root,
            target_version,
            dry_run=args.dry_run,
            include_matching=args.include_matching,
            **extra_kw,
        )
    home = installation.home_of(ROOT)
    if args.verb == "uninstall":
        home = home or installation.installed_home()
        if home is not None or _has_uninstall_targets(args):
            try:
                return _uninstall(
                    home,
                    dry_run=args.dry_run,
                    plugins=not args.no_plugins,
                    cache=args.all or args.cache,
                    lsp=args.all or args.lsp,
                    config=args.all or args.config,
                    yes=args.yes,
                )
            except (_Stopped, OSError) as error:
                print(f"FAIL {error}", file=sys.stderr)
                return 1
    if home is None:
        if (
            kind_of(ROOT) == "plugin"
            and (installed := installation.installed_home())
            and (target := installation.latest_version_dir(installed))
        ):
            forwarded = sys.argv[1:] if argv is None else argv
            cmd = [sys.executable, *(["-I"] if sys.flags.isolated else []), str(target / "scripts" / "self.py"), *forwarded]
            return subprocess.run(cmd, check=False).returncode
        here = one_line(shown(ROOT.resolve(), 400))
        print(program_line(ROOT))
        print(f"folder: {here}")
        if kind_of(ROOT) == "plugin":
            print(f"It was not installed with install.sh, so it is not changed here. Update this plugin through the AI tool that installed {here}.", file=sys.stderr)
        else:
            print(f"It was not installed with install.sh, so it is not changed here. A clone gets a new version with `git pull` in {here},", file=sys.stderr)
            print("then `uv sync --all-groups` and `uv run scripts/project.py`, and plugins sync with `gye self plugins`.", file=sys.stderr)
        if drifted := _drifted_plugins(__version__):
            print(f"note plugins on other versions: {', '.join(drifted)}; run: gye self plugins")
        return 1 if args.verb else 0
    try:
        if args.verb == "update":
            if args.automatic:
                return _update_by_itself(home)
            print(_update(home, automatic=False, sync_plugins=not args.no_plugins))
            return 0
        if args.verb == "auto":
            return _auto(home, args.state == "on")
        return _status(home)
    except (_Stopped, OSError) as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
