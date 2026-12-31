"""Functions that Spring starts by the clock."""

from __future__ import annotations

import json
import re
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own

from gungye_wiki.adapters.route_map.spring_clients import SpringClientReader  # noqa: E402
from gungye_wiki.domain.route_map import MapConfig  # noqa: E402
from scripts import answer, build, fetch, query  # noqa: E402
from test_map_kb import API, FALLBACK, KbCase, run  # noqa: E402
from test_map_write import commit  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402

IMPORT = "import org.springframework.scheduling.annotation.*;\n"


def times(annotation: str, head: str = IMPORT) -> list[tuple[str, str]]:
    java = f"{head}class Nightly {{\n  static final String AT = \"0 0 3 * * *\";\n  {annotation}\n  void close() {{ }}\n}}\n"
    read = SpringClientReader().read("api", {"src/main/java/Nightly.java": java}, MapConfig())
    assert all((u.rel, u.type, u.function) == ("runs_at", "schedule", "Nightly.close") for u in read.uses)
    return [(u.attrs["when"], u.attrs.get("setting", "")) for u in read.uses]


@NEEDS_PARSERS
class TestScheduled(unittest.TestCase):
    def test_when_it_runs(self) -> None:
        for annotation, wanted in (
            ('@Scheduled(cron = "0 0 2 * * *", zone = "Asia/Seoul")', [("cron=0 0 2 * * * zone=Asia/Seoul", "")]),
            ("@Scheduled(cron = AT)", [("cron=0 0 3 * * *", "")]),
            ("@Scheduled(fixedRate = 5 * 60, timeUnit = TimeUnit.SECONDS)", [("fixedRate=5 * 60 timeUnit=SECONDS", "")]),
            ('@Scheduled(cron = "${jobs.close}")', [("cron=미확인", "jobs.close")]),
            ('@Scheduled(cron = "${jobs.close:0 0 1 * * *}")', [("cron=미확인", "jobs.close")]),
            ("@Scheduled(fixedDelay = Times.LONG)", [("fixedDelay=미확인", "")]),
            ('@Schedules({@Scheduled(cron = "1 * * * * *"), @Scheduled(fixedRate = 9)})',
             [("cron=1 * * * * *", ""), ("fixedRate=9", "")]),
            ('@Scheduled(cron = "-")', []),
        ):
            with self.subTest(annotation):
                self.assertEqual(times(annotation), wanted)

    def test_an_annotation_of_the_same_name_is_not_it(self) -> None:
        self.assertEqual(times('@Scheduled(cron = "1 * * * * *")', "import demo.Scheduled;\n"), [])


@NEEDS_PARSERS
class TestScheduleInTheKb(KbCase):
    def test_a_job_is_a_start_and_says_when(self) -> None:
        self.allow(FALLBACK)
        java = (f"{IMPORT}class Nightly {{\n  private final Books books = new Books();\n"
                '  @Scheduled(cron = "0 0 2 * * *")\n  void close() { books.total(); }\n'
                '  @Scheduled(cron = "${jobs.sweep}")\n  void sweep() { }\n}\nclass Books { void total() { } }\n')
        commit(self.root / "api", {"src/main/java/Nightly.java": java})
        self.map()
        close = "fn.api/src/main/java/Nightly.java::Nightly.close()"
        self.assertIn((close, "schedule.api/Nightly.close cron=0 0 2 * * *"), self.edges("runs_at"))
        waiting = next(n for n in self.rows().table("node") if n["type"] == "schedule" and "sweep" in n["id"])
        self.assertEqual(json.loads(waiting["attrs_json"]), {"when": "cron=미확인", "setting": "jobs.sweep"})
        for command in (fetch.main, build.main):
            self.assertEqual(run(command, "--kb", str(self.kb))[0], 0)
        for command in (query.main, answer.main):
            shown = run(command, "--kb", str(self.kb), "Nightly.close")
            self.assertIn("cron=0 0 2 * * *", str(shown))
            shown = run(command, "--kb", str(self.kb), "Nightly.sweep")
            self.assertIn("미확인 (jobs.sweep)", str(shown))
        before = self.bytes()
        self.map("--full")
        self.assertEqual(self.bytes(), before)

    def test_a_pack_without_schedules_keeps_the_rest_of_the_map(self) -> None:
        self.allow(FALLBACK)
        pack = self.root / "own-pack"
        shutil.copytree(ROOT / "packs" / "code-repo", pack)
        types, evidence = pack / "types.toml", pack / "evidence.toml"
        text = types.read_text(encoding="utf-8")
        for name in ("types.schedule", "rels.runs_at"):
            text = re.sub(rf"\[{re.escape(name)}\]\n(?:.+\n)+", "", text)
        types.write_text(text, encoding="utf-8")
        cited = evidence.read_text(encoding="utf-8")
        evidence.write_text(cited.replace('"schedule", ', ""), encoding="utf-8")
        config = self.kb / "kb.toml"
        config.write_text(re.sub(r'(?m)^pack = .*$', f"pack = {json.dumps(pack.as_posix())}", config.read_text(encoding="utf-8"), count=1),
                          encoding="utf-8")
        java = API.replace("  @GetMapping\n", '  @org.springframework.scheduling.annotation.Scheduled(fixedRate = 9)\n  void tick() { }\n  @GetMapping\n')
        commit(self.root / "api", {"src/main/java/Orders.java": java})
        out, _ = self.map()
        self.assertIn("NOTE map 1 scheduled start(s)", out)
        self.assertEqual(len(self.edges("routes")), 2)
        self.assertEqual(self.edges("runs_at"), {})

        note = out[out.index("NOTE map"):]
        added = "\n".join(line.strip() for line in note.splitlines() if re.match(r"\s+(\[(types|rels)|\w+ = )", line))
        types.write_text(f"{text}\n{added}\n", encoding="utf-8")
        evidence.write_text(cited, encoding="utf-8")
        out, _ = self.map()
        self.assertNotIn("NOTE", out)
        self.assertEqual([dst for _, dst in self.edges("runs_at")], ["schedule.api/Orders.tick fixedRate=9"])
        self.assertEqual(len(self.edges("routes")), 2)


if __name__ == "__main__":
    unittest.main()
