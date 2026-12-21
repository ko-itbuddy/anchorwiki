"""CLI: uv run scripts/answer.py [--kb DIR] [--sync auto|always|manual] [--format markdown|json] QUESTION

DB-first standardized answer packet generator. Static sync runs before reading
so commit hashes, document revisions, and SQLite indexes stay fresh without AI calls.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.query_uc import execute_query  # noqa: E402
from kagkit.application.sync_uc import sync_kb  # noqa: E402
from kagkit.domain.answer_schema import (  # noqa: E402
    build_answer_packet,
    render_answer_markdown,
    validate_ai_response_markdown,
)
from kagkit.domain.logical_form import parse_plan  # noqa: E402
from kagkit.domain.yaml_config import merge_kag_config, parse_simple_yaml  # noqa: E402
from scripts._wiring import (  # noqa: E402
    load_kb_context,
    make_cache,
    make_evidence_adapters,
    make_vcs_by_kind,
)


def _load_cfg(kb_dir: Path) -> dict:
    root_yaml = ROOT / "kag.yaml"
    override = parse_simple_yaml(root_yaml.read_text(encoding="utf-8")) if root_yaml.is_file() else {}
    return merge_kag_config(override)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Emit a standardized DB-first AnswerPacket (Markdown table or JSON) for AI explanation."
    )
    parser.add_argument("question", nargs="?", default=None, help="Question text")
    parser.add_argument("--plan", default=None, help="Optional logical-form JSON plan")
    parser.add_argument("--kb", default="kb", help="KB directory")
    parser.add_argument("--sync", default="auto", choices=["auto", "always", "manual"])
    parser.add_argument("--format", dest="fmt", default=None, choices=["markdown", "json"])
    parser.add_argument("--no-align", action="store_true")
    parser.add_argument("--validate-file", default=None, help="Validate an AI reply Markdown file")
    args = parser.parse_args(argv)

    if args.validate_file:
        fp = Path(args.validate_file)
        if not fp.is_file():
            print(f"FAIL answer validate file not found: {fp}", file=sys.stderr)
            return 2
        ok, errs = validate_ai_response_markdown(fp.read_text(encoding="utf-8"))
        if not ok:
            for e in errs:
                print(f"FAIL answer validate {e}", file=sys.stderr)
            return 1
        print("ok answer validate")
        return 0

    if not args.question and not args.plan:
        print("FAIL answer provide a question, --plan, or --validate-file", file=sys.stderr)
        return 2

    try:
        ctx = load_kb_context(args.kb)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL answer {exc}", file=sys.stderr)
        return 1

    cfg = _load_cfg(ctx.kb_dir)
    fmt = args.fmt or str(cfg["answer"]["default_format"])
    adapters = make_evidence_adapters(ctx.kb_dir)
    vcs_map = make_vcs_by_kind()

    sync_mode = "auto_before_io" if args.sync == "auto" else args.sync
    sres = sync_kb(
        ctx.fs,
        ctx.codec,
        ctx.store,
        ctx.clock,
        ctx.pack,
        vcs_map,
        adapters,
        kb_dir=str(ctx.kb_dir),
        dump_dir=str(ctx.dump_dir),
        mode=sync_mode,
        ttl_seconds=int(cfg["sync"]["ttl_seconds"]),
        auto_refresh=bool(cfg["sync"]["auto_refresh_on_drift"]),
        auto_rebuild=bool(cfg["sync"]["rebuild_on_drift"]),
    )
    if not sres.ok:
        for e in sres.errors:
            print(f"FAIL answer sync {e}", file=sys.stderr)
        return sres.exit_code

    plan = None
    if args.plan:
        try:
            plan = parse_plan(json.loads(Path(args.plan).read_text(encoding="utf-8")), max_steps=ctx.pack.max_steps)
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL answer invalid plan: {exc}", file=sys.stderr)
            return 2

    cache = None
    try:
        cache = make_cache(ctx.cfg.cache)
    except Exception:  # noqa: BLE001
        cache = None

    qres = execute_query(
        fs=ctx.fs,
        codec=ctx.codec,
        store=ctx.store,
        clock=ctx.clock,
        pack=ctx.pack,
        evidence_adapters=adapters,
        kb_dir=str(ctx.kb_dir),
        dump_dir=str(ctx.dump_dir),
        question=args.question,
        plan=plan,
        use_alignment=not args.no_align,
        cache=cache,
    )
    if not qres.ok:
        for e in qres.errors:
            print(f"FAIL answer query {e}", file=sys.stderr)
        return qres.exit_code

    rows = ctx.store.load_all()
    ev_by_key: dict[str, list[dict]] = defaultdict(list)
    for ev in rows.table("evidence"):
        ev_by_key[str(ev["row_key"])].append(ev)
    adapter_by_kind = {k: v.adapter for k, v in ctx.pack.evidence_kinds.items()}

    excerpt_by_id: dict[str, str] = {}
    for vdata in qres.bundle.values():
        if vdata.get("kind") == "sources":
            for s in vdata.get("items", []):
                excerpt_by_id[str(s.get("id") or "")] = str(s.get("text") or "")

    warnings: list[str] = []
    for rk in sres.downgraded:
        warnings.append(f"변경 감지로 `heuristic` 강등됨: `{rk}`")
    for sup in sres.superseded:
        warnings.append(f"대체된 조항/버전: `{sup}`")

    packet = build_answer_packet(
        question=qres.question,
        kb=str(args.kb),
        bundle=qres.bundle,
        ev_by_key=ev_by_key,
        adapter_by_kind=adapter_by_kind,
        excerpt_by_id=excerpt_by_id,
        synced_at=sres.synced_at,
        store_fingerprint=sres.store_fingerprint,
        sync_mode=sres.mode,
        sync_fetched=sres.fetched_sources,
        warnings=warnings,
        unverified_badge=str(cfg["answer"]["unverified_badge"]),
    )
    if fmt == "json":
        print(json.dumps(packet.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(render_answer_markdown(packet), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
