"""The invented wiki that is measured, and what one run of it is."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SIZES = ("small", "middle", "large")
ITEMS = dict(zip(SIZES, (1_000, 10_000, 50_000)))  # sections of documents and stored facts, half each
LETTERS = dict(zip(SIZES, (100_000, 1_000_000, 5_000_000)))  # the long part of a long text
CHAIN = dict(zip(SIZES, (1_001, 3_000, 10_000)))  # decisions, each replacing the one before
REPOSITORIES = dict(zip(SIZES, (8, 24, 100)))  # sources that are a git repository each
SECTIONS = 10  # in one document
BATCH = 1_000  # rows of one `record many` while the wiki is made
# `record`, for bare rows: what is measured is the write, and a row of these has no neighbour, words or question.
BARE_RECORD = ("from scripts import record\nrecord._not_linked = lambda *_: ({}, 0)\n"
               "raise SystemExit(record.main(sys.argv[1:]))")
WORDS = ("lantern", "harbor", "orchard", "saddle", "quartz", "meadow", "copper", "willow", "pebble", "falcon", "ember")


class CannotMeasure(Exception):
    """A step that only prepares a measurement failed."""


@dataclass
class World:
    """One wiki of one side, with the home and settings of its own. `master` is the copy that every run starts from."""

    code: Path  # the checkout whose program is measured
    home: Path
    master: Path
    items: int
    made: int = 0  # ids given out while preparing

    @property
    def size(self) -> str:
        return next(size for size, items in ITEMS.items() if items == self.items)

    def env(self) -> dict[str, str]:
        set_apart = {"HOME": self.home, "USERPROFILE": self.home, "GUNGYE_WIKI_CONFIG_DIR": self.home / "settings", "GUNGYE_WIKI_CACHE_DIR": self.home / "cache"}
        return {**os.environ, **{name: str(path) for name, path in set_apart.items()}, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}

    def start(self, args: list[str]) -> subprocess.Popen:
        return subprocess.Popen([sys.executable, *args], cwd=self.home, env=self.env(), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")

    def command(self, script: str, *args: str) -> list[str]:
        if script == "record":
            return self.python(BARE_RECORD, *args, "--kb", str(self.home / "kb"))
        return [str(self.code / "scripts" / f"{script}.py"), *args, "--kb", str(self.home / "kb")]

    def python(self, program: str, *args: str) -> list[str]:
        """A piece of the program that no command reaches alone, with the code of this side."""
        return ["-c", f"import sys; sys.path.insert(0, {str(self.code)!r})\n{program}", *args]

    def must(self, script: str, *args: str) -> str:
        child = self.start(self.command(script, *args))
        out, err = child.communicate()
        if child.returncode:
            raise CannotMeasure(f"{script} ended with {child.returncode}: {(out + err).strip()[-600:]}")
        return out

    def node(self, name: str) -> str:
        return json.dumps({"id": name, "type": "obligation", "label": f"{WORDS[len(name) % 11]} duty {name}",
                           "summary": f"a duty named {name}", "origin": "agent", "confidence": "heuristic", "attrs_json": "{}"})

    def fact(self, name: str) -> list[str]:
        """What `record` is given to write one fact down."""
        return ["node", "--json", self.node(name), "--evidence", "docs:d00000.md:Rule 1"]

    def record(self, name: str) -> list[str]:
        return self.command("record", *self.fact(name))

    def new_name(self) -> str:
        self.made += 1
        return f"ob.new{self.made}"

    def many(self, names: list[str]) -> Path:
        """A file of rows for `record many`, each resting on a section of its own."""
        file = self.home / "rows.jsonl"
        sections = max(1, self.items // 2)
        file.write_text("".join(json.dumps({"table": "node", "row": json.loads(self.node(name)), "evidence": [
            f"docs:d{n % sections // SECTIONS:05}.md:Rule {n % sections % SECTIONS + 1}"]}) + "\n" for n, name in enumerate(names)), encoding="utf-8")
        return file

    def stored(self) -> str:
        return "".join(path.read_text(encoding="utf-8") for path in (self.home / "kb" / "dumps").glob("*.sql"))

    def reset(self) -> None:
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.copytree(self.master, self.home, symlinks=True)


def make_wiki(code: Path, top: Path, items: int) -> World:
    """Documents of numbered sections, and as many facts that rest on them."""
    world = World(code, top / "home", top / "master", items)
    docs = world.home / "docs"
    docs.mkdir(parents=True)
    for d in range(max(1, items // 2 // SECTIONS)):
        text = "".join(f"## Rule {n}\nA {WORDS[(d + n) % 11]} of kind {WORDS[(d * 3 + n) % 7]} is kept {d % 30 + n} days.\n\n" for n in range(1, SECTIONS + 1))
        (docs / f"d{d:05}.md").write_text(f"# Shop rules {d}\n\n{text}", encoding="utf-8")
    world.must("init", "--pack", "policy-docs")
    world.must("add_source", "docs", str(docs), "--kind", "doc")
    world.must("ingest")
    names = [f"ob.n{n:06}" for n in range(items // 2)]
    for at in range(0, len(names), BATCH):
        world.must("record", "many", "--file", str(world.many(names[at:at + BATCH])))
    shutil.copytree(world.home, world.master, symlinks=True)
    return world


@dataclass
class Job:
    """What is timed, one program after the other or all `together`, and what makes its result right."""

    programs: list[list[str]]
    wrong: Callable[[list[str]], str] = lambda outs: ""  # from what was printed: "" or what is wrong
    together: bool = False


def says(*words: str) -> Callable[[list[str]], str]:
    return lambda outs: ", ".join(f"no {word!r} in the output" for word in words if word not in "".join(outs))


def has_rows(world: World, names: list[str]) -> Callable[[list[str]], str]:
    def wrong(outs: list[str]) -> str:
        stored = world.stored()
        counts = {name: stored.count(f"'{name}',") for name in names}
        lost = [name for name, count in counts.items() if not count]
        return f"{len(lost)} of {len(names)} rows are not stored: {lost[:3]}" if lost else ""

    return wrong
