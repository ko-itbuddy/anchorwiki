"""CLI: uv run scripts/lsp.py list | install NAME... [--yes] | uninstall NAME... | doctor [NAME...]

Language servers of lsp-servers.toml: pinned versions, installed only under
~/.local/share/gungye-wiki/ (or $GUNGYE_WIKI_HOME). NAME is a server name or `all`.

  list       what is installed, pinned version, path, size, license, parser packages
  install    shows what it would download; downloads only with --yes
  uninstall  removes the files it installed, nothing else
  doctor     starts each server on a tiny project and asks a question with a known answer

Exit codes: 0 = done, 1 = something failed or is missing, 2 = bad arguments,
3 = install shown but not confirmed with --yes.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("lsp")  # before an import that such a Python cannot do

import tomllib  # noqa: E402

from gungye_wiki.adapters import parser_packages  # noqa: E402
from gungye_wiki.adapters.lsp.catalog import Pinned, find, load_catalog  # noqa: E402
from gungye_wiki.adapters.lsp.installer import Installer  # noqa: E402
from gungye_wiki.adapters.lsp.probe import check  # noqa: E402
from gungye_wiki.adapters.lsp.runtimes import unmet  # noqa: E402
from gungye_wiki.adapters.program import kind_of  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from gungye_wiki.ports.lsp import ServerFailed  # noqa: E402


def _size(count: int) -> str:
    return f"{count / 1_000_000:.1f} MB"


def _norm_pkg(name: str) -> str:
    out: list[str] = []
    sep = False
    for ch in name.lower():
        if ch in "-_.":
            if not sep:
                out.append("-")
                sep = True
        else:
            out.append(ch)
            sep = False
    return "".join(out)


def _cached_parsers() -> dict[str, str]:
    try:
        place = parser_packages.environment(ROOT)
    except OSError:
        return {}
    if place is None or not (place / "complete").is_file():
        return {}
    sites = [str(s) for s in (*place.glob("lib/python*/site-packages"), place / "Lib" / "site-packages") if s.is_dir()]
    if not sites:
        return {}
    found: dict[str, str] = {}
    for dist in metadata.distributions(path=sites):
        if raw := dist.metadata["Name"]:
            found[_norm_pkg(raw)] = dist.version
    return found


def _parsers() -> list[dict[str, str]]:
    extras = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["optional-dependencies"]
    cached = _cached_parsers()
    found = []
    for extra, packages in extras.items():
        for package in packages:
            name, _, pinned = package.partition("==")
            try:
                version = metadata.version(name)
            except metadata.PackageNotFoundError:
                version = cached.get(_norm_pkg(name), "")
            found.append({"name": name, "extra": extra, "pinned": pinned, "installed": version})
    return found


def _servers(catalog: dict[str, Pinned], installer: Installer) -> list[dict[str, object]]:
    kept = {(i.name, i.version): i for i in installer.installed()}
    rows = []
    for server in catalog.values():
        row: dict[str, object] = {
            "name": server.name, "title": server.title, "languages": server.languages,
            "pinned": server.version, "installed": "", "from": "", "path": "", "size": 0,
            "license": server.license, "problem": "",
        }
        try:
            ready = find(server, installer.home(server))
            row.update({"installed": ready.version or "unknown", "path": ready.home, "from": "PATH"})
            if (mine := kept.pop((server.name, server.version), None)) is not None:
                row.update({"from": "gungye-wiki", "size": mine.size})
            elif ready.version != server.version:
                row["problem"] = "not the pinned version"
        except ServerFailed as error:
            row["problem"] = str(error)
        rows.append(row)
    for left in kept.values():
        rows.append({
            "name": left.name, "title": "", "languages": (), "pinned": "", "installed": left.version,
            "from": "gungye-wiki", "path": str(left.path), "size": left.size, "license": left.license,
            "problem": "older than the pinned version or no longer known",
        })
    return rows


def _list(catalog: dict[str, Pinned], installer: Installer, as_json: bool) -> int:
    servers, parsers = _servers(catalog, installer), _parsers()
    if as_json:
        print(json.dumps({"servers": servers, "parsers": parsers}, ensure_ascii=False, indent=2))
        return 0
    print("language servers")
    for row in servers:
        state = f"{row['installed']} ({row['from']})" if row["installed"] else "missing"
        size = f", {_size(int(str(row['size'])))}" if row["size"] else ""
        print(f"  {row['name']:<11} {state}, pinned {row['pinned'] or '-'}{size}, {row['license']}")
        if row["path"]:
            print(f"  {'':<11} {row['path']}")
        if row["problem"]:
            print(f"  {'':<11} ! {row['problem']}")
    print("parser packages")
    clone = kind_of(ROOT) == "clone"
    for parser in parsers:
        how = f"run with `uv run --extra {parser['extra']}`" if clone else "run `gye install parsers --yes`"
        state = parser["installed"] or f"missing; {how}"
        print(f"  {parser['name']:<23} {state}, pinned {parser['pinned']}")
    return 0


def _install(servers: list[Pinned], installer: Installer, yes: bool) -> int:
    failed = False
    todo = []
    for server in servers:
        if installer.home(server) is not None:
            print(f"ok {server.name} {server.version} is already installed")
        else:
            todo.append(server)
    for server in todo:
        print(f"{server.name}: {server.title} {server.version}, {server.license}")
        print(f"  from {server.source}")
        if server.packages:
            count = len(json.loads(server.lock_file.read_text(encoding="utf-8"))["packages"]) - 1
            print(f"  packages {', '.join(server.packages)} ({count} with what they need), sha512 each")
        print(f"  size {_size(server.size)} {'on disk' if server.kind == 'npm' else 'download'}, sha256 {server.sha256}")
        print(f"  into {installer.root / server.name / server.version}")
        if wrong := unmet(server):
            print(f"  ! {wrong}")
    if todo and not yes:
        print("nothing was downloaded; add --yes to install", file=sys.stderr)
        return 3
    for server in todo:
        try:
            done = installer.install(server)
            print(f"ok installed {done.name} {done.version}, {_size(done.size)}, {done.path}")
        except ServerFailed as error:
            failed = True
            print(f"FAIL {server.name}: {error}", file=sys.stderr)
    return 1 if failed else 0


def _uninstall(names: list[str], installer: Installer) -> int:
    code = 0
    for name in names:
        try:
            gone, kept = installer.uninstall(name)
        except (ServerFailed, OSError) as error:
            print(f"FAIL {name}: {error}", file=sys.stderr)
            code = 1
            continue
        for item in gone:
            print(f"ok removed {item.name} {item.version}, {_size(item.size)}")
        if not gone:
            print(f"{name}: nothing installed here")
        if kept:
            print(f"  kept {len(kept)} files that were not installed by this command: {kept[0].parent}")
    return code


def _examine(server: Pinned, installer: Installer) -> tuple[bool, str]:
    begun = time.monotonic()
    try:
        ready = find(server, home := installer.home(server))
        if home is not None and (wrong := unmet(server)):
            raise ServerFailed(wrong)
        with tempfile.TemporaryDirectory(prefix="gungye-wiki-", ignore_cleanup_errors=True) as folder:
            answered, can = check(ready, Path(folder).resolve())
    except ServerFailed as error:
        return False, f"FAIL {server.name}: {error}"
    asks = [k for k in ("definition", "references", "implementation") if can.get(f"{k}Provider")]
    known = "answered a known question" if answered else "starts (no known question to ask)"
    note = "" if ready.version == server.version else f" ! pinned {server.version}"
    return True, (f"ok {server.name} {ready.version or 'unknown version'}: {known} in "
                  f"{time.monotonic() - begun:.1f} s; offers {', '.join(asks) or 'none of the relation questions'}{note}")


def _doctor(servers: list[Pinned], installer: Installer) -> int:
    code = 0
    with ThreadPoolExecutor(max_workers=3) as pool:  # each server is its own process; three keep memory low
        for ok, line in pool.map(lambda s: _examine(s, installer), servers):
            print(line, file=sys.stdout if ok else sys.stderr)
            code = code if ok else 1
    return code


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="gye", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    verbs = parser.add_subparsers(dest="verb", required=True)
    verbs.add_parser("list").add_argument("--json", action="store_true")
    install = verbs.add_parser("install")
    install.add_argument("--yes", action="store_true", help="download and install")
    for command in (install, verbs.add_parser("uninstall")):
        command.add_argument("names", nargs="+", metavar="NAME")
    verbs.add_parser("doctor").add_argument("names", nargs="*", metavar="NAME")
    args = parser.parse_args(argv)

    catalog, installer = load_catalog(), Installer()
    if args.verb == "list":
        return _list(catalog, installer, args.json)
    known = set(catalog) | ({i.name for i in installer.installed()} if args.verb == "uninstall" else set())
    if unknown := sorted(set(args.names) - known - {"all"}):
        parser.error(f"unknown server: {', '.join(unknown)} (known: {', '.join(sorted(known))}, all)")
    every = not args.names or "all" in args.names
    names = [n for n in dict.fromkeys([*catalog, *sorted(known)]) if every or n in args.names]
    if args.verb == "uninstall":
        return _uninstall(names, installer)
    servers = [catalog[n] for n in names]
    if args.verb == "install":
        return _install(servers, installer, args.yes)
    return _doctor(servers, installer)


if __name__ == "__main__":
    raise SystemExit(main())
