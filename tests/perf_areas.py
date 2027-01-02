"""Shared performance labels for development, measurement and release evidence."""

import platform
from collections.abc import Iterable
from dataclasses import dataclass

UMBRELLA_LABEL = "performance"


@dataclass(frozen=True)
class PerfArea:
    bench_names: tuple[str, ...]
    load_tests: tuple[str, ...]
    summary: str


PERF_AREAS = {
    "perf:search": PerfArea(
        ("ask", "look"),
        ("test_search_speed", "test_query_scaling", "test_a_question_reads_only_its_rows", "test_lookups_use_an_index",
         "test_found_batch_prefetch", "test_link_reads", "test_reads_ahead"),
        "Questions, index lookups and linked rows",
    ),
    "perf:store": PerfArea(
        ("build", "build-one-change", "record", "review", "delete-restore", "writers-at-once-2", "writers-at-once-4",
         "writers-at-once-8", "readers-and-writers", "many-rows", "long-chain"),
        ("test_bottlenecks", "test_many_at_once", "test_load_context_perf", "test_batches", "test_view_reuse", "test_repeated_work"),
        "Builds, writes and concurrent access",
    ),
    "perf:ingest": PerfArea(
        ("update", "long-text-document", "long-text-html", "many-repositories"),
        ("test_git_call_count", "test_files_opened", "test_one_opening", "test_first_view_asks_once"),
        "Source updates and document readers",
    ),
    "perf:map": PerfArea(
        ("long-text-code", "long-text-sql"),
        ("test_slow_files", "test_map_reuse", "test_server_turns"),
        "Code and SQL maps",
    ),
    "perf:cli": PerfArea(
        ("ask", "record"),
        ("test_gye_speed", "test_start_loads_no_reader", "test_guards_in_time"),
        "Command startup and guards",
    ),
}


def normalize_perf_areas(given: Iterable[str]) -> tuple[str, ...]:
    selected: set[str] = set()
    for name in given:
        if name in (UMBRELLA_LABEL, "all"):
            selected.update(PERF_AREAS)
            continue
        tag = name if name.startswith("perf:") else f"perf:{name}"
        if tag not in PERF_AREAS:
            raise ValueError(f"unknown performance area {name!r}, choose from {', '.join(PERF_AREAS)} or all")
        selected.add(tag)
    return tuple(tag for tag in PERF_AREAS if tag in selected)


def perf_labels_from_github(labels: Iterable[str]) -> tuple[str, ...]:
    return normalize_perf_areas(name for name in labels if name == UMBRELLA_LABEL or name.startswith("perf:"))


def bench_names_for_areas(areas: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(n for tag in normalize_perf_areas(areas) for n in PERF_AREAS[tag].bench_names))


LOAD_SYSTEM = "Windows"


def load_refusal() -> str:
    """Why a load or speed run does not start on this computer; "" on the one system where it does."""
    here = platform.system()
    if here == LOAD_SYSTEM:
        return ""
    return f"load and speed runs do not start on {here}: run this on a {LOAD_SYSTEM} computer, after the functional tests are green"


def load_test_files_for_areas(areas: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(n for tag in normalize_perf_areas(areas) for n in PERF_AREAS[tag].load_tests))
