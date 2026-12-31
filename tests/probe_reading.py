"""What readers without the lock are told while another program writes. A person starts it; no test, CI job or release list does.

    uv run python tests/probe_reading.py [--seconds N] [--stops N]

One process divides a table of an invented wiki into parts and joins it again, without a pause, while others read the wiki in each way
that takes no lock. Then writers are killed at any moment, and the next command has to find every row. It counts what was said and
judges no time. A reader may say that somebody is writing. It ends with 1 when one was told anything else, or when a row was lost.
"""

from __future__ import annotations

import argparse
import multiprocessing
import random
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]

from gungye_wiki.adapters.codec import journal  # noqa: E402
from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec, files_apart  # noqa: E402
from gungye_wiki.adapters.peer_folder import read_folder  # noqa: E402
from gungye_wiki.domain.peers import ListedKB  # noqa: E402
from tests.test_no_text_in_files import Computer  # noqa: E402
from tests.test_sql_files_in_parts import FORM, SMALL, limit, wiki  # noqa: E402

ID = "0f8fad5bd9cb469fa16570867728950e"
SOMEBODY_WRITES = ("another session is writing", "it is being written at this moment", "a write there is not finished")
LARGE = 8 << 20


def write_for_ever(home: str, started: Any) -> None:
    files = Path(home) / "kb" / "dumps"
    here, number = Computer(Path(home) / "writer", files), 0
    # The wiki lies in no git, so a person would be asked whether a stopped write is theirs.
    with mock.patch.object(journal.os, "fsync"), mock.patch.object(journal, "refuse_unknown_journal"):
        while True:
            number += 1
            with limit(SMALL if number % 4 < 2 else LARGE), here.codec.change(str(files)) as unit:
                unit.put("node", [{**unit.get("node", ("fn.a",)), "summary": f"s{number}"}])
                unit.keep()
            started.set()


def other_wiki(kb: Path) -> None:
    if problem := read_folder(ListedKB("other", str(kb), ID)).peer.problem:
        raise ValueError(problem)


READERS: dict[str, Callable[[Path], object]] = {
    "files_apart": lambda kb: files_apart(kb).rows(), "read_folder": other_wiki, "steps": lambda kb: SqlDumpCodec(FORM).steps(str(kb / "dumps")),
}


def read_until(name: str, home: str, stop: Any, told: Any) -> None:
    kb, said = Path(home) / "kb", Counter[str]()
    while not stop.is_set():
        try:
            READERS[name](kb)
            said["read"] += 1
        except Exception as exc:  # noqa: BLE001  # whatever a reader is told is what is looked for
            said[f"{type(exc).__name__}: {str(exc).replace(home, '<home>')[:300]}"] += 1
    told.put((name, dict(said)))


def readers(home: Path, seconds: float) -> bool:
    many = multiprocessing.get_context("spawn")
    stop, started, told = many.Event(), many.Event(), many.Queue()
    writer = many.Process(target=write_for_ever, args=(str(home), started))
    reading = [many.Process(target=read_until, args=(name, str(home), stop, told)) for name in READERS]
    writer.start()
    started.wait()
    for process in reading:
        process.start()
    time.sleep(seconds)
    stop.set()
    right = writer.is_alive()
    if not right:
        print("WRONG the writer has stopped by itself")
    for name, said in sorted(told.get() for _ in reading):
        print(f"{name}: {sum(said.values())} times")
        for text, times in sorted(said.items(), key=lambda item: -item[1]):
            known = text == "read" or any(words in text for words in SOMEBODY_WRITES)
            right = right and known
            print(f"  {'     ' if known else 'WRONG'} {times} {text}")
    writer.kill()
    writer.join()
    for process in reading:
        process.join()
    return right


def stopped(home: Path, times: int) -> bool:
    files, many, found = home / "kb" / "dumps", multiprocessing.get_context("spawn"), Counter[str]()
    wanted = sorted(row["id"] for row in wiki().table("node"))
    for number in range(times):
        started = many.Event()
        writer = many.Process(target=write_for_ever, args=(str(home), started))
        writer.start()
        started.wait()
        time.sleep(random.uniform(0, 1))
        writer.kill()
        writer.join()
        waits = home / "kb" / ".state" / "dumps-journal"
        found["with a write that waits" if (waits / "COMMIT").exists() else "with one that never counted" if waits.exists() else "between two writes"] += 1
        with mock.patch.object(journal, "refuse_unknown_journal"):
            there = sorted(row["id"] for row in Computer(home / f"next{number}", files).rows().table("node"))
        if there != wanted or (faults := SqlDumpCodec(FORM).check_format(str(files))):
            print(f"WRONG after stop {number + 1}: {len(there)} of {len(wanted)} rows, {faults if there == wanted else 'files not looked at'}")
            return False
    print(f"stopped {times} times, every row was there: {dict(found)}")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=20, help="how long the readers read")
    parser.add_argument("--stops", type=int, default=10, help="how many writers are killed")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as top:
        home = Path(top).resolve()
        files = home / "kb" / "dumps"
        files.mkdir(parents=True)
        (files.parent / "kb.toml").write_text(f'codec = "{FORM}"\n[kb]\nid = "{ID}"\n', encoding="utf-8")
        Computer(home / "maker", files).become(wiki())
        right = readers(home, args.seconds)
        return 0 if stopped(home, args.stops) and right else 1


if __name__ == "__main__":
    sys.exit(main())
