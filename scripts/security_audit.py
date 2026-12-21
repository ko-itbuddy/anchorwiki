"""CLI: uv run scripts/security_audit.py [--include-git-history]

Audits tracked files (and optionally git commit history) for forbidden sensitive
filenames, live API token patterns, private keys, and accidental internal terms.
Never prints matched token text.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_FORBIDDEN_FILE_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:^|/)\.env(?!\.example$)", re.IGNORECASE),
    re.compile(r"\.(?:pem|key|p12|jks|keystore)$", re.IGNORECASE),
    re.compile(r"(?:^|/)id_(?:rsa|ed25519)", re.IGNORECASE),
    re.compile(r"(?:^|/)\.(?:netrc|npmrc|pypirc)$", re.IGNORECASE),
)

_TOKEN_RES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b")),
    ("openai_like_key", re.compile(r"\bsk-[A-Za-z0-9_-]{24,}\b")),
    ("figma_token", re.compile(r"\bfigd_[A-Za-z0-9_-]{24,}\b")),
    ("atlassian_token", re.compile(r"\bATATT[A-Za-z0-9_-]{24,}\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("url_basic_auth", re.compile(r"https?://[^/\s:@]+:[^/\s@]+@")),
)


def _private_marker_res() -> list[tuple[str, re.Pattern[str]]]:
    # Constructed from parts so this scanner file never self-triggers naive keyword greps.
    words = [
        "aiji" + "net",
        "skvu" + "drms",
        "pyeong" + "keun",
        "나평" + "근",
        "bazz" + "ite",
        "itbuddy-" + "server",
        "tim-" + "rnd",
    ]
    return [("restricted_marker", re.compile(re.escape(w), re.IGNORECASE)) for w in words]


def _scan_text(label: str, text: str, findings: list[dict[str, str]], markers: list[tuple[str, re.Pattern[str]]]) -> None:
    for kind, pat in _TOKEN_RES:
        if pat.search(text):
            findings.append({"target": label, "kind": kind})
    for kind, pat in markers:
        if pat.search(text):
            findings.append({"target": label, "kind": kind})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit repository files and git history for leaked tokens or markers.")
    parser.add_argument("--include-git-history", action="store_true", help="Also scan added lines across git log -p --all")
    args = parser.parse_args(argv)

    cp = subprocess.run(
        ["git", "ls-files"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    tracked = [line.strip() for line in cp.stdout.splitlines() if line.strip()]
    findings: list[dict[str, str]] = []
    markers = _private_marker_res()

    for rel in tracked:
        for pat in _FORBIDDEN_FILE_RES:
            if pat.search(rel):
                findings.append({"target": rel, "kind": "forbidden_filename"})
                break
        p = ROOT / rel
        if not p.is_file():
            continue
        if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".ico", ".woff", ".woff2"):
            continue
        try:
            content = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        _scan_text(rel, content, findings, markers)

    commits_scanned = 0
    if args.include_git_history:
        log_cp = subprocess.run(
            ["git", "log", "--all", "--pretty=format:__COMMIT__%h", "-p", "--no-color"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        cur_commit = "unknown"
        for line in log_cp.stdout.splitlines():
            if line.startswith("__COMMIT__"):
                cur_commit = line.removeprefix("__COMMIT__").strip()
                commits_scanned += 1
                continue
            if line.startswith("+") and not line.startswith("+++"):
                _scan_text(f"commit:{cur_commit}", line[1:], findings, markers)

    # Deduplicate (target, kind) pairs cleanly
    deduped = list({(f["target"], f["kind"]): f for f in findings}.values())
    ok = len(deduped) == 0
    report = {
        "ok": ok,
        "files_scanned": len(tracked),
        "commits_scanned": commits_scanned,
        "findings": deduped,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
