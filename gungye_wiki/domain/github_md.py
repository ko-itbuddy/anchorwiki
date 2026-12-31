"""Pure domain helpers for parsing GitHub targets and formatting unit bodies (no I/O, no regex)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import urlsplit

_CLOSING_KEYWORDS = frozenset({
    "close", "closes", "closed",
    "fix", "fixes", "fixed",
    "resolve", "resolves", "resolved",
})
_UNIT_SEGMENTS = {
    "issues": "issue",
    "pull": "pull",
    "milestone": "milestone",
    "discussions": "discussion",
}


def _has_creds(parsed_netloc: str) -> bool:
    return "@" in parsed_netloc


def _clean_segment(seg: str) -> bool:
    return bool(seg) and seg not in (".", "..") and "/" not in seg and not any(c.isspace() for c in seg)


def _positive_int(raw: str) -> int:
    if not raw.isascii() or not raw.isdigit():
        raise ValueError(f"invalid GitHub numeric id: {raw!r}")
    num = int(raw)
    if num <= 0:
        raise ValueError(f"invalid GitHub numeric id: {raw!r}")
    return num


def _split_repo(raw: str) -> tuple[str, str]:
    owner, slash, repo = raw.strip().strip("/").partition("/")
    if not slash or "/" in repo or not _clean_segment(owner) or not _clean_segment(repo):
        raise ValueError(f"invalid GitHub repository name: {raw!r}")
    return owner, repo.removesuffix(".git")


def parse_github_url(target: str, *, default_repo: str = "") -> dict[str, Any]:
    """Parse a GitHub URL or shorthand (`owner/repo#N`, `#N`) into structured target fields."""
    raw = (target or "").strip()
    if not raw:
        raise ValueError("GitHub target is empty")

    if raw.startswith("#"):
        if not default_repo.strip():
            raise ValueError(f"shorthand target {raw!r} requires a default repository")
        owner, repo = _split_repo(default_repo)
        num = _positive_int(raw[1:])
        return {
            "kind": "issue",
            "host": "github.com",
            "owner": owner,
            "repo": repo,
            "number": num,
            "origin_url": f"https://github.com/{owner}/{repo}/issues/{num}",
        }

    if "://" not in raw:
        repo_part, hash_sep, num_part = raw.partition("#")
        if hash_sep:
            owner, repo = _split_repo(repo_part)
            num = _positive_int(num_part)
            return {
                "kind": "issue",
                "host": "github.com",
                "owner": owner,
                "repo": repo,
                "number": num,
                "origin_url": f"https://github.com/{owner}/{repo}/issues/{num}",
            }
        if "/" in raw and " " not in raw:
            owner, repo = _split_repo(raw)
            return {
                "kind": "repo",
                "host": "github.com",
                "owner": owner,
                "repo": repo,
                "origin_url": f"https://github.com/{owner}/{repo}",
            }
        raise ValueError(f"unrecognized GitHub target: {raw!r}")

    parsed = urlsplit(raw)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"GitHub URL must use http:// or https://: {raw!r}")
    if _has_creds(parsed.netloc):
        raise ValueError("GitHub URL must not contain embedded credentials")
    host = parsed.netloc.lower()
    scheme = parsed.scheme.lower()
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        raise ValueError(f"unrecognized GitHub URL path: {raw!r}")

    if parts[0] in ("users", "orgs") and len(parts) >= 4 and parts[2] == "projects":
        scope = parts[0]
        owner = parts[1]
        if not _clean_segment(owner):
            raise ValueError(f"invalid GitHub project owner: {owner!r}")
        num = _positive_int(parts[3])
        return {
            "kind": "project",
            "scope": scope,
            "host": host,
            "owner": owner,
            "number": num,
            "origin_url": f"{scheme}://{host}/{scope}/{owner}/projects/{num}",
        }

    owner, repo = parts[0], parts[1].removesuffix(".git")
    if not _clean_segment(owner) or not _clean_segment(repo):
        raise ValueError(f"invalid GitHub repository path: {raw!r}")
    if len(parts) == 2:
        return {
            "kind": "repo",
            "host": host,
            "owner": owner,
            "repo": repo,
            "origin_url": f"{scheme}://{host}/{owner}/{repo}",
        }
    if len(parts) >= 4 and parts[2] in _UNIT_SEGMENTS:
        kind = _UNIT_SEGMENTS[parts[2]]
        num = _positive_int(parts[3])
        return {
            "kind": kind,
            "host": host,
            "owner": owner,
            "repo": repo,
            "number": num,
            "origin_url": f"{scheme}://{host}/{owner}/{repo}/{parts[2]}/{num}",
        }
    raise ValueError(f"unrecognized GitHub URL path: {raw!r}")


def is_valid_github_origin_url(url: str) -> bool:
    """True when `url` is a valid credential-free GitHub unit or repository URL."""
    try:
        parsed = parse_github_url(url)
    except ValueError:
        return False
    return url.startswith(("http://", "https://")) and bool(parsed.get("origin_url"))


def _strip_punct(token: str) -> str:
    return token.strip(".,;:!?()[]{}'\"")


def extract_closing_issues(text: str, owner: str, repo: str) -> tuple[str, ...]:
    """Return deduplicated `owner/repo#N` refs preceded by a GitHub closing keyword."""
    tokens = text.replace("\n", " ").replace("\r", " ").split()
    found: list[str] = []
    seen: set[str] = set()
    for prev, cur in zip(tokens, tokens[1:]):
        if _strip_punct(prev).lower() not in _CLOSING_KEYWORDS:
            continue
        ref = _strip_punct(cur)
        repo_part, hash_sep, num_part = ref.partition("#")
        if not hash_sep or not num_part.isascii() or not num_part.isdigit():
            continue
        if int(num_part) <= 0:
            continue
        if not repo_part:
            norm = f"{owner}/{repo}#{int(num_part)}"
        else:
            try:
                ref_owner, ref_repo = _split_repo(repo_part)
            except ValueError:
                continue
            norm = f"{ref_owner}/{ref_repo}#{int(num_part)}"
        if norm not in seen:
            seen.add(norm)
            found.append(norm)
    return tuple(found)


def format_issue_body(
    body: str,
    *,
    state: str,
    labels: Iterable[str],
    milestone: str,
    closing_refs: Iterable[str],
    comments_count: int,
) -> str:
    meta = [f"- state: {state or 'unknown'}"]
    label_list = [x for x in labels if x]
    if label_list:
        meta.append(f"- labels: {', '.join(label_list)}")
    if milestone:
        meta.append(f"- milestone: {milestone}")
    refs = list(closing_refs)
    if refs:
        meta.append(f"- closing_issues: {', '.join(refs)}")
    if comments_count:
        meta.append(f"- comments: {comments_count}")
    return "\n\n".join(part for part in ("\n".join(meta), (body or "").strip()) if part)


def format_pr_body(
    body: str,
    *,
    state: str,
    draft: bool,
    base_ref: str,
    head_ref: str,
    changed_files: int,
    additions: int,
    deletions: int,
    reviews: Iterable[Mapping[str, Any]],
    closing_refs: Iterable[str],
) -> str:
    shown_state = f"{state} (draft)" if draft else state
    meta = [
        f"- state: {shown_state or 'unknown'}",
        f"- branches: {head_ref} -> {base_ref}" if base_ref or head_ref else "",
        f"- changes: {changed_files} file(s), +{additions}/-{deletions}",
    ]
    refs = list(closing_refs)
    if refs:
        meta.append(f"- closing_issues: {', '.join(refs)}")
    review_states = [str(r.get("state") or "").strip() for r in reviews if isinstance(r, Mapping) and r.get("state")]
    if review_states:
        meta.append(f"- reviews: {', '.join(review_states)}")
    return "\n\n".join(part for part in ("\n".join(line for line in meta if line), (body or "").strip()) if part)


def format_milestone_body(
    description: str,
    *,
    state: str,
    due_on: str,
    open_issues: int,
    closed_issues: int,
) -> str:
    meta = [
        f"- state: {state or 'unknown'}",
        f"- due_on: {due_on}" if due_on else "",
        f"- progress: {closed_issues} closed, {open_issues} open",
    ]
    return "\n\n".join(part for part in ("\n".join(line for line in meta if line), (description or "").strip()) if part)


def format_discussion_body(
    body: str,
    *,
    category: str,
    answered: bool,
    comments_count: int,
) -> str:
    meta = [
        f"- category: {category}" if category else "",
        f"- answered: {'yes' if answered else 'no'}",
        f"- comments: {comments_count}" if comments_count else "",
    ]
    return "\n\n".join(part for part in ("\n".join(line for line in meta if line), (body or "").strip()) if part)


def format_project_body(
    description: str,
    *,
    fields: Iterable[str],
    items: Iterable[Mapping[str, Any]],
) -> str:
    meta: list[str] = []
    field_list = [f for f in fields if f]
    if field_list:
        meta.append(f"- fields: {', '.join(field_list)}")
    item_lines = []
    for item in items:
        content = item.get("content") if isinstance(item, Mapping) else None
        if isinstance(content, Mapping):
            title = " ".join(str(content.get("title") or "").split())
            num = content.get("number")
            if title:
                item_lines.append(f"  - #{num} {title}" if num else f"  - {title}")
    if item_lines:
        meta.append("- items:\n" + "\n".join(item_lines))
    return "\n\n".join(part for part in ("\n".join(meta), (description or "").strip()) if part)
