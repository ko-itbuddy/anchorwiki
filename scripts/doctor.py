"""CLI: uv run scripts/doctor.py [--json]

Do the parts of Gungye Wiki on this computer fit together: the program that runs, the command `gye` in the
terminal, the version in the plugin files, uv and Python, each KB on your list and the one of this folder,
the guard and the push check, and which programs that work beside it are here (skillshare, JAO, Ollama).
Then every language server that is installed gets its question (`gye doctor NAME`
asks one). It changes nothing and asks no server on the network. Exit codes: 0 = all fits, 1 = something does not.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import packages_missing, python_too_old, stop_if_too_old  # noqa: E402

if _old := python_too_old(sys.version_info[:3]) or packages_missing():  # before an import that such a Python cannot do
    if "--json" in sys.argv:
        _do = "install uv" if python_too_old(sys.version_info[:3]) else "gye install parsers --yes"
        print(json.dumps({"schema": 1, "ok": False, "wrong": 1, "findings": [{"about": "python", "state": "wrong", "said": _old, "do": _do}]}))
    stop_if_too_old("doctor", packages=True)

import argparse  # noqa: E402
import platform  # noqa: E402
import subprocess  # noqa: E402
import tomllib  # noqa: E402
from collections.abc import Iterator  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from contextlib import nullcontext  # noqa: E402
from importlib.util import find_spec  # noqa: E402

from gungye_wiki import __version__  # noqa: E402
from gungye_wiki.adapters.system.home_place import user_home  # noqa: E402
from gungye_wiki.application.index_uc import INDEX, code_index_ids  # noqa: E402
from gungye_wiki.application.missing_text_uc import missing_in  # noqa: E402
from gungye_wiki.adapters.cache._paths import default_cache_dir  # noqa: E402
from gungye_wiki.adapters.cache.view_cache import FolderViewCache  # noqa: E402
from gungye_wiki.adapters.chooser.jev import check_jev_tls, jev_tls_settings  # noqa: E402
from gungye_wiki.adapters.clock import SystemClock  # noqa: E402
from gungye_wiki.adapters.companions import _JAO, _QUIET, _listed, _ollama, _skillshare  # noqa: E402
from gungye_wiki.adapters.debug_log import VARIABLE, folder  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.lsp.runtimes import remedy  # noqa: E402
from gungye_wiki.adapters.system.console import output_code_page  # noqa: E402
from gungye_wiki.adapters.system.on_path import on_path  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.peers import read_list  # noqa: E402
from gungye_wiki.adapters.program import installed_plugins, kind_of, program_line, shim_is_safe, shim_target, starter, terminal_line, version_in  # noqa: E402
from gungye_wiki.adapters.vcs.git_env import run_git  # noqa: E402
from gungye_wiki.adapters.vcs.questions import linked_folders  # noqa: E402
from gungye_wiki.adapters.vcs.trust import how_to_accept, quoted, shown  # noqa: E402
from gungye_wiki.adapters.vcs.waiting import waiting  # noqa: E402
from gungye_wiki.adapters.which_kb import ASK, WhichKBError, choose  # noqa: E402
from gungye_wiki.domain.disclosure import own_sources  # noqa: E402
from gungye_wiki.domain.model import DUMP_FORMATS, UntrustedRepositoryError, local_columns  # noqa: E402
from gungye_wiki.domain.pack_steps import numbered  # noqa: E402
from gungye_wiki.domain.signs import is_number  # noqa: E402
from gungye_wiki.domain.told import one_line  # noqa: E402
from gungye_wiki.domain.versions_fit import (  # noqa: E402
    FITS,
    NOTE,
    WRONG,
    Finding,
    Shim,
    how_to_update,
    judge_branch,
    judge_guard,
    judge_kb,
    judge_manifests,
    judge_shim,
    summary,
)
from scripts import lsp  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from gungye_wiki.adapters.store.apart import look_apart  # noqa: E402
from gungye_wiki.adapters.store.first import RowsFirst  # noqa: E402
from scripts._wiring import _open, add_kb_option, make_codec, open_packs, resolve_packs  # noqa: E402

_MANIFESTS = (
    ".claude-plugin/plugin.json", ".antigravity-plugin/plugin.json", "gemini-extension.json",
)
_HOOKS = {"Claude Code": ".claude/settings.json", "Codex": ".codex/hooks.json", "Gemini CLI": ".gemini/settings.json", "Antigravity": ".agents/hooks.json"}
_PLUGIN_HOOKS = {"Claude Code, Codex and Gemini CLI": "hooks/hooks.json", "Antigravity": "hooks.json"}
_GUARD = "agent-src/hooks/guard.py"
_UTF8 = 65001  # the code page
_UV = "https://docs.astral.sh/uv/"


def _plugin_guard_wired(tool: str, folder: Path) -> bool:
    hook_file = "hooks.json" if tool == "Antigravity" else "hooks/hooks.json"
    guard_file = folder / _GUARD
    return guard_file.is_file() and not guard_file.is_symlink() and _GUARD in _text(folder / hook_file)


def _started(command: list[str], said: str = "") -> tuple[int, str]:
    """Exit code and output of a program that has 20 seconds; -1 when it does not start or does not end."""
    try:
        done = subprocess.run(command, input=said, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, shown(exc)
    return done.returncode, shown(done.stdout.strip() or done.stderr.strip())


def _git_says(*args: str) -> str:
    """"" too where git is missing, or may not start in the folder of the program."""
    try:
        done = run_git(ROOT, list(args), text=True, encoding="utf-8", errors="replace")
    except (OSError, RuntimeError, UntrustedRepositoryError):
        return ""
    return str(done.stdout).strip() if done.returncode == 0 else ""


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


class Doctor:
    def __init__(self) -> None:
        self.kind = kind_of(ROOT)
        self.update = how_to_update(self.kind, str(ROOT))
        self.shim = self._shim()
        self.uv = on_path("uv")
        self.gye = "gye" if self.uv and self.shim and self.shim.root == str(ROOT) else starter(ROOT)

    @staticmethod
    def _shim() -> Shim | None:
        if not (found := on_path("gye")):
            return None
        if not (target := shim_target(Path(found))):
            return Shim(found) if target is None else Shim(found, "a folder it does not name")
        root = Path(target).resolve()
        return Shim(found, str(root), version_in(root), shim_is_safe(Path(found)))

    def manifests(self) -> Finding:
        found: dict[str, str] = {}
        for name in _MANIFESTS:
            if (ROOT / name).is_file():
                try:
                    found[name] = shown(json.loads(_text(ROOT / name)).get("version", ""), 40)
                except (ValueError, AttributeError):
                    found[name] = ""
        try:
            found["pyproject.toml"] = shown(tomllib.loads(_text(ROOT / "pyproject.toml"))["project"]["version"], 40)
        except (ValueError, LookupError, TypeError):
            found["pyproject.toml"] = ""
        return judge_manifests(found, __version__, self.kind, str(ROOT))

    def branch(self) -> Iterator[Finding]:
        if self.kind != "clone":
            return
        branch = _git_says("symbolic-ref", "--quiet", "--short", "HEAD")
        if branch.startswith("release/"):
            tag = _git_says("rev-parse", "--quiet", f"refs/tags/v{branch.removeprefix('release/')}")
            if found := judge_branch(branch, bool(tag), str(ROOT)):
                yield found

    def tools(self) -> Iterator[Finding]:
        yield Finding("python", FITS, f"Python {platform.python_version()} ({sys.executable})")
        if not self.uv:
            what = "uv is not on PATH; questions work without it, the command gye, the guard and drawing a map do not"
            yield Finding("uv", WRONG if self.shim and self.shim.root else NOTE, what, f"install it: {_UV}")
            return
        code, said = _started([self.uv, "--version"])
        yield Finding("uv", WRONG, f"{self.uv} does not start: {said}", f"install it again: {_UV}") if code else Finding("uv", FITS, f"{said} ({self.uv})")

    def plugins(self) -> Iterator[Finding]:
        here = ROOT.resolve()
        found = installed_plugins()
        drifted = [(tool, path, ver) for tool, path, ver in found if path != here and ver != __version__]
        if drifted:
            said = "other Gungye Wiki plugin versions on this computer: " + ", ".join(
                f"{tool} is {ver} ({one_line(shown(path, 400))})" for tool, path, ver in drifted
            )
            yield Finding("plugins", NOTE, said, f"{self.gye} self plugins (or update each plugin in its AI tool)")
        lacking: list[str] = []
        for tool, path, _ver in found:
            if not path.is_dir():
                continue
            hook_file = "hooks.json" if tool == "Antigravity" else "hooks/hooks.json"
            hook_text = _text(path / hook_file)
            missing = [
                name for name in ("session_start.py", "skill_hint.py")
                if name not in hook_text or not (path / "agent-src" / "hooks" / name).is_file()
            ]
            if missing:
                lacking.append(f"{tool} lacks {', '.join(missing)} ({one_line(shown(path, 400))})")
        if lacking:
            yield Finding("plugin hooks", NOTE, "; ".join(lacking), f"{self.gye} self plugins")

    def kbs(self, only: str | None = None) -> Iterator[Finding]:
        listed: dict[Path, str] = {}
        if only is not None:
            folder = Path(only).resolve()
            try:
                listed = {Path(kb.path).resolve(): kb.name for kb in read_list()}
            except ValueError:
                pass
            label = listed.get(folder) or getattr(only, "label", "") or folder.name
            name = label if listed.get(folder) == label else quoted(str(folder))
            yield from self.kb(folder, label, name)
            return
        try:
            listed = {Path(kb.path).resolve(): kb.name for kb in read_list()}
        except ValueError as exc:
            yield Finding("your list", WRONG, shown(exc, 400), f"correct that file, or take it away and add your KBs again: {self.gye} peers add <folder>")
        try:
            current = choose(None, True)
            here = Path(current).resolve()
            if here not in listed and (here / "kb.toml").exists():
                yield from self.kb(here, current.label, quoted(str(here)))
        except WhichKBError as exc:
            if not str(exc).startswith(ASK):  # that one says only that there is no KB here and no default
                yield Finding("default", WRONG, shown(exc, 400), f"{self.gye} default <name>, or {self.gye} default --none")
        for folder, name in listed.items():
            try:
                choose(f"@{name}", False)
            except WhichKBError as exc:
                yield Finding(f"kb {name}", WRONG, shown(exc, 400), f"{self.gye} peers add <its folder now>, or {self.gye} peers remove {name}")
                continue
            yield from self.kb(folder, name, name)

    def kb(self, folder: Path, label: str, name: str) -> Iterator[Finding]:
        """`name` is what stands after `--kb` in a command."""
        label = shown(label)
        try:
            fits = self._fit(folder, label, name)
        except (OSError, ValueError, LookupError, TypeError) as exc:
            newer = "newer version" in str(exc) or "unknown dump table" in str(exc)
            fits = Finding(f"kb {label}", WRONG, f"{label} was written by a newer Gungye Wiki: {shown(exc, 300)}", self.update) if newer else Finding(
                f"kb {label}", WRONG, f"{label} cannot be read: {shown(exc, 300)}", f"{self.gye} check --kb {name} says more")
        yield fits
        if fits.state != WRONG:
            cfg = LocalFS(ROOT).read_kb_config(str(folder))
            if cfg.unread:
                yield Finding(f"settings {label}", NOTE, shown("; ".join(cfg.unread), 600), f"correct those lines in {quoted(str(folder / 'kb.toml'))}")
            yield from _content(folder, label, name, self.gye)
            yield from _texts(folder, label, name, self.gye)
            yield from _push_check(folder, label, cfg.team)

    def _fit(self, folder: Path, label: str, name: str) -> Finding:
        if linked_folders(folder):
            return self._not_accepted(folder, label)
        cfg = LocalFS(ROOT).read_kb_config(str(folder))
        if cfg.codec not in DUMP_FORMATS:
            return judge_kb(label, name, shown(cfg.codec, 40), {}, (), self.gye, self.update)
        if _open(folder, cfg, False):
            return self._not_accepted(folder, label)
        folders = resolve_packs(cfg, folder)
        if missing := [ref for ref, place in zip(cfg.pack, folders) if not place.is_dir()]:
            return Finding(f"kb {label}", WRONG, f"{label} uses the pack {shown(', '.join(missing))}, which is not here", f"{self.update}, or put that pack in its place")
        pack = open_packs(TomlPackLoader(), folders)
        recorded = [{"version": v, "sha256": sha, "pack": ""} for v, sha in make_codec(cfg.codec).steps(str(folder / "dumps")).items()]
        steps = {shown(number, 40): sha for number, sha in make_codec(cfg.codec).steps(str(folder / "dumps")).items()}
        return judge_kb(label, name, cfg.codec, steps, [(number, m.sha256) for number, (_, m) in numbered(pack, recorded).items()], self.gye, self.update)

    @staticmethod
    def _not_accepted(folder: Path, label: str) -> Finding:
        said = f"{label} names folders outside itself that you have not accepted, so it was not read"
        return Finding(f"kb {label}", WRONG, said, " ".join(line.strip() for line in how_to_accept(folder).splitlines()))

    def guard(self) -> Finding:
        """The guard of a clone acts for an AI that is started in there, that of the plugin in every folder."""
        plugin = self.kind == "plugin"
        if not plugin and not Path.cwd().resolve().is_relative_to(ROOT):
            active = [(tool, path) for tool, path, _ in installed_plugins() if _plugin_guard_wired(tool, path)]
            if active:
                broken = ""
                for path in dict.fromkeys(p for _, p in active):
                    if broken := self._tried(True, guard_root=path):
                        break
                return judge_guard(False, str(ROOT), (), broken, False, global_plugins=sorted({tool for tool, _ in active}))
            return judge_guard(False, str(ROOT), (), "")
        missing = [program for program, file in (_PLUGIN_HOOKS if plugin else _HOOKS).items() if _GUARD not in _text(ROOT / file)]
        return judge_guard(True, str(ROOT), missing, self._tried(plugin), plugin)

    def _tried(self, plugin: bool, guard_root: Path | None = None) -> str:
        """Asks the guard about writes that are never made."""
        root = guard_root or ROOT
        if not self.uv and not plugin:
            return "uv is not on PATH, and uv starts it"
        use_temp = plugin or not (root / "examples" / "shop" / "kb" / "kb.toml").is_file()
        with tempfile.TemporaryDirectory() if use_temp else nullcontext() as aside:
            if use_temp and aside is not None:
                kb = Path(aside) / "kb"
                (kb / "dumps" / "node").mkdir(parents=True)
                (kb / "kb.toml").write_text('pack = "packs/code-repo"\ncodec = "sqldump-6"\n', encoding="utf-8")
                note = Path(aside) / "notes.md"
            else:
                kb, note = root / "examples" / "shop" / "kb", root / "notes.md"
            rows = (kb / "dumps" / "node.sql", kb / "dumps" / "node" / "0a.sql")
            for path, stops in (*((str(file), True) for file in rows), (str(note), False)):
                asked = json.dumps({"tool_name": "Write", "tool_input": {"file_path": path, "content": ""}})
                code, said = _started([sys.executable, "-I", str(root / _GUARD), "--agent", "claude", *(["--plugin"] if plugin else [])], asked)
                if (code, '"deny"' in said) != (0, stops) if plugin else code != (2 if stops else 0):
                    return f"asked about a write to {path} it ended with {code} {said}".rstrip()
        return ""

    @staticmethod
    def _server(server: lsp.Pinned, installer: lsp.Installer) -> tuple[bool, str, str]:
        ok, line = lsp._examine(server, installer)
        return ok, line, "" if ok else remedy(server)

    def servers(self) -> Iterator[Finding]:
        """As `gye doctor NAME` does it. One that nobody installed is no fault."""
        catalog, installer = lsp.load_catalog(), lsp.Installer()
        there = {str(row["name"]) for row in lsp._servers(catalog, installer) if row["installed"]}
        install = f"{self.gye} install NAME --yes"
        if absent := [name for name in catalog if name not in there]:
            yield Finding("language servers", NOTE, f"not installed: {', '.join(absent)}; only drawing a map uses them", install)
        with ThreadPoolExecutor(max_workers=3) as pool:
            for ok, line, do in pool.map(lambda name: self._server(catalog[name], installer), [name for name in catalog if name in there]):
                yield Finding("language server", FITS if ok else WRONG, line.partition(" ")[2], "" if ok else do or install)


def _texts(folder: Path, label: str, name: str, gye: str) -> Iterator[Finding]:
    """Passages without a text here, where the files hold none. Nothing is made or brought up to date for it."""
    cfg = LocalFS(ROOT).read_kb_config(str(folder))
    if not local_columns(cfg.codec, "chunk") or cfg.cache == "null":  # that one keeps nothing: each command reads them for itself
        return
    place = FolderViewCache(default_cache_dir() / "views", folder, folder).rows_there()
    try:
        with look_apart(folder, place, SystemClock(), cfg.codec) if place else nullcontext() as unit:
            missing = missing_in(unit) if unit else None
    except (OSError, sqlite3.Error):
        missing = None
    if missing is None:
        yield Finding(f"text {label}", NOTE, "which passages have no text on this computer is not known: no command has read this state of the wiki here", f"{gye} check --kb {name} says it")
    elif missing:
        yield Finding(f"text {label}", NOTE, missing.what(), f"{gye} ingest --kb {name}")


def _content(folder: Path, label: str, name: str, gye: str) -> Iterator[Finding]:
    """A code repository that no tool has read, and sources without a word on where they are refreshed."""
    try:
        cfg = LocalFS(ROOT).read_kb_config(str(folder))
        pack = open_packs(TomlPackLoader(), resolve_packs(cfg, folder))
        with tempfile.TemporaryDirectory() as aside:  # a look leaves its lock beside what it reads; here nothing is left
            copy = shutil.copytree(folder / "dumps", Path(aside) / "dumps")
            with make_codec(cfg.codec, first=RowsFirst(lambda: None, pack)).look(str(copy), "source", "node") as seen:
                sources = own_sources(seen.find("source"))
                ids = code_index_ids(pack, sources)
                read = {node["id"] for node in seen.find("node", type=INDEX)}
    except (OSError, RuntimeError, ValueError, LookupError, TypeError) as exc:
        yield Finding(f"read {label}", NOTE, f"whether its code was read is not known: {shown(exc, 200)}", f"{gye} check --kb {name} says more")
        return
    if unread := sorted(source for index, source in ids.items() if index not in read):
        said = f"no tool has read the code of {', '.join(shown(u, 60) for u in unread)} yet"
        yield Finding(f"read {label}", WRONG, f"{said}; when extract.py says that it takes none of it, {gye} map --source <name> --kb {name} reads it",
                      f"{gye} extract --source {quoted(unread[0])} --kb {name}")
    if sources and not cfg.refresh:
        yield Finding(f"refresh {label}", NOTE, "kb.toml does not say where the automatic refresh runs",
                      f'{gye} sync schedule --kb {name} --every-minutes 60 prints one; then add the line refresh = "<computer>" at the top of kb.toml')


def _push_check(folder: Path, label: str, team: bool = False) -> Iterator[Finding]:
    """A check that is not on is a fault. For one person it is a note where they switched it off themselves, or where the repository has
    no remote at all."""
    if find_spec("scripts.push_check") is None:  # not a part of every version
        return
    from scripts.push_check import NOT_ON, has_no_remote, missing_push_check

    if said := missing_push_check(folder):
        what, _, command = said.partition(": ")[2].partition("; ")
        chosen, off = said.startswith("note"), NOT_ON in said
        nowhere = off and not chosen and not team and has_no_remote(folder)
        if (chosen or off) and team:
            what += " (kb.toml says team = true)"
        elif nowhere:
            what += " (the repository has no remote yet)"
        yield Finding(f"push {label}", NOTE if nowhere or chosen and not team else WRONG, what, command.removeprefix("run "))
    else:
        yield Finding(f"push {label}", FITS, "the push check is in place, or there is no repository")


def _waiting() -> Iterator[Finding]:
    """The folders where a command was refused and nobody has answered. Only a person answers."""
    if folders := [folder for folder in waiting() if os.path.lexists(folder)]:
        said = f"{len(folders)} folder(s) wait for your yes: {', '.join(shown(folder) for folder in folders[:5])}"
        yield Finding("waiting", NOTE, said, f"in a terminal window of your own: {terminal_line('trust')}")


def _recording() -> Iterator[Finding]:
    """Somebody turned the log on for a fault and may have forgotten it."""
    if os.environ.get(VARIABLE, "") in ("", "0"):
        return
    place, said = folder(), "every command writes down where its time goes"
    if place.exists() and not os.access(place, os.W_OK):
        said = "every command is to write down where its time goes, and cannot: the folder takes no file"
    yield Finding("log", NOTE, f"{VARIABLE} is set, so {said}: {one_line(place)}", f"when the fault is found, take {VARIABLE} out of the environment again; the folder can be deleted")


def _console() -> Iterator[Finding]:
    """This program writes UTF-8, and PowerShell reads captured output by the code page of its console."""
    if (page := output_code_page()) not in (0, _UTF8):
        yield Finding(
            "console", NOTE, f"the output code page is {page} and not {_UTF8}: Korean text that PowerShell captures from a command comes out garbled",
            "run this in each new PowerShell window, or put it into your profile: [Console]::OutputEncoding = [Text.Encoding]::UTF8")


def _jev() -> Iterator[Finding]:
    if settings := jev_tls_settings():
        ca_file, issue = settings
        problem = issue or check_jev_tls(ca_file)
        yield Finding("Jev TLS", WRONG if problem else FITS, problem or "api.typesafe.ai certificate verified")


def _version_char(char: str) -> bool:
    return char.isalnum() or char in "_.+-"


def _semver_number(part: str) -> bool:
    return is_number(part) and (part == "0" or not part.startswith("0"))


def _semver_ident(part: str, *, numeric_rule: bool) -> bool:
    if not part or not part.isascii() or not all(char.isalnum() or char == "-" for char in part):
        return False
    return not numeric_rule or not is_number(part) or _semver_number(part)


def _version(text: str) -> str:
    text = text.removeprefix("v")
    before_build, plus, build = text.partition("+")
    if plus and not all(_semver_ident(part, numeric_rule=False) for part in build.split(".")):
        return ""
    core, dash, pre = before_build.partition("-")
    parts = core.split(".")
    if len(parts) != 3 or not all(_semver_number(part) for part in parts):
        return ""
    if dash and not all(_semver_ident(part, numeric_rule=True) for part in pre.split(".")):
        return ""
    return text


def _version_in_token(token: str) -> str:
    pos = 0
    while pos <= len(token):
        dash = token.find("-", pos)
        seg = token[pos:] if dash < 0 else token[pos:dash]
        if "." in seg:
            return _version(token[pos:])
        if dash < 0 or not seg.isascii() or "+" in seg or not any(char.isalpha() for char in seg):
            return ""
        pos = dash + 1
    return ""


def _version_in(text: str) -> str:
    at = 0
    while at < len(text):
        if not _version_char(text[at]):
            at += 1
            continue
        end = at + 1
        while end < len(text) and _version_char(text[end]):
            end += 1
        if version := _version_in_token(text[at:end]):
            return version
        at = end
    return ""


def _companion_version(program: str) -> str:
    try:
        done = subprocess.run([program, "--version"], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=5, env={**os.environ, **_QUIET},
                              cwd=user_home(), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return _version_in(done.stdout) if done.returncode == 0 else ""


def _jao_status(claude: str | None) -> Finding:
    if claude is None:
        return Finding("jao", NOTE, "skipped: Claude Code is missing; JAO is a Claude Code plugin")
    plugins = _listed([claude, "plugin", "list", "--json"])
    if plugins is None:
        return Finding("jao", NOTE, "skipped: Claude Code did not supply the compatible plugin-list interface")
    found = [one for one in plugins if str(one.get("id")).partition("@")[0] == _JAO]
    if not found:
        return Finding("jao", NOTE, "skipped: JAO is not installed")
    enabled = [one for one in found if one.get("enabled") is True]
    version = _version(str((enabled or found)[0].get("version", "")))
    owner = ("JAO selects models; Gungye Wiki defers duplicate model selection" if enabled else "JAO model selection is disabled")
    if not version:
        return Finding("jao", NOTE, f"installed; compatibility check skipped: unrecognized plugin version; {owner}")
    return Finding("jao", FITS, f"version {version}; compatible plugin-list interface; {owner}")


def _companions() -> Iterator[Finding]:
    for name in ("skillshare", "ollama"):
        program = on_path(name)
        if program is None:
            yield Finding(name, NOTE, "skipped: not on PATH")
            continue
        version = _companion_version(program)
        if not version:
            yield Finding(name, NOTE, "installed; compatibility check skipped: unrecognized version interface")
            continue
        status = _skillshare(program, ROOT) if name == "skillshare" else _ollama(ROOT)
        if status.state == NOTE:
            yield Finding(name, NOTE, f"version {version}; integration check skipped: {status.said}", status.do)
        else:
            yield Finding(name, FITS, f"version {version}; compatible command interface; {status.said}")
    yield _jao_status(on_path("claude"))


def examine(kb: str | None = None, *, skip_lsp: bool = False) -> Iterator[Finding]:
    doctor = Doctor()
    yield Finding("program", FITS, f"{program_line(ROOT)}{'' if doctor.kind == 'copy' else f' in {ROOT}'}")
    yield judge_shim(doctor.shim, __version__, str(ROOT), doctor.gye, doctor.update)
    yield doctor.manifests()
    yield from doctor.plugins()
    yield from doctor.branch()
    yield from doctor.tools()
    yield from _console()
    yield from _jev()
    yield from doctor.kbs(kb)
    yield from _waiting()
    yield from _recording()
    yield doctor.guard()
    yield from _companions()
    if skip_lsp:
        yield Finding("language servers", NOTE, "skipped (--no-lsp)")
    else:
        yield from doctor.servers()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gye doctor", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", help="one JSON object, for a run without a person")
    parser.add_argument("--no-lsp", "--fast", dest="no_lsp", action="store_true", help="skip language server probes for a faster check")
    add_kb_option(parser, preview=True, what="check only this KB (folder or listed name)", reads=True)
    args = parser.parse_args(argv)
    found = []
    with plain_output():
        for one in examine(args.kb, skip_lsp=args.no_lsp):
            found.append(one)
            if not args.json:
                print(f"{one.state:<5} {one.about}: {one.said}" + (f"\n      do: {one.do}" if one.do else ""), flush=True)
        done = summary(found)
        if args.json:
            print(json.dumps(done, ensure_ascii=False, indent=2))
        elif done["ok"]:
            print("ok doctor everything fits")
        else:
            names = ", ".join(dict.fromkeys(f.about for f in found if f.state == WRONG))
            print(f"FAIL doctor {done['wrong']} of these do not fit: {names}", file=sys.stderr)
    return 0 if done["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
