"""CLI: uv run scripts/pick.py --kb <dir> --sql one.sql [--sql two.sql] '<question>' ; then --of ID --marks '1:3 2:0 ...'

For a question about all places of a job. The files of the rows that the SELECTs return are the candidates. Their code
goes, shortened, into private files for a reader, and the files that the reader marks 2 or 3 are the answer. A mark is
the opinion of an AI that nobody reviewed, not a fact of the knowledge base.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import unicodedata
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("pick", packages=True)

from gungye_wiki.adapters.cache.passing_folder import passing_folder  # noqa: E402
from gungye_wiki.adapters.program import as_commands_for  # noqa: E402
from gungye_wiki.application.part_files_uc import remove_old_parts, remove_parts, write_parts  # noqa: E402
from gungye_wiki.application.places_uc import Dropped, read_whole, shown_file  # noqa: E402
from gungye_wiki.application.view_uc import CheckedView, open_view, refresh_stamp  # noqa: E402
from gungye_wiki.domain.code_to_read import ASK, candidates, cap_utf8, shorter  # noqa: E402
from gungye_wiki.domain.freshness import sync_mode_of  # noqa: E402
from gungye_wiki.domain.personal_data import mask_personal  # noqa: E402
from gungye_wiki.domain.redaction import MASK, mask_output, mask_values  # noqa: E402
from gungye_wiki.domain.shell_words import in_powershell, quoted  # noqa: E402
from gungye_wiki.domain.told import one_line  # noqa: E402
from gungye_wiki.ports.protocols import AsksInSql  # noqa: E402
from scripts._wiring import (  # noqa: E402
    KBContext,
    add_kb_option,
    closes_snapshots,
    load_kb_context,
    make_evidence_adapters,
    make_history,
    make_vcs_by_kind,
    make_view,
    with_fetch_line,
)
from scripts.answer import originals  # noqa: E402

_ROWS = 14  # rows of the wiki shown with one file
_PART = 100_000  # bytes of one file for a reader
_SELECTED = 100  # rows of one SELECT that are taken in
_MAX_SQLS = 10  # SELECT files accepted in one call
_MAX_RAW_BYTES = 1_000_000  # raw file bytes read into AST shortening
_MAX_QUESTION_CHARS = 2_000  # characters of question copied into each part file
_MAX_QUESTION_INPUT = 20_000  # characters of raw question accepted before masking

File = tuple[str, str]  # (source, path)


def _options() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Hand the code of the files that SELECTs return to a reader, and name those that it marks.")
    parser.add_argument("question", nargs="?", default=None)
    add_kb_option(parser)
    parser.add_argument("--sql", action="append", default=[], metavar="FILE", help="A file holding one read-only SELECT whose first column holds node ids; once for each SELECT")
    parser.add_argument("--of", metavar="ID", help="The reading, as the first call printed it")
    parser.add_argument("--marks", action="append", metavar="'N:MARK ...'", help="With --of: what the readers answered; marks 2 and 3 are the answer")
    return parser


def _marked(ctx: KBContext, reading: str, said: list[str]) -> int:
    if len(reading) != 10 or set(reading) - set("0123456789abcdef"):
        print("FAIL pick --of is not the id of a reading", file=sys.stderr)
        return 2
    root = ctx.fs.join_path(str(ctx.kb_dir), ".state", "reading")
    lists = sorted(
        p for p in (ctx.fs.list_files(root) if ctx.fs.is_dir(root) else ())
        if Path(p).name == "files.json" and Path(p).parent.name.endswith(f"-{reading}")
    )
    if not lists:
        print("FAIL pick there is no such reading here; it may be over, so ask again", file=sys.stderr)
        return 2
    files: list[str] = json.loads(ctx.fs.read_text(lists[-1]))
    tokens = [word for text in said for word in text.replace(",", " ").split()]
    if not tokens:
        print("FAIL pick --marks holds no number:mark", file=sys.stderr)
        return 2
    max_digits = max(1, len(str(len(files))))
    marks: dict[int, int] = {}
    for pos, word in enumerate(tokens, 1):
        n_str, sep, m_str = word.partition(":")
        if sep != ":" or not (1 <= len(n_str) <= max_digits) or not n_str.isascii() or not n_str.isdecimal() or m_str not in ("0", "1", "2", "3"):
            print(f"FAIL pick invalid mark at position {pos} (expected N:0..3 for 1..{len(files)})", file=sys.stderr)
            return 2
        idx, score = int(n_str), int(m_str)
        if not (0 < idx <= len(files)):
            print(f"FAIL pick invalid mark at position {pos} (expected N:0..3 for 1..{len(files)})", file=sys.stderr)
            return 2
        if idx in marks and marks[idx] != score:
            print(f"FAIL pick conflicting marks for file {idx}", file=sys.stderr)
            return 2
        marks[idx] = score
    chosen = [files[n - 1] for n, m in sorted(marks.items(), key=lambda one: (-one[1], one[0])) if m >= 2]
    print(f"[heuristic] {len(chosen)} of {len(files)} file(s) do a part of the job, by an AI that read them just now; nobody reviewed this")
    for one in chosen:
        print(f"  {one}")
    if unread := [files[n - 1] for n in range(1, len(files) + 1) if n not in marks]:
        print(f"no mark, so not judged ({len(unread)}): {', '.join(unread)}")
    remove_parts(ctx.fs, str(ctx.kb_dir), reading)
    return 0


def _selected(view: CheckedView, ctx: KBContext, sqls: list[str]) -> tuple[list[list[File]], dict[File, list[dict]]]:
    """For each SELECT the files of its rows, in its order, and for each file the rows that named it."""
    store = view.current
    rows = store.load_all()
    nodes = {str(n["id"]): n for n in rows.table("node")}
    code = {str(r["name"]) for r in rows.table("source") if ctx.pack.adapter_of(str(r["kind"])) == "code"}
    at: dict[str, dict[File, None]] = {}
    for one in rows.table("evidence"):
        key = str(one["row_key"])
        raw_loc = one.get("locator_json") or "{}"
        loc = raw_loc if isinstance(raw_loc, dict) else json.loads(raw_loc)
        if key.startswith("node:") and one["source"] in code and (path := loc.get("path")):
            pair = (str(one["source"]), str(path))
            at.setdefault(key.removeprefix("node:"), {})[pair] = None
    lists: list[list[File]] = []
    found: dict[File, dict[str, dict]] = {}
    for sql in sqls:
        ids = [i for i in dict.fromkeys(cast(AsksInSql, store).select_ids(sql, min(_SELECTED, ctx.pack.max_rows))) if i in at and i in nodes and f"node:{i}" not in view.refuted]
        lists.append(list(dict.fromkeys(pair for i in ids for pair in at[i])))
        for i in ids:
            for pair in at[i]:
                found.setdefault(pair, {})[i] = nodes[i]
    return lists, {pair: list(by_id.values()) for pair, by_id in found.items()}


def _packets(ctx: KBContext, question: str, files: list[File], found: dict[File, list[dict]]) -> tuple[list[str], list[str]]:
    """(texts for the readers, the file behind each number); files that nobody may read are said and left out."""
    _, sources, by_kind, personal = originals(ctx)
    masked_q = mask_personal(mask_values(mask_output(question), words=True), ctx.cfg.personal.patterns, MASK)
    q_text = mask_values(mask_output(one_line(masked_q)[:_MAX_QUESTION_CHARS]), words=True)
    ask = ASK.format(question=q_text)
    budget = max(1, _PART - len(ask.encode("utf-8")) - 32)
    texts: list[list[str]] = [[]]
    names: list[str] = []
    size = 0
    for source, path in files:
        read = read_whole(source, path, sources, by_kind, personal, ctx.cfg.personal.patterns, most_bytes=_MAX_RAW_BYTES)
        if isinstance(read, Dropped):
            print(f"left out: {one_line(read.place)}: {one_line(read.why)}")
            continue
        shown = mask_output(shown_file(source, path, ctx.cfg.personal.patterns))
        names.append(shown)
        rows = found[(source, path)]
        keep = {label.strip().split(".")[-1] for row in rows for label in str(row.get("label") or "").split(",")}
        said = [f"- {one_line(str(row.get('label') or ''))} | {one_line(str(row.get('summary') or ''))}" for row in rows[:_ROWS]]
        body = [f"| {line}" for line in shorter(read, keep).split("\n")]
        text = mask_output("\n".join([f"=== {len(names)} {shown}", *said, *body]))
        if len(text.encode("utf-8")) > budget:
            text = mask_output(cap_utf8(text, budget))
        length = len(text.encode("utf-8"))
        if texts[-1] and size + length + 1 > budget:
            texts.append([])
            size = 0
        texts[-1].append(text)
        size += length + 1
    return [mask_output("\n".join([ask, *part, f"end of part {n}"])) for n, part in enumerate(texts, 1) if part], names


@closes_snapshots("pick")
def main(argv: list[str] | None = None) -> int:
    args = _options().parse_args(argv)
    if args.of or args.marks:
        if not (args.of and args.marks) or args.sql or args.question is not None:
            print("FAIL pick --of and --marks go together without --sql or a question", file=sys.stderr)
            return 2
        try:
            ctx = load_kb_context(args.kb, sources="skip")
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL pick {exc}", file=sys.stderr)
            return 1
        return _marked(ctx, args.of, args.marks)
    if not args.question or not args.sql:
        print("FAIL pick a question and at least one --sql are needed", file=sys.stderr)
        return 2
    if len(args.sql) > _MAX_SQLS:
        print(f"FAIL pick at most {_MAX_SQLS} --sql files may be given", file=sys.stderr)
        return 2
    try:
        ctx = load_kb_context(args.kb)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL pick {exc}", file=sys.stderr)
        return 1
    question = unicodedata.normalize("NFC", args.question)
    if len(question) > _MAX_QUESTION_INPUT:
        print(f"FAIL pick question is longer than {_MAX_QUESTION_INPUT} characters", file=sys.stderr)
        return 2
    try:
        sqls = [Path(path).read_text(encoding="utf-8-sig") for path in args.sql]
    except (OSError, UnicodeDecodeError) as exc:
        print(f"FAIL pick --sql names a file that cannot be read: {exc}", file=sys.stderr)
        return 2

    adapters = make_evidence_adapters(ctx.kb_dir)
    vcs_by_kind = make_vcs_by_kind()
    mode = sync_mode_of(None, "manual", bool(ctx.snapshotted))
    _, errors = refresh_stamp(ctx.fs, ctx.codec, ctx.clock, vcs_by_kind, kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), mode=mode, ttl_seconds=1800)
    if errors:
        for err in errors:
            print(f"FAIL pick sync {with_fetch_line(err, ctx.kb_dir)}", file=sys.stderr)
        return 1
    with passing_folder("kag-view-") as view_dir:
        stores, view_cache, notes = make_view(ctx.cfg, ctx.kb_dir, view_dir)
        view, errors = open_view(
            ctx.fs, ctx.codec, ctx.clock, ctx.pack, vcs_by_kind, adapters,
            kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), stores=stores, notes=notes, cache=view_cache,
            latest_sources=ctx.snapshotted, history=make_history(), peers=ctx.peers, include_refuted=False,
        )
        if view is None:
            for err in errors:
                print(f"FAIL pick {err}", file=sys.stderr)
            return 1
        try:
            lists, found = _selected(view, ctx, sqls)
        except ValueError as exc:
            print(f"FAIL pick --sql did not run: {one_line(mask_values(str(exc), code=True))}", file=sys.stderr)
            return 2
        texts, names = _packets(ctx, question, candidates(lists), found)
    if not names:
        print("no file with code came from the SELECTs; this does not mean that the knowledge base has nothing")
        return 1
    nonce = f"{ctx.clock.now().isoformat()}\n{os.urandom(8).hex()}\n{question}"
    reading = hashlib.sha256(nonce.encode("utf-8", "surrogateescape")).hexdigest()[:10]
    remove_old_parts(ctx.fs, ctx.clock, str(ctx.kb_dir))
    paths = write_parts(ctx.fs, ctx.clock, str(ctx.kb_dir), reading, texts)
    try:
        ctx.fs.change_private(ctx.fs.join_path(str(Path(paths[0]).parent), "files.json"), lambda _: json.dumps(names, ensure_ascii=False))
    except BaseException:
        remove_parts(ctx.fs, str(ctx.kb_dir), reading)
        raise
    print(f"{len(names)} candidate file(s) in {len(paths)} part(s). Give each part to a kb-part-reader of its own:")
    for path in paths:
        print(f"  {path}")
    kb_arg = str(ctx.kb_dir)
    print(as_commands_for(ROOT, f"Then: uv run scripts/pick.py --kb {quoted(kb_arg)} --of {quoted(reading)} --marks '<what each reader answered>'{in_powershell(kb_arg, reading)}"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
