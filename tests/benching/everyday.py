"""What people wait for every day."""

from __future__ import annotations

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
    ("record", "everyday", "one fact written down", record_one),
    ("review", "everyday", "the verdict on one fact", review),
    ("delete-restore", "everyday", "one fact deleted and brought back", delete_restore),
    ("update", "everyday", "the wiki after one document changed", update),
]
