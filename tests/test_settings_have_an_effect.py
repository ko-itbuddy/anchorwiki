"""Every setting of `kag.yaml` is read by something, and `check.py` names the ones in a file that change nothing."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest import mock

from gungye_wiki.adapters.reader import config as reader_config
from gungye_wiki.domain.design_unit import DesignUnitSpec, ensure_structured_unit_body
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.domain.yaml_config import DEFAULT_KAG_CONFIG, lint_unit_against_conventions, merge_kag_config
from scripts import answer, check, init, skill_share, sync
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]


def names(settings: dict[str, Any], front: str = "") -> Iterator[str]:
    for key, value in settings.items():
        if isinstance(value, dict):
            yield from names(value, f"{front}{key}.")
        else:
            yield f"{front}{key}"


class Watched(dict):
    """Settings that write down which of them was asked for."""

    def __init__(self, settings: dict[str, Any], seen: set[str], front: str = "") -> None:
        super().__init__({k: Watched(v, seen, f"{front}{k}.") if isinstance(v, dict) else v for k, v in settings.items()})
        self.seen, self.front = seen, front

    def __getitem__(self, key: str) -> Any:
        self.seen.add(self.front + key)
        return super().__getitem__(key)

    def get(self, key: str, default: Any = None) -> Any:
        self.seen.add(self.front + key)
        return super().get(key, default)


class SettingsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(self.top / "config"), "GUNGYE_WIKI_CACHE_DIR": str(self.top / "cache")}))
        self.kb = self.top / "kb"
        self.assertEqual(run(init, "--pack", str(ROOT / "packs" / "code-repo"), "--name", "t", "--visibility", "private", "--kb", str(self.kb))[0], 0)

    def models(self, **settings: str) -> dict[str, dict[str, str]]:
        home = self.top / "home"
        shutil.rmtree(home, ignore_errors=True)
        (home / "agent-src").mkdir(parents=True)
        lines = "".join(f"  {key}: {json.dumps(value)}\n" for key, value in settings.items())
        (home / "kag.yaml").write_text("models:\n" + lines, encoding="utf-8")
        with mock.patch.dict(os.environ):
            for name in ("GUNGYE_WIKI_READER_BACKEND", "OLLAMA_HOST", "OLLAMA_MODEL"):
                os.environ.pop(name, None)
            return reader_config.load_models_config(home)

    def test_every_setting_is_read(self) -> None:
        seen: set[str] = set()
        settings = Watched(merge_kag_config({}), seen)
        for module in (answer, sync, skill_share):
            self.enterContext(mock.patch.object(module, "load_effective_kag_config", lambda *_: (settings, [])))
        draft = self.top / "draft.md"
        draft.write_text("x", encoding="utf-8")
        run(answer, "refund", "--kb", str(self.kb))
        run(answer, "--validate-file", str(draft), "--kb", str(self.kb))
        run(sync, "once", "--kb", str(self.kb))
        with mock.patch.object(sync.time, "sleep", side_effect=KeyboardInterrupt):
            run(sync, "watch", "--max-runs", "1", "--kb", str(self.kb))
        run(skill_share, "budget")
        for connector in ("figma", "confluence", "jira"):
            spec = DesignUnitSpec(unit_id="a", title="A", connector=connector, body="x")
            lint_unit_against_conventions(spec, settings, strict_sections=True)
            ensure_structured_unit_body(connector, "x", cfg=settings)
        plain = self.models()
        for name in DEFAULT_KAG_CONFIG["models"]:
            if self.models(**{name: "another"}) != plain:
                seen.add(f"models.{name}")
        self.assertEqual([name for name in names(DEFAULT_KAG_CONFIG) if name not in seen], [])

    def test_the_file_names_every_setting_once(self) -> None:
        self.assertEqual(sorted(names(LocalFS(ROOT).read_yaml(str(ROOT / "kag.yaml")))), sorted(names(DEFAULT_KAG_CONFIG)))

    def test_a_setting_without_effect_is_named(self) -> None:
        self.assertNotIn("change nothing", run(check, "--kb", str(self.kb))[1])
        (self.kb / "kag.yaml").write_text(
            "sync:\n  mode: manual\n  colour: red\nmodels:\n  claude_reader: sonnet\n  ollama_model: big\nanswer:\n  unverified_badge: sure\n", encoding="utf-8")
        said = run(check, "--kb", str(self.kb))[1]
        line = next(line for line in said.splitlines() if "change nothing" in line)
        for name in ("sync.colour", "models.claude_reader", "models.ollama_model", "answer.unverified_badge", "agent-src/models.toml"):
            self.assertIn(name, line)
        self.assertNotIn("sync.mode", line)


if __name__ == "__main__":
    unittest.main()
