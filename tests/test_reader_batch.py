"""Check verified results, one retry, and interruption recovery."""

from __future__ import annotations

import json
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path

import tests  # noqa: E402, F401
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.application.reader_batch_uc import run_batch
from gungye_wiki.domain.reader_batch import BatchItem, verify_result
from scripts.reader import _read_batch_file


class ReaderBatchTest(unittest.TestCase):
    def test_strict_model_result(self) -> None:
        item = BatchItem("x", "정확한 인용")
        raw = {"summary": "Read", "quote": "정확한 인용"}
        self.assertEqual(verify_result(item, json.dumps(raw))["confidence"], "heuristic")
        for invalid in (raw | {"confidence": "confirmed"}, raw | {"quote": "정확한  인용"}, raw | {"summary": 1}):
            with self.assertRaises(ValueError):
                verify_result(item, json.dumps(invalid))
        with self.assertRaises(ValueError):
            verify_result(item, '{"summary":"a","summary":"b","quote":"정확한 인용"}')

    def test_interrupt_resume_and_escalation(self) -> None:
        items = [BatchItem("one", "One text"), BatchItem("two", "Two text"), BatchItem("three", "Three text")]
        with tempfile.TemporaryDirectory() as temp:
            checkpoint = Path(temp) / "checkpoint"
            queue = Path(temp) / "queue"
            write = LocalFS().replace_text
            prompts: list[str] = []

            def batch(generate: Callable[[str], str]) -> dict[str, object]:
                return run_batch(
                    items, "test-model", generate,
                    read_checkpoint=lambda: _read_batch_file(checkpoint),
                    write_checkpoint=lambda text: write(str(checkpoint), text),
                    read_queue=lambda: _read_batch_file(queue),
                    write_queue=lambda text: write(str(queue), text),
                )

            def interrupted(prompt: str) -> str:
                prompts.append(prompt)
                if "One text" in prompt:
                    return json.dumps({"summary": "First", "quote": "One text"})
                raise InterruptedError

            with self.assertRaises(InterruptedError):
                batch(interrupted)
            self.assertEqual(len(prompts), 2)
            prompts.clear()

            def resumed(prompt: str) -> str:
                prompts.append(prompt)
                text = "invented" if "Two text" in prompt else "Three text"
                return json.dumps({"summary": "Read", "quote": text})

            result = batch(resumed)
            self.assertEqual(result, {"escalated": 1, "results": [
                {"id": "one", "summary": "First", "quote": "One text", "confidence": "heuristic"},
                {"id": "three", "summary": "Read", "quote": "Three text", "confidence": "heuristic"},
            ]})
            self.assertEqual(len(prompts), 3)
            self.assertTrue(all("One text" not in prompt for prompt in prompts))
            entry = json.loads(queue.read_text(encoding="utf-8"))
            self.assertEqual((entry["id"], entry["confidence"]), ("two", "heuristic"))
            queue.unlink()  # a checkpoint reached disk before its queue
            prompts.clear()
            self.assertEqual(batch(resumed), result)
            self.assertEqual(prompts, [])
            self.assertEqual(json.loads(queue.read_text(encoding="utf-8")), entry)
