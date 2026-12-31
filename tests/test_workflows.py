"""The checkout of a CI job holds no login and no setting that a plain clone does not have."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

import yaml

import tests  # noqa: F401 - settings of its own

ROOT = Path(__file__).resolve().parents[1]
_WANTED = re.compile(r"(?m)^\s+persist-credentials: false\s*(?:#.*)?$")


def checkout_steps(text: str) -> list[str]:
    """Each step that uses actions/checkout, from its `- ` to the next line that is not deeper."""
    lines = text.splitlines()
    steps = []
    for number, line in enumerate(lines):
        if not re.match(r"\s*(?:- )?uses:\s*[\"']?actions/checkout@", line):
            continue
        start = number
        while not lines[start].lstrip().startswith("- "):
            start -= 1
        depth = len(lines[start]) - len(lines[start].lstrip())
        end = start + 1
        while end < len(lines) and (not lines[end].strip() or len(lines[end]) - len(lines[end].lstrip()) > depth):
            end += 1
        steps.append("\n".join(lines[start:end]))
    return steps


class TestWorkflows(unittest.TestCase):
    def test_no_checkout_leaves_its_login_in_the_settings_of_the_folder(self) -> None:
        """git_env.py does not start git in a folder with such settings, and rightly."""
        files = sorted(p for p in (ROOT / ".github").rglob("*.y*ml"))
        found = 0
        for path in files:
            text = path.read_text(encoding="utf-8")
            steps = checkout_steps(text)
            self.assertEqual(len(steps), len(re.findall(r"(?m)^[^#\n]*actions/checkout@", text)), path.name)
            for step in steps:
                found += 1
                self.assertRegex(step, _WANTED, f"{path.name}: a checkout step without `persist-credentials: false`")
        self.assertGreater(found, 0)

    def test_a_push_starts_nothing_and_each_event_its_own_jobs(self) -> None:
        """Three systems are for a release; what each event starts is said in CONTRIBUTING.md."""
        jobs: dict[str, dict[str, str]] = {}
        for path in sorted((ROOT / ".github" / "workflows").glob("*.y*ml")):
            text = path.read_text(encoding="utf-8")
            events = re.findall(r"(?m)^  (\w+):", re.search(r"(?ms)^on:\n(.*?)^\S", text).group(1))
            self.assertLessEqual(set(events), {"pull_request", "workflow_dispatch"}, path.name)
            self.assertEqual(re.findall(r"branches: \[(.*?)\]", text), ["main, next"] if path.name == "wrong-base.yml" else ['"release/**", next'] if "pull_request" in events else [], path.name)
            for job in re.split(r"(?m)^  (?=[\w-]+:$)", text.split("\njobs:\n")[1])[1:]:
                only = re.search(r"(?m)^    if: github\.event_name == '(\w+)'$", job)
                system = re.search(r"(?m)^    runs-on: (\w+)-latest$", job).group(1)
                for event in [only.group(1)] if only else events:
                    jobs.setdefault(event, {})[job.split(":")[0]] = system
        self.assertEqual(jobs, {
            "pull_request": {"ready": "ubuntu", "tests": "ubuntu", "checks": "ubuntu", "wrong-base": "ubuntu"},
            "workflow_dispatch": {
                "windows-tests": "windows", "windows-checks": "windows", "windows-every-test": "ubuntu",
                "verify": "macos", "pages": "ubuntu", "publish-pypi": "ubuntu", "publish-npm": "ubuntu", "manifests": "ubuntu",
            },
        })

    def test_registry_publication_requires_an_explicit_dispatch_input(self) -> None:
        path = ROOT / ".github/workflows/publish-registries.yml"
        workflow = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        self.assertEqual(set(workflow["on"]), {"workflow_dispatch"})
        inputs = workflow["on"]["workflow_dispatch"]["inputs"]
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        jobs = workflow["jobs"]
        for name in ("version", "sha256sums_url", "windows_url", "windows_sha256"):
            self.assertEqual((inputs[name]["type"], inputs[name]["required"]), ("string", "true"))
        for registry in ("pypi", "npm"):
            name = f"publish_{registry}"
            self.assertEqual((inputs[name]["type"], inputs[name]["default"]), ("boolean", "false"))
            job = jobs[f"publish-{registry}"]
            self.assertEqual(job["if"], f"inputs.{name} == true")
            self.assertEqual(job["permissions"], {"contents": "read", "id-token": "write"})
        self.assertNotIn("permissions", jobs["manifests"])
        for job in jobs.values():
            actions = {step["uses"]: step for step in job["steps"] if "uses" in step}
            checkout = actions["actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"]
            self.assertEqual(checkout["with"]["persist-credentials"], "false")
            for action in actions:
                self.assertRegex(action, r"^[^@]+@[0-9a-f]{40}$")
        pypi = jobs["publish-pypi"]["steps"]
        self.assertIn("astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951", [step.get("uses") for step in pypi])
        self.assertIn("uv build", [step.get("run") for step in pypi])
        self.assertIn("uv publish --trusted-publishing always", [step.get("run") for step in pypi])
        publish = next(step for step in jobs["publish-npm"]["steps"] if step.get("run") == "npm publish --provenance --access public")
        self.assertEqual(publish["working-directory"], "npm/gungye-wiki")

    def test_the_workflows_run_every_part(self) -> None:
        ci, mac, action = ((ROOT / ".github" / rel).read_text(encoding="utf-8") for rel in ("workflows/ci.yml", "workflows/macos.yml", "actions/verify/action.yml"))
        for listed in (lists := re.findall(r"part: \[([\d, ]+)\]", ci)):
            numbers = [int(n) for n in listed.split(",")]
            self.assertEqual(numbers, list(range(1, len(numbers) + 1)))
        self.assertEqual(len(lists), 2)  # of a pull request, and of every test on Windows
        # The total is the number of jobs in the matrix, so it cannot disagree with the list.
        self.assertIn("part: ${{ matrix.part }}/${{ strategy.job-total }}", ci)
        self.assertEqual(re.findall(r"part-(\d+): \$\{\{ matrix\.part == (\d+) && steps\.verify\.outputs\.part \|\| '' \}\}", ci), [(str(n), str(n)) for n in numbers])
        self.assertIn('tests/verify.py --part "$PART"', action)
        # Without a condition and before the first step that reads an example KB: a checkout of next has no branch main.
        steps = re.split(r"(?m)^    - ", action.split("  steps:\n")[1])[1:]
        (at,) = [n for n, step in enumerate(steps) if "git branch main HEAD" in step]
        self.assertNotIn("if:", steps[at])
        self.assertLess(at, min(n for n, step in enumerate(steps) if "uv run" in step))
        self.assertIn("value: ${{ steps.tests.outputs.part }}", action)
        # All parts but the last, to which verify.py gives the tests for two drives.
        self.assertIn("- name: Temporary folders on D\n        if: matrix.part != strategy.job-total\n", ci)
        for workflow in (ci, mac):
            self.assertIn("uses: ./.github/actions/verify", workflow)
            self.assertNotIn("continue-on-error", workflow)

    def test_the_last_job_fails_unless_every_test_ran_once(self) -> None:
        ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        (step,) = re.findall(r"(?ms)^      - name: Add up what the parts ran$.*?^        run: \|\n((?:^          [^\n]*\n)+)", ci)
        good = {"part-1": "1/2 5 8 abc", "part-2": "2/2 3 8 abc"}
        for said, right in ((good, True), ({}, False), ({"part-1": good["part-1"]}, False), ({"part-1": "1/2 8 8 abc"}, False), (good | {"part-2": "1/2 3 8 abc"}, False),
                            (good | {"part-2": "2/2 2 8 abc"}, False), (good | {"part-2": "2/2 3 9 abc"}, False), (good | {"part-2": "2/2 3 8 other"}, False), (good | {"part-2": ""}, False)):
            with self.subTest(said=said):
                done = subprocess.run([sys.executable, "-c", textwrap.dedent(step)], env=os.environ | {"PARTS": json.dumps(said)}, capture_output=True, text=True, check=False)
                self.assertEqual(done.returncode == 0, right, done.stdout + done.stderr)

    def test_the_option_of_another_step_does_not_count(self) -> None:
        text = (
            "    steps:\n      - name: get it\n        uses: actions/checkout@v7\n        with:\n          fetch-depth: 0\n"
            "      - uses: actions/checkout@v7\n        with:\n          persist-credentials: false\n"
        )
        self.assertEqual([bool(_WANTED.search(step)) for step in checkout_steps(text)], [False, True])


if __name__ == "__main__":
    unittest.main()
