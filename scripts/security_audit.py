"""CLI: uv run scripts/security_audit.py [--include-git-history]

Audits tracked files (and optionally git history: added lines and commit messages) for forbidden sensitive
filenames, live API token patterns, private keys, and accidental internal terms.
Never prints matched token text; a finding in the history names the commit only.

Exit codes:
  0 = clean (zero findings, complete scan)
  1 = policy violation (one or more findings)
  2 = audit execution failure (e.g., git ls-files / git log failed)
  4 = git was not started in this checkout; the message says what to do
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("security_audit")  # before an import that such a Python cannot do

from gungye_wiki.adapters.vcs.git_env import run_git  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from gungye_wiki.domain.model import SourceUnreachableError  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

_FORBIDDEN_FILE_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:^|/)\.env(?!\.example$)", re.IGNORECASE),
    re.compile(r"\.(?:pem|key|p12|jks|keystore)$", re.IGNORECASE),
    re.compile(r"(?:^|/)id_(?:rsa|ed25519)", re.IGNORECASE),
    re.compile(r"(?:^|/)\.(?:netrc|npmrc|pypirc)$", re.IGNORECASE),
    re.compile(r"(?:^|/)[^/]*(?:sec" + r"ret|creden" + r"tial)[^/]*$", re.IGNORECASE),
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


def _commit_messages() -> list[tuple[str, str]] | None:
    """Every commit with its message, or None when one of them could not be read.

    A message may hold any line, so git gives each commit with its size and no mark in the text is looked for."""
    ids = run_git(ROOT, ["log", "--all", "--format=%H"])
    if ids.returncode != 0:
        return None
    done = run_git(ROOT, ["cat-file", "--batch"], input=ids.stdout)
    if done.returncode != 0:
        return None
    messages: list[tuple[str, str]] = []
    rest = io.BytesIO(done.stdout)
    for commit in ids.stdout.decode("ascii").split():
        head = rest.readline().decode("ascii", errors="replace").split()
        if len(head) != 3 or head[:2] != [commit, "commit"]:
            return None
        body = rest.read(int(head[2]))
        if len(body) != int(head[2]):
            return None
        rest.read(1)  # the line end that git puts behind each object
        messages.append((commit, body.partition(b"\n\n")[2].decode("utf-8", errors="ignore")))
    return messages


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit repository files and git history for leaked tokens or markers.")
    parser.add_argument("--include-git-history", action="store_true", help="Also scan the added lines and the message of every commit on every branch")
    args = parser.parse_args(argv)

    try:
        cp = run_git(ROOT, ["ls-files", "-z"])
    except SourceUnreachableError as exc:
        print(f"FAIL security_audit nothing was checked: {exc}", file=sys.stderr)
        return 4
    if cp.returncode != 0:
        err_report = {
            "ok": False,
            "error": f"git ls-files failed (rc={cp.returncode})",
            "files_tracked": 0,
            "files_scanned": 0,
            "files_skipped": 0,
            "commits_scanned": 0,
            "findings": [],
        }
        print(json.dumps(err_report, ensure_ascii=False, indent=2))
        return 2

    tracked = [part.decode("utf-8", errors="replace") for part in cp.stdout.split(b"\0") if part]
    findings: list[dict[str, str]] = []
    markers = _private_marker_res()
    files_scanned = 0
    files_skipped = 0

    for rel in tracked:
        forbidden = False
        for pat in _FORBIDDEN_FILE_RES:
            if pat.search(rel):
                findings.append({"target": rel, "kind": "forbidden_filename"})
                forbidden = True
                break
        if forbidden:
            files_skipped += 1
            continue
        p = ROOT / rel
        if p.is_symlink() or not p.is_file():
            files_skipped += 1
            continue
        if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".ico", ".woff", ".woff2"):
            files_skipped += 1
            continue
        try:
            content = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            files_skipped += 1
            continue
        files_scanned += 1
        _scan_text(rel, content, findings, markers)

    commits_scanned = 0
    if args.include_git_history:
        log_cp = run_git(ROOT, ["log", "--all", "--pretty=format:__COMMIT__%h", "-p", "--cc", "--no-color"])
        messages = _commit_messages() if log_cp.returncode == 0 else None
        if messages is None:
            err_report = {
                "ok": False,
                "error": f"git log --all -p failed (rc={log_cp.returncode})" if log_cp.returncode else "the commit messages could not be read",
                "files_tracked": len(tracked),
                "files_scanned": files_scanned,
                "files_skipped": files_skipped,
                "commits_scanned": 0,
                "findings": findings,
            }
            print(json.dumps(err_report, ensure_ascii=False, indent=2))
            return 2
        cur_commit = "unknown"
        # Only a line feed ends a line of git: a text may hold other characters that Python takes for one.
        for line in log_cp.stdout.decode("utf-8", errors="ignore").split("\n"):
            if line.startswith("__COMMIT__"):
                cur_commit = line.removeprefix("__COMMIT__").strip()
                commits_scanned += 1
                continue
            # In a merge a line has a sign for each parent, and only what differs from all of them is shown.
            if line.lstrip(" ").startswith("+"):
                _scan_text(f"commit:{cur_commit}", line, findings, markers)

        for commit, message in messages:
            _scan_text(f"commit-message:{commit[:12]}", message, findings, markers)

    deduped = list({(f["target"], f["kind"]): f for f in findings}.values())
    ok = len(deduped) == 0
    report = {
        "ok": ok,
        "files_tracked": len(tracked),
        "files_scanned": files_scanned,
        "files_skipped": files_skipped,
        "commits_scanned": commits_scanned,
        "findings": deduped,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
