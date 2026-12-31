"""Unit, CLI, contract, and E2E tests for Figma/UI unit-level image caching & design adapter."""

from __future__ import annotations

import argparse
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from tests import in_program  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.evidence.design_adapter import (  # noqa: E402
    DesignEvidenceAdapter,
    DesignImageCache,
)
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of  # noqa: E402
from gungye_wiki.application.fetch_uc import STAMP_REL  # noqa: E402
from gungye_wiki.application.gateway import init_kb, record_row  # noqa: E402
from gungye_wiki.application.refresh_uc import refresh_evidence  # noqa: E402
from gungye_wiki.application.review_uc import add_review_verdict, promote_row  # noqa: E402
from gungye_wiki.adapters.cache.image_cache import inspect_image_bytes  # noqa: E402
from gungye_wiki.domain.design_unit import (  # noqa: E402
    DesignUnitSpec,
    parse_figma_url,
    resolve_and_validate_origin_url,
    parse_unit_markdown,
    render_unit_markdown,
    sanitize_unit_slug,
)
from gungye_wiki.domain.model import Anchor, DriftStatus, Locator, Source  # noqa: E402
from datetime import datetime, timezone  # noqa: E402
from tests.hashes import read_of, sha_of  # noqa: E402


def _make_png(width: int, height: int, fill: bytes = b"\x00") -> bytes:
    ihdr = (
        width.to_bytes(4, "big")
        + height.to_bytes(4, "big")
        + b"\x08\x02\x00\x00\x00"
    )
    return b"\x89PNG\r\n\x1a\n" + len(ihdr).to_bytes(4, "big") + b"IHDR" + ihdr + fill + b"\x00\x00\x00\x00"


def _make_jpeg(width: int, height: int) -> bytes:
    # Minimal SOI + SOF0 segment + EOI
    sof_body = b"\x08" + height.to_bytes(2, "big") + width.to_bytes(2, "big") + b"\x03\x01\x11\x00"
    seg_len = (len(sof_body) + 2).to_bytes(2, "big")
    return b"\xff\xd8\xff\xc0" + seg_len + sof_body + b"\xff\xd9"


def _make_webp_vp8x(width: int, height: int) -> bytes:
    body = (
        b"WEBP"
        + b"VP8X"
        + (10).to_bytes(4, "little")
        + b"\x00\x00\x00\x00"
        + (width - 1).to_bytes(3, "little")
        + (height - 1).to_bytes(3, "little")
    )
    return b"RIFF" + len(body).to_bytes(4, "little") + body


def _make_webp_vp8l(width: int, height: int) -> bytes:
    bits = ((width - 1) & 0x3FFF) | (((height - 1) & 0x3FFF) << 14)
    body = b"WEBP" + b"VP8L" + (9).to_bytes(4, "little") + b"\x2f" + bits.to_bytes(4, "little") + b"\x00\x00\x00\x00"
    return b"RIFF" + len(body).to_bytes(4, "little") + body


def _make_svg(width: int, height: int, extra: str = "") -> bytes:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">'
        f"<rect width=\"{width}\" height=\"{height}\" />{extra}</svg>"
    ).encode("utf-8")


def _fake_token() -> str:
    # Built dynamically so static secret scans stay clean.
    return "gh" + "p_" + ("A" * 36)


def _run_script(script: str, args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return in_program.start(script, args, env, cwd=ROOT)


class TestDesignUnit(unittest.TestCase):
    def test_parse_figma_url_variants(self) -> None:
        r1 = parse_figma_url("https://www.figma.com/design/AbCd123/Demo-App?node-id=12-34&t=xyz")
        self.assertEqual(r1["file_key"], "AbCd123")
        self.assertEqual(r1["node_id"], "12:34")
        self.assertEqual(r1["safe_node_id"], "12-34")
        self.assertTrue(r1["has_node_id"])

        r2 = parse_figma_url("https://figma.com/file/Key99/Spec?node-id=56%3A78")
        self.assertEqual(r2["file_key"], "Key99")
        self.assertEqual(r2["node_id"], "56:78")
        self.assertTrue(r2["has_node_id"])

        r3 = parse_figma_url("https://www.figma.com/design/KeyNoNode/Overview")
        self.assertEqual(r3["file_key"], "KeyNoNode")
        self.assertEqual(r3["node_id"], "")
        self.assertFalse(r3["has_node_id"])

        with self.assertRaises(ValueError):
            parse_figma_url("https://example.com/design/AbCd/Foo")

    def test_sanitize_slug_rejects_reserved_and_empty(self) -> None:
        self.assertEqual(sanitize_unit_slug("12:34/modal"), "12-34-modal")
        with self.assertRaises(ValueError):
            sanitize_unit_slug("CON")
        with self.assertRaises(ValueError):
            sanitize_unit_slug("///")

    def test_inspect_image_bytes_formats_and_bounds(self) -> None:
        self.assertEqual(inspect_image_bytes(_make_png(1440, 900), ".png"), (1440, 900))
        self.assertEqual(inspect_image_bytes(_make_png(4096, 4096), ".png"), (4096, 4096))
        self.assertEqual(inspect_image_bytes(_make_jpeg(800, 600), ".jpg"), (800, 600))
        self.assertEqual(inspect_image_bytes(_make_webp_vp8x(640, 480), ".webp"), (640, 480))
        self.assertEqual(inspect_image_bytes(_make_webp_vp8l(320, 240), ".webp"), (320, 240))
        self.assertEqual(inspect_image_bytes(_make_svg(120, 40), ".svg"), (120, 40))

        # SVG viewBox fallback
        vb_svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 250 125"></svg>'
        self.assertEqual(inspect_image_bytes(vb_svg, ".svg"), (250, 125))

        # Oversized full-canvas rejected
        with self.assertRaisesRegex(ValueError, "exceed unit limit"):
            inspect_image_bytes(_make_png(4097, 800), ".png")
        with self.assertRaisesRegex(ValueError, "exceed unit limit"):
            inspect_image_bytes(_make_png(800, 5000), ".png")

        # Empty / corrupt rejected
        with self.assertRaises(ValueError):
            inspect_image_bytes(b"", ".png")
        with self.assertRaises(ValueError):
            inspect_image_bytes(b"not-a-png", ".png")
        with self.assertRaises(ValueError):
            inspect_image_bytes(b"\xff\xd8\xff\xd9", ".jpg")
        with self.assertRaises(ValueError):
            inspect_image_bytes(b"<div>not svg</div>", ".svg")

    def test_an_image_has_to_hold_what_its_ending_says(self) -> None:
        for data, ext, kind in ((_make_png(8, 8), ".jpg", "JPEG"), (_make_jpeg(8, 8), ".webp", "WEBP"), (_make_webp_vp8l(8, 8), ".png", "PNG"),
                                (b"GIF89a\x08\x00\x08\x00", ".png", "PNG")):
            with self.subTest(ext=ext, data=data[:4]), self.assertRaisesRegex(ValueError, f"unrecognized {kind} header"):
                inspect_image_bytes(data, ext)

    def test_a_broken_image_is_refused(self) -> None:
        for data, ext in ((_make_png(8, 8)[:20], ".png"), (_make_jpeg(8, 8)[:8], ".jpg"), (_make_webp_vp8x(8, 8)[:24], ".webp")):
            with self.subTest(ext), self.assertRaisesRegex(ValueError, "corrupt or unrecognized"):
                inspect_image_bytes(data, ext)

    def test_a_header_that_names_a_very_large_image(self) -> None:
        for data, ext in ((_make_png(2**31, 2**32 - 1), ".png"), (_make_jpeg(65535, 65535), ".jpg"), (_make_webp_vp8x(2**24, 2**24), ".webp")):
            with self.subTest(ext), self.assertRaisesRegex(ValueError, "exceed unit limit"):
                inspect_image_bytes(data, ext)

    def test_render_parse_unit_markdown_rejects_abs_path(self) -> None:
        spec = DesignUnitSpec(
            unit_id="refund-modal",
            title="환불 모달",
            unit_kind="component",
            version="v2",
            file_key="Demo123",
            node_id="12:34",
            parent_unit_id="checkout-screen",
            image_sha256="a" * 64,
            image_width=480,
            image_height=320,
            cached_image_rel="ui-src/refund-modal@v2-aaaaaaaaaaaa.png",
            body="취소 버튼과 확인 버튼을 제공한다.",
        )
        md = render_unit_markdown(spec)
        parsed = parse_unit_markdown(md)
        self.assertEqual(parsed, spec)

        bad_spec = DesignUnitSpec(
            unit_id="bad",
            title="Bad",
            cached_image_rel="/Users/someone/cache/img.png",
        )
        with self.assertRaisesRegex(ValueError, "relative"):
            render_unit_markdown(bad_spec)

    def test_cli_save_status_secret_and_cache_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kb = root / "kb"
            ui_src = root / "ui-src"
            cache_dir = root / "ext-cache"
            img_v1 = root / "modal-v1.png"
            img_v2 = root / "modal-v2.png"
            big_img = root / "canvas.png"
            bad_svg = root / "bad.svg"
            ui_src.mkdir()
            img_v1.write_bytes(_make_png(480, 320, b"\x01"))
            img_v2.write_bytes(_make_png(480, 320, b"\x02"))
            big_img.write_bytes(_make_png(4200, 3000))
            bad_svg.write_bytes(_make_svg(100, 100, extra=f"<!-- {_fake_token()} -->"))
            env = {"GUNGYE_WIKI_CACHE_DIR": str(cache_dir)}

            self.assertEqual(
                _run_script("init.py", ["--pack", "packs/ui-design", "--kb", str(kb)], env).returncode,
                0,
            )
            self.assertEqual(
                _run_script(
                    "add_source.py",
                    ["ui-src", str(ui_src), "--kind", "design", "--kb", str(kb)],
                    env,
                ).returncode,
                0,
            )

            # Invalid parse-url & invalid --unit-kind exit 2
            self.assertEqual(_run_script("design_unit.py", ["parse-url", "https://example.com"], env).returncode, 2)
            self.assertEqual(
                _run_script(
                    "design_unit.py",
                    [
                        "save", "--kb", str(kb), "--source", "ui-src",
                        "--unit-id", "m", "--title", "M", "--unit-kind", "bogus",
                    ],
                    env,
                ).returncode,
                2,
            )

            # Status starts as missing
            st0 = _run_script(
                "design_unit.py",
                ["status", "--kb", str(kb), "--source", "ui-src", "--unit-id", "refund-modal", "--version", "v1"],
                env,
            )
            self.assertEqual(st0.returncode, 0, st0.stderr)
            self.assertEqual(json.loads(st0.stdout)["status"], "missing")

            # Oversized full-canvas rejected (exit 1)
            ov = _run_script(
                "design_unit.py",
                [
                    "save", "--kb", str(kb), "--source", "ui-src",
                    "--unit-id", "canvas", "--title", "Canvas", "--image", str(big_img),
                ],
                env,
            )
            self.assertEqual(ov.returncode, 1)
            self.assertIn("exceed unit limit", ov.stderr)
            self.assertFalse((ui_src / "canvas.unit.md").exists())

            # Secret text and secret SVG rejected (exit 1)
            sec_txt = _run_script(
                "design_unit.py",
                [
                    "save", "--kb", str(kb), "--source", "ui-src",
                    "--unit-id", "sec1", "--title", "Sec", "--text", f"token={_fake_token()}",
                ],
                env,
            )
            self.assertEqual(sec_txt.returncode, 1)
            self.assertIn("refused_secret", sec_txt.stderr)
            self.assertFalse((ui_src / "sec1.unit.md").exists())

            sec_svg = _run_script(
                "design_unit.py",
                [
                    "save", "--kb", str(kb), "--source", "ui-src",
                    "--unit-id", "sec2", "--title", "Sec2", "--image", str(bad_svg),
                ],
                env,
            )
            self.assertEqual(sec_svg.returncode, 1)
            self.assertIn("refused_secret", sec_svg.stderr)
            self.assertFalse((ui_src / "sec2.unit.md").exists())

            # Valid unit save
            sv = _run_script(
                "design_unit.py",
                [
                    "save", "--kb", str(kb), "--source", "ui-src",
                    "--unit-id", "refund-modal", "--title", "환불 확인 모달",
                    "--unit-kind", "component",
                    "--url", "https://www.figma.com/design/DemoKey/App?node-id=12-34",
                    "--version", "v1",
                    "--image", str(img_v1),
                    "--text", "사유 선택 후 확인 버튼을 활성화한다.",
                ],
                env,
            )
            self.assertEqual(sv.returncode, 0, sv.stderr)

            # No binary images inside ui_src or kb
            self.assertEqual(list(ui_src.rglob("*.png")), [])
            self.assertEqual(list(kb.rglob("*.png")), [])

            # .unit.md stores only relative cache path
            unit_md = (ui_src / "refund-modal.unit.md").read_text(encoding="utf-8")
            self.assertNotIn(str(cache_dir), unit_md)
            parsed = parse_unit_markdown(unit_md)
            cached_file = cache_dir / "design-units" / parsed.cached_image_rel
            self.assertTrue(cached_file.is_file())
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(cached_file.parent.stat().st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(cached_file.stat().st_mode), 0o600)

            # Status: unchanged for same version+image, stale on version or image change
            st1 = _run_script(
                "design_unit.py",
                [
                    "status", "--kb", str(kb), "--source", "ui-src",
                    "--unit-id", "refund-modal", "--version", "v1", "--image", str(img_v1),
                ],
                env,
            )
            self.assertEqual(json.loads(st1.stdout)["status"], "unchanged")

            st2 = _run_script(
                "design_unit.py",
                [
                    "status", "--kb", str(kb), "--source", "ui-src",
                    "--unit-id", "refund-modal", "--version", "v2", "--image", str(img_v1),
                ],
                env,
            )
            self.assertEqual(json.loads(st2.stdout)["status"], "stale")

            st3 = _run_script(
                "design_unit.py",
                [
                    "status", "--kb", str(kb), "--source", "ui-src",
                    "--unit-id", "refund-modal", "--version", "v1", "--image", str(img_v2),
                ],
                env,
            )
            self.assertEqual(json.loads(st3.stdout)["status"], "stale")

    def test_cli_import_dir_and_empty_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kb = root / "kb"
            ui_src = root / "ui-src"
            exp_empty = root / "empty"
            exp = root / "export"
            cache_dir = root / "cache"
            ui_src.mkdir()
            exp_empty.mkdir()
            exp.mkdir()
            env = {"GUNGYE_WIKI_CACHE_DIR": str(cache_dir)}

            self.assertEqual(_run_script("init.py", ["--pack", "packs/ui-design", "--kb", str(kb)], env).returncode, 0)
            self.assertEqual(
                _run_script("add_source.py", ["ui-src", str(ui_src), "--kind", "design", "--kb", str(kb)], env).returncode,
                0,
            )

            # Empty directory fails
            empty_res = _run_script(
                "design_unit.py",
                ["import-dir", str(exp_empty), "--kb", str(kb), "--source", "ui-src"],
                env,
            )
            self.assertEqual(empty_res.returncode, 1)
            self.assertIn("empty input", empty_res.stderr)

            # Valid unit images + sidecar + manifest
            (exp / "login-screen.png").write_bytes(_make_png(1440, 900))
            (exp / "login-screen.md").write_text("이메일과 비밀번호 입력 후 로그인한다.", encoding="utf-8")
            (exp / "pay-btn.svg").write_bytes(_make_svg(120, 44))
            (exp / "manifest.json").write_text(
                json.dumps(
                    {
                        "units": {
                            "pay-btn": {
                                "title": "결제 버튼",
                                "unit_kind": "component",
                                "file_key": "ExpKey",
                                "node_id": "20:5",
                                "body": "금액이 0원보다 크면 활성화된다.",
                            }
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            imp = _run_script(
                "design_unit.py",
                ["import-dir", str(exp), "--kb", str(kb), "--source", "ui-src"],
                env,
            )
            self.assertEqual(imp.returncode, 0, imp.stderr)
            self.assertIn("imported=2", imp.stdout)
            self.assertTrue((ui_src / "login-screen.unit.md").is_file())
            btn_spec = parse_unit_markdown((ui_src / "pay-btn.unit.md").read_text(encoding="utf-8"))
            self.assertEqual(btn_spec.unit_kind, "component")
            self.assertEqual(btn_spec.file_key, "ExpKey")
            self.assertEqual(btn_spec.node_id, "20:5")
            self.assertEqual(list(ui_src.rglob("*.png")), [])

    def test_design_adapter_drift_and_refresh_downgrade(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kb = root / "kb"
            ui_src = root / "ui-src"
            ui_src.mkdir()
            fs = LocalFS(ROOT)
            codec = WikiCodec()
            pack = TomlPackLoader().load(str(ROOT / "packs" / "ui-design"))
            now = datetime(2026, 6, 1, 0, 0, tzinfo=timezone.utc)
            clock = FixedClock(now)

            init_kb(
                fs, TomlPackLoader(), codec, clock,
                kb_dir=str(kb),
                pack_rel="packs/ui-design",
                pack_abs=str(ROOT / "packs" / "ui-design"),
                store_name="sqlite",
                cache_name="null",
            )
            store = SqliteStore(str(kb / "kb.db"))
            record_row(
                codec,
        str(kb / "dumps"), pack, faults_of, "source",
                {"name": "ui", "kind": "design", "location": str(ui_src), "main_branch": None, "settings_json": "{}"},
            )
            unit_path = ui_src / "card.unit.md"
            spec_v1 = DesignUnitSpec(
                unit_id="card",
                title="상품 카드",
                unit_kind="component",
                version="v1",
                file_key="Fk1",
                node_id="3:4",
                image_sha256="1" * 64,
                image_width=320,
                image_height=200,
                body="가격과 할인을 표시한다.",
            )
            unit_path.write_text(render_unit_markdown(spec_v1), encoding="utf-8")

            ad = DesignEvidenceAdapter()
            src = Source(name="ui", kind="design", location=str(ui_src))
            loc = ad.parse("figma:Fk1/3:4#card")
            gye = ad.anchor(src, loc)
            self.assertIn("figma:Fk1/3:4 (card@v1)", ad.format(loc, gye))
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.SAME)
            self.assertTrue(ad.is_servable(src, gye))

            # Record & promote a node referencing card.unit.md
            record_row(
                codec,
        str(kb / "dumps"), pack, faults_of, "node",
                {
                    "id": "component.card",
                    "type": "component",
                    "label": "상품 카드",
                    "summary": "가격과 할인을 표시한다.",
                    "attrs_json": json.dumps({"unit_id": "card", "file_key": "Fk1", "node_id": "3:4", "width": 320, "height": 200}),
                    "origin": "agent",
                    "confidence": "heuristic",
                },
                [{"kind": "design", "source": "ui", "locator_json": loc.to_json(), "anchor_json": gye.to_json()}],
            )
            add_review_verdict(
                codec,
        clock, str(kb / "dumps"), pack, faults_of,
                row_key="node:component.card", expected_sha256=sha_of(str(kb / "dumps"), "node:component.card"), verdict="pass", reason="verified",
            )
            promote_row(codec, str(kb / "dumps"), pack, faults_of, "node:component.card")
            fs.write_json(str(kb / STAMP_REL), {"ui": now.isoformat()})

            # Version bump with identical image+text -> MOVED, stays confirmed!
            spec_v2 = DesignUnitSpec(**{**spec_v1.__dict__, "version": "v2"})
            unit_path.write_text(render_unit_markdown(spec_v2), encoding="utf-8")
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.MOVED)
            ref1 = refresh_evidence(
                fs, codec, clock, pack, {"design": ad},
                kb_dir=str(kb), dump_dir=str(kb / "dumps"),
            )
            self.assertTrue(ref1.ok)
            self.assertEqual(ref1.moved, 1)
            self.assertEqual(ref1.downgraded, [])
            node_after_v2 = codec.read(str(kb / "dumps")).get("node", ("component.card",))
            self.assertEqual(node_after_v2["confidence"], "confirmed")

            # Image hash changed -> CHANGED, downgraded to heuristic!
            spec_v3 = DesignUnitSpec(**{**spec_v2.__dict__, "image_sha256": "2" * 64})
            unit_path.write_text(render_unit_markdown(spec_v3), encoding="utf-8")
            ref2 = refresh_evidence(
                fs, codec, clock, pack, {"design": ad},
                kb_dir=str(kb), dump_dir=str(kb / "dumps"),
            )
            self.assertTrue(ref2.ok)
            self.assertEqual(ref2.downgraded, ["node:component.card"])
            node_after_v3 = codec.read(str(kb / "dumps")).get("node", ("component.card",))
            self.assertEqual(node_after_v3["confidence"], "heuristic")

            # Deleted unit -> GONE
            unit_path.unlink()
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.GONE)

    def test_ui_design_full_e2e_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kb = root / "kb"
            ui_src = root / "ui-src"
            cache_dir = root / "cache"
            screen_png = root / "checkout.png"
            modal_png = root / "modal.png"
            ui_src.mkdir()
            screen_png.write_bytes(_make_png(1440, 900, b"\x11"))
            modal_png.write_bytes(_make_png(480, 320, b"\x22"))
            env = {"GUNGYE_WIKI_CACHE_DIR": str(cache_dir)}

            self.assertEqual(_run_script("init.py", ["--pack", "packs/ui-design", "--kb", str(kb)], env).returncode, 0)
            self.assertEqual(
                _run_script("add_source.py", ["ui-src", str(ui_src), "--kind", "design", "--kb", str(kb)], env).returncode,
                0,
            )
            self.assertEqual(
                _run_script(
                    "design_unit.py",
                    [
                        "save", "--kb", str(kb), "--source", "ui-src",
                        "--unit-id", "checkout-screen", "--title", "결제 화면",
                        "--unit-kind", "screen",
                        "--url", "https://www.figma.com/design/ShopUI/App?node-id=10-1",
                        "--version", "v1", "--image", str(screen_png),
                        "--text", "결제 수단과 환불 안내 링크를 표시한다.",
                    ],
                    env,
                ).returncode,
                0,
            )
            self.assertEqual(
                _run_script(
                    "design_unit.py",
                    [
                        "save", "--kb", str(kb), "--source", "ui-src",
                        "--unit-id", "refund-modal", "--title", "환불 확인 모달",
                        "--unit-kind", "component", "--parent-unit-id", "checkout-screen",
                        "--url", "https://www.figma.com/design/ShopUI/App?node-id=12-34",
                        "--version", "v1", "--image", str(modal_png),
                        "--keywords", "환불,모달,확인버튼",
                        "--text", "환불 사유를 선택하면 확인 버튼이 활성화된다.",
                    ],
                    env,
                ).returncode,
                0,
            )
            for script, args in [
                ("fetch.py", ["--kb", str(kb)]),
                ("ingest.py", ["--source", "ui-src", "--kb", str(kb)]),
                ("extract.py", ["--source", "ui-src", "--kb", str(kb)]),
                ("record.py", ["concept", "--kb", str(kb), "--json", '{"key":"modal","phrase":"모달","confidence":"heuristic"}']),
                ("record.py", ["concept", "--kb", str(kb), "--json", '{"key":"component","phrase":"컴포넌트","confidence":"heuristic"}']),
                ("record.py", ["concept_rel", "--kb", str(kb), "--json", '{"src":"modal","rel":"isA","dst":"component","evidence":"ui taxonomy","confidence":"heuristic"}']),
                ("review.py", ["add", "--row-key", "node:component.refund-modal", "--verdict", "pass", "--reason", "spec matches unit", "--kb", str(kb)]),
                ("promote.py", ["node:component.refund-modal", "--kb", str(kb)]),
                ("build.py", ["--kb", str(kb)]),
            ]:
                if script == "review.py":  # the row is there now, and this is what was read of it
                    args += read_of(kb, "node:component.refund-modal")
                cp = _run_script(script, args, env)
                self.assertEqual(cp.returncode, 0, f"{script} failed: {cp.stdout}\n{cp.stderr}")

            chk = _run_script("check.py", ["--kb", str(kb)], env)
            self.assertEqual(chk.returncode, 0, f"{chk.stdout}\n{chk.stderr}")

            q = _run_script("query.py", ["--kb", str(kb), "환불 확인 모달"], env)
            self.assertEqual(q.returncode, 0, f"{q.stdout}\n{q.stderr}")
            self.assertIn("figma:ShopUI/12:34", q.stdout)

            # Verify parent->child contains edge and extracted keyword schema exist in dump
            rows = WikiCodec().read(str(kb / "dumps"))
            self.assertTrue(
                any(
                    e["src"] == "screen.checkout-screen" and e["rel"] == "contains" and e["dst"] == "component.refund-modal"
                    for e in rows.table("edge")
                )
            )
            self.assertTrue(any(t["term"] == "확인버튼" for t in rows.table("term")))
            self.assertTrue(any(nc["node_id"] == "component.refund-modal" for nc in rows.table("node_concept")))

            # Export portable image+doc bundle and re-import into a second source
            bundle_out = root / "bundles"
            exp_cp = _run_script(
                "design_unit.py",
                ["export-bundle", "--kb", str(kb), "--source", "ui-src", "--out", str(bundle_out)],
                env,
            )
            self.assertEqual(exp_cp.returncode, 0, exp_cp.stderr)
            self.assertTrue((bundle_out / "refund-modal" / "doc.md").is_file())
            self.assertTrue((bundle_out / "refund-modal" / "meta.json").is_file())
            self.assertTrue((bundle_out / "refund-modal" / "image.png").is_file())

            ui_src2 = root / "ui-src-2"
            ui_src2.mkdir()
            self.assertEqual(
                _run_script("add_source.py", ["ui-src-2", str(ui_src2), "--kind", "design", "--kb", str(kb)], env).returncode,
                0,
            )
            reimp = _run_script(
                "design_unit.py",
                ["import-dir", str(bundle_out), "--kb", str(kb), "--source", "ui-src-2"],
                env,
            )
            self.assertEqual(reimp.returncode, 0, reimp.stderr)
            self.assertIn("imported=2", reimp.stdout)
            re_spec = parse_unit_markdown((ui_src2 / "refund-modal.unit.md").read_text(encoding="utf-8"))
            self.assertIn("확인버튼", re_spec.keywords)


SIZES = {  # an SVG -> its size, None when it is refused
    "a comment and a type before the root": (b'<!DOCTYPE svg [<!ENTITY a "<svg width=1 height=1>">]><!-- <svg width="2" height="2"> --><svg width="30px" height="4.2">', (30, 5)),
    "a prefix and a view box": (b'<svg:svg xmlns:svg="x" viewBox="0,0,250 125">', (250, 125)),
    "a `>` in an attribute": (b'<svg data-a="a>b" width="3" height="4">', (3, 4)),
    "another unit takes the view box": (b'<svg width="100%" height="4em" viewBox="0 0 7 8">', (7, 8)),
    "no tag that ends": (b'<svg width="1" height="1"', None),
    "another element": (b'<svgx width="1" height="1">', None),
}
ORIGINS = (  # connector, address, ticket or page, accepted
    ("jira", "https://a.example/browse/shop-7?x=1", "SHOP-7", True),
    ("jira", "https://a.example/x?to=/browse/SHOP-7", "SHOP-7", False),
    ("jira", "https://a.example/browse/SHOP-7a", "", False),
    ("confluence", "https://a.example/wiki/spaces/S/pages/12/Title", "12", True),
    ("confluence", "https://a.example/pages/viewpage.action?pageId=12", "12", True),
    ("confluence", "https://a.example/wiki/spaces/S/pages/123", "12", False),
    ("confluence", "https://a.example/x?xpageId=12", "12", False),
)


class TestWhatOtherFormatsSay(unittest.TestCase):
    def test_the_size_of_an_svg(self) -> None:
        for name, (data, size) in SIZES.items():
            with self.subTest(name):
                if size:
                    self.assertEqual(inspect_image_bytes(data, ".svg"), size)
                else:
                    with self.assertRaises(ValueError):
                        inspect_image_bytes(data, ".svg")

    def test_an_address_has_to_name_its_page_or_ticket(self) -> None:
        for connector, url, wanted, accepted in ORIGINS:
            with self.subTest(url):
                given = {"ticket_key": wanted} if connector == "jira" else {"page_id": wanted}
                if accepted:
                    self.assertEqual(resolve_and_validate_origin_url(connector, url, **given), url)
                else:
                    with self.assertRaises(ValueError):
                        resolve_and_validate_origin_url(connector, url, **given)


class TestMetaOfABundle(unittest.TestCase):
    def test_a_meta_json_that_cannot_be_used_is_named_instead_of_a_traceback(self) -> None:
        from scripts.design_unit import _bundle_unit

        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "screen-a"
            bundle.mkdir()
            (bundle / "doc.md").write_text("text", encoding="utf-8")
            for text in ("{", "[]"):
                (bundle / "meta.json").write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "invalid screen-a/meta.json"):
                    _bundle_unit(bundle, argparse.Namespace(unit_kind="screen", version="v1"))


if __name__ == "__main__":
    unittest.main()
