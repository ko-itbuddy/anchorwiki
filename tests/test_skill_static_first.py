"""A skill may start an agent or have source code read only after the static step."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.projection._frontmatter import parse_frontmatter  # noqa: E402
from gungye_wiki.adapters.projection.plugin_proj import SKILL_START  # noqa: E402
from gungye_wiki.domain.decision import _state_problem  # noqa: E402

_spec = importlib.util.spec_from_file_location("guard", ROOT / "agent-src" / "hooks" / "guard.py")
assert _spec and _spec.loader
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)
READS_CODE = guard.READS_CODE_RE  # the guard and this test mean the same by "reads code"

MAP_STEP = "scripts/map.py"
# The reviewer gets one row picked by the review queue and reads only its evidence, so the queue is its static step.
# The same holds for everyday words: the reviewer gets one row with its words.
# A question: answer.py finds and cuts the passages, and a reader gets one part of them.
OTHER_STATIC_STEP = {"ask": "scripts/answer.py", "review": "scripts/review.py next", "build-terms": "scripts/words.py --kb <dir> --ask"}

STARTS_AGENT = re.compile(
    r"\bkb-(?:reader|writer|reviewer)\b|\bsub-?agents?\b|\bopen-space\b"
    r"|\b(?:spawn|launch|start|invoke|dispatch|ask|give|use|delegate to|hand \w+ to)\b[^.\n]{0,30}\bagents?\b"
    r"|에이전트[^.\n]{0,20}(?:띄|시작|맡|실행|부르)",
    re.IGNORECASE,
)


def violation(name: str, text: str) -> str | None:
    """Return the words that come before the static step, or None."""
    _, body = parse_frontmatter(text)
    body = body.replace(SKILL_START.strip(), "")  # how a command is written in the plugin; no step
    found = [m for m in (STARTS_AGENT.search(body), READS_CODE.search(body)) if m]
    if not found:
        return None
    first = min(found, key=lambda m: m.start())
    step = OTHER_STATIC_STEP.get(name, MAP_STEP)
    in_plugin = "gye " + step.removeprefix("scripts/").replace(".py", "", 1)
    command = re.search(rf"\buv run (?:--extra \w+ )?{re.escape(step)}|\b{re.escape(in_plugin)}(?!\w)", body)
    if command and command.start() < first.start():
        return None
    return f"{name}: {first.group(0)!r} comes before `uv run {step}`"


class TestSkillStaticFirst(unittest.TestCase):
    def test_open_words_do_not_trigger_a_model_without_a_request(self) -> None:
        for skill in ("refresh", "ask", "build-terms"):
            with self.subTest(skill=skill):
                text = (ROOT / "agent-src/skills" / skill / "skill.src.md").read_text(encoding="utf-8")
                self.assertIn("report how many words remain", text)
                self.assertIn("only if the user explicitly requests model classification", text)
                self.assertNotRegex(text, r"(?i)\b(haiku|sonnet)\b")
                if skill == "build-terms":
                    self.assertLess(text.index("report how many words remain"), text.index("`kb-reader`"))
                    self.assertIn("TYPESAFE_API_KEY", text)
                    self.assertIn("private wikis stay out of Jev unless enabled by the user", text)

    def test_every_skill_and_projection_runs_the_static_step_first(self) -> None:
        paths = [p.relative_to(ROOT).as_posix() for p in sorted((ROOT / "agent-src/skills").glob("*/skill.src.md"))]
        self.assertGreaterEqual(len(paths), 12)
        projected = LocalFS(ROOT).list_projected_skill_files()
        self.assertTrue(projected)
        for path in paths + projected:
            with self.subTest(path=path):
                text = (ROOT / path).read_text(encoding="utf-8")
                self.assertIsNone(violation(path.split("/")[-2], text))

    def test_map_skill_starts_with_the_map_command(self) -> None:
        _, body = parse_frontmatter((ROOT / "agent-src/skills/map/skill.src.md").read_text(encoding="utf-8"))
        commands = re.findall(r"uv run (?:--extra \w+ )?(\S+)", body)
        self.assertEqual(commands[0], MAP_STEP)

    def test_filling_takes_the_listed_gaps_before_code_agents_and_writes(self) -> None:
        _, body = parse_frontmatter((ROOT / "agent-src/skills/map/skill.src.md").read_text(encoding="utf-8"))
        listed = body.index("--gaps --fillable")
        self.assertLess(body.index(MAP_STEP), listed)
        for later in (STARTS_AGENT.search(body), READS_CODE.search(body), re.search(r"scripts/record\.py", body)):
            assert later is not None
            self.assertGreater(later.start(), listed, later.group(0))
        self.assertRegex(body, r"Not enough evidence: write nothing\. The gap stays open")
        self.assertIn("next --filled", body)

    def test_every_agent_text_that_fills_the_map_is_bound_to_gaps(self) -> None:
        folder = ROOT / "agent-src" / "agents"
        writer = (folder / "kb-writer.md").read_text(encoding="utf-8")
        self.assertIn("--gaps --fillable", writer)
        self.assertIn("leave the gap open", writer)
        self.assertIn("with `--evidence '", writer)  # in a trial run 34 of 38 filled calls lacked the deciding line
        for path in sorted(folder.glob("*.md")):
            with self.subTest(agent=path.stem):
                self.assertFalse(guard.reads_code(path.read_text(encoding="utf-8").replace("cited source", "cited")))

    def test_a_base_address_is_checked_against_the_map_before_review(self) -> None:
        # In a trial run a prefix without the context path passed review and linked nothing.
        for name in ("skills/map/skill.src.md", "agents/kb-reviewer.md"):
            with self.subTest(text=name):
                text = (ROOT / "agent-src" / name).read_text(encoding="utf-8")
                self.assertIn("context path included", text)
                self.assertIn("--reason target-not-indexed", text)

    def test_texts_name_the_none_answer_and_leave_a_persons_verdict_to_people(self) -> None:
        texts = {
            name: (ROOT / "agent-src" / name).read_text(encoding="utf-8")
            for name in ("skills/map/skill.src.md", "skills/review/skill.src.md", "skills/ask/skill.src.md",
                         "agents/kb-writer.md", "agents/kb-reviewer.md")
        }
        for name in ("skills/map/skill.src.md", "agents/kb-writer.md"):
            for command in re.findall(r"record\.py none [^`\n]*", texts[name]) or [""]:
                self.assertIn("--gap '<id>' --evidence '<source>:<path>:<line>'", command, name)  # refused without it
            self.assertIn("`prefixes`", texts[name], name)
        self.assertIn('`state` is `none`', texts["agents/kb-reviewer.md"])
        for name in ("skills/review/skill.src.md", "agents/kb-reviewer.md"):
            self.assertRegex(texts[name], r"[Nn]ever use `--by-person`", name)
        self.assertIn("[confirmed:model]", texts["skills/ask/skill.src.md"])
        self.assertNotIn("[confirmed]", "".join(texts.values()))
        self.assertIn("[address reviewed by a model only:", texts["skills/ask/skill.src.md"])
        self.assertIn("no other entry fits as well", texts["skills/map/skill.src.md"])
        self.assertIn("in their own terminal", texts["skills/review/skill.src.md"])

    def test_evidence_is_given_as_a_place(self) -> None:
        for path in sorted((ROOT / "agent-src").rglob("*.md")):
            with self.subTest(text=path.name):
                self.assertNotRegex(path.read_text(encoding="utf-8"), r"--evidence '[\[{]|anchor_json")

    def test_wrong_order_is_reported(self) -> None:
        bad = {
            "agent only": "1. Spawn an agent for each repository.",
            "role before map": "1. Invoke `kb-reader`.\n2. Run `uv run scripts/map.py --source a=b`.",
            "code before map": "1. Read the source files of the client.\n2. `uv run scripts/map.py --source a=b`",
            "agent before map in the plugin": "1. Invoke `kb-reader`.\n2. Run `gye map --source a=b`.",
            "other script first": "1. `uv run scripts/fetch.py`\n2. Inspect the code.",
            "named, not run": "1. Unlike scripts/map.py, start an agent.",
            "korean agent": "1. 에이전트를 띄운다.",
            "korean code": "1. 코드를 먼저 읽는다.\n2. `uv run scripts/map.py --source a=b`",
        }
        for label, body in bad.items():
            with self.subTest(label=label):
                self.assertIsNotNone(violation("demo", f"---\nname: demo\n---\n\n{body}\n"))

    def test_right_order_and_unrelated_text_pass(self) -> None:
        good = {
            "map then agent": "1. `uv run scripts/map.py --source a=b`\n2. Give one agent the gap rows.",
            "map then code": "1. `uv run --extra map scripts/map.py`\n2. Read the code at each gap row.",
            "map then agent in the plugin": "1. `gye map --source a=b`\n2. Give one agent the gap rows.",
            "neither": "1. `uv run scripts/answer.py`\n2. Explain the output.",
        }
        for label, body in good.items():
            with self.subTest(label=label):
                self.assertIsNone(violation("demo", body))

    def test_review_queue_counts_only_for_review(self) -> None:
        body = "1. `uv run scripts/review.py next --kb kb`\n2. Invoke `kb-reviewer`."
        self.assertIsNone(violation("review", body))
        self.assertIsNotNone(violation("demo", body))
        words = "1. `uv run scripts/words.py --kb <dir> --ask`\n2. Give this JSON to `kb-reviewer`."
        self.assertIsNone(violation("build-terms", words))
        self.assertIsNotNone(violation("build-terms", words.replace("--ask", "--missing")))
        self.assertIsNotNone(violation("demo", words))

    def test_the_cited_text_decides_and_not_the_mark(self) -> None:
        # Measured: told that a weak row is never the answer, a small model refused 7 of 40 recorded answers.
        text = (ROOT / "agent-src/skills/ask/skill.src.md").read_text(encoding="utf-8")
        for needed in ("counts as an answer when its cited sentence states what was asked", "keep the mark beside it", "are not the answer",
                       "is missing without a message", "say in words that the answer rests on"):
            with self.subTest(text=needed):
                self.assertIn(needed, text)

    def test_the_record_skill_gives_a_decision_what_the_gateway_asks_for(self) -> None:
        text = (ROOT / "agent-src/skills/record/skill.src.md").read_text(encoding="utf-8")
        forms = [json.loads(form) for form in re.findall(r"`(\{\"state\".*?\})`", text)]
        self.assertEqual({form["state"] for form in forms}, {"open", "valid"})
        for form in forms:
            with self.subTest(state=form["state"]):
                self.assertEqual(_state_problem(form, True), "")
                for field in set(form) - {"state"}:
                    self.assertIn(field, _state_problem({k: v for k, v in form.items() if k != field}, True))

    def test_the_marks_an_agent_looks_for_are_the_ones_printed(self) -> None:
        # The skill lists them in one place; whoever renames a mark is sent there and to the guide pages.
        rules, marks = (ROOT / "agent-src/skills/ask/skill.src.md").read_text(encoding="utf-8").split("\n## Marks\n")
        printed = "".join(path.read_text(encoding="utf-8") for path in [*(ROOT / "gungye_wiki").rglob("*.py"), ROOT / "scripts/query.py"])
        listed = [m for line in marks.splitlines() if line.startswith("- ") for m in re.findall(r"`([^`]+)`", line)]
        self.assertGreaterEqual(len(listed), 16)
        for mark in listed:
            with self.subTest(mark=mark):
                self.assertIn(mark, printed)
                self.assertNotIn(mark, rules)
        for page in ("docs/guide/badges.md", "docs/guide/en/badges.md"):
            decisions = ("[valid since ", "[replaced by ", "[conflicts with ", "what holds now is not certain", "[state not recorded]")
            self.assertLessEqual(set(decisions), set(listed))
            for mark in ("[weak: 질문의 일부만 맞음", "[맞는 낱말: ", "이 지식 베이스에 없는 낱말: ", "답이 아닌 단서", "위의 표에도 있음", "[undecided: 아직 정해지지 않음]", *decisions):
                with self.subTest(page=page, mark=mark):
                    self.assertIn(mark, printed)
                    self.assertIn(mark, (ROOT / page).read_text(encoding="utf-8"))

    def test_ids_and_names_stand_in_single_quotes_and_odd_ones_stay_out_of_commands(self) -> None:
        for path in sorted((ROOT / "agent-src").glob("skills/*/skill.src.md")) + sorted((ROOT / "agent-src" / "agents").glob("*.md")):
            with self.subTest(text=path.relative_to(ROOT).as_posix()):
                text = path.read_text(encoding="utf-8")
                # A shell still runs what stands between double quotes.
                self.assertNotRegex(text, r'(?:scripts/\w+\.py|--(?!json)[a-z-]+)(?: [\w<>.-]+)* "')
                if "'<" in text and path.parent.name != "new-pack":
                    self.assertIn("or a line break never goes into a command: show it to the user", text)

    @unittest.skipUnless(shutil.which("sh"), "needs sh")
    def test_ordinary_names_with_a_dollar_or_a_backslash_arrive_unchanged(self) -> None:
        # Names like these are everyday ones in PHP and JavaScript: no row of theirs may be lost to the rule.
        text = (ROOT / "agent-src/skills/review/skill.src.md").read_text(encoding="utf-8")
        command = re.search(r"scripts/promote\.py ('<key>')", text)
        assert command
        for key in (r"node:fn.src/Order.php::App\Order\Refund.check", "node:fn.web/$api.ts::use$Store", 'node:a`b"c'):
            with self.subTest(key=key):
                line = "printf %s " + command.group(1).replace("<key>", key)
                done = subprocess.run(["sh", "-c", line], capture_output=True, check=True)
                self.assertEqual(done.stdout.decode("utf-8"), key)


if __name__ == "__main__":
    unittest.main()
