"""Thin CLI driving adapter: uv run scripts/connect.py figma|confluence|jira ...

`login atlassian` signs in to Jira and Confluence in the browser, `logout atlassian` ends that,
`tools atlassian` lists what the server of Atlassian offers to this program."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("connect", packages=True)  # before an import that such a Python cannot do

from kagkit.adapters.connectors._http import NotSetUp, ServiceRefused  # noqa: E402
from kagkit.application.connect_uc import check_remote_unit_status, sync_remote_unit  # noqa: E402
from kagkit.application.unit_uc import resolve_source_dir  # noqa: E402
from kagkit.domain.redaction import RefusedContent  # noqa: E402
from kagkit.domain.design_unit import MAX_UNIT_DIMENSION_PX  # noqa: E402
from kagkit.domain.given_and_stored import Given, adf_texts, compare, figma_texts, storage_texts  # noqa: E402
from kagkit.domain.kinds import known_only  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context, make_atlassian, make_connector, make_sign_in, report_refused  # noqa: E402


def _tell_left_out(connector: str, conn: Any) -> None:
    for what in conn.left_out:
        print(f"WARN connect {connector} not taken: {what}", file=sys.stderr)


_MOST_UNITS = 3


def _texts(connector: str, answer: dict[str, Any]) -> Iterator[Given]:
    if connector == "figma":
        return figma_texts(answer["document"])
    if connector == "jira":
        description = (answer.get("fields") or {}).get("description")
        return iter([(description, "text", False)]) if isinstance(description, str) else adf_texts(description)
    if connector == "github":
        body = answer.get("body") or answer.get("description") or answer.get("shortDescription") or ""
        return iter([(str(body), "text", False)]) if body else iter(())
    return storage_texts(str(((answer.get("body") or {}).get("storage") or {}).get("value") or ""))


def _why(exc: Exception) -> str:
    """Only words of our own: those of another fault could name the unit."""
    if isinstance(exc, RefusedContent):
        return "its text looks like it holds a key, so it would not be stored"
    if isinstance(exc, (ServiceRefused, NotSetUp)):
        return str(exc)
    return "it is larger than --max-px" if "max_px" in str(exc) else f"stopped by {type(exc).__name__}"


def _check(connector: str, conn: Any, addresses: list[str], max_px: int) -> int:
    """Reads up to three units, keeps nothing, and prints numbers and kinds only: no text, title or address."""
    if not 0 < len(addresses) <= _MOST_UNITS:
        print(f"FAIL connect {connector} check needs 1 to {_MOST_UNITS} addresses, one on a line, and got {len(addresses)}", file=sys.stderr)
        return 2
    good = 0
    for number, address in enumerate(addresses, start=1):
        try:
            target = conn.parse_target(address)
        except ValueError:
            print(f"FAIL {connector} {number}: this is not an address the {connector} reader knows")
            continue
        try:
            with tempfile.TemporaryDirectory() as folder:
                conn.keep_images_in(Path(folder) / "images")
                spec = conn.sync_unit(target, source_name="check", source_dir=str(Path(folder) / "units"), max_px=max_px)
            res = compare(_texts(connector, conn.answer), f"{spec.title}\n{spec.body}")
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL {connector} {number}: {_why(exc)}")
            continue
        good += res.ok
        images = int(bool(spec.image_sha256)) + len(spec.extra_images)
        print(f"{'ok' if res.ok else 'FAIL'} {connector} {number}: texts={res.given} stored={res.stored} "
              f"hidden_and_told={res.left_out} missing={len(res.missing)} images={images}")
        if res.missing:
            print("  lost without a word: " + known_only(res.kinds(), "kinds of its own"))
        if conn.left_out:
            print("  told as not taken: " + ", ".join(getattr(what, "without_own_names", what) for what in conn.left_out))
    print(f"{'ok' if good == len(addresses) else 'FAIL'} {connector}: {good} of {len(addresses)} units complete")
    return 0 if good == len(addresses) else 1


ACCOUNT_COMMANDS = ("login", "logout", "tools")


def _account(argv: list[str]) -> int:
    """The commands about the sign-in itself. They print no content, no address of a site and nothing of the sign-in."""
    from kagkit.adapters.connectors.atlassian_mcp import TOOLS, shape_of
    from kagkit.adapters.connectors.atlassian_sign_in import LOGIN, LOGOUT, SCOPES

    parser = argparse.ArgumentParser(description="The sign-in in the browser. Jira and Confluence share one.")
    parser.add_argument("cmd", choices=ACCOUNT_COMMANDS)
    parser.add_argument("service", choices=["atlassian"])
    args = parser.parse_args(argv)
    sign_in = make_sign_in()
    try:
        if args.cmd == "login":
            print("Service: Atlassian (Jira and Confluence), in your browser")
            print(f"Rights:  reading only ({', '.join(scope for scope in SCOPES if scope.startswith('read:'))}), and staying signed in")
            print(f"Undo:    {LOGOUT}\n", flush=True)
            sign_in.login()
            print("ok connect atlassian login signed in, for reading only")
        elif args.cmd == "logout":
            was, told = sign_in.logout()
            if not was:
                print("ok connect atlassian logout nobody was signed in")
            elif told:
                print("ok connect atlassian logout signed out, here and at Atlassian")
            else:
                print("ok connect atlassian logout signed out here")
                print("WARN connect atlassian Atlassian did not confirm it: remove AnchorWiki at https://id.atlassian.com/manage-profile/apps too", file=sys.stderr)
        else:
            offered = {str(tool.get("name")): tool for tool in make_atlassian(sign_in).tools()}
            for name in sorted(TOOLS):
                print(f"{name}({', '.join(shape_of(offered[name]))})" if name in offered else f"{name}: not offered")
            print(f"ok connect atlassian tools used={len(TOOLS & set(offered))} not_used={len(set(offered) - TOOLS)}")
        return 0
    except KeyboardInterrupt:
        print(f"FAIL connect atlassian {args.cmd} stopped. Again: {LOGIN}", file=sys.stderr)
    except (NotSetUp, OSError) as exc:
        print(f"FAIL connect atlassian {args.cmd} {exc}", file=sys.stderr)
    return 1


@closes_snapshots("connect")
def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ACCOUNT_COMMANDS:
        return _account(argv)
    parser = argparse.ArgumentParser(
        description="Sync unit-level image+document bundles with mandatory origin_url from Figma, Confluence, or Jira.",
        epilog="login atlassian signs in to Jira and Confluence in the browser, logout atlassian ends it. list, check, status and sync do not use that sign-in: they need the token.",
    )
    parser.add_argument("connector", choices=["figma", "confluence", "jira", "github"])
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_parse = sub.add_parser("parse-url", help="Parse a Figma, Confluence, or Jira URL/ID.")
    p_parse.add_argument("target", help="URL or identifier")

    p_list = sub.add_parser("list", help="List shallow unit metadata (no full dump).")
    p_list.add_argument("target", help="File/space/issue target")

    p_check = sub.add_parser("check", help="Read up to 3 units, keep nothing, and count what would be missing (numbers only).")
    p_check.add_argument("--from", dest="addresses", default="-", metavar="FILE",
                         help="File with one address on a line (default: standard input)")
    p_check.add_argument("--max-px", type=int, default=MAX_UNIT_DIMENSION_PX, help="Max unit image px")

    p_status = sub.add_parser("status", help="Compare remote revision against local .unit.md.")
    p_status.add_argument("target", help="Remote URL/ID")
    add_kb_option(p_status, reads=True)
    p_status.add_argument("--source", required=True, help="Registered source name")
    p_status.add_argument("--unit-id", required=True, help="Local unit id")

    p_sync = sub.add_parser("sync", help="Fetch one unit's structured spec + image into cache + .unit.md.")
    p_sync.add_argument("target", help="Figma node URL, Confluence page URL/id, or Jira browse URL/key")
    add_kb_option(p_sync)
    p_sync.add_argument("--source", required=True, help="Registered source name")
    p_sync.add_argument("--unit-id", default="", help="Optional unit id override")
    p_sync.add_argument("--max-px", type=int, default=MAX_UNIT_DIMENSION_PX, help="Max unit image px")

    args = parser.parse_args(argv)
    conn = make_connector(args.connector)
    if args.cmd == "check":
        try:
            lines = sys.stdin.read() if args.addresses == "-" else Path(args.addresses).read_text(encoding="utf-8")
        except (OSError, ValueError) as exc:
            print(f"FAIL connect {args.connector} check cannot read the file with the addresses: {type(exc).__name__}", file=sys.stderr)
            return 2
        return _check(args.connector, conn, lines.split(), args.max_px)

    try:
        target = conn.parse_target(args.target)
    except ValueError as exc:
        print(f"FAIL connect {args.connector} {exc}", file=sys.stderr)
        return 2

    if args.cmd == "parse-url":
        print(json.dumps(target, ensure_ascii=False, sort_keys=True))
        return 0

    try:
        if args.cmd == "list":
            units = conn.list_units(target)
            _tell_left_out(args.connector, conn)
            print(json.dumps({"connector": args.connector, "units": units}, ensure_ascii=False, indent=2))
            return 0

        ctx = load_kb_context(args.kb, sources="verify" if args.cmd == "sync" else "read")
        src_dir = resolve_source_dir(ctx.fs, ctx.codec, str(ctx.kb_dir), str(ctx.dump_dir), args.source)

        if args.cmd == "status":
            res = check_remote_unit_status(ctx.fs, conn, target, source_dir=src_dir, unit_id=args.unit_id)
            print(json.dumps(res.data, ensure_ascii=False, sort_keys=True))
            return res.exit_code

        if args.cmd == "sync":
            res = sync_remote_unit(
                conn,
                target,
                source_name=args.source,
                source_dir=src_dir,
                unit_id=args.unit_id,
                max_px=args.max_px,
            )
            _tell_left_out(args.connector, conn)
            print(f"ok connect {args.connector} sync {res.message}")
            return res.exit_code
    except RefusedContent as exc:
        return report_refused([exc.refusal])
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL connect {args.connector} {args.cmd} {exc}", file=sys.stderr)
        return 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
