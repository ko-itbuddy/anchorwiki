"""What people wait for every day."""

from __future__ import annotations

import json
import shutil

from benching.world import SECTIONS, Job, World, has_rows, says


def build(world: World) -> Job:
    for file in (*world.home.glob("cache/**/*.db*"), *world.home.glob("kb/*.db*")):
        file.unlink()
    return Job([world.command("build")], says("ok build", f"chunks={max(1, world.items // 2 // SECTIONS) * SECTIONS}"))


def build_after_change(world: World) -> Job:
    """A row arrives in the SQL files, as with a pull, and the database still holds what was there before."""
    stale = [p.relative_to(world.home) for p in (*world.home.glob("cache/**/*.db*"), *world.home.glob("kb/*.db*"))]
    world.must("record", *world.record(world.new_name())[1:-2])
    for kept in stale:
        for late in (world.home / kept).parent.glob(f"{kept.name}*"):
            late.unlink()
    for kept in stale:
        shutil.copy2(world.master / kept, world.home / kept)
    return Job([world.command("build")], says("ok build", f"nodes={world.items // 2 + 1}"))


def ask(world: World) -> Job:
    return Job([world.command("answer", "lantern duty ob.n000007")], says("ob.n000007"))


def look_before_a_change(world: World) -> Job:
    """An article that lays up to a thousand duties on somebody: all of them have to be in the answer."""
    article = {"id": "article.hub", "type": "article", "label": "hub_article", "summary": "", "origin": "agent", "confidence": "heuristic", "attrs_json": '{"number": "1"}'}
    duties = [f"ob.n{n:06}" for n in range(min(1_000, world.items // 2))]
    lines = [{"table": "node", "row": article}, *({"table": "edge", "row": {
        "src": article["id"], "rel": "requires", "dst": duty, "origin": "agent", "confidence": "heuristic"}} for duty in duties)]
    file = world.home / "links.jsonl"
    file.write_text("".join(json.dumps({**line, "evidence": ["docs:d00000.md:Rule 1"]}) + "\n" for line in lines), encoding="utf-8")
    world.must("record", "many", "--file", str(file))
    world.must("build")
    return Job([world.command("answer", "hub_article 바꾸면 뭐 봐야 해?")], says(f"{len(duties)}개 중 {len(duties)}개", duties[-1]))


def record_one(world: World) -> Job:
    name = world.new_name()
    return Job([world.record(name)], has_rows(world, [name]))


def review(world: World) -> Job:
    args = ("add", "--row-key", "node:ob.n000003", "--verdict", "pass", "--reason", "read")
    return Job([world.command("review", *args)], says("verdict=pass"))


def delete_restore(world: World) -> Job:
    return Job([world.command("delete", "node:ob.n000005", "--reason", "measured", "--apply"),
                world.command("restore", "node:ob.n000005", "--apply")], says("deleted node:ob.n000005", "restored node:ob.n000005"))


def update(world: World) -> Job:
    with (world.home / "docs" / "d00000.md").open("a", encoding="utf-8") as doc:
        doc.write("## Rule 99\nA parcel that nobody takes is kept 9 days.\n")
    return Job([world.command("ingest")], says(f"chunks={max(1, world.items // 2 // SECTIONS) * SECTIONS + 1}"))

# name, group, what a user waits for, how one run is prepared
EVERYDAY = [
    ("build", "everyday", "the database from nothing, after a clone", build),
    ("build-one-change", "everyday", "the database after one row arrived", build_after_change),
    ("ask", "everyday", "an answer to a question", ask),
    ("look", "everyday", "what to look at before a change, with up to a thousand links", look_before_a_change),
    ("record", "everyday", "one fact written down", record_one),
    ("review", "everyday", "the verdict on one fact", review),
    ("delete-restore", "everyday", "one fact deleted and brought back", delete_restore),
    ("update", "everyday", "the wiki after one document changed", update),
]
