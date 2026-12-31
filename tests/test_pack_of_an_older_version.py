"""A wiki with a pack of its own that lacks types of this version: the program brings its own one, the move names the rest."""

from __future__ import annotations

import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.domain.pack_lines import lines_to_take_over  # noqa: E402
from gungye_wiki.domain.pack_schema import lint_pack  # noqa: E402
from old_form import commit  # noqa: E402
from scripts import add_source, check, extract, fetch, init  # noqa: E402
from test_map_kb import run  # noqa: E402
from test_move_format import _Wiki  # noqa: E402

SHIPPED = ROOT / "packs" / "code-repo"
LATER = ("types.schedule", "rels.runs_at", "rels.uses_component", "rels.creates", "rels.updates", "rels.deletes")


def older_pack(folder: Path, *without: str) -> Path:
    """The pack of the program under another name, without these blocks of types.toml."""
    shutil.copytree(SHIPPED, folder)
    types = folder / "types.toml"
    text = types.read_text(encoding="utf-8")
    for block in without:
        text, count = re.subn(rf"(?ms)^\[{re.escape(block)}\]\n.*?(?=^\[|\Z)", "", text)
        assert count == 1, block
    if "types.schedule" in without:
        text = text.replace('component-unresolved = "tool"\n', "")
        kinds = folder / "evidence.toml"
        kinds.write_text(kinds.read_text(encoding="utf-8").replace('"schedule", ', ""), encoding="utf-8")
    types.write_text(text, encoding="utf-8")
    name = folder / "pack.toml"
    name.write_text(re.sub(r'(?m)^name = .*$', 'name = "our-shop"', name.read_text(encoding="utf-8")), encoding="utf-8")
    return folder


class TestTypeOfTheProgram(unittest.TestCase):
    def test_extract_and_check_work_without_it_in_the_pack(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        commit(root / "wiki", {"README.md": "Our wiki.\n"})
        pack, kb = older_pack(root / "wiki" / "our-shop", "types.source_index"), str(root / "wiki" / "kb")
        before = (pack / "types.toml").read_bytes()
        commit(root / "tool", {"rates.py": "def rate():\n    return 1\n"})
        for main, *args in (
            (init.main, "--pack", str(pack)), (add_source.main, "tool", str(root / "tool"), "--kind", "code"), (fetch.main,), (extract.main,),
        ):
            code, out, err = run(main, "--kb", kb, *args)
            self.assertEqual(code, 0, out + err)
        _, out, err = run(check.main, "--kb", kb)
        self.assertIn("ok C15_sources_indexed 1", out, err)
        self.assertEqual((pack / "types.toml").read_bytes(), before)

    def test_it_is_the_type_that_the_shipped_pack_has(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        ours, theirs = (TomlPackLoader().load(str(p)).node_types["source_index"] for p in (older_pack(root / "p", "types.source_index"), SHIPPED))
        self.assertEqual(ours, theirs)

    def test_a_pack_that_knows_no_code_does_not_get_it(self) -> None:
        self.assertNotIn("source_index", TomlPackLoader().load(str(ROOT / "packs" / "work-log")).node_types)


class TestMoveNamesTheRest(_Wiki):
    form = "sqldump-2"

    def use(self, *without: str) -> Path:
        pack = older_pack(self.repo / "our-shop", *without)
        config = self.kb / "kb.toml"
        config.write_text(config.read_text(encoding="utf-8").replace('"packs/code-repo"', '"our-shop"'), encoding="utf-8")
        return pack

    def test_every_type_and_relation_with_the_lines_to_copy(self) -> None:
        pack = self.use(*LATER, "types.source_index")

        code, out, err = self.move()

        self.assertEqual((code, err), (0, ""), out)
        note = next(line for line in out.splitlines() if line.startswith("note: the pack 'our-shop'"))
        for block in LATER:
            self.assertRegex(note, rf"(type|relation) {block.partition('.')[2]}\b")
        said_of_the_pack = "\n".join(line for line in out.splitlines() if not line.startswith("WARN"))  # a warning may list every type there is
        self.assertNotIn("source_index", said_of_the_pack)
        self.assertRegex(out.splitlines()[-1], r"^all \d+ rows moved$")
        # Whoever copies the lines has all that the pack of the program has.
        said = out[out.index("  add to types.toml:\n"):].splitlines()[1:]
        under = said.index("  add to types.toml under [gap_reasons]:")
        text = (pack / "types.toml").read_text(encoding="utf-8")
        text = text.replace("[gap_reasons]\n", f"[gap_reasons]\n{said[under + 1].strip()}\n")
        (pack / "types.toml").write_text(text + "\n" + "\n".join(line.strip() for line in said[:under]) + "\n", encoding="utf-8")
        self.assertIn('  add to node_types of [kinds.code] in evidence.toml: "schedule"', said)
        ours, theirs = (TomlPackLoader().load(str(p)) for p in (pack, SHIPPED))
        self.assertEqual(lint_pack(ours), [])
        self.assertEqual(ours.gap_reasons, theirs.gap_reasons)
        for part in ("node_types", "rels"):
            mine, other = getattr(ours, part), getattr(theirs, part)
            self.assertEqual({k: v for k, v in mine.items() if not k.startswith("ext.") and v.writer},
                             {k: v for k, v in other.items() if not k.startswith("ext.") and v.writer})

    def test_nothing_is_said_of_a_pack_that_has_all(self) -> None:
        self.use()
        code, out, err = self.move()
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("note: the pack", out)

    def test_a_relation_joins_only_types_that_the_pack_will_have(self) -> None:
        pack = older_pack(self.repo / "small", "rels.uses_component")
        types = pack / "types.toml"
        text = re.sub(r"(?ms)^\[types\.class\]\n.*?(?=^\[)", "", types.read_text(encoding="utf-8")).replace('"class", ', "").replace(', "class"', "")
        types.write_text(text, encoding="utf-8")
        said = lines_to_take_over(TomlPackLoader().load(str(pack)), TomlPackLoader().load(str(SHIPPED)))
        self.assertIn('    dst = ["function"]', said)


if __name__ == "__main__":
    unittest.main()
