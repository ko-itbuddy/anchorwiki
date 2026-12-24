"""A copy of the shop example whose files say no text, on a computer that has none and cannot read them again: each line of an original
is another one now, and no git here holds the version that was read."""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from scripts._wiring import make_codec, make_first, open_packs, resolve_packs  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from tests.old_form import commit  # noqa: E402

SHOP = ROOT / "examples" / "shop"
FORM = "sqldump-5"


def shop(home: Path, *, texts: bool = False) -> Path:
    """The folder of the wiki. With `texts` its database is filled as on the computer that wrote it."""
    shutil.copytree(SHOP, home / "shop", ignore=shutil.ignore_patterns(".state", "kb.db*"))
    kb = home / "shop" / "kb"
    rows = SqlDumpCodec().read(str(kb / "dumps"))
    shutil.rmtree(kb / "dumps")
    (kb / "dumps").mkdir()
    settings = kb / "kb.toml"
    settings.write_text(settings.read_text(encoding="utf-8").replace("sqldump-4", FORM), encoding="utf-8")
    cfg = LocalFS(ROOT).read_kb_config(str(kb))
    with tempfile.TemporaryDirectory() as elsewhere:
        first = make_first(cfg, kb if texts else Path(elsewhere), open_packs(TomlPackLoader(), resolve_packs(cfg)))
        with make_codec(FORM, first=first).change(str(kb / "dumps")) as unit:
            unit.become(rows, of=unit.mark())
            assert unit.keep() == ()
    for original in (f for folder in ("code", "docs") for f in (home / "shop" / folder).rglob("*") if f.is_file()):
        original.write_text(original.read_text(encoding="utf-8").replace(" ", "  "), encoding="utf-8")
    commit(home, {".gitignore": ".state/\nkb.db*\n"})
    return kb
