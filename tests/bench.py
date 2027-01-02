"""The benchmark: how long what people wait for takes. A person starts it; no test, CI job or release list does.

    uv run python tests/bench.py [NAME ...] [--size small|middle|large] [--against COMMIT] [--runs N] [--json FILE] [--list]

Without a name it measures what is done every day; a name of the second group, or `load`, measures what bears much.
It measures only on the system `perf_areas.LOAD_SYSTEM` names; `--list` and
`--list-areas` answer everywhere. It reports numbers and never judges a time. It ends with 0 when everything was measured and every result was right,
with 1 when a result was wrong (named), with 2 when it could not measure.

The wiki is invented, always the same, and made once for each size in a temporary folder with a home of its own. Every
run starts from a copy of it, so a run finds what the run before found. With `--against` the other commit is checked
out beside, makes a wiki of its own with its own code, and old and new run in turn.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from perf_areas import PERF_AREAS, bench_names_for_areas, load_refusal, normalize_perf_areas
from benching.everyday import EVERYDAY
from benching.load import LOAD
from benching.world import ITEMS, ROOT, SIZES, CannotMeasure, Job, World, make_wiki

MEASUREMENTS: list[tuple[str, str, str, Callable[[World], Job]]] = [*EVERYDAY, *LOAD]


def cpu() -> float:
    """Seconds of work of the programs that were started and have ended; Windows does not tell it."""
    spent = os.times()
    return spent.children_user + spent.children_system


def once(world: World, prepare: Callable[[World], Job]) -> tuple[float, float, str]:
    """Wall seconds, CPU seconds and what is wrong, "" for nothing."""
    world.reset()
    job = prepare(world)
    running: list[subprocess.Popen] = []
    ended: list[tuple[int, str, str]] = []
    worked, began = cpu(), time.perf_counter()
    try:
        for args in job.programs:
            running.append(world.start(args))
            if not job.together:
                out, err = running[-1].communicate()
                ended.append((running[-1].returncode, out, err))
        if job.together:
            for child in running:
                out, err = child.communicate()
                ended.append((child.returncode, out, err))
        wall, worked = time.perf_counter() - began, cpu() - worked
    finally:
        for child in running:
            if child.poll() is None:
                child.kill()
                child.communicate()
    failed = [f"ended with {code}: {(out + err).strip()[-300:]}" for code, out, err in ended if code]
    return wall, worked, failed[0] if failed else job.wrong([out + err for _, out, err in ended])


def chosen(names: list[str]) -> list[tuple[str, str, str, Callable[[World], Job]]]:
    known = {one[0] for one in MEASUREMENTS} | {"everyday", "load"}
    if unknown := [name for name in names if name not in known and not any(k.startswith(f"{name}-") for k in known)]:
        raise CannotMeasure(f"no measurement is called {unknown[0]}; --list names them")
    wanted = names or ["everyday"]
    return [one for one in MEASUREMENTS if any(name in (one[0], one[1]) or one[0].startswith(f"{name}-") for name in wanted)]


def git(*args: str) -> str:
    done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise CannotMeasure(f"git {args[0]}: {done.stderr.strip()}")
    return done.stdout.strip()


def measure(picked: list, size: str, runs: int, sides: dict[str, Path], top: Path) -> list[dict]:
    worlds = {}
    for side, code in sides.items():
        print(f"making the {size} wiki ({ITEMS[size]} items) with the {side} code", file=sys.stderr, flush=True)
        worlds[side] = make_wiki(code, top / side, ITEMS[size])
    found = []
    for name, _, what, prepare in picked:
        taken: dict[str, list[tuple[float, float, str]]] = {side: [] for side in sides}
        for run in range(runs):
            print(f"{name}, run {run + 1} of {runs}", file=sys.stderr, flush=True)
            for side, world in worlds.items():  # in turn, so that a busy moment meets both
                taken[side].append(once(world, prepare))
        row: dict = {"name": name, "what": what, "size": size, "runs": runs}
        for side, results in taken.items():
            walls = [wall for wall, _, _ in results]
            row[side] = {"median": statistics.median(walls), "lowest": min(walls), "highest": max(walls),
                         "cpu": statistics.median(worked for _, worked, _ in results), "wrong": next((w for _, _, w in results if w), "")}
        found.append(row)
    return sorted(found, key=lambda row: -row["new"]["median"])  # worst first


def table(found: list[dict], against: str) -> str:
    head = f"{'name':22} {'size':7} {'median s':>9} {'lowest':>8} {'highest':>8} {'CPU s':>7} {'runs':>4}" + ("  old median  new/old" if against else "")
    lines = [head]
    for row in found:
        new = row["new"]
        line = f"{row['name']:22} {row['size']:7} {new['median']:9.3f} {new['lowest']:8.3f} {new['highest']:8.3f} {new['cpu']:7.2f} {row['runs']:4}"
        if against:
            line += f"  {row['old']['median']:10.3f}  {new['median'] / max(row['old']['median'], 1e-9):7.2f}"
        lines.append(line)
    lines += [f"WRONG {row['name']} ({side}): {row[side]['wrong']}" for row in found for side in ("new", "old") if row.get(side, {}).get("wrong")]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="How long what people wait for takes. It judges no time.")
    parser.add_argument("names", nargs="*", metavar="NAME", help="measurements, or `everyday` (the default) or `load`")
    parser.add_argument("--size", choices=SIZES, default="small")
    parser.add_argument("--against", metavar="COMMIT", help="measure this commit too, in turn with the present code")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--json", metavar="FILE", help="write the numbers there as well")
    parser.add_argument("--list", action="store_true", help="name the measurements and stop")
    parser.add_argument("--area", nargs="+", metavar="AREA")
    parser.add_argument("--list-areas", action="store_true")
    args = parser.parse_args(argv)
    if args.list_areas:
        for tag, area in PERF_AREAS.items():
            print(f"{tag:14} {area.summary}: {', '.join(area.bench_names)}")
        return 0
    try:
        areas = normalize_perf_areas(args.area or [])
    except ValueError as exc:
        parser.error(str(exc))
    if args.list:
        print("\n".join(f"{name:22} {group:9} {what}" for name, group, what, _ in MEASUREMENTS))
        return 0
    if why := load_refusal():
        parser.error(why)
    machine = (f"{platform.system()} {platform.release()} {platform.machine()}, {os.cpu_count()} CPUs, "
               f"Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}")
    other = None
    with tempfile.TemporaryDirectory(prefix="bench-", ignore_cleanup_errors=True) as temporary:
        top = Path(temporary).resolve()
        try:
            picked = chosen([*args.names, *bench_names_for_areas(areas)])
            sides = {"new": ROOT}
            if args.against:
                other = top / "other-code"
                args.against = git("rev-parse", "--verify", f"{args.against}^{{commit}}")
                git("worktree", "add", "--quiet", "--detach", str(other), args.against)
                sides["old"] = other
            found = measure(picked, args.size, max(1, args.runs), sides, top)
        except (CannotMeasure, OSError) as exc:
            print(f"could not measure: {exc}", file=sys.stderr)
            return 2
        finally:
            if other is not None and other.exists():
                git("worktree", "remove", "--force", str(other))
    print(machine)
    print(table(found, args.against or ""))
    if args.json:
        Path(args.json).write_text(json.dumps({"machine": machine, "areas": list(areas), "against": args.against, "measured": found}, indent=2) + "\n", encoding="utf-8")
    return 1 if any(row[side]["wrong"] for row in found for side in ("new", "old") if side in row) else 0


if __name__ == "__main__":
    raise SystemExit(main())
