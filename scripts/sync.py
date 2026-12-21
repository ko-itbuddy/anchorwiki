"""CLI: uv run scripts/sync.py once|watch|schedule|config [--kb DIR] ..."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.sync_uc import sync_kb  # noqa: E402
from kagkit.domain.yaml_config import merge_kag_config, parse_simple_yaml, validate_kag_config  # noqa: E402
from scripts._wiring import load_kb_context, make_evidence_adapters, make_vcs_by_kind  # noqa: E402


def load_effective_yaml(kb_dir: Path) -> dict:
    override: dict = {}
    root_yaml = ROOT / "kag.yaml"
    if root_yaml.is_file():
        override = parse_simple_yaml(root_yaml.read_text(encoding="utf-8"))
    merged = merge_kag_config(override)
    kb_yaml = kb_dir / "kag.yaml"
    if kb_yaml.is_file():
        kb_override = parse_simple_yaml(kb_yaml.read_text(encoding="utf-8"))
        # Merge kb override on top of root yaml
        for k, v in kb_override.items():
            if isinstance(v, dict) and isinstance(merged.get(k), dict):
                merged[k] = {**merged[k], **v}
            else:
                merged[k] = v
    return merged


def _run_once(args: argparse.Namespace) -> int:
    ctx = load_kb_context(args.kb)
    cfg = load_effective_yaml(ctx.kb_dir)
    sync_cfg = cfg["sync"]
    mode = args.mode or sync_cfg["mode"]
    ttl = args.ttl_seconds if args.ttl_seconds is not None else int(sync_cfg["ttl_seconds"])
    res = sync_kb(
        ctx.fs,
        ctx.codec,
        ctx.store,
        ctx.clock,
        ctx.pack,
        make_vcs_by_kind(),
        make_evidence_adapters(ctx.kb_dir),
        kb_dir=str(ctx.kb_dir),
        dump_dir=str(ctx.dump_dir),
        mode=mode,
        ttl_seconds=ttl,
        auto_refresh=bool(sync_cfg["auto_refresh_on_drift"]),
        auto_rebuild=bool(sync_cfg["rebuild_on_drift"]),
    )
    payload = {
        "ok": res.ok,
        "mode": res.mode,
        "fetched_sources": res.fetched_sources,
        "moved": res.moved,
        "downgraded": res.downgraded,
        "superseded": res.superseded,
        "rebuilt": res.rebuilt,
        "store_fingerprint": res.store_fingerprint,
        "synced_at": res.synced_at,
        "errors": res.errors,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return res.exit_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Static zero-AI sync (git hashes, doc revisions, drift checks, SQLite rebuild)."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_once = sub.add_parser("once", help="Run static sync once.")
    p_once.add_argument("--kb", default="kb")
    p_once.add_argument("--mode", default=None, choices=["auto_before_io", "always", "ttl", "periodic", "manual"])
    p_once.add_argument("--ttl-seconds", type=int, default=None)

    p_watch = sub.add_parser("watch", help="Run periodic static sync loop.")
    p_watch.add_argument("--kb", default="kb")
    p_watch.add_argument("--interval", type=int, default=None, help="Interval in seconds")
    p_watch.add_argument("--max-runs", type=int, default=0, help="Stop after N runs (0 = infinite)")

    p_sched = sub.add_parser("schedule", help="Print ready-to-use periodic sync recipes.")
    p_sched.add_argument("--kb", default="kb")
    p_sched.add_argument("--every-minutes", type=int, default=5)

    p_cfg = sub.add_parser("config", help="Validate and print effective merged kag.yaml.")
    p_cfg.add_argument("--kb", default="kb")

    args = parser.parse_args(argv)
    if args.cmd == "config":
        cfg = load_effective_yaml(Path(args.kb).resolve())
        errs = validate_kag_config(cfg)
        if errs:
            for e in errs:
                print(f"FAIL sync config {e}", file=sys.stderr)
            return 1
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "schedule":
        kb_abs = str(Path(args.kb).resolve())
        sec = max(60, args.every_minutes * 60)
        print(
            json.dumps(
                {
                    "herdr_core": f'hc run --bg --name kag-sync --cwd "{ROOT}" uv run scripts/sync.py watch --kb "{kb_abs}" --interval {sec}',
                    "cron": f'*/{args.every_minutes} * * * * cd "{ROOT}" && uv run scripts/sync.py once --kb "{kb_abs}" --mode always',
                    "linux_systemd_user_exec": f'ExecStart=/usr/bin/env uv run --project "{ROOT}" scripts/sync.py once --kb "{kb_abs}" --mode always',
                    "macos_launchd_interval_sec": sec,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.cmd == "once":
        try:
            return _run_once(args)
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL sync once {exc}", file=sys.stderr)
            return 1

    if args.cmd == "watch":
        cfg = load_effective_yaml(Path(args.kb).resolve())
        interval = args.interval if args.interval is not None else int(cfg["sync"]["periodic_interval_seconds"])
        runs = 0
        while True:
            runs += 1
            ns = argparse.Namespace(kb=args.kb, mode="always", ttl_seconds=0)
            rc = _run_once(ns)
            if args.max_runs and runs >= args.max_runs:
                return rc
            time.sleep(max(1, interval))

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
