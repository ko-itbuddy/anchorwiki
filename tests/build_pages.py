"""Build Gungye Wiki's GitHub Pages product showcase and user guide site.

Single source of truth: reads README.md and docs/ directly (zero duplicated markdown).
Uses only Python stdlib and `markdown-it-py` (already a project dependency).

CLI: uv run python tests/build_pages.py --out _site
"""

from __future__ import annotations

import argparse
import html
import json
import posixpath
import re
import shutil
import sys
from dataclasses import dataclass, replace
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from markdown_it import MarkdownIt

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from pages_landing import LANDINGS, render_landing  # noqa: E402
from pages_theme import (
    CSS,
    JS_TEMPLATE,
    rel_href,
    render_guide_pager,
    render_shell,
    render_sidebar_nav,
    render_step_bar,
)

ROOT = Path(__file__).resolve().parents[1]
REPO_BLOB_URL = "https://github.com/ko-itbuddy/gungye-wiki/blob/main/"


@dataclass(frozen=True)
class PageSpec:
    src: str
    out: str
    title: str
    lang: str
    section: str
    active_top: str = "guide"


PAGES: tuple[PageSpec, ...] = (
    PageSpec("README.md", "overview.html", "Gungye Wiki 전체 개요", "ko", "소개 · 빠른 시작", "home"),
    PageSpec("docs/i18n/README.en.md", "en/overview.html", "Gungye Wiki Overview", "en", "Start Here", "home"),
    PageSpec("docs/i18n/README.ja.md", "docs/i18n/README.ja.html", "Gungye Wiki (日本語)", "ja", "Overview", "home"),
    PageSpec("docs/i18n/README.zh-CN.md", "docs/i18n/README.zh-CN.html", "Gungye Wiki (简体中文)", "zh-CN", "Overview", "home"),
    PageSpec("docs/i18n/README.es.md", "docs/i18n/README.es.html", "Gungye Wiki (Español)", "es", "Overview", "home"),
    PageSpec("docs/i18n/README.de.md", "docs/i18n/README.de.html", "Gungye Wiki (Deutsch)", "de", "Overview", "home"),
    PageSpec("docs/guide/install.md", "docs/guide/install.html", "설치와 gye 전환", "ko", "소개 · 빠른 시작", "guide"),
    PageSpec("docs/guide/start-a-team-kb.md", "docs/guide/start-a-team-kb.html", "1. 팀 지식 베이스 시작하기", "ko", "따라 하기 안내", "guide"),
    PageSpec("docs/guide/connect-repositories.md", "docs/guide/connect-repositories.html", "2. 저장소를 연결하고 지도 그리기", "ko", "따라 하기 안내", "guide"),
    PageSpec("docs/guide/fill-gaps.md", "docs/guide/fill-gaps.html", "3. 빈 곳 채우기", "ko", "따라 하기 안내", "guide"),
    PageSpec("docs/guide/ask.md", "docs/guide/ask.html", "4. 물어보기", "ko", "따라 하기 안내", "guide"),
    PageSpec("docs/guide/update.md", "docs/guide/update.html", "5. 바뀐 뒤에 맞추기", "ko", "따라 하기 안내", "guide"),
    PageSpec("docs/guide/badges.md", "docs/guide/badges.html", "답에 붙는 표시 읽기", "ko", "더 잘 쓰기", "guide"),
    PageSpec("docs/guide/import-items.md", "docs/guide/import-items.html", "다른 도구의 지식 베이스 옮겨 오기", "ko", "더 잘 쓰기", "guide"),
    PageSpec("docs/guide/link-when-writing.md", "docs/guide/link-when-writing.html", "적을 때 바로 이어 넣기", "ko", "더 잘 쓰기", "guide"),
    PageSpec("docs/guide/one-wiki-or-many.md", "docs/guide/one-wiki-or-many.html", "위키를 프로젝트마다 둘까, 하나로 묶을까", "ko", "더 잘 쓰기", "guide"),
    PageSpec("docs/guide/company-security.md", "docs/guide/company-security.html", "회사 환경·Git 서비스별 보안 설정", "ko", "더 잘 쓰기", "guide"),
    PageSpec("docs/guide/large-files.md", "docs/guide/large-files.html", "대용량 파일·클라우드 저장소 연동", "ko", "더 잘 쓰기", "guide"),
    PageSpec("docs/guide/hooks-and-prompts.md", "docs/guide/hooks-and-prompts.html", "스킬·훅 동작과 실전 프롬프트 가이드", "ko", "더 잘 쓰기", "guide"),
    PageSpec("docs/guide/en/install.md", "docs/guide/en/install.html", "Installation and gye Migration", "en", "Start Here", "guide"),
    PageSpec("docs/guide/en/start-a-team-kb.md", "docs/guide/en/start-a-team-kb.html", "1. Start a team knowledge base", "en", "Guides", "guide"),
    PageSpec("docs/guide/en/connect-repositories.md", "docs/guide/en/connect-repositories.html", "2. Connect repositories and draw the map", "en", "Guides", "guide"),
    PageSpec("docs/guide/en/fill-gaps.md", "docs/guide/en/fill-gaps.html", "3. Fill the gaps", "en", "Guides", "guide"),
    PageSpec("docs/guide/en/ask.md", "docs/guide/en/ask.html", "4. Ask questions", "en", "Guides", "guide"),
    PageSpec("docs/guide/en/update.md", "docs/guide/en/update.html", "5. Catch up after changes", "en", "Guides", "guide"),
    PageSpec("docs/guide/en/badges.md", "docs/guide/en/badges.html", "Read the marks on an answer", "en", "Go Further", "guide"),
    PageSpec("docs/guide/en/import-items.md", "docs/guide/en/import-items.html", "Take over another tool's KB", "en", "Go Further", "guide"),
    PageSpec("docs/guide/en/link-when-writing.md", "docs/guide/en/link-when-writing.html", "Link a row when you write it", "en", "Go Further", "guide"),
    PageSpec("docs/guide/en/one-wiki-or-many.md", "docs/guide/en/one-wiki-or-many.html", "One wiki or many", "en", "Go Further", "guide"),
    PageSpec("docs/guide/en/company-security.md", "docs/guide/en/company-security.html", "Company security settings by Git host", "en", "Go Further", "guide"),
    PageSpec("docs/guide/en/large-files.md", "docs/guide/en/large-files.html", "Large files and cloud storage", "en", "Go Further", "guide"),
    PageSpec("docs/guide/en/hooks-and-prompts.md", "docs/guide/en/hooks-and-prompts.html", "Hooks, skills & prompt guide", "en", "Go Further", "guide"),
    PageSpec("docs/guide/en/work-log.md", "docs/guide/en/work-log.html", "Work log and self-improving lessons", "en", "Go Further", "work"),
    PageSpec("docs/work-log.md", "docs/work-log.html", "작업 일지와 교훈", "ko", "더 잘 쓰기", "work"),
    PageSpec("docs/reference.md", "docs/reference.html", "자세한 설정과 규격", "ko", "원리와 상세 설정", "ref"),
    PageSpec("docs/impact-report-format.md", "docs/impact-report-format.html", "영향 보고서 형식", "ko", "원리와 상세 설정", "ref"),
    PageSpec("docs/design.md", "docs/design.html", "Technical Design", "en", "How It Works & Reference", "ref"),
    PageSpec("docs/architecture.md", "docs/architecture.html", "아키텍처 설명", "ko", "원리와 상세 설정", "ref"),
    PageSpec("docs/grouper.md", "docs/grouper.html", "묶음 계산 (grouper)", "ko", "원리와 상세 설정", "ref"),
    PageSpec("docs/conventions.md", "docs/conventions.html", "외부 자료 규격", "ko", "원리와 상세 설정", "ref"),
    PageSpec("docs/rag-vs-cag-vs-kag.md", "docs/rag-vs-cag-vs-kag.html", "RAG vs CAG vs KAG", "ko", "원리와 상세 설정", "ref"),
    PageSpec("docs/why-peewee.md", "docs/why-peewee.html", "왜 Peewee인가", "ko", "원리와 상세 설정", "ref"),
    PageSpec("CHANGELOG.md", "CHANGELOG.html", "변경 기록 (Changelog)", "ko", "변경 기록", "ref"),
    PageSpec("CONTRIBUTING.md", "CONTRIBUTING.html", "기여 가이드", "ko", "기여", "ref"),
    PageSpec("docs/i18n/CONTRIBUTING.en.md", "docs/i18n/CONTRIBUTING.en.html", "Contributing guide", "en", "Contributing", "ref"),
    PageSpec("docs/contributing/first-contribution.md", "docs/contributing/first-contribution.html", "처음 기여하기", "ko", "기여", "ref"),
    PageSpec("docs/contributing/first-contribution.en.md", "docs/contributing/first-contribution.en.html", "Your first contribution", "en", "Contributing", "ref"),
    PageSpec("docs/contributing/areas.md", "docs/contributing/areas.html", "영역별 담당 파일", "ko", "기여", "ref"),
    PageSpec("docs/tips-for-contributors.md", "docs/tips-for-contributors.html", "기여자 팁", "ko", "기여", "ref"),
    PageSpec("docs/i18n/tips-for-contributors.en.md", "docs/i18n/tips-for-contributors.en.html", "Tips for contributors", "en", "Contributing", "ref"),
    PageSpec("docs/releasing.md", "docs/releasing.html", "새 버전 내기", "ko", "관리자", "ref"),
    PageSpec("SECURITY.md", "SECURITY.html", "보안 문제 알리기", "ko", "보안", "ref"),
)

STATIC_FILES: tuple[str, ...] = (
    "docs/assets/banner.svg",
    "docs/assets/favicon.svg",
    "docs/assets/og-card.svg",
    "docs/assets/logo.svg",
    "docs/diagrams/kag-architecture.html",
)

_SRC_TO_OUT = {p.src: p.out for p in PAGES}
_ASSET_SET = set(STATIC_FILES)
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_SLUG_DROP_RE = re.compile(r"[^\w\s-]", re.UNICODE)


def github_slug(text: str, seen: dict[str, int]) -> str:
    plain = html.unescape(_TAG_RE.sub("", text)).strip().lower()
    plain = _WS_RE.sub("-", _SLUG_DROP_RE.sub("", plain)).strip("-") or "section"
    count = seen.get(plain, 0)
    seen[plain] = count + 1
    return plain if count == 0 else f"{plain}-{count}"


def rewrite_url(raw_url: str, page: PageSpec) -> str:
    url = raw_url.strip()
    if not url or url.startswith("#") or url.startswith("//") or _SCHEME_RE.match(url):
        return raw_url
    parts = urlsplit(url)
    path_part = unquote(parts.path)
    frag = f"#{parts.fragment}" if parts.fragment else ""
    src_dir = posixpath.dirname(page.src)
    joined = posixpath.normpath(posixpath.join(src_dir, path_part)) if src_dir else posixpath.normpath(path_part)
    if joined.startswith("../"):
        return raw_url
    if joined in _SRC_TO_OUT:
        return rel_href(page.out, _SRC_TO_OUT[joined]) + frag
    if joined in _ASSET_SET:
        return rel_href(page.out, joined) + frag
    return f"{REPO_BLOB_URL}{quote(joined.rstrip('/'), safe='/')}{frag}"


def _rewrite_html_attrs(fragment: str, page: PageSpec) -> str:
    def repl(match: re.Match[str]) -> str:
        attr, q, val = match.group(1), match.group(2), match.group(3)
        return f"{attr}={q}{html.escape(rewrite_url(html.unescape(val), page), quote=True)}{q}"

    return re.sub(r'\b(href|src)=(["\'])([^"\']+)\2', repl, fragment)


def render_markdown(md_text: str, page: PageSpec) -> tuple[str, list[tuple[int, str, str]], str]:
    md = MarkdownIt("commonmark", {"html": True, "linkify": False, "typographer": False}).enable("table").enable("strikethrough")
    tokens = md.parse(md_text)
    seen_slugs: dict[str, int] = {}
    toc: list[tuple[int, str, str]] = []
    title_from_h1 = page.title

    for i, tok in enumerate(tokens):
        if tok.type == "heading_open" and tok.tag in ("h1", "h2", "h3", "h4"):
            level = int(tok.tag[1])
            heading_text = tokens[i + 1].content if i + 1 < len(tokens) else ""
            tok.attrSet("id", slug := github_slug(heading_text, seen_slugs))
            if level == 1 and heading_text.strip():
                title_from_h1 = heading_text.strip()
            if level in (2, 3) and heading_text.strip():
                toc.append((level, slug, heading_text.strip()))
        elif tok.type == "inline" and tok.children:
            for child in tok.children:
                if child.type == "link_open" and (href := child.attrGet("href")):
                    child.attrSet("href", rewrite_url(href, page))
                elif child.type == "image" and (src := child.attrGet("src")):
                    child.attrSet("src", rewrite_url(src, page))
                elif child.type == "html_inline":
                    child.content = _rewrite_html_attrs(child.content, page)
        elif tok.type == "html_block":
            tok.content = _rewrite_html_attrs(tok.content, page)

    def render_fence(toks: Any, idx: int, options: Any, env: Any) -> str:
        t = toks[idx]
        info = (t.info or "").strip().split()[0].lower() if (t.info or "").strip() else ""
        if info == "mermaid":
            return f'<pre class="mermaid">{html.escape(t.content)}</pre>\n'
        cls = f' class="language-{html.escape(info, quote=True)}"' if info else ""
        return f'<div class="code-wrap"><button class="copy-btn" type="button">Copy</button><pre><code{cls}>{html.escape(t.content)}</code></pre></div>\n'

    md.renderer.rules["fence"] = render_fence  # type: ignore[assignment]
    body_html = md.renderer.render(tokens, md.options, {})
    plain = _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", body_html))).strip()
    return body_html, toc, f"{title_from_h1} {plain}"[:1800]


def _render_toc(page: PageSpec, toc: list[tuple[int, str, str]]) -> str:
    if not toc:
        return ""
    title = "On this page" if page.lang == "en" else "이 페이지 목차"
    lines = [f'<div class="toc-title">{html.escape(title)}</div>']
    for level, slug, label in toc:
        lines.append(f'<a class="{"lvl-3" if level == 3 else "lvl-2"}" href="#{html.escape(slug, quote=True)}">{html.escape(label)}</a>')
    return "\n".join(lines)


def _render_mobile_toc(page: PageSpec, toc: list[tuple[int, str, str]]) -> str:
    if len(toc) < 3:
        return ""
    title = "On this page" if page.lang == "en" else "이 페이지 목차"
    links = "".join(
        f'<a class="{"lvl-3" if level == 3 else "lvl-2"}" href="#{html.escape(slug, quote=True)}">{html.escape(label)}</a>'
        for level, slug, label in toc
    )
    return f'<details class="mobile-toc"><summary>{html.escape(title)}</summary><div class="mtoc-list">{links}</div></details>'


def _guide_visual_addon(page: PageSpec) -> str:
    if page.out == "docs/guide/ask.html":
        return """<div class="visual-card">
  <h4>답변 구조와 배지 한눈에 보기</h4>
  <div class="anatomy-grid">
    <div class="anatomy-row"><span class="badge badge-tool">1</span><div><strong>핵심 결과:</strong> 근거 사실·관계 경로 건수 요약</div></div>
    <div class="anatomy-row"><span class="badge badge-tool">1a</span><div><strong>물은 이름의 관계:</strong> 직접 이어진 코드·문서·CRUD 표</div></div>
    <div class="anatomy-row"><span class="badge badge-rust">1b</span><div><strong>깨질 수 있는 곳:</strong> 몇 단계 떨어진 화면·API·큐</div></div>
    <div class="anatomy-row"><span class="badge badge-warn">1c</span><div><strong>값이 비면:</strong> <code>테이블.열</code> NULL 흐름·확인 SQL</div></div>
    <div class="anatomy-row"><span class="badge badge-ok">2</span><div><strong>근거 명세표:</strong> 파일·줄 번호·커밋 해시·신뢰도</div></div>
    <div class="anatomy-row"><span class="badge badge-warn">4b</span><div><strong>바뀐 원본:</strong> SHA-256 불일치 시 옛/새 내용 분리</div></div>
  </div>
  <div class="badge-strip">
    <span class="badge badge-ok">[confirmed:human]</span>
    <span class="badge badge-ok">[confirmed:model]</span>
    <span class="badge badge-tool">[tool-checked]</span>
    <span class="badge badge-warn">[heuristic:미확인]</span>
  </div>
</div>"""
    if page.out == "docs/guide/en/ask.html":
        return """<div class="visual-card">
  <h4>Answer Anatomy &amp; Badges at a Glance</h4>
  <div class="anatomy-grid">
    <div class="anatomy-row"><span class="badge badge-tool">1</span><div><strong>Key results:</strong> count of matched facts and edges</div></div>
    <div class="anatomy-row"><span class="badge badge-tool">1a</span><div><strong>Direct relations:</strong> immediate callers, docs, CRUD table</div></div>
    <div class="anatomy-row"><span class="badge badge-rust">1b</span><div><strong>What may break:</strong> multi-hop UI, API, jobs and queues</div></div>
    <div class="anatomy-row"><span class="badge badge-warn">1c</span><div><strong>If empty (NULL):</strong> value flow and DB check SQL</div></div>
    <div class="anatomy-row"><span class="badge badge-ok">2</span><div><strong>Provenance table:</strong> file, lines, commit, badge</div></div>
    <div class="anatomy-row"><span class="badge badge-warn">4b</span><div><strong>Changed originals:</strong> SHA-256 drift shown side by side</div></div>
  </div>
  <div class="badge-strip">
    <span class="badge badge-ok">[confirmed:human]</span>
    <span class="badge badge-ok">[confirmed:model]</span>
    <span class="badge badge-tool">[tool-checked]</span>
    <span class="badge badge-warn">[heuristic:unverified]</span>
  </div>
</div>"""
    if page.out == "docs/guide/en/work-log.html":
        return """<div class="visual-card">
  <h4>Self-Improving Work Log Cycle (<code>gye log</code>)</h4>
  <svg viewBox="0 0 640 90" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Self-improving work log cycle">
    <rect x="4" y="14" width="136" height="60" rx="10" fill="var(--surface)" stroke="#D95D2E" stroke-width="2"/>
    <text x="72" y="38" text-anchor="middle" font-size="11" font-weight="800" fill="#D95D2E">1. Capture</text>
    <text x="72" y="58" text-anchor="middle" font-size="11" font-family="ui-monospace,monospace" fill="var(--text)">gye log learn</text>
    <line x1="140" y1="44" x2="168" y2="44" stroke="#D95D2E" stroke-width="2"/>
    <rect x="168" y="14" width="142" height="60" rx="10" fill="var(--surface)" stroke="#2B7A9B" stroke-width="2"/>
    <text x="239" y="38" text-anchor="middle" font-size="11" font-weight="800" fill="#2B7A9B">2. Verify</text>
    <text x="239" y="58" text-anchor="middle" font-size="11" font-family="ui-monospace,monospace" fill="var(--text)">review / confirm</text>
    <line x1="310" y1="44" x2="338" y2="44" stroke="#2B7A9B" stroke-width="2"/>
    <rect x="338" y="14" width="142" height="60" rx="10" fill="var(--surface)" stroke="#1A7F37" stroke-width="2"/>
    <text x="409" y="38" text-anchor="middle" font-size="11" font-weight="800" fill="#1A7F37">3. 0.5s Recall</text>
    <text x="409" y="58" text-anchor="middle" font-size="11" font-family="ui-monospace,monospace" fill="var(--text)">gye log lessons</text>
    <line x1="480" y1="44" x2="508" y2="44" stroke="#1A7F37" stroke-width="2"/>
    <rect x="508" y="14" width="128" height="60" rx="10" fill="var(--surface)" stroke="#9A6700" stroke-width="2"/>
    <text x="572" y="38" text-anchor="middle" font-size="11" font-weight="800" fill="#9A6700">4. Share</text>
    <text x="572" y="58" text-anchor="middle" font-size="11" font-family="ui-monospace,monospace" fill="var(--text)">gye log share</text>
  </svg>
</div>"""
    if page.out == "docs/work-log.html":
        return """<div class="visual-card">
  <h4>작업 일지·교훈 순환 &amp; 빠른 명령표 (<code>gye log</code>)</h4>
  <svg viewBox="0 0 640 90" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="작업 일지와 교훈 순환도">
    <rect x="4" y="14" width="136" height="60" rx="10" fill="var(--surface)" stroke="#2B7A9B" stroke-width="2"/>
    <text x="72" y="38" text-anchor="middle" font-size="11" font-weight="800" fill="#2B7A9B">1. 적기</text>
    <text x="72" y="58" text-anchor="middle" font-size="11" font-family="ui-monospace,monospace" fill="var(--text)">gye log add</text>
    <line x1="140" y1="44" x2="168" y2="44" stroke="#2B7A9B" stroke-width="2"/>
    <rect x="168" y="14" width="142" height="60" rx="10" fill="var(--surface)" stroke="#D95D2E" stroke-width="2"/>
    <text x="239" y="38" text-anchor="middle" font-size="11" font-weight="800" fill="#D95D2E">2. 교훈 남기기</text>
    <text x="239" y="58" text-anchor="middle" font-size="11" font-family="ui-monospace,monospace" fill="var(--text)">gye log learn</text>
    <line x1="310" y1="44" x2="338" y2="44" stroke="#D95D2E" stroke-width="2"/>
    <rect x="338" y="14" width="142" height="60" rx="10" fill="var(--surface)" stroke="#1A7F37" stroke-width="2"/>
    <text x="409" y="38" text-anchor="middle" font-size="11" font-weight="800" fill="#1A7F37">3. 수정 전 조회</text>
    <text x="409" y="58" text-anchor="middle" font-size="11" font-family="ui-monospace,monospace" fill="var(--text)">gye log lessons</text>
    <line x1="480" y1="44" x2="508" y2="44" stroke="#1A7F37" stroke-width="2"/>
    <rect x="508" y="14" width="128" height="60" rx="10" fill="var(--surface)" stroke="#2B7A9B" stroke-width="2"/>
    <text x="572" y="38" text-anchor="middle" font-size="11" font-weight="800" fill="#2B7A9B">4. 기간·보고서</text>
    <text x="572" y="58" text-anchor="middle" font-size="11" font-family="ui-monospace,monospace" fill="var(--text)">ask / report</text>
  </svg>
  <p class="tab-note">아래 본문의 <code>uv run scripts/log.py ...</code>는 한 줄 설치·플러그인 환경에서 <code>gye log ...</code>와 같습니다. (예: <code>gye log ask --when 7d</code>, <code>gye log report --week this</code>)</p>
</div>"""
    return ""


class _HrefCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, val in attrs:
            if val and ((tag in ("a", "link") and name == "href") or (tag in ("img", "iframe", "script") and name == "src")):
                self.links.append(val)


def verify_internal_links(out_dir: Path, html_paths: list[str]) -> list[str]:
    broken: list[str] = []
    for rel in html_paths:
        html_file = out_dir / rel
        collector = _HrefCollector()
        collector.feed(html_file.read_text(encoding="utf-8"))
        for raw in collector.links:
            if raw.startswith("#") or raw.startswith("//") or _SCHEME_RE.match(raw):
                continue
            path_part = unquote(urlsplit(raw).path)
            if not path_part:
                continue
            if not (html_file.parent / path_part).resolve().is_file():
                broken.append(f"{rel} -> {raw}")
    return broken


def build_site(repo_root: Path, out_dir: Path) -> dict[str, int]:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    assets_dir = out_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    (assets_dir / "site.css").write_text(CSS + "\n", encoding="utf-8")
    (assets_dir / "site.js").write_text(JS_TEMPLATE + "\n", encoding="utf-8")

    for rel in STATIC_FILES:
        src = repo_root / rel
        if not src.is_file():
            raise FileNotFoundError(f"missing static asset: {rel}")
        dst = out_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    search_index: list[dict[str, str]] = []
    html_paths: list[str] = []

    for overview in (page for page in PAGES if page.active_top == "home"):
        lang = overview.lang
        out_rel = LANDINGS[lang]["out"]
        markdown = (repo_root / overview.src).read_text(encoding="utf-8")
        _, start, release = markdown.partition("<!-- release-overview:start -->")
        release, end, _ = release.partition("<!-- release-overview:end -->")
        if not start or not end:
            raise ValueError(f"missing release overview in {overview.src}")
        release_html, _, release_plain = render_markdown(release, replace(overview, out=out_rel))
        page_html, plain = render_landing(lang, release_html)
        title = LANDINGS[lang]["title"]
        section = overview.section
        plain = f"{plain} {release_plain}"
        dst = out_dir / out_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(page_html, encoding="utf-8")
        html_paths.append(out_rel)
        search_index.append({"title": title, "section": section, "url": out_rel, "lang": lang, "text": plain})

    for page in PAGES:
        src_path = repo_root / page.src
        if not src_path.is_file():
            raise FileNotFoundError(f"missing source page: {page.src}")
        body_html, toc, plain = render_markdown(src_path.read_text(encoding="utf-8"), page)
        wrapped_body = (
            f"{render_step_bar(page.out, page.lang)}"
            f"{_render_mobile_toc(page, toc)}"
            f"{_guide_visual_addon(page)}"
            f"{body_html}"
            f"{render_guide_pager(page.out, page.lang)}"
        )
        full_html = render_shell(
            page.out, page.title, page.lang, wrapped_body,
            sidebar_html=render_sidebar_nav(page.out, page.lang), toc_html=_render_toc(page, toc), active_top=page.active_top,
        )
        dst = out_dir / page.out
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(full_html, encoding="utf-8")
        html_paths.append(page.out)
        search_index.append({"title": page.title, "section": page.section, "url": page.out, "lang": page.lang, "text": plain})

    (out_dir / "search-index.json").write_text(json.dumps(search_index, ensure_ascii=False), encoding="utf-8")

    broken = verify_internal_links(out_dir, html_paths)
    if broken:
        raise RuntimeError(f"broken internal links ({len(broken)}):\n" + "\n".join(f"  - {b}" for b in broken[:20]))

    return {"pages": len(html_paths), "assets": len(STATIC_FILES) + 2, "search_entries": len(search_index)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Gungye Wiki GitHub Pages documentation site.")
    parser.add_argument("--out", type=Path, required=True, help="Output folder (e.g. _site)")
    args = parser.parse_args(argv)
    stats = build_site(ROOT, args.out.resolve())
    print(f"ok pages={stats['pages']} assets={stats['assets']} search={stats['search_entries']} out={args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
