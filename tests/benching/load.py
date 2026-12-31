"""What bears much: many programs at once, very long texts, very many rows."""

from __future__ import annotations

import subprocess
from collections.abc import Callable

from benching.world import CHAIN, LETTERS, REPOSITORIES, CannotMeasure, Job, World, has_rows, says


def writers(count: int) -> Callable[[World], Job]:
    def prepare(world: World) -> Job:
        names = [world.new_name() for _ in range(count)]
        return Job([world.record(name) for name in names], has_rows(world, names), together=True)

    return prepare


def readers_and_writers(world: World) -> Job:
    names = [world.new_name() for _ in range(2)]
    asked = [world.command("answer", f"lantern duty ob.n00000{n}") for n in range(4)]
    return Job([*asked, *(world.record(name) for name in names)], has_rows(world, names), together=True)


def long_document(world: World) -> Job:
    size = LETTERS[world.size]
    with (world.home / "docs" / "d00000.md").open("a", encoding="utf-8") as doc:
        doc.write("## Rule 50\n" + "word " * (size // 5) + "\n\n## Rule 51\nThe zebrafinch is behind the long line.\n")
    return Job([world.command("ingest"), world.command("answer", "zebrafinch")], says("ok ingest", "Rule 51"))


def long_piece(program: str) -> Callable[[World], Job]:
    def prepare(world: World) -> Job:
        return Job([world.python(program, str(LETTERS[world.size]))], says("found"))

    return prepare


SQL = """from gungye_wiki.adapters.table_access.sql import looks_like_sql
n = int(sys.argv[1])
print("found" if looks_like_sql("/*" + " x" * (n // 2) + " */ delete from item") else "nothing")"""

HTML = """from gungye_wiki.domain.whole_html import WholeHtml
class Read(WholeHtml):
    said = []
    def handle_data(self, data): self.said.append(data)
page = Read()
page.feed('<p title="' + "x " * (int(sys.argv[1]) // 2) + '">behind</p>')
page.close()
print("found" if "behind" in "".join(page.said) else "nothing")"""

CODE = """from gungye_wiki.adapters.call_graph.definitions import definitions_in
found = definitions_in("a.py", "x = '" + "a" * int(sys.argv[1]) + "'\\ndef behind():\\n    pass\\n")
print("found" if found and "behind" in str(found) else "nothing")"""

CHAINED = """import json
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.domain.decision import standing
from gungye_wiki.domain.model import Rows
pack = TomlPackLoader().load(sys.argv[2])
names = [f"decision.n{i:06}" for i in range(int(sys.argv[1]))]
attrs = json.dumps({"state": "valid", "decided_on": "2026-01-05", "decided_by": "owner"})
rows = Rows.empty()
rows.set_table("node", [{"id": n, "type": "decision", "label": n, "summary": n, "origin": "agent", "confidence": "heuristic", "attrs_json": attrs} for n in names])
rows.set_table("edge", [{"src": b, "rel": "replaces", "dst": a, "origin": "agent", "confidence": "heuristic"} for a, b in zip(names, names[1:])])
print("found" if standing(rows, pack)[names[0]]["replaced_by"] == names[-1] else "nothing")"""


def long_chain(world: World) -> Job:
    return Job([world.python(CHAINED, str(CHAIN[world.size]), str(world.code / "packs" / "code-repo"))], says("found"))


def many_rows(world: World) -> Job:
    """As many rows again as the wiki has items, in one file; then the database from nothing and one question."""
    names = [f"ob.many{n:06}" for n in range(world.items)]
    file = world.many(names)
    return Job([world.command("record", "many", "--file", str(file)), world.command("build"), world.command("answer", "duty ob.many000007")],
               lambda outs: has_rows(world, names)(outs) or says("ob.many000007")(outs))


def many_repositories(world: World) -> Job:
    """The second question to a wiki whose sources are git repositories, every other one with a remote, when nothing has changed."""
    def git(*args: object) -> None:
        done = subprocess.run(["git", *map(str, args)], cwd=world.home, env=world.env(), capture_output=True, text=True, encoding="utf-8")
        if done.returncode:
            raise CannotMeasure(f"git {args[0]}: {done.stderr.strip()}")

    remotes = world.home / "remotes"
    (world.home / ".gitconfig").write_text(
        f'[user]\n\tname = T\n\temail = t@example.invalid\n[url "{remotes.as_posix()}/"]\n\tinsteadOf = https://git.example.invalid/\n', encoding="utf-8")
    for number in range(REPOSITORIES[world.size]):
        name, repo = f"r{number:03}", world.home / "repositories" / f"r{number:03}"
        repo.mkdir(parents=True)
        for part in range(5):
            text = "".join(f"## Rule {n}\nA lantern of {name} is kept {n} days.\n\n" for n in range(1, 11))
            (repo / f"p{part}.md").write_text(f"# Part {part}\n\n{text}", encoding="utf-8")
        git("init", "-q", "-b", "main", repo)
        git("-C", repo, "add", ".")
        git("-C", repo, "commit", "-qm", "one")
        if number % 2:
            git("clone", "-q", "--bare", repo, remotes / f"{name}.git")
            git("-C", repo, "remote", "add", "origin", f"https://git.example.invalid/{name}.git")
            git("-C", repo, "fetch", "-q", "origin")
        world.must("add_source", name, str(repo), "--kind", "doc")
    world.must("ingest")
    question = "lantern r001 ob.n000007"
    world.must("answer", question)
    return Job([world.command("answer", question)], says("ob.n000007"))


# name, group, what a user waits for, how one run is prepared
LOAD = [
    ("writers-at-once-2", "load", "2 programs record into one wiki", writers(2)),
    ("writers-at-once-4", "load", "4 programs record into one wiki", writers(4)),
    ("writers-at-once-8", "load", "8 programs record into one wiki", writers(8)),
    ("readers-and-writers", "load", "4 questions while 2 programs record", readers_and_writers),
    ("long-text-document", "load", "a document with a very long line is taken in", long_document),
    ("long-text-sql", "load", "SQL behind a very long comment is seen", long_piece(SQL)),
    ("long-text-html", "load", "text behind a very long tag is read", long_piece(HTML)),
    ("long-text-code", "load", "a function behind a very long string is found", long_piece(CODE)),
    ("many-rows", "load", "as many rows again in one file, then build and ask", many_rows),
    ("many-repositories", "load", "the second question to a wiki of many git repositories", many_repositories),
    ("long-chain", "load", "how a long chain of decisions stands", long_chain),
]
