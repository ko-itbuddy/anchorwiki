"""CLI: uv run scripts/words.py --row ID --add "word; two words" | --file words.json | --missing | --review | --judge FILE
     | --jev | --ask | --answers FILE | --auto [--cli codex|agy] [--model M] | --decisions [--last 20] [--kb DIR]

Everyday words of single rows: a search finds the row by them, an answer never cites them.
`--file` takes {"<node id>": ["word", ...]}; `--missing` lists the rows without words as JSON.
Until a word is reviewed, a row that only it leads to is marked. `--review` prints the next row with
unreviewed words for an independent reviewer: is this what people call THIS thing, and does it not
fit one of the rows beside it better? Without `--row`, keyword decisions follow the row words.
`--judge` takes the verdicts, one for each word:
[{"row_key": ..., "row_sha256": ..., "verdict": "pass|refuted|unresolved", "reason": ...}].
A word that passes is confirmed, a refuted one leads nowhere.

Keywords, few of them for the whole wiki, each with many words: `--ask` prints the words of names that
lead to no keyword, with places; `--answers FILE` takes
{"choices": [{"word", "choice", "sure": true|false}], "new": [{"key", "words", "from", "reason"}]}.
`--decisions` shows who gave which word its place.
The program joins the words that are certain: the same word as one of a keyword, in another form.
Run `--jev` before asking the model when Jev is on. To turn on this paid service of TypeSafe, write
`use = "jev"` into keyword-chooser.toml in your own settings folder (~/.config/gungye-wiki), and set
TYPESAFE_API_KEY in the terminal. A knowledge base cannot turn it on. Then words of names and names of keywords
go to api.typesafe.ai: no code, path, id or text, no word that looks like a key or personal data, and
nothing at all from a knowledge base that does not say `visibility = "public"` unless you opt in with
`allow_private = true` or `allow_kbs = ["<name>"]` in `keyword-chooser.toml`.
`deny_kbs = ["<pattern>"]` always excludes matching names, paths, or sources.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("words", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.auto_repair import WORD_AUTO_CLIS, ask_readonly_json  # noqa: E402
from gungye_wiki.adapters.chooser.files import FileChooser  # noqa: E402
from gungye_wiki.adapters.chooser.jev import WHAT_LEAVES, cli_chooser_of_this_user, jev_enabled, jev_of_this_user  # noqa: E402
from gungye_wiki.adapters.peers import read_list  # noqa: E402
from gungye_wiki.adapters.system.on_path import on_path  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.application.keywords_uc import Taken, ask_outside, decisions, join_sure, keywords_of, model_sources, model_state, open_questions, take_in  # noqa: E402
from gungye_wiki.application.review_uc import review_and_promote_many, review_items  # noqa: E402
from gungye_wiki.application.words_uc import WORD_COLUMNS, WORD_STATUSES, add_words, count_without_words, export_words, judge_words, next_words_review, without_words  # noqa: E402
from gungye_wiki.domain.alignment import OWN_WORDS  # noqa: E402
from gungye_wiki.domain.keyword_choice import Answer, Limits, Question, looks_private, may_be_sent  # noqa: E402
from gungye_wiki.domain.keyword_words import spoken  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.peers import PUBLIC  # noqa: E402
from gungye_wiki.domain.redaction import mask_output, mask_tree  # noqa: E402
from gungye_wiki.domain.row_hash import latest_verdicts  # noqa: E402
from gungye_wiki.domain.shell_words import in_powershell, quoted  # noqa: E402
from gungye_wiki.domain.told import one_line  # noqa: E402

from scripts._terminal import answered, somebody_sees, somebody_there  # noqa: E402
from scripts._linked import ask_waiting  # noqa: E402
from scripts._wiring import KBContext, add_kb_option, closes_snapshots, load_kb_context, named_row  # noqa: E402


@closes_snapshots("words")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Add everyday words to rows, for search only.", epilog=(__doc__ or "").partition("its place.\n")[2],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--row", action="append", default=[], metavar="ID", help="Node id that gets the words of --add; with --review it may be given more than once")
    parser.add_argument("--add", default="", help="Words or short phrases, separated by ';'")
    parser.add_argument("--file", default="", help='JSON file: {"<node id>": ["word", ...]}')
    parser.add_argument("--missing", action="store_true", help="List the rows that have no words yet, as JSON")
    parser.add_argument("--count", action="store_true", help="With --missing: only how many rows, by type")
    parser.add_argument("--reason", default="", help="Why a word may also be a term or a word of another row")
    parser.add_argument("--review", action="store_true", help="Print a row (the one of --row) with its unreviewed words, as JSON")
    parser.add_argument("--judge", default="", metavar="FILE", help="JSON list of verdicts of an independent reviewer")
    parser.add_argument("--jev", action="store_true", help="Ask Jev about all sendable open words when enabled")
    parser.add_argument("--ask", action="store_true", help="Print the words of names that lead to no keyword, and the keywords, as JSON")
    parser.add_argument("--answers", default="", metavar="FILE", help="Choices for the words of --ask, and new keywords, as JSON")
    parser.add_argument("--auto", action="store_true", help="Run deterministic + Jev + read-only codex/agy keyword generation, mapping, independent review, and build")
    parser.add_argument("--cli", default="", choices=("", *WORD_AUTO_CLIS), help="With --auto: read-only CLI to use (codex or agy)")
    parser.add_argument("--model", default="", help="With --auto: override model name for the read-only CLI")
    parser.add_argument("--decisions", action="store_true", help="The latest words that got their place: keyword, by whom, when, verdict")
    parser.add_argument("--last", type=int, default=20, help="With --decisions: how many")
    parser.add_argument("--export", action="store_true", help="Export words and their current review in a stable order")
    parser.add_argument("--status", nargs="?", const="all", choices=("all", *WORD_STATUSES), help="Count words by status, or filter the export")
    parser.add_argument("--format", choices=("tsv", "json"), help="Export format (default: tsv)")
    parser.add_argument("--json", action="store_true", help="Export JSON")
    parser.add_argument("--out", metavar="FILE", help="Write the export to a new file")
    add_kb_option(parser)
    args = parser.parse_args(argv)
    reviewed, args.row = args.row, args.row[-1] if args.row else ""
    if len(reviewed) > 1 and not args.review:
        parser.error("--row is given once, except with --review")
    if args.export and args.status == "all":
        args.status = None
    listing = args.export or args.status is not None
    asked = (args.add, args.file, args.missing, args.review, args.judge, args.jev, args.ask, args.answers, args.auto, args.decisions, listing)
    if sum(map(bool, asked)) != 1 or bool(args.row) != (bool(args.add) or args.review and bool(args.row)):
        print("FAIL words give --row with --add, or --file, --missing, --review, --judge, --jev, --ask, --answers, --auto, --decisions, --export or --status", file=sys.stderr)
        return 2
    if args.count and not args.missing:
        print("FAIL words --count goes with --missing", file=sys.stderr)
        return 2
    if (args.format or args.json or args.out) and not args.export:
        parser.error("--format, --json and --out go with --export")
    if args.json and args.format == "tsv":
        parser.error("--json conflicts with --format tsv")
    try:
        ctx = load_kb_context(args.kb, sources="skip")
        if listing:
            return _export(ctx, args)
        if args.count:
            with ctx.codec.look(str(ctx.dump_dir)) as unit:
                print(json.dumps(count_without_words(unit.everything(), ctx.pack), ensure_ascii=False))
            return 0
        if args.missing:
            with ctx.codec.look(str(ctx.dump_dir)) as unit:
                print(json.dumps(without_words(unit.everything(), ctx.pack), ensure_ascii=False, indent=1))
            return 0
        if args.auto:
            ok, summary = auto_keywords(ctx, cli=args.cli, model=args.model)
            print(summary, file=sys.stdout if ok else sys.stderr)
            return 0 if ok else 1
        if args.jev or args.ask or args.answers or args.decisions:
            return _keywords(ctx, args)
        if args.review:
            return _review(ctx, reviewed or [""])
        if args.judge:
            errors = judge_words(ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack, ctx.check_rows, json.loads(Path(args.judge).read_text(encoding="utf-8")))
            for error in errors:
                print(f"FAIL words {error}", file=sys.stderr)
            if not errors:
                print("ok words judged; run build.py")
                _ask_again(ctx)
            return 1 if errors else 0
        if args.row:
            if (row := named_row(ctx, args.row, ("words.py", argv))) is None:
                return 2
            args.row = row
        given = json.loads(Path(args.file).read_text(encoding="utf-8")) if args.file else {args.row: args.add.split(";")}
        if not isinstance(given, dict) or not all(isinstance(v, list) and all(isinstance(w, str) for w in v) for v in given.values()):
            raise ValueError("--file must hold an object of lists of words")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL words {exc}", file=sys.stderr)
        return 1
    done = add_words(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, given, reason=args.reason)
    for error in done.errors:
        print(f"FAIL words {error}", file=sys.stderr)
    if done.ok:
        print(f"ok words rows={done.rows} new={done.words}; run build.py, then review them")
    return 0 if done.ok else 1


def _inside_kb(output: Path, kb_dir: Path) -> bool:
    for path in (output.parent.resolve(), output.resolve()):
        if path.is_relative_to(kb_dir):
            return True
        if any(cur.is_dir() and os.path.samefile(cur, kb_dir) for cur in (path, *path.parents)):
            return True
    return False


def _export(ctx: KBContext, args: argparse.Namespace) -> int:
    output = Path(args.out) if args.out else None
    if output is not None and _inside_kb(output, ctx.kb_dir):
        raise ValueError("--out must be outside the KB")
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        records = export_words(unit.everything(), None if args.status == "all" else args.status)
    if not args.export:
        print(json.dumps({"count": len(records), **{s: sum(row["verdict"] == s for row in records) for s in WORD_STATUSES}}))
        return 0
    records = [{column: mask_output(value) for column, value in row.items()} for row in records]
    if args.json or args.format == "json":
        text = json.dumps(records, ensure_ascii=False) + "\n"
    else:
        stream = io.StringIO(newline="")
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(WORD_COLUMNS)
        writer.writerows([row[column] for column in WORD_COLUMNS] for row in records)
        text = stream.getvalue()
    if output is not None:
        with output.open("x", encoding="utf-8", newline="") as file:
            file.write(text)
    else:
        sys.stdout.write(text)
    return 0


def _review(ctx: KBContext, asked: list[str]) -> int:
    """The row with words to judge, or for several rows a list of them; one review takes them all."""
    rows = [named_row(ctx, one) for one in asked]
    if None in rows:
        return 0
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        everything = unit.everything()
    items = [asdict(item) for row in rows if (item := next_words_review(everything, ctx.pack, row or ""))]
    if not items:
        print("ok words review none")
        return 0
    print(json.dumps(mask_tree(items if len(asked) > 1 else items[0]), ensure_ascii=False, indent=1))
    return 0


def _ask_again(ctx: KBContext) -> None:
    """The questions that waited for this review."""
    try:
        ask_waiting(ctx)
    except Exception as exc:  # noqa: BLE001  the verdicts are stored; what failed is the asking
        print(f"WARN words the questions that waited were not asked again ({type(exc).__name__}): {exc}", file=sys.stderr)


def _keywords(ctx: KBContext, args: argparse.Namespace) -> int:
    limits, dumps = Limits(), str(ctx.dump_dir)
    if args.decisions:
        print(json.dumps(mask_tree(decisions(ctx.codec, dumps, args.last)), ensure_ascii=False, indent=1))
        return 0
    if getattr(args, "jev", False):
        settled = _settle_count(ctx, limits)
        settled.report()
        return 0 if settled.ok else 1
    on = jev_enabled()
    if not on:
        print("note words Jev is off", file=sys.stderr)
    if args.answers:
        return _take(ctx, FileChooser(Path(args.answers)), limits, args.answers, on=on)
    program = 0
    if not on:
        sure = join_sure(ctx.codec, dumps, ctx.pack, ctx.check_rows, limits=limits)
        if sure.error:
            print(one_line(f"FAIL words {sure.error}"), file=sys.stderr)
            return 1
        program = sure.joined
    try:
        packet = _build_chooser_packet(ctx, limits, on=on)
    except _ModelGate as exc:
        print(one_line(str(exc)), file=sys.stderr)
        return _MODEL_BLOCKED
    print(json.dumps(packet, ensure_ascii=False, indent=1))
    _counts(program=program, jev="ready" if on else "off", model=len(packet["questions"]))
    return 0


def _jev_scope(ctx: Any) -> tuple[tuple[str, ...], tuple[str, ...], str]:
    """KB names/IDs, folder/source tokens, and any source-read error (fail closed for Jev)."""
    cfg = getattr(ctx, "cfg", None)
    identity = getattr(cfg, "identity", None)
    names: list[str] = [val for val in (getattr(identity, "name", "") or "", getattr(identity, "id", "") or "") if val]
    places: list[str] = []
    kb_dir = getattr(ctx, "kb_dir", None)
    if kb_dir:
        resolved = Path(kb_dir).resolve()
        places.append(str(resolved))
        places.extend(part for part in resolved.parts if part not in ("/", "\\"))
        try:
            for entry in read_list():
                if Path(entry.path).resolve() == resolved:
                    names.append(entry.name)
        except (OSError, ValueError):
            pass
    try:
        with ctx.codec.look(str(ctx.dump_dir)) as unit:
            sources = unit.everything().table("source")
    except (OSError, ValueError) as exc:
        return tuple(dict.fromkeys(names)), tuple(dict.fromkeys(p for p in places if p)), str(exc)
    for src in sources:
        places.append(str(src.get("name") or ""))
        loc = str(src.get("location") or "")
        if loc:
            places.append(loc)
            places.extend(part for part in loc.replace("\\", "/").split("/") if part)
    return tuple(dict.fromkeys(names)), tuple(dict.fromkeys(p for p in places if p)), ""


def _jev_command(ctx: KBContext) -> str:
    kb = getattr(ctx, "named", None)
    if isinstance(kb, str) and kb:
        return f"uv run scripts/words.py --jev --kb {quoted(kb)}{in_powershell(kb)}"
    return "uv run scripts/words.py --jev"


def _counts(*, program: int = 0, jev: int | str = 0, model: int = 0, unasked: int = 0) -> None:
    print(f"words: program={program} jev={jev} model={model} unasked={unasked}", file=sys.stderr)


@dataclass(frozen=True)
class _Settled:
    ok: bool
    program: int = 0
    jev: int | str = 0
    joined: int = 0
    unasked: int = 0

    def report(self, model: int = 0) -> None:
        _counts(program=self.program, jev=self.jev, model=model, unasked=self.unasked)


def _settle_count(ctx: KBContext, limits: Limits) -> _Settled:
    """Run the program, then Jev if enabled."""
    dumps = str(ctx.dump_dir)
    sure = join_sure(ctx.codec, dumps, ctx.pack, ctx.check_rows, limits=limits)
    if sure.error:
        print(one_line(f"FAIL words {sure.error}"), file=sys.stderr)
        return _Settled(False)
    if not jev_enabled():
        print("note words Jev is off", file=sys.stderr)
        return _Settled(True, sure.joined, "off", sure.joined)
    with ctx.codec.look(dumps) as unit:
        _, _, pending, prior_error = _state(ctx, unit.everything(), limits, on=True)
    if not pending and not prior_error:
        return _Settled(True, sure.joined, joined=sure.joined)
    names, places, source_err = _jev_scope(ctx)
    if source_err:
        print(one_line(f"FAIL words could not inspect sources ({source_err}); run {_jev_command(ctx)}"), file=sys.stderr)
        return _Settled(False, sure.joined, joined=sure.joined, unasked=len(pending))
    jev, why = jev_of_this_user(lambda: _visibility(ctx), names=names, places=places)
    if jev is None:
        print(one_line(f"FAIL words {why}; run {_jev_command(ctx)}"), file=sys.stderr)
        return _Settled(False, sure.joined, joined=sure.joined, unasked=len(pending))
    print(f"note words {WHAT_LEAVES}", file=sys.stderr)
    done = ask_outside(ctx.codec, dumps, ctx.pack, ctx.check_rows, jev, ctx.cfg.personal, limits=limits,
                       notes=ctx.fs, kb_dir=str(ctx.kb_dir), timestamp=ctx.clock.now().isoformat())
    with ctx.codec.look(dumps) as unit:
        _, _, unasked, error = _state(ctx, unit.everything(), limits, on=True)
    if why := done.error or error or ("Jev has unasked words" if unasked else ""):
        print(one_line(f"FAIL words {why}; run {_jev_command(ctx)}"), file=sys.stderr)
    return _Settled(not why, sure.joined, done.asked, sure.joined + done.joined, len(unasked))


def _take(ctx: KBContext, chooser: FileChooser, limits: Limits, file: str, *, on: bool) -> int:
    if not chooser.readable:
        print(f"FAIL words {file} cannot be read as an object of choices; nothing is changed", file=sys.stderr)
        return 1
    try:
        done = _take_model(ctx, chooser, chooser.new, limits, on=on)
    except _ModelGate as exc:
        print(one_line(str(exc)), file=sys.stderr)
        return _MODEL_BLOCKED
    if done.error:
        print(one_line(f"FAIL words {done.error}; nothing is changed"), file=sys.stderr)
        return 1
    for why in done.refused:
        print(one_line(f"refused {why}"))
    for word, why in done.waits:
        print(one_line(f"waits {word}: {why}"))
    written = done.joined + done.nothing + len(done.made)
    _counts(jev="ready" if on else "off", model=written)
    if not written:
        print("ok words nothing written" if not done.refused else "FAIL words every answer was refused; nothing is changed")
        return 1 if done.refused else 0
    print(one_line(
        f"ok words joined={done.joined} nothing={done.nothing} new={len(done.made)} ({', '.join(done.made)}); run build.py"))
    return 0


class _JsonChooser:
    """In-memory KeywordChooser backed by validated JSON emitted by a read-only CLI."""

    most_options = FileChooser.most_options
    most_questions = FileChooser.most_questions

    def __init__(self, name: str, data: dict[str, Any]) -> None:
        self.name = name
        self._raw = data

    def choose(self, questions: Sequence[Question]) -> list[Answer]:
        del questions
        choices = self._raw.get("choices")
        if not isinstance(choices, list):
            return []
        out: list[Answer] = []
        for item in choices:
            if not isinstance(item, dict):
                continue
            word, choice = item.get("word"), item.get("choice")
            if isinstance(word, str) and isinstance(choice, str) and word.strip() and choice.strip():
                out.append(Answer(word.strip(), choice.strip(), 1.0 if item.get("sure", True) is True else 0.5))
        return out


_MODEL_BLOCKED = 5


class _ModelGate(ValueError):
    """The whole model batch is refused before any row is written."""


def _visibility(ctx: KBContext) -> str:
    return str(getattr(getattr(ctx.cfg, "identity", None), "visibility", ""))


def _state(
    ctx: KBContext, rows: Rows, limits: Limits, *, on: bool,
) -> tuple[dict[str, list[str]], list[Question], list[str], str]:
    return model_state(rows, limits, ctx.cfg.personal, ctx.fs, str(ctx.kb_dir), jev=on)


def _check_jev(ctx: KBContext, unasked: list[str], error: str) -> None:
    if unasked or error:
        _counts(unasked=len(unasked))
        detail = error or f"Jev has not answered {len(unasked)} sendable word(s)"
        raise _ModelGate(f"FAIL words {detail}; run {_jev_command(ctx)}")


def _confirm_batch(size: int, cap: int) -> None:
    if size <= cap:
        return
    prompt = f"{size} words exceed the model cap of {cap}. Continue? [y/N] "
    if not (somebody_there() and somebody_sees() and answered(prompt, file=sys.stderr).lower() == "y"):
        _counts(jev="off")
        raise _ModelGate(f"FAIL words Jev is off and {size} words exceed the model cap of {cap}; a person must confirm at a terminal")


def _build_chooser_packet(ctx: KBContext, limits: Limits, *, on: bool) -> dict[str, Any]:
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        keywords, asked, unasked, error = _state(ctx, unit.everything(), limits, on=on)
    _check_jev(ctx, unasked, error)
    if on:
        asked = asked[:limits.words_per_run]
    else:
        _confirm_batch(len(asked), limits.words_per_run)
    own = ctx.cfg.personal.patterns
    questions = [
        {
            "word": q.word, "rows": q.rows, "options": list(q.options),
            "places": [p for p in q.places if not looks_private(p, own)] if _visibility(ctx) == PUBLIC else [],
        }
        for q in asked
    ]
    return mask_tree({"keywords": keywords, "questions": questions})


def _take_model(
    ctx: KBContext, chooser: FileChooser | _JsonChooser, new: list[dict[str, Any]], limits: Limits, *,
    on: bool, sent: set[str] | None = None,
) -> Taken:
    def allowed(rows: Rows) -> list[Question]:
        _, questions, unasked, error = _state(ctx, rows, limits, on=on)
        _check_jev(ctx, unasked, error)
        if on:
            questions = questions[:limits.words_per_run]
        questions = [q for q in questions if sent is None or q.word in sent]
        offered = {q.word for q in questions}
        choice_words = {a.word for a in chooser.choose([])}
        open_set, covered, sendable_single = model_sources(rows, limits, ctx.cfg.personal)
        own = ctx.cfg.personal.patterns
        all_refs: set[str] = set()
        bad_new_words: set[str] = set()
        for entry in new:
            from_list = entry["from"] if isinstance(entry.get("from"), list) else []
            words_list = entry["words"] if isinstance(entry.get("words"), list) else []
            if any(looks_private(value, own) for value in (entry.get("key"), *from_list, *words_list) if isinstance(value, str)):
                raise _ModelGate("FAIL words new keyword contains private text")
            sources = {spoken(word) for word in from_list if isinstance(word, str)}
            if sources - covered:
                raise _ModelGate("FAIL words new keyword contains a word without a source")
            refs = sources | ({spoken(word) for word in words_list if isinstance(word, str)} & covered)
            all_refs.update(refs)
            bad_new_words.update((refs & open_set) - offered)
            singles = refs - open_set
            bad_new_words.update(singles - sendable_single)
            if singles and (sent is not None or not str(entry.get("reason") or "").strip()):
                bad_new_words.update(singles)
        total_used = choice_words | all_refs
        if on or sent is not None:
            if len(total_used) > limits.words_per_run:
                raise _ModelGate(f"FAIL words answers exceed the model batch cap of {limits.words_per_run}")
        else:
            _confirm_batch(max(len(total_used), len(new)), limits.words_per_run)
        if unoffered := (choice_words - offered) | bad_new_words:
            _counts(jev="ready" if on else "off", unasked=len(unoffered))
            follow = f"; run {_jev_command(ctx)}, then --ask" if on else "; run --ask"
            raise _ModelGate(f"FAIL words answers contain words outside the current model batch{follow}")
        return questions

    return take_in(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, chooser, new, limits=limits, allowed=allowed)


def _chooser_prompt(packet: dict[str, Any]) -> str:
    return (
        "You map software project words to domain keywords for Gungye Wiki.\n"
        "Return ONLY valid JSON with shape:\n"
        '{"choices": [{"word": "...", "choice": "<existing or new keyword key, or none, or nothing>", "sure": true}], '
        '"new": [{"key": "<snake_case>", "words": ["<display>"], "from": ["<word>"], "reason": "<short reason>"}]}\n'
        "Use existing keywords when they fit; create concise domain keywords in `new` only when a coherent subject is missing.\n"
        "Input JSON:\n"
        + json.dumps(packet, ensure_ascii=False)
    )


def _review_unreviewed_terms(
    ctx: KBContext,
    chosen_cli: str,
    chosen_model: str,
    *,
    runner: Any = None,
    limit: int = 40,
) -> int:
    """Independently review unreviewed heuristic `term` rows in a fresh read-only CLI call."""
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        rows = unit.everything()
    judged_map = {key: str(rev["row_sha256"]) for key, rev in latest_verdicts(rows).items()}
    keywords = keywords_of(rows, Limits())
    own = ctx.cfg.personal.patterns
    pending = [
        item for item in review_items(rows, "term")
        if str(item.row.get("confidence")) != "confirmed"
        and judged_map.get(item.row_key) != item.row_sha256
        and may_be_sent(str(item.row.get("term") or ""), own)
        and may_be_sent(str(item.row.get("concept") or ""), own)
    ][:limit]
    if not pending:
        return 0
    packet = mask_tree([
        {
            "row_key": item.row_key,
            "row_sha256": item.row_sha256,
            "term": item.row.get("term", ""),
            "concept": item.row.get("concept", ""),
            "concept_words": [w for w in keywords.get(str(item.row.get("concept", "")), [])[:8] if may_be_sent(w, own)],
        }
        for item in pending
    ])
    prompt = (
        "You are an independent adversarial reviewer verifying term-to-keyword mappings.\n"
        "Refute mappings that are wrong, overly generic, or misleading. Pass only accurate mappings.\n"
        "Return ONLY a valid JSON list of objects with exact fields:\n"
        '[{"row_key": "...", "row_sha256": "...", "verdict": "pass|refuted|unresolved", "reason": "..."}]\n'
        "Items JSON:\n"
        + json.dumps(packet, ensure_ascii=False)
    )
    try:
        verdicts = ask_readonly_json(chosen_cli, prompt, model=chosen_model, repo_root=ROOT, runner=runner)
    except (RuntimeError, ValueError) as exc:
        print(one_line(f"WARN words auto review: {exc}"), file=sys.stderr)
        return 0
    if not isinstance(verdicts, list):
        return 0
    valid_by_key = {item.row_key: (item.row_sha256, str(item.row.get("concept", ""))) for item in pending}
    own_verdicts: list[dict[str, str]] = []
    kw_items: list[dict[str, str]] = []
    for entry in verdicts:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("row_key") or "").strip()
        sha = str(entry.get("row_sha256") or "").strip()
        verdict = str(entry.get("verdict") or "").strip()
        reason = str(entry.get("reason") or "").strip()
        if key not in valid_by_key or sha != valid_by_key[key][0] or verdict not in ("pass", "refuted", "unresolved") or not reason:
            continue
        if valid_by_key[key][1].startswith(OWN_WORDS):
            own_verdicts.append({"row_key": key, "row_sha256": sha, "verdict": verdict, "reason": reason})
        else:
            kw_items.append({"row_key": key, "verdict": verdict, "reason": reason, "expected_sha256": sha})
    judged_count = 0
    if own_verdicts:
        if errs := judge_words(ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack, ctx.check_rows, own_verdicts):
            print(one_line(f"WARN words auto review: {'; '.join(errs)}"), file=sys.stderr)
        else:
            judged_count += len(own_verdicts)
    if kw_items:
        if errs := review_and_promote_many(ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack, ctx.check_rows, kw_items):
            print(one_line(f"WARN words auto review: {'; '.join(errs)}"), file=sys.stderr)
        else:
            judged_count += len(kw_items)
    return judged_count


def _rebuild_if_changed(ctx: KBContext, changed: bool) -> str:
    if not changed:
        return ""
    build_res = build_kb(ctx.codec, ctx.store, ctx.clock, str(ctx.dump_dir), ctx.pack, personal=ctx.cfg.personal)
    if not build_res.ok:
        return one_line(f"FAIL words auto build: {'; '.join(build_res.errors or ['failed'])}")
    return ""


def auto_keywords(
    ctx: KBContext,
    *,
    cli: str = "",
    model: str = "",
    limits: Limits | None = None,
    runner: Any = None,
    max_rounds: int = 2,
) -> tuple[bool, str]:
    """Run deterministic + opt-in Jev + opted-in read-only codex/agy keyword generation, mapping, review, and build."""
    use_limits = limits or Limits()
    settled = _settle_count(ctx, use_limits)
    if not settled.ok:
        settled.report()
        if build_err := _rebuild_if_changed(ctx, settled.joined > 0):
            return False, build_err
        return False, "FAIL words auto: deterministic/Jev settle failed"
    changed = settled.joined > 0
    names, places, source_err = _jev_scope(ctx)
    if source_err:
        chosen, why = None, f"automated keyword CLI off: could not inspect sources ({source_err})"
    else:
        chosen, why = cli_chooser_of_this_user(
            lambda: str(getattr(getattr(getattr(ctx, "cfg", None), "identity", None), "visibility", "")),
            names=names,
            places=places,
            explicit_cli=cli,
            explicit_model=model,
        )
    if why:
        print(one_line(f"WARN words auto: {why}"), file=sys.stderr)
    chosen_cli, chosen_model = chosen if chosen else ("", "")
    joined = settled.joined
    on = settled.jev != "off"
    made: list[str] = []
    judged = 0
    rounds = 0
    if chosen_cli and (runner is not None or on_path(chosen_cli) is not None):
        for _ in range(max_rounds):
            try:
                packet = _build_chooser_packet(ctx, use_limits, on=on)
            except _ModelGate as exc:
                return False, _rebuild_if_changed(ctx, changed) or str(exc)
            if not packet["questions"]:
                break
            rounds += 1
            try:
                raw = ask_readonly_json(chosen_cli, _chooser_prompt(packet), model=chosen_model, repo_root=ROOT, runner=runner)
            except (RuntimeError, ValueError) as exc:
                print(one_line(f"WARN words auto chooser: {exc}"), file=sys.stderr)
                break
            if not isinstance(raw, dict):
                break
            raw_new = raw.get("new")
            new_kws = [item for item in raw_new if isinstance(item, dict)] if isinstance(raw_new, list) else []
            try:
                done = _take_model(ctx, _JsonChooser(chosen_cli, raw), new_kws, use_limits, on=on,
                                   sent={q["word"] for q in packet["questions"]})
            except _ModelGate as exc:
                return False, _rebuild_if_changed(ctx, changed) or str(exc)
            if done.error:
                if build_err := _rebuild_if_changed(ctx, changed):
                    return False, build_err
                return False, one_line(f"FAIL words auto: {done.error}")
            joined += done.joined + done.nothing
            made.extend(done.made)
            if done.joined + done.nothing + len(done.made) == 0:
                break
            changed = True
        judged = _review_unreviewed_terms(ctx, chosen_cli, chosen_model, runner=runner)
        changed = changed or judged > 0
    if build_err := _rebuild_if_changed(ctx, changed):
        return False, build_err
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        left = len(open_questions(unit.everything(), use_limits))
    settled.report(model=joined - settled.joined + len(made))
    summary = f"ok words auto: cli={chosen_cli or 'none'} rounds={rounds} joined={joined} new={len(made)} judged={judged} left={left}"
    return True, summary


if __name__ == "__main__":
    raise SystemExit(main())
