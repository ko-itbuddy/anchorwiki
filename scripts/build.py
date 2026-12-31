"""CLI: uv run scripts/build.py [--kb DIR] [--offline]"""

from __future__ import annotations

import argparse
import sys
from contextlib import suppress
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("build", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.store.made_anew import line_of_key, merge_hint_for  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.application.missing_text_uc import missing_texts  # noqa: E402
from gungye_wiki.domain.redaction import mask_values  # noqa: E402
from gungye_wiki.domain.shell_words import quoted  # noqa: E402
from gungye_wiki.domain.told import one_line  # noqa: E402
from scripts._copies import tell_cleared  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context, with_texts_to_build  # noqa: E402


@closes_snapshots("build")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rebuild derived KB query store from dumps.")
    add_kb_option(parser)
    parser.add_argument("--offline", action="store_true", help="Read only the originals and fetched refs on this computer")
    parser.add_argument(
        "--discard-db-changes", action="store_true",
        help="Replace the database even if it was changed after its build (a recovery copy is not needed)",
    )
    args = parser.parse_args(argv)

    try:
        ctx = with_texts_to_build(load_kb_context(args.kb, sources="skip", offline=args.offline), offline=args.offline)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL build {exc}", file=sys.stderr)
        return 1

    res = build_kb(ctx.codec, ctx.store, ctx.clock, str(ctx.dump_dir), ctx.pack, discard_db_changes=args.discard_db_changes, personal=ctx.cfg.personal)
    if res.warning:
        print(f"WARN build {res.warning}", file=sys.stderr)
    if not res.ok:
        kb_q = quoted(str(ctx.kb_dir))
        errs = res.errors or []
        if any("kb.toml does not name the pack" in err for err in errs):
            for err in errs:
                print(one_line(mask_values(f"FAIL build {err.replace('<dir>', kb_q)}")), file=sys.stderr)
            return 1
        refused: list[tuple[str, str, str]] = []
        if ctx.cfg.codec == "sqldump-6":
            with suppress(Exception), ctx.codec.look(str(ctx.dump_dir)) as seen:
                refused = seen.refused()
        if refused:
            for file, key, reason in refused:
                place = line_of_key(ctx.dump_dir, file, key, ctx.cfg.codec)
                print(
                    one_line(mask_values(
                        f"FAIL build dumps/{place}: {key}: {reason}{merge_hint_for(reason, ctx.cfg.codec, kb_q)}"
                    )),
                    file=sys.stderr,
                )
        else:
            for err in errs:
                print(one_line(mask_values(f"FAIL build {err.replace('<dir>', kb_q)}")), file=sys.stderr)
        return 1
    tell_cleared(ctx, "build")
    counts = res.counts or {}
    print(
        f"ok build store={ctx.cfg.store} fp={res.fingerprint[:12]} "
        f"nodes={counts.get('node', 0)} chunks={counts.get('chunk', 0)} "
        f"evidence={counts.get('evidence', 0)}", flush=True
    )
    if missing := missing_texts(ctx.codec, str(ctx.dump_dir)):  # last: it names what is left to run
        print(f"WARN build {missing.after_a_build(str(ctx.kb_dir))}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
