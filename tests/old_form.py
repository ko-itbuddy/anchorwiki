"""What an extractor with the old ids writes, for building KBs that still need `migrate.py --ids`."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from tests.living_codec import WikiCodec
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter
from gungye_wiki.adapters.vcs.git_facts import command_scope
from gungye_wiki.domain.extraction import _first_doc_line, _symbol_block_end
from gungye_wiki.domain.model import Locator, Source, canonical_json

_DEF = re.compile(r"^\s*(def|class)\s+([A-Za-z_]\w*)\s*[:(]")
_CALL = re.compile(r"\b([A-Za-z_]\w*)\s*\(")


def git(repo: Path, *args: str) -> str:
    identity = ["-c", "user.name=tester", "-c", "user.email=tester@example.invalid"]
    return subprocess.check_output(["git", *identity, *args], cwd=str(repo), text=True).strip()


def commit(repo: Path, files: dict[str, str]) -> None:
    if not (repo / ".git").is_dir():
        repo.mkdir(parents=True, exist_ok=True)
        git(repo, "init", "-q", "-b", "main")
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8", newline="\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "c", "--allow-empty")


@command_scope()  # one command: git is asked once for each file
def old_extract(dump_dir: str, repos: dict[str, Path]) -> None:
    """Run the old rules over `repos`: ids depend on how many sources are extracted at once."""
    codec, adapter = WikiCodec(), CodeEvidenceAdapter()
    rows = codec.read(dump_dir)
    for source, repo in repos.items():
        src = Source(source, "code", str(repo), "main")
        files = sorted(p for p in git(repo, "ls-files").split("\n") if p.endswith(".py"))
        stems = [Path(p).stem for p in files]
        defined: dict[str, str] = {}
        calls: list[tuple[str, str, str]] = []
        modules: list[tuple[str, str, int, list[tuple[str, str]]]] = []
        for path in files:
            lines = (repo / path).read_text(encoding="utf-8").split("\n")
            stem = Path(path).stem
            parts = [source] if len(repos) > 1 else []
            if stems.count(stem) > 1 and "/" in path:
                parts.append(path.rsplit("/", 1)[0].replace("/", "."))
            scope = ".".join([*parts, stem])

            def put(table: str, row: dict, line: int, end: int, symbol: str) -> None:
                key = f"node:{row['id']}" if table == "node" else f"edge:{row['src']}|{row['rel']}|{row['dst']}"
                locator = Locator("code", {"path": path, "line": line, "line_end": end, "symbol": symbol})
                rows.upsert(table, dict(row, origin="extract", confidence="heuristic"))
                rows.upsert(
                    "evidence",
                    {
                        "row_key": key,
                        "seq": 1,
                        "kind": "code",
                        "source": source,
                        "locator_json": locator.to_json(),
                        "anchor_json": adapter.anchor(src, locator).to_json(),
                    },
                )

            def node(node_id: str, kind: str, label: str, summary: str, attrs: dict, line: int, end: int, symbol: str) -> None:
                row = {"id": node_id, "type": kind, "label": label, "summary": summary, "attrs_json": canonical_json(attrs)}
                put("node", row, line, end, symbol)

            module = f"mod.{scope}"
            summary = lines[0].strip("\"' ") if lines[0].startswith('"""') else f"Module {path}"
            node(module, "module", path.rsplit("/", 1)[-1], summary, {"path": path, "language": "python"}, 1, len(lines), stem)
            inside: list[tuple[str, str]] = []
            for index, line in enumerate(lines):
                if not (match := _DEF.match(line)):
                    continue
                kind = "function" if match.group(1) == "def" else "class"
                name = match.group(2)
                node_id = f"{'fn' if kind == 'function' else 'cla'}.{scope}.{name}"
                end = _symbol_block_end(lines, index)
                doc = _first_doc_line(lines, index) or f"{kind} {name} in {path}"
                node(node_id, kind, name, doc, {"path": path, "symbol": name, "language": "python"}, index + 1, end, name)
                defined[name] = node_id
                inside.append((node_id, name))
                put("edge", {"src": module, "rel": "contains", "dst": node_id}, 1, len(lines), stem)
                if kind == "function":
                    calls += [(node_id, m, path) for body in lines[index + 1 : end] for m in _CALL.findall(body)]
            modules.append((path, stem, len(lines), inside))
        for caller, name, path in calls:
            target = defined.get(name)
            if target and target != caller and target.startswith("fn."):
                stem = Path(path).stem
                length = len((repo / path).read_text(encoding="utf-8").split("\n"))
                locator = Locator("code", {"path": path, "line": 1, "line_end": length, "symbol": stem})
                rows.upsert("edge", {"src": caller, "rel": "calls", "dst": target, "origin": "extract", "confidence": "heuristic"})
                rows.upsert(
                    "evidence",
                    {
                        "row_key": f"edge:{caller}|calls|{target}",
                        "seq": 1,
                        "kind": "code",
                        "source": source,
                        "locator_json": locator.to_json(),
                        "anchor_json": adapter.anchor(src, locator).to_json(),
                    },
                )
    codec.write(dump_dir, rows)
