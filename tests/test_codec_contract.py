"""Dump codec contract suite run against every registered DumpCodec adapter."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.codec.jsonl_codec import JsonlCodec  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402


def _make_codecs() -> list[object]:
    return [SqlDumpCodec(), JsonlCodec()]


class TestCodecContract(unittest.TestCase):
    def test_roundtrip_byte_identical_with_special_chars(self) -> None:
        rows = Rows.empty()
        rows.upsert(
            "source",
            {
                "name": "s1",
                "kind": "doc",
                "location": "../docs",
                "main_branch": None,
                "settings_json": '{"note":"a\'b"}',
            },
        )
        rows.upsert(
            "chunk",
            {
                "chunk_id": "c_multiline",
                "source": "s1",
                "locator_json": '{"doc_id":"d1","paragraph":1,"section":"환불 정책"}',
                "anchor_json": '{"sha256":"abc"}',
                "parent_id": None,
                "text": "첫 줄 '인용'\n두 번째 줄\n세 번째 줄",
            },
        )
        rows.upsert(
            "node",
            {
                "id": "n2",
                "type": "policy_rule",
                "label": "부분 환불",
                "summary": "쿠폰 주문은 '할인' 차감\n후 환불",
                "attrs_json": '{"doc_id":"d1","section":"쿠폰"}',
                "origin": "agent",
                "confidence": "heuristic",
            },
        )
        rows.upsert(
            "node",
            {
                "id": "n1",
                "type": "policy_rule",
                "label": "환불 기간",
                "summary": "7일 이내",
                "attrs_json": '{"doc_id":"d1"}',
                "origin": "owner",
                "confidence": "heuristic",
            },
        )

        for codec in _make_codecs():
            with self.subTest(codec=codec.name), tempfile.TemporaryDirectory() as tmp:
                d1 = Path(tmp) / "w1"
                d2 = Path(tmp) / "w2"
                codec.write(str(d1), rows)
                self.assertEqual(codec.check_format(str(d1)), [])

                loaded = codec.read(str(d1))
                self.assertEqual(loaded.to_dict(), rows.to_dict())

                # Second write is byte-identical.
                codec.write(str(d2), loaded)
                self.assertEqual(codec.fingerprint(str(d1)), codec.fingerprint(str(d2)))
                for f1 in sorted(d1.iterdir()):
                    f2 = d2 / f1.name
                    self.assertTrue(f2.exists())
                    self.assertEqual(f1.read_bytes(), f2.read_bytes())

                # Empty directory fails format check.
                empty_dir = Path(tmp) / "empty"
                empty_dir.mkdir()
                self.assertEqual(codec.check_format(str(empty_dir)), ["empty input"])


if __name__ == "__main__":
    unittest.main()
