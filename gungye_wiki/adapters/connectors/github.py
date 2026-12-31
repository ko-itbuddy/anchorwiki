"""GitHub project management connector implementing `ConnectorPort` (`gh` CLI first, token HTTP fallback)."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.cache.image_cache import DesignImageCache
from gungye_wiki.adapters.connectors._http import NotSetUp, ServiceRefused, safe_any_json
from gungye_wiki.adapters.connectors._unit import refuse, written
from gungye_wiki.adapters.system.on_path import on_path
from gungye_wiki.adapters.vcs.trust import shown
from gungye_wiki.domain.design_unit import (
    MAX_UNIT_DIMENSION_PX,
    DesignUnitSpec,
    normalize_keywords,
    resolve_and_validate_origin_url,
    sanitize_unit_slug,
)
from gungye_wiki.domain.github_md import (
    extract_closing_issues,
    format_discussion_body,
    format_issue_body,
    format_milestone_body,
    format_pr_body,
    format_project_body,
    parse_github_url,
)
from gungye_wiki.ports.protocols import BinaryAssetCachePort

GhRunner = Callable[[list[str]], tuple[int, str, str]]
HttpGetJson = Callable[[str, dict[str, str]], Any]
HttpPostJson = Callable[[str, dict[str, str], dict[str, Any]], Any]

_DISCUSSION_QUERY = (
    "query($owner:String!,$repo:String!,$num:Int!){"
    "repository(owner:$owner,name:$repo){"
    "discussion(number:$num){number title body updatedAt url category{name} answer{body} comments{totalCount}}"
    "}}"
)
_PROJECT_QUERY_ORG = (
    "query($owner:String!,$num:Int!){"
    "organization(login:$owner){"
    "projectV2(number:$num){number title shortDescription updatedAt url "
    "fields(first:50){nodes{... on ProjectV2FieldCommon{name}}} "
    "items(first:50){nodes{content{... on Issue{number title}... on PullRequest{number title}}}}}"
    "}}"
)
_PROJECT_QUERY_USER = (
    "query($owner:String!,$num:Int!){"
    "user(login:$owner){"
    "projectV2(number:$num){number title shortDescription updatedAt url "
    "fields(first:50){nodes{... on ProjectV2FieldCommon{name}}} "
    "items(first:50){nodes{content{... on Issue{number title}... on PullRequest{number title}}}}}"
    "}}"
)


def _default_gh_runner(cmd: list[str]) -> tuple[int, str, str]:
    done = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    return done.returncode, done.stdout, done.stderr


def _default_http_post_json(url: str, headers: dict[str, str], payload: dict[str, Any]) -> Any:
    body = json.dumps(payload).encode("utf-8")
    return safe_any_json(url, {**headers, "Content-Type": "application/json"}, body=body)


def _known_host(host: str) -> str:
    """The host to ask. Only github.com, and the one that GH_HOST names on this computer, get a request and with it a token:
    an address says where a thing is, not whom to trust with it."""
    low = (host or "github.com").lower()
    if low in ("github.com", "www.github.com"):
        return "github.com"
    if low == os.environ.get("GH_HOST", "").strip().lower():
        return low
    raise NotSetUp(
        f"the address names the host {shown(low, 100)}, which this computer does not know as a GitHub host. If it is yours, set "
        "GH_HOST to it in a terminal window of your own and run this again"
    )


def _api_base(host: str) -> str:
    low = (host or "github.com").lower()
    if low == "github.com":
        return "https://api.github.com"
    return f"https://{low}/api/v3"


def _graphql_url(host: str) -> str:
    low = (host or "github.com").lower()
    if low == "github.com":
        return "https://api.github.com/graphql"
    return f"https://{low}/api/graphql"


class GitHubConnector:
    kind = "github"
    holds = "GitHub issues, pull requests, milestones, discussions, and projects"
    reader = "1"

    def __init__(
        self,
        *,
        token: str | None = None,
        default_repo: str = "",
        gh_runner: GhRunner | None = None,
        http_get_json: HttpGetJson | None = None,
        http_post_json: HttpPostJson | None = None,
        image_cache: BinaryAssetCachePort | None = None,
        _probe_gh: bool = True,
    ) -> None:
        self._token = token
        self._default_repo = default_repo
        if gh_runner is not None:
            self._gh_runner: GhRunner | None = gh_runner
        elif _probe_gh and (gh_bin := on_path("gh")) is not None:
            full = str(gh_bin)
            self._gh_runner = lambda cmd, b=full: _default_gh_runner([b, *cmd[1:]] if cmd and cmd[0] == "gh" else cmd)
        else:
            self._gh_runner = None
        self._http_get_json = http_get_json or safe_any_json
        self._http_post_json = http_post_json or _default_http_post_json
        self._cache: BinaryAssetCachePort | None = image_cache
        self.left_out: tuple[str, ...] = ()
        self.answer: dict[str, Any] = {}

    def keep_images_in(self, folder: Path) -> None:
        self._cache = DesignImageCache(folder)

    def parse_target(self, target: str) -> dict[str, Any]:
        return parse_github_url(target, default_repo=self._default_repo)

    def _effective_token(self) -> str:
        if self._token is not None:
            return self._token.strip()
        return (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()

    def _headers(self) -> dict[str, str]:
        tok = self._effective_token()
        if not tok:
            raise NotSetUp("GitHub access is not set up: run `gh auth login` or set GITHUB_TOKEN")
        return {
            "Authorization": f"Bearer {tok}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "gungye-wiki-github-connector/1",
        }

    def _rest(self, host: str, path: str) -> Any:
        host = _known_host(host)
        if self._gh_runner is not None:
            cmd = ["gh", "api"]
            if host != "github.com" or os.environ.get("GH_HOST"):  # without it gh asks GH_HOST
                cmd += ["--hostname", host]
            cmd.append(path)
            code, out, err = self._gh_runner(cmd)
            if code != 0:
                raise ServiceRefused(0, f"gh api failed ({code}): {err.strip() or out.strip()}")
            return json.loads(out)
        return self._http_get_json(f"{_api_base(host)}{path}", self._headers())

    def _graphql(self, host: str, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        host = _known_host(host)
        if self._gh_runner is not None:
            cmd = ["gh", "api", "graphql"]
            if host != "github.com" or os.environ.get("GH_HOST"):  # without it gh asks GH_HOST
                cmd += ["--hostname", host]
            cmd += ["-f", f"query={query}"]
            for key, value in variables.items():
                flag = "-F" if isinstance(value, int) else "-f"
                cmd += [flag, f"{key}={value}"]
            code, out, err = self._gh_runner(cmd)
            if code != 0:
                raise ServiceRefused(0, f"gh api graphql failed ({code}): {err.strip() or out.strip()}")
            return dict(json.loads(out))
        return dict(self._http_post_json(_graphql_url(host), self._headers(), {"query": query, "variables": variables}))

    def _fetch(self, target: dict[str, Any]) -> dict[str, Any]:
        kind = str(target["kind"])
        host = str(target.get("host") or "github.com")
        owner = str(target["owner"])
        if kind == "issue":
            repo = str(target["repo"])
            num = int(target["number"])
            return dict(self._rest(host, f"/repos/{owner}/{repo}/issues/{num}"))
        if kind == "pull":
            repo = str(target["repo"])
            num = int(target["number"])
            return dict(self._rest(host, f"/repos/{owner}/{repo}/pulls/{num}"))
        if kind == "milestone":
            repo = str(target["repo"])
            num = int(target["number"])
            return dict(self._rest(host, f"/repos/{owner}/{repo}/milestones/{num}"))
        if kind == "discussion":
            repo = str(target["repo"])
            num = int(target["number"])
            data = self._graphql(host, _DISCUSSION_QUERY, {"owner": owner, "repo": repo, "num": num})
            return dict(((data.get("data") or {}).get("repository") or {}).get("discussion") or {})
        if kind == "project":
            num = int(target["number"])
            scope = str(target.get("scope") or "orgs")
            query = _PROJECT_QUERY_ORG if scope == "orgs" else _PROJECT_QUERY_USER
            root_key = "organization" if scope == "orgs" else "user"
            data = self._graphql(host, query, {"owner": owner, "num": num})
            return dict(((data.get("data") or {}).get(root_key) or {}).get("projectV2") or {})
        raise ValueError(f"unsupported GitHub unit kind: {kind!r}")

    def current_revision(self, target: dict[str, Any]) -> str | None:
        data = self._fetch(target)
        rev = data.get("updated_at") or data.get("updatedAt")
        return str(rev) if rev else None

    def list_units(self, target: dict[str, Any], *, max_px: int = MAX_UNIT_DIMENSION_PX) -> list[dict[str, Any]]:
        kind = str(target["kind"])
        host = str(target.get("host") or "github.com")
        owner = str(target["owner"])
        if kind != "repo":
            rev = self.current_revision(target)
            return [{"unit_kind": kind, "origin_url": str(target.get("origin_url") or ""), "version": rev or "v1"}]
        repo = str(target["repo"])
        units: list[dict[str, Any]] = []
        for item in self._rest(host, f"/repos/{owner}/{repo}/issues?state=all&per_page=50"):
            if isinstance(item, dict) and "pull_request" not in item:
                units.append({
                    "unit_kind": "issue",
                    "number": int(item["number"]),
                    "title": str(item.get("title") or ""),
                    "origin_url": str(item.get("html_url") or ""),
                    "version": str(item.get("updated_at") or "v1"),
                })
        for pr in self._rest(host, f"/repos/{owner}/{repo}/pulls?state=all&per_page=50"):
            if isinstance(pr, dict):
                units.append({
                    "unit_kind": "pull",
                    "number": int(pr["number"]),
                    "title": str(pr.get("title") or ""),
                    "origin_url": str(pr.get("html_url") or ""),
                    "version": str(pr.get("updated_at") or "v1"),
                })
        for ms in self._rest(host, f"/repos/{owner}/{repo}/milestones?state=all&per_page=50"):
            if isinstance(ms, dict):
                units.append({
                    "unit_kind": "milestone",
                    "number": int(ms["number"]),
                    "title": str(ms.get("title") or ""),
                    "origin_url": str(ms.get("html_url") or ""),
                    "version": str(ms.get("updated_at") or "v1"),
                })
        return units

    def _format_unit(
        self, kind: str, host: str, owner: str, repo: str, num: int, data: dict[str, Any],
    ) -> tuple[str, str, dict[str, str], list[str], list[str]]:
        away: list[str] = []
        keywords: list[str] = [kind]
        facts: dict[str, str] = {"kind": kind}
        if kind == "issue":
            title = f"[#{num}] {' '.join(str(data.get('title') or '').split())}"
            labels = [str(lb.get("name") or "") for lb in data.get("labels") or [] if isinstance(lb, dict) and lb.get("name")]
            ms_title = str((data.get("milestone") or {}).get("title") or "")
            raw_body = str(data.get("body") or "")
            closing = extract_closing_issues(raw_body, owner, repo)
            comments_n = int(data.get("comments") or 0)
            body = format_issue_body(raw_body, state=str(data.get("state") or ""), labels=labels, milestone=ms_title, closing_refs=closing, comments_count=comments_n)
            keywords += labels + ([ms_title] if ms_title else [])
            facts["state"] = str(data.get("state") or "")
            if comments_n:
                away.append(f"comments ({comments_n}) not fetched in full")
            return title, body, facts, away, keywords
        if kind == "pull":
            title = f"[PR #{num}] {' '.join(str(data.get('title') or '').split())}"
            reviews_raw = self._rest(host, f"/repos/{owner}/{repo}/pulls/{num}/reviews")
            reviews = [r for r in reviews_raw if isinstance(r, dict)] if isinstance(reviews_raw, list) else []
            raw_body = str(data.get("body") or "")
            closing = extract_closing_issues(raw_body, owner, repo)
            body = format_pr_body(
                raw_body,
                state=str(data.get("state") or ""),
                draft=bool(data.get("draft")),
                base_ref=str((data.get("base") or {}).get("ref") or ""),
                head_ref=str((data.get("head") or {}).get("ref") or ""),
                changed_files=int(data.get("changed_files") or 0),
                additions=int(data.get("additions") or 0),
                deletions=int(data.get("deletions") or 0),
                reviews=reviews,
                closing_refs=closing,
            )
            facts["state"] = str(data.get("state") or "")
            return title, body, facts, away, keywords
        if kind == "milestone":
            title = f"[Milestone {num}] {' '.join(str(data.get('title') or '').split())}"
            body = format_milestone_body(
                str(data.get("description") or ""),
                state=str(data.get("state") or ""),
                due_on=str(data.get("due_on") or ""),
                open_issues=int(data.get("open_issues") or 0),
                closed_issues=int(data.get("closed_issues") or 0),
            )
            facts["state"] = str(data.get("state") or "")
            return title, body, facts, away, keywords
        if kind == "discussion":
            title = f"[Discussion #{num}] {' '.join(str(data.get('title') or '').split())}"
            category = str((data.get("category") or {}).get("name") or "")
            comments_n = int((data.get("comments") or {}).get("totalCount") or 0)
            body = format_discussion_body(
                str(data.get("body") or ""),
                category=category,
                answered=bool(data.get("answer")),
                comments_count=comments_n,
            )
            if category:
                keywords.append(category)
            return title, body, facts, away, keywords
        if kind == "project":
            title = f"[Project {num}] {' '.join(str(data.get('title') or '').split())}"
            fields = [str(f.get("name") or "") for f in (data.get("fields") or {}).get("nodes") or [] if isinstance(f, dict) and f.get("name")]
            items = list((data.get("items") or {}).get("nodes") or [])
            body = format_project_body(str(data.get("shortDescription") or ""), fields=fields, items=items)
            return title, body, facts, away, keywords
        raise ValueError(f"unsupported GitHub unit kind: {kind!r}")

    def sync_unit(
        self,
        target: dict[str, Any],
        *,
        source_name: str,
        source_dir: str,
        unit_id: str = "",
        max_px: int = MAX_UNIT_DIMENSION_PX,
    ) -> DesignUnitSpec:
        kind = str(target["kind"])
        host = str(target.get("host") or "github.com")
        owner = str(target["owner"])
        repo = str(target.get("repo") or "")
        num = int(target.get("number") or 0)
        data = self._fetch(target)
        raw_origin = str(data.get("html_url") or data.get("url") or target.get("origin_url") or "")
        origin_url = resolve_and_validate_origin_url("github", raw_origin)
        version = str(data.get("updated_at") or data.get("updatedAt") or "v1")
        default_uid = f"gh-{owner}-{repo}-{kind}-{num}" if repo else f"gh-{owner}-{kind}-{num}"
        uid = unit_id.strip() or sanitize_unit_slug(default_uid)
        title, body, facts, away, keywords = self._format_unit(kind, host, owner, repo, num, data)
        refuse(source_name, uid, f"{title}\n{body}")
        self.answer = data
        return written(
            self,
            source_dir,
            uid=uid,
            origin_url=origin_url,
            raw_body=body,
            facts=facts,
            left_out=away,
            title=title,
            unit_kind=kind,
            version=version,
            changed_at=version,
            keywords=normalize_keywords(keywords),
        )
