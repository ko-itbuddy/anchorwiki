"""Routes that OWASP Noir lists, when it is installed: only of frameworks that no reader of ours reads.

Noir gets a copy of the committed files in a folder of its own, and a home of its own: the settings of the user may
name an AI service, or an address to send requests to. What it says is not certain. It also lists what the program never
registers, and a prefix from the environment can be missing without a word. So its routes are marked, and its silence
is no proof.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from kagkit.adapters.system.on_path import on_path
from kagkit.domain.code_files import first_code
from kagkit.domain.route_map import ANY_VERB, PARAM, Gap, Route, split_path
from kagkit.domain.route_map import Path as Address
from kagkit.domain.signs import is_number, is_word
from kagkit.ports.route_map import NOIR, NOIR_TITLE, ProgramRead

# Library of adapters/libraries/known.toml that a reader of ours reads -> its names at Noir.
READ_BY_US = {
    "Express": ("js_express",), "NestJS": ("js_nestjs", "ts_nestjs"), "FastAPI": ("python_fastapi",),
    "Spring MVC annotations": ("java_spring",), "Laravel routes": ("php_laravel",), "React Navigation": (), "Expo Router": ("js_expo_router",),
}
# The addresses of screens in a browser, and every PHP file as an address of its own.
_NO_API = ("js_react_router", "ts_tanstack_router", "php_pure")
LEFT_TO_US = tuple(sorted({*(name for names in READ_BY_US.values() for name in names), *_NO_API}))

_ENDINGS = frozenset("json toml yaml yml xml gradle kts mod sum properties conf sbt csproj fsproj vbproj gemspec cr gleam hs zig cabal".split())
_NAMES = frozenset(("Gemfile", "Rakefile", "Pipfile", "requirements.txt", "routes"))
_KEPT = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR")  # of the environment
_EVERY = frozenset("GET POST PUT PATCH DELETE HEAD OPTIONS".split())
_SECONDS = 300
_SIGNS = set(":*?(){}<>[]^$\\|")  # of a parameter or a pattern


def find_noir() -> Noir | None:
    """The Noir of this machine; None when there is none, and with KAG_NOIR=off."""
    program = None if os.environ.get("KAG_NOIR", "").lower() == "off" else on_path(NOIR)
    if program is None:
        return None
    with tempfile.TemporaryDirectory(prefix="anchorwiki-noir-") as home:
        try:
            done = _run([program, "--version"], home, 30)
        except (OSError, subprocess.TimeoutExpired):
            return None
    version = done.stdout.strip()
    return Noir(program, version) if version and all(map(is_number, version.split(".")[:2])) else None


def _run(command: list[str], home: str, seconds: int) -> subprocess.CompletedProcess[str]:
    env = {name: value for name in _KEPT if (value := os.environ.get(name))}
    env.update(NOIR_HOME=home, HOME=home, USERPROFILE=home)
    return subprocess.run(command, cwd=home, env=env, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                          errors="replace", timeout=seconds, check=False)


@dataclass
class Noir:
    """The `RouteProgram` port."""

    at: str  # full path
    version: str
    name: str = NOIR

    def language(self, rel_path: str) -> str | None:
        name = rel_path.rsplit("/", 1)[-1]
        wanted = first_code([rel_path]) or name in _NAMES or name.rpartition(".")[2].lower() in _ENDINGS
        return self.name if wanted else None

    def read(self, repo: str, files: dict[str, str]) -> ProgramRead:
        with tempfile.TemporaryDirectory(prefix="anchorwiki-noir-") as folder:
            home, source = Path(folder, "home"), Path(folder, "home", "source")
            source.mkdir(parents=True)
            lost = _lay_out(files, source)
            command = [self.at, "scan", source.name, "-f", "json", "--strict", "--no-log", "--no-color", "--no-spinner",
                       "--exclude-techs", ",".join(LEFT_TO_US)]
            try:
                done = _run(command, str(home), _SECONDS)
                found = read_report(done.stdout, done.returncode, repo, files, self.version, f"{source.name}/")
            except subprocess.TimeoutExpired:
                found = _nothing(self.version, problem=f"it was stopped after {_SECONDS} seconds")
            except OSError as error:
                found = _nothing(self.version, problem=f"it did not start: {error.strerror}")
        found.file, found.not_given = first_code(files), tuple(name for name in lost if first_code([name]))
        return found


def _nothing(version: str, problem: str = "") -> ProgramRead:
    return ProgramRead(f"{NOIR_TITLE} {version}", version, problem=problem)


def _lay_out(files: Mapping[str, str], root: Path) -> list[str]:
    """Write the files below `root`; return those that this machine cannot hold under their name."""
    lost = []
    for name, text in files.items():
        path = root / name
        try:
            if not path.resolve().is_relative_to(root.resolve()):
                raise OSError("outside of the folder")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8", newline="") as out:  # two names may differ only in case
                out.write(text)
        except OSError:
            lost.append(name)
    return lost


def read_report(said: str, code: int, repo: str, files: Mapping[str, str], version: str, below: str) -> ProgramRead:
    """What a report in JSON holds. `below`: the folder that Noir puts before each path."""
    found = _nothing(version)
    title = found.program
    try:
        report = json.loads(said)
        endpoints, errors = report["endpoints"], report["errors"]
        if not isinstance(endpoints, list) or not isinstance(errors, list):
            raise ValueError("no lists")
    except (ValueError, KeyError, TypeError):
        found.problem = f"it ended with code {code} and without a list"
        return found
    if errors or code:
        told = "; ".join(str(e.get("message") if isinstance(e, dict) else e) for e in errors[:3])
        found.problem = (told or f"it ended with code {code}").replace(below, "")
    lines = {name: text.split("\n") for name, text in files.items()}
    for route in _as_any(_entries(endpoints, repo, lines, title, below, found)):
        address = None if route.said else _address(route.url)
        fact = route.fact
        if address is None:
            found.gaps.append(Gap("route", "address_not_certain", repo, fact.file, fact.line, fact.verb, route.url,
                                  route.said or "address not understood", read_by=title))
        else:
            found.routes.append(replace(fact, path=address))
    return found


@dataclass(frozen=True)
class _Entry:
    """One endpoint of the report; the path of `fact` is still empty."""

    fact: Route
    url: str
    said: str  # what Noir could not resolve


def _entries(endpoints: Iterable[Any], repo: str, lines: Mapping[str, list[str]], title: str, below: str, found: ProgramRead) -> list[_Entry]:
    entries = []
    for item in endpoints:
        try:
            details = item["details"]
            url, verb = str(item["url"]), str(item["method"]).upper()
            of_code = all(o["kind"] == "code" for o in details.get("origins", ()))
            if details["technology"] in LEFT_TO_US or item["protocol"] != "http" or not of_code or not is_word(verb):
                found.left_out += 1
                continue
            file, line = _place(details["code_paths"][0], lines, below)
            name, handler_file, handler_line = _handler(item.get("handler"), lines, below)
            open_parts = item.get("resolution") or {}
            said = ", ".join(f"{part} {state}" for part, state in sorted(open_parts.items()))
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            found.left_out += 1
            continue
        entries.append(_Entry(Route(
            repo, file, line, verb, (), name, handler_file=handler_file, handler_lines=(handler_line, handler_line), read_by=title,
        ), url, said))
    return entries


def _place(at: Mapping[str, Any], lines: Mapping[str, list[str]], below: str) -> tuple[str, int]:
    """(file, line) as the source has them; ValueError when it has no such place."""
    file, line = str(at["path"]).replace("\\", "/").removeprefix(below), int(at["line"])
    if not 1 <= line <= len(lines.get(file, ())):
        raise ValueError("no such place")
    return file, line


def _handler(told: Any, lines: Mapping[str, list[str]], below: str) -> tuple[str, str, int]:
    """(name, file, line). It counts only when the line shows the name; `closure` has none."""
    if not told or not told.get("name"):
        return "", "", 0
    name = str(told["name"]).rpartition("#")[2]  # `orders#index`, as Rails writes it
    if name == "closure":
        return name, "", 0
    try:
        file, line = _place(told, lines, below)
    except (KeyError, TypeError, ValueError):
        return name, "", 0
    last = name.replace("::", ".").rpartition(".")[2]
    return (name, file, line) if last and last in lines[file][line - 1] else (name, "", 0)


def _as_any(entries: Collection[_Entry]) -> list[_Entry]:
    """One entry for a declaration that takes every verb: Noir lists each of them."""
    verbs: dict[tuple[str, int, str], set[str]] = {}
    for one in entries:
        verbs.setdefault((one.fact.file, one.fact.line, one.url), set()).add(one.fact.verb)
    merged = [replace(one, fact=replace(one.fact, verb=ANY_VERB)) if verbs[one.fact.file, one.fact.line, one.url] >= _EVERY else one
              for one in entries]
    return list(dict.fromkeys(merged))


def _address(url: str) -> Address | None:
    """None for an address with a pattern, or with a parameter that takes several parts or only a piece of one."""
    if "://" in url:
        return None
    parts = tuple(PARAM if _is_parameter(part) else part for part in split_path(url))
    return None if any(part != PARAM and _SIGNS & set(part) for part in parts) else parts


def _is_parameter(part: str) -> bool:
    """`:id`, `{id}`, `{id:int}`, `<id>`, `<int:id>`; not `<path:rest>`, which takes several parts."""
    if part.startswith(":"):
        return is_word(part[1:])
    inside = part[1:-1]
    if part.startswith("{") and part.endswith("}"):
        return is_word(inside.partition(":")[0])
    if part.startswith("<") and part.endswith(">"):
        kind, colon, name = inside.rpartition(":")
        return is_word(name) and kind != "path"
    return False
