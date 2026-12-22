"""A skill may start an agent or have source code read only after the static step."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.projection._frontmatter import parse_frontmatter  # noqa: E402

MAP_STEP = "scripts/map.py"
# The reviewer gets one row picked by the review queue and reads only its evidence, so the queue is its static step.
OTHER_STATIC_STEP = {"review": "scripts/review.py next"}

STARTS_AGENT = re.compile(
    r"\bkb-(?:reader|writer|reviewer)\b|\bsub-?agents?\b|\bopen-space\b"
    r"|\b(?:spawn|launch|start|invoke|dispatch|ask|give|use|delegate to|hand \w+ to)\b[^.\n]{0,30}\bagents?\b"
    r"|에이전트[^.\n]{0,20}(?:띄|시작|맡|실행|부르)",
    re.IGNORECASE,
)
READS_CODE = re.compile(
    r"\b(?:read|open|inspect|inspecting|reading|browse|scan|grep|search|explore|look (?:at|through|into))\b[^.\n]{0,40}"
    r"\b(?:code|codebase|source files?|sources|source tree|repository|repositories|repos?|controllers?)\b"
    r"|(?:코드|소스|저장소)[^.\n]{0,20}(?:읽|열어|훑|뒤져|살펴)",
    re.IGNORECASE,
)


def violation(name: str, text: str) -> str | None:
    """Return the words that come before the static step, or None."""
    _, body = parse_frontmatter(text)
    found = [m for m in (STARTS_AGENT.search(body), READS_CODE.search(body)) if m]
    if not found:
        return None
    first = min(found, key=lambda m: m.start())
    step = OTHER_STATIC_STEP.get(name, MAP_STEP)
    command = re.search(rf"\buv run (?:--extra \w+ )?{re.escape(step)}", body)
    if command and command.start() < first.start():
        return None
    return f"{name}: {first.group(0)!r} comes before `uv run {step}`"


class TestSkillStaticFirst(unittest.TestCase):
    def test_every_skill_and_projection_runs_the_static_step_first(self) -> None:
        paths = [p.relative_to(ROOT).as_posix() for p in sorted((ROOT / "agent-src/skills").glob("*/SKILL.md"))]
        self.assertGreaterEqual(len(paths), 12)
        projected = LocalFS(ROOT).list_projected_skill_files()
        self.assertTrue(projected)
        for path in paths + projected:
            with self.subTest(path=path):
                text = (ROOT / path).read_text(encoding="utf-8")
                self.assertIsNone(violation(path.split("/")[-2], text))

    def test_map_skill_starts_with_the_map_command(self) -> None:
        _, body = parse_frontmatter((ROOT / "agent-src/skills/map/SKILL.md").read_text(encoding="utf-8"))
        commands = re.findall(r"uv run (?:--extra \w+ )?(\S+)", body)
        self.assertEqual(commands[0], MAP_STEP)

    def test_wrong_order_is_reported(self) -> None:
        bad = {
            "agent only": "1. Spawn an agent for each repository.",
            "role before map": "1. Invoke `kb-reader`.\n2. Run `uv run scripts/map.py --source a=b`.",
            "code before map": "1. Read the source files of the client.\n2. `uv run scripts/map.py --source a=b`",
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
            "neither": "1. `uv run scripts/answer.py`\n2. Explain the output.",
        }
        for label, body in good.items():
            with self.subTest(label=label):
                self.assertIsNone(violation("demo", body))

    def test_review_queue_counts_only_for_review(self) -> None:
        body = "1. `uv run scripts/review.py next --kb kb`\n2. Invoke `kb-reviewer`."
        self.assertIsNone(violation("review", body))
        self.assertIsNotNone(violation("demo", body))


if __name__ == "__main__":
    unittest.main()
