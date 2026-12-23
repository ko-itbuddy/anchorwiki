"""CLI: uv run scripts/add_source.py NAME LOCATION --kind KIND [--branch main] [--kb DIR]"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.domain.disclosure import PEER_EVIDENCE, PEER_KIND  # noqa: E402
from kagkit.adapters.vcs.trust import in_powershell, may_read, outside_fact, quoted, remember  # noqa: E402
from kagkit.application.gateway import record_row  # noqa: E402
from scripts._wiring import closes_snapshots, load_kb_context  # noqa: E402

# An address of a repository or page: https://host/x, ssh://host/x, git@host:x. Not a drive (C:/x).
_ADDRESS = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+://|[^/\\\s]+@[^/\\\s]+:")
_READ_FROM_A_FOLDER = ("code", "doc")


@closes_snapshots("add_source")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Register a source in the KB.")
    parser.add_argument("name", help="Source identifier")
    parser.add_argument("location", help="Path of a local folder (relative to kb dir or absolute); a code source is a clone. Web page snapshots take a URL")
    parser.add_argument("--kind", required=True, help="Evidence kind allowed by the pack")
    parser.add_argument("--branch", default=None, help="Main branch name for git sources")
    parser.add_argument("--settings", default="{}", help="Optional JSON settings object")
    parser.add_argument("--kb", default="kb", help="KB directory")
    args = parser.parse_args(argv)

    try:
        ctx = load_kb_context(args.kb, sources="skip")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL add_source {exc}", file=sys.stderr)
        return 1

    if args.name.lower().startswith("kb."):
        print("FAIL add_source names that begin with kb. are kept for other knowledge bases; choose another name", file=sys.stderr)
        return 1

    if args.kind not in ctx.pack.evidence_kinds or args.kind in (PEER_KIND, PEER_EVIDENCE):  # those are for link.py
        print(
            f"FAIL add_source kind {args.kind!r} not allowed by pack {ctx.pack.name!r}",
            file=sys.stderr,
        )
        return 1

    if ctx.pack.evidence_kinds[args.kind].adapter in _READ_FROM_A_FOLDER and _ADDRESS.match(args.location.strip(" '\"")):
        # The address is not repeated: it can hold a token.
        print(
            f"FAIL add_source {args.name!r}: a {args.kind} source is read from a folder on this machine, not from an address. "
            f"Clone it and name the clone{in_powershell(args.name, args.kb)}:\n  git clone <address> <folder>\n"
            f"  uv run scripts/add_source.py {quoted(args.name)} <folder> --kind {args.kind} --kb {quoted(args.kb)}\n"
            f"A relative <folder> in the second command starts at the KB folder.",
            file=sys.stderr,
        )
        return 1

    if not args.location.startswith(("http://", "https://")):
        resolved = Path(ctx.fs.resolve_path(str(ctx.kb_dir), args.location))
        if not resolved.exists():
            # Not repeated when it could be an address: that can hold a token.
            named = "" if any(mark in args.location for mark in ("@", ":/", "?")) else f": {args.location}"
            print(f"FAIL add_source {args.name!r}: no such folder or file{named}", file=sys.stderr)
            return 1

    try:
        settings_obj = json.loads(args.settings)
    except ValueError as exc:
        print(f"FAIL add_source invalid --settings JSON: {exc}", file=sys.stderr)
        return 2

    row = {
        "name": args.name,
        "kind": args.kind,
        "location": args.location.replace("\\", "/"),
        "main_branch": args.branch,
        "settings_json": json.dumps(settings_obj, ensure_ascii=False, sort_keys=True),
    }
    res = record_row(ctx.codec, str(ctx.dump_dir), ctx.pack, "source", row)
    if not res.ok:
        print(f"FAIL add_source {res.error}", file=sys.stderr)
        return 1
    if not args.location.startswith(("http://", "https://")) and not may_read(ctx.kb_dir, resolved):
        remember(resolved, outside_fact(ctx.kb_dir))  # named here by the user, not by a KB they received
    print(f"ok add_source {args.name} kind={args.kind} location={row['location']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
