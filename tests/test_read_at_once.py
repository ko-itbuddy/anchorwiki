"""The files of a source are read by two git processes, and give what reading them one by one gives."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from hosted import use_host  # noqa: E402
from old_form import commit, git  # noqa: E402

from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.vcs import git_vcs  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import command_scope  # noqa: E402
from gungye_wiki.application.ingest_uc import chunk_rows  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from scripts._wiring import make_evidence_adapters, make_vcs_by_kind  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))


def stored(repo: Path, content: bytes) -> str:
    return subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=repo, input=content, capture_output=True, check=True).stdout.decode().strip()


def put(repo: Path, mode: str, blob: str, path: str) -> None:
    git(repo, "update-index", "--add", "--cacheinfo", f"{mode},{blob},{path}")


class ReadAtOnceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        use_host(self, self.tmp)
        self.repo = self.tmp / "repo"
        commit(self.repo, {"plain.py": "def plain():\n    return 1\n"})

    def read(self, at_once: bool, location: Path | None = None) -> tuple:
        rows = Rows.empty()
        rows.upsert("source", {"name": "s", "kind": "code", "location": str(location or self.repo), "main_branch": "main", "settings_json": "{}"})
        started = []
        run_git = git_vcs.run_git

        def counted(cwd, args, *more, **how):
            started.append(args[0])
            return run_git(cwd, args, *more, **how)

        ahead = mock.patch.object(git_vcs, "run_git", counted) if at_once else mock.patch.object(git_vcs.GitVersionControl, "prefetch", lambda *_: None)
        with ahead, command_scope():
            rows, outcome = chunk_rows(LocalFS(ROOT), PACK, make_vcs_by_kind(), make_evidence_adapters(self.tmp), rows, kb_dir=str(self.tmp), go_on=True)
        return rows.table("chunk"), outcome.errors, outcome.unread, outcome.refused, started

    def both(self, location: Path | None = None) -> tuple[list, dict]:
        whole, single = self.read(True, location), self.read(False, location)
        self.assertEqual(whole[:4], single[:4])
        return whole[0], whole[2]

    def test_every_kind_of_entry_reads_the_same(self) -> None:
        for path, content in {
            "crlf.py": b"def crlf():\r\n    return 1\r\n", "cr.py": b"def cr():\r    return 1\r", "empty.py": b"",
            "bom.py": b"\xef\xbb\xbfdef bom():\n    return 1\n", "korean.py": 'def old():\n    return "환불"\n'.encode("cp949"),
            "zero.py": b"def zero():\n    return '\x00'\n", "환불 규칙.py": b"def rule():\n    return 7\n", "e\u0301.py": b"def apart():\n    return 7\n",
            "deep/a b.py": b"def deep():\n    return 7\n", **({} if os.name == "nt" else {"two\nlines.py": b"def lines():\n    return 7\n"}),
        }.items():
            put(self.repo, "100644", stored(self.repo, content), path)
        put(self.repo, "120000", stored(self.repo, b"plain.py"), "link.py")
        put(self.repo, "160000", git(self.repo, "rev-parse", "HEAD"), "module.py")
        lost = stored(self.repo, b"def lost():\n    return 1\n")
        put(self.repo, "100644", lost, "lost.py")
        git(self.repo, "commit", "-qm", "all kinds")
        gone = self.repo / ".git" / "objects" / lost[:2] / lost[2:]
        gone.chmod(0o600)
        gone.unlink()
        chunks, unread = self.both()
        text = "\n".join(c["text"] for c in chunks)
        for name in ("plain", "crlf", "bom", "zero", "rule", "apart", "deep"):
            self.assertIn(f"def {name}()", text)
        self.assertNotIn("\r", text)
        self.assertNotIn("def old()", text)  # saved as CP949: no text of it is made up
        self.assertEqual({path for _, path in unread}, {"korean.py", "lost.py", "module.py"})

    def test_a_folder_of_a_repository_and_only_what_is_committed(self) -> None:
        commit(self.repo, {"part/app.py": "def app():\n    return 1\n", "part/part/app.py": "def inner():\n    return 1\n"})
        (self.repo / "part" / "app.py").write_text("def unsaved():\n    return 2\n", encoding="utf-8")
        chunks, _ = self.both(self.repo / "part")
        self.assertEqual(sorted(c["text"].split("(")[0] for c in chunks), ["def app", "def inner"])

    def test_the_number_of_git_processes_does_not_grow_with_the_files(self) -> None:
        few = self.read(True)[4]
        commit(self.repo, {f"m{i}.py": f"def f{i}():\n    return {i}\n" for i in range(30)})
        many = self.read(True)[4]
        self.assertEqual(len(self.read(True)[0]), 31)
        self.assertEqual(sorted(few), sorted(many))


if __name__ == "__main__":
    unittest.main()
