"""Design system, navigation trees, responsive CSS, and interactive JS for Gungye Wiki GitHub Pages."""

from __future__ import annotations

import html
import posixpath

REPO_URL = "https://github.com/ko-itbuddy/gungye-wiki"
SITE_URL = "https://ko-itbuddy.github.io/gungye-wiki/"
SITE_TITLE = "궁예위키 · Gungye Wiki"
OG_IMAGE_URL = f"{SITE_URL}docs/assets/og-card.svg"

KO_NAV: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("소개 · 빠른 시작", (
        ("홈 · 제품 소개", "index.html"),
        ("전체 개요 (README)", "overview.html"),
        ("설치와 gye 전환", "docs/guide/install.html"),
    )),
    ("차례대로 따라 하기 (1-5단계)", (
        ("1. 팀 위키 시작·합류", "docs/guide/start-a-team-kb.html"),
        ("2. 저장소 연결·지도 그리기", "docs/guide/connect-repositories.html"),
        ("3. 빈 곳 채우기", "docs/guide/fill-gaps.html"),
        ("4. 물어보기·영향 추적", "docs/guide/ask.html"),
        ("5. 바뀐 뒤 맞추기", "docs/guide/update.html"),
    )),
    ("더 잘 쓰기", (
        ("답에 붙는 표시 (배지)", "docs/guide/badges.html"),
        ("작업 일지와 교훈 (gye log)", "docs/work-log.html"),
        ("프로젝트별 vs 통합 위키", "docs/guide/one-wiki-or-many.html"),
        ("회사·Git 서비스별 보안 설정", "docs/guide/company-security.html"),
        ("대용량 파일 (git-annex·S3·NCP·Drive)", "docs/guide/large-files.html"),
        ("스킬·훅 동작과 프롬프트 가이드", "docs/guide/hooks-and-prompts.html"),
        ("다른 도구에서 옮겨 오기", "docs/guide/import-items.html"),
    )),
    ("원리와 상세 설정", (
        ("RAG vs CAG vs KAG", "docs/rag-vs-cag-vs-kag.html"),
        ("구조와 저장 원리", "docs/architecture.html"),
        ("설계와 기술 규격", "docs/design.html"),
        ("대화형 구조 다이어그램", "docs/diagrams/kag-architecture.html"),
        ("자세한 설정·플러그인·커넥터", "docs/reference.html"),
        ("영향 보고서 형식", "docs/impact-report-format.html"),
        ("묶음 계산 (grouper)", "docs/grouper.html"),
        ("변경 기록 (Changelog)", "CHANGELOG.html"),
        ("릴리스 절차", "docs/releasing.html"),
    )),
)

EN_NAV: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("Start Here", (
        ("Home · Showcase", "en/index.html"),
        ("Overview (README)", "en/overview.html"),
        ("Installation and gye Migration", "docs/guide/en/install.html"),
    )),
    ("Step-by-Step Guide (1–5)", (
        ("1. Start or join a team KB", "docs/guide/en/start-a-team-kb.html"),
        ("2. Connect repos & map", "docs/guide/en/connect-repositories.html"),
        ("3. Fill the gaps", "docs/guide/en/fill-gaps.html"),
        ("4. Ask & trace impact", "docs/guide/en/ask.html"),
        ("5. Catch up after changes", "docs/guide/en/update.html"),
    )),
    ("Go Further", (
        ("Read answer marks (badges)", "docs/guide/en/badges.html"),
        ("Work log & lessons", "docs/guide/en/work-log.html"),
        ("One wiki or many", "docs/guide/en/one-wiki-or-many.html"),
        ("Company security by Git host", "docs/guide/en/company-security.html"),
        ("Large files (git-annex, S3, NCP, Drive)", "docs/guide/en/large-files.html"),
        ("Hooks, skills & prompt guide", "docs/guide/en/hooks-and-prompts.html"),
        ("Import from another tool", "docs/guide/en/import-items.html"),
    )),
    ("How It Works & Reference", (
        ("RAG vs CAG vs KAG (KO)", "docs/rag-vs-cag-vs-kag.html"),
        ("Architecture (KO)", "docs/architecture.html"),
        ("Technical Design", "docs/design.html"),
        ("Interactive diagram (KO)", "docs/diagrams/kag-architecture.html"),
        ("Reference & connectors (KO)", "docs/reference.html"),
        ("Impact report format (KO)", "docs/impact-report-format.html"),
        ("Changelog", "CHANGELOG.html"),
        ("Contributing guide", "docs/i18n/CONTRIBUTING.en.html"),
    )),
)

KO_GUIDE_STEPS: tuple[tuple[str, str, str], ...] = (
    ("1", "팀 위키 시작", "docs/guide/start-a-team-kb.html"),
    ("2", "저장소·지도", "docs/guide/connect-repositories.html"),
    ("3", "빈 곳 채우기", "docs/guide/fill-gaps.html"),
    ("4", "물어보기", "docs/guide/ask.html"),
    ("5", "바뀐 뒤 맞추기", "docs/guide/update.html"),
)

EN_GUIDE_STEPS: tuple[tuple[str, str, str], ...] = (
    ("1", "Start KB", "docs/guide/en/start-a-team-kb.html"),
    ("2", "Repos & Map", "docs/guide/en/connect-repositories.html"),
    ("3", "Fill Gaps", "docs/guide/en/fill-gaps.html"),
    ("4", "Ask & Impact", "docs/guide/en/ask.html"),
    ("5", "Catch Up", "docs/guide/en/update.html"),
)

LANG_LINKS: tuple[tuple[str, str, str], ...] = (
    ("ko", "한국어", "index.html"),
    ("en", "English", "en/index.html"),
    ("ja", "日本語", "ja/index.html"),
    ("zh-CN", "简体中文", "zh-CN/index.html"),
    ("es", "Español", "es/index.html"),
    ("de", "Deutsch", "de/index.html"),
)

# Exact KO <-> EN paired pages for 1-click language switching.
_PAIR_KO_TO_EN: dict[str, str] = {
    "index.html": "en/index.html",
    "overview.html": "en/overview.html",
    "docs/work-log.html": "docs/guide/en/work-log.html",
    "docs/guide/install.html": "docs/guide/en/install.html",
    "docs/guide/start-a-team-kb.html": "docs/guide/en/start-a-team-kb.html",
    "docs/guide/connect-repositories.html": "docs/guide/en/connect-repositories.html",
    "docs/guide/fill-gaps.html": "docs/guide/en/fill-gaps.html",
    "docs/guide/ask.html": "docs/guide/en/ask.html",
    "docs/guide/update.html": "docs/guide/en/update.html",
    "docs/guide/badges.html": "docs/guide/en/badges.html",
    "docs/guide/import-items.html": "docs/guide/en/import-items.html",
    "docs/guide/one-wiki-or-many.html": "docs/guide/en/one-wiki-or-many.html",
    "docs/guide/company-security.html": "docs/guide/en/company-security.html",
    "docs/guide/large-files.html": "docs/guide/en/large-files.html",
    "docs/guide/hooks-and-prompts.html": "docs/guide/en/hooks-and-prompts.html",
    "CONTRIBUTING.html": "docs/i18n/CONTRIBUTING.en.html",
    "docs/contributing/first-contribution.html": "docs/contributing/first-contribution.en.html",
    "docs/tips-for-contributors.html": "docs/i18n/tips-for-contributors.en.html",
}
_PAIR_EN_TO_KO: dict[str, str] = {v: k for k, v in _PAIR_KO_TO_EN.items()}

CSS = """
:root {
  --navy: #16202E;
  --ice: #F3F6FA;
  --teal: #2B7A9B;
  --teal-soft: #E6F2F7;
  --rust: #D95D2E;
  --rust-soft: #FDEEE8;
  --green: #1A7F37;
  --green-soft: #E6F6EA;
  --amber: #9A6700;
  --amber-soft: #FFF5D8;
  --bg: #FFFFFF;
  --bg-alt: #F3F6FA;
  --surface: #FFFFFF;
  --border: #D5DDE6;
  --text: #16202E;
  --muted: #526274;
  --code-bg: #F3F6FA;
  --code-fg: #16202E;
  --shadow: 0 10px 30px rgba(22, 32, 46, 0.08);
  --topbar-h: 58px;
  --sidebar-w: 274px;
  --toc-w: 230px;
}
html[data-theme="dark"] {
  --bg: #0F1620;
  --bg-alt: #16202E;
  --surface: #1A2636;
  --border: #2B3B4F;
  --text: #F0F4F8;
  --muted: #9AB0C6;
  --teal: #58B4D8;
  --teal-soft: #1B3646;
  --rust: #F07B4E;
  --rust-soft: #3D241B;
  --green: #56D364;
  --green-soft: #193524;
  --amber: #E3B341;
  --amber-soft: #3A2E14;
  --code-bg: #111A26;
  --code-fg: #E8EFF6;
  --shadow: 0 14px 36px rgba(0, 0, 0, 0.38);
}
* { box-sizing: border-box; }
html, body { max-width: 100%; overflow-x: hidden; }
html { scroll-behavior: smooth; scroll-padding-top: calc(var(--topbar-h) + 18px); }
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Pretendard Variable", Pretendard, "Noto Sans KR", Helvetica, Arial, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.66;
  font-size: 15px;
}
a { color: var(--teal); text-decoration: none; }
a:hover { text-decoration: underline; }

/* Topbar */
.topbar {
  position: sticky; top: 0; z-index: 40;
  min-height: 58px; width: 100%;
  display: flex; align-items: center; gap: 10px;
  reading-flow: flex-visual;
  padding: 0 18px;
  background: color-mix(in srgb, var(--bg) 94%, transparent);
  backdrop-filter: blur(10px);
  border-bottom: 1px solid var(--border);
}
.menu-btn {
  display: none; align-items: center; justify-content: center;
  width: 34px; height: 34px; flex-shrink: 0;
  border: 1px solid var(--border); background: var(--surface); color: var(--text);
  border-radius: 8px; cursor: pointer; font-size: 16px; line-height: 1; padding: 0;
}
.brand {
  display: inline-flex; align-items: center; gap: 7px;
  font-weight: 800; font-size: 16px; color: var(--text); white-space: nowrap; flex-shrink: 0;
}
.brand:hover { text-decoration: none; }
.brand-icon { width: 24px; height: 24px; flex-shrink: 0; display: block; }
.topbar-links { display: contents; }
.topbar-nav { display: flex; align-items: center; gap: 3px; margin-left: 4px; }
.topbar-nav a {
  color: var(--muted); font-size: 13.5px; font-weight: 600; padding: 6px 8px; border-radius: 7px; white-space: nowrap;
}
.topbar-nav a:hover, .topbar-nav a.active { color: var(--text); background: var(--bg-alt); text-decoration: none; }
.topbar-spacer { order: 1; flex: 1; min-width: 4px; }
.search-trigger {
  order: 1; display: inline-flex; align-items: center; gap: 7px; flex-shrink: 0;
  border: 1px solid var(--border); background: var(--bg-alt); color: var(--muted);
  border-radius: 8px; padding: 6px 12px; cursor: pointer; font-size: 13px; min-width: 165px;
}
.search-trigger:hover { border-color: var(--teal); color: var(--text); }
.search-icon { font-size: 13px; line-height: 1; }
.search-trigger kbd {
  margin-left: auto; font-size: 11px; padding: 1px 5px;
  border: 1px solid var(--border); border-radius: 4px; background: var(--surface);
}
.lang-quick, .lang-select, .theme-btn, .gh-link {
  border: 1px solid var(--border); background: var(--surface); color: var(--text);
  border-radius: 8px; padding: 6px 10px; font-size: 13px; font-weight: 600;
  cursor: pointer; white-space: nowrap; flex-shrink: 0; line-height: 1.2;
}
.lang-quick { order: 1; display: inline-flex; align-items: center; color: var(--teal); }
.lang-quick:hover, .gh-link:hover, .theme-btn:hover { text-decoration: none; border-color: var(--teal); }
.topbar .lang-select { order: 2; }
.theme-btn { order: 3; }
.topbar .gh-link { order: 4; }
.gh-link { display: inline-flex; align-items: center; }
.theme-icon-mobile { display: none; }

/* Layout & Sidebar */
.layout {
  display: grid;
  grid-template-columns: var(--sidebar-w) minmax(0, 1fr) var(--toc-w);
  max-width: 1460px;
  margin: 0 auto;
}
.layout > *, .hero > *, .explorer-grid > *, .compare-grid > *, .role-grid > *, .stack-grid > * { min-width: 0; max-width: 100%; }
.sidebar {
  position: sticky; top: var(--topbar-h); height: calc(100vh - var(--topbar-h));
  overflow-y: auto; padding: 20px 14px 40px; border-right: 1px solid var(--border);
  background: var(--bg);
}
body.is-landing > .sidebar { display: none; }
.sidebar-backdrop {
  display: none; position: fixed; inset: var(--topbar-h) 0 0 0;
  background: rgba(15, 22, 32, 0.5); z-index: 45;
}
.sidebar-backdrop.open { display: block; }
.sidebar-mobile-head {
  display: none; padding: 0 8px 14px; margin-bottom: 14px;
  border-bottom: 1px solid var(--border); gap: 8px; flex-wrap: wrap; align-items: center;
}
.sidebar-mobile-head .lang-select { flex: 1; min-width: 120px; }
.nav-group { margin-bottom: 20px; }
.nav-title { font-size: 11.5px; font-weight: 800; letter-spacing: 0.03em; color: var(--muted); padding: 0 10px 6px; }
.nav-link {
  display: block; padding: 6px 10px; border-radius: 7px; color: var(--text);
  font-size: 13.5px; line-height: 1.4; margin-bottom: 2px;
}
.nav-link:hover { background: var(--bg-alt); text-decoration: none; }
.nav-link.active { background: var(--teal-soft); color: var(--teal); font-weight: 700; }

/* Content */
.content { padding: 30px 44px 72px; min-width: 0; max-width: 900px; overflow-wrap: break-word; }
.content img { max-width: 100%; height: auto; border-radius: 10px; }
.content h1 { font-size: clamp(1.55rem, 3.2vw, 2rem); line-height: 1.25; margin: 0.2em 0 0.6em; border-bottom: 1px solid var(--border); padding-bottom: 0.3em; }
.content h2 { font-size: clamp(1.22rem, 2.4vw, 1.42rem); line-height: 1.3; margin: 1.8em 0 0.55em; border-bottom: 1px solid var(--border); padding-bottom: 0.22em; }
.content h3 { font-size: 1.1rem; margin: 1.4em 0 0.45em; }
.content blockquote {
  margin: 1em 0; padding: 8px 16px; border-left: 4px solid var(--teal); color: var(--muted); background: var(--bg-alt); border-radius: 0 8px 8px 0;
}
.content code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.87em; background: var(--code-bg); color: var(--code-fg);
  padding: 0.14em 0.38em; border-radius: 5px; overflow-wrap: anywhere;
}
html[lang="ko"] { word-break: keep-all; overflow-wrap: break-word; }
.code-wrap { position: relative; margin: 1em 0; max-width: 100%; min-width: 0; }
.code-wrap pre {
  margin: 0; padding: 36px 14px 14px 14px; overflow-x: auto; max-width: 100%;
  background: var(--code-bg); border: 1px solid var(--border); border-radius: 10px; line-height: 1.52;
  -webkit-overflow-scrolling: touch;
}
.code-wrap pre code { background: none; padding: 0; font-size: 12.8px; overflow-wrap: normal; word-break: normal; }
.copy-btn {
  position: absolute; top: 7px; right: 8px; border: 1px solid var(--border);
  background: var(--surface); color: var(--muted); border-radius: 6px; padding: 2px 9px;
  font-size: 11px; font-weight: 700; cursor: pointer; z-index: 2;
}
.copy-btn:hover { border-color: var(--teal); color: var(--text); }
.content table { width: 100%; border-collapse: collapse; margin: 1em 0; display: block; overflow-x: auto; -webkit-overflow-scrolling: touch; }
.content th, .content td { border: 1px solid var(--border); padding: 8px 11px; text-align: left; font-size: 13.8px; }
.content th { background: var(--bg-alt); font-weight: 700; }
pre.mermaid {
  background: var(--bg-alt); border: 1px solid var(--border); border-radius: 10px;
  padding: 14px; overflow-x: auto; max-width: 100%; text-align: center;
}
.toc {
  position: sticky; top: var(--topbar-h); height: calc(100vh - var(--topbar-h));
  overflow-y: auto; padding: 24px 16px; font-size: 13px;
}
.toc-title { font-size: 12px; font-weight: 800; color: var(--muted); margin-bottom: 8px; }
.toc a { display: block; color: var(--muted); padding: 3px 0; line-height: 1.4; }
.toc a.lvl-3 { padding-left: 12px; font-size: 12.5px; }
.toc a:hover { color: var(--teal); text-decoration: none; }

/* Mobile in-page TOC */
details.mobile-toc {
  display: none; margin: 0 0 18px; border: 1px solid var(--border);
  border-radius: 10px; background: var(--bg-alt); padding: 10px 14px;
}
details.mobile-toc summary { font-size: 13px; font-weight: 800; color: var(--text); cursor: pointer; }
details.mobile-toc .mtoc-list { display: flex; flex-direction: column; gap: 4px; margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--border); }
details.mobile-toc a { font-size: 13px; color: var(--muted); padding: 2px 0; }
details.mobile-toc a.lvl-3 { padding-left: 12px; font-size: 12.5px; }

/* Guide Step Progress & Pager */
.step-bar {
  display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px;
  margin: 0 0 22px; padding: 10px; background: var(--bg-alt); border: 1px solid var(--border); border-radius: 12px;
}
.step-item {
  display: flex; align-items: center; gap: 7px; padding: 6px 8px; border-radius: 8px;
  font-size: 12.5px; font-weight: 600; color: var(--muted); text-decoration: none;
}
.step-item:hover { background: var(--surface); color: var(--text); text-decoration: none; }
.step-num {
  width: 22px; height: 22px; border-radius: 999px; display: inline-flex; align-items: center; justify-content: center;
  background: var(--border); color: var(--text); font-size: 11.5px; font-weight: 800; flex-shrink: 0;
}
.step-item.done .step-num { background: var(--teal); color: #fff; }
.step-item.current { background: var(--surface); color: var(--text); box-shadow: 0 1px 4px rgba(0,0,0,0.08); }
.step-item.current .step-num { background: var(--rust); color: #fff; }
.guide-pager {
  margin-top: 44px; padding-top: 20px; border-top: 1px solid var(--border);
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px;
}
.pager-card {
  display: flex; flex-direction: column; gap: 3px; padding: 14px 16px;
  border: 1px solid var(--border); border-radius: 12px; background: var(--surface); color: var(--text);
}
.pager-card:hover { border-color: var(--teal); text-decoration: none; box-shadow: var(--shadow); }
.pager-card.next { text-align: right; }
.pager-label { font-size: 11.5px; font-weight: 700; color: var(--muted); }
.pager-title { font-size: 14.5px; font-weight: 700; color: var(--teal); }

/* Visual Anatomy Cards inside Guides */
.visual-card {
  margin: 18px 0 24px; padding: 18px; border: 1px solid var(--border);
  border-radius: 14px; background: var(--bg-alt); max-width: 100%; overflow: hidden;
}
.visual-card h4 { margin: 0 0 10px; font-size: 13.5px; color: var(--teal); font-weight: 800; }
.visual-card svg { width: 100%; max-width: 100%; height: auto; display: block; }
.anatomy-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-top: 10px; }
.anatomy-row {
  display: flex; align-items: flex-start; gap: 8px; padding: 8px 10px;
  background: var(--surface); border: 1px solid var(--border); border-radius: 9px; font-size: 12.8px; line-height: 1.45;
}
.anatomy-row strong { color: var(--text); }
.badge-strip { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 12px; }

/* Landing Showcase */
.landing-main { max-width: 1160px; margin: 0 auto; padding: 32px 24px 72px; min-width: 0; }
.hero {
  display: grid; grid-template-columns: minmax(0, 1.06fr) minmax(0, 0.94fr); gap: 28px; align-items: center;
  padding: 36px; border-radius: 22px; background: var(--bg-alt);
  border: 2px solid var(--teal); box-shadow: var(--shadow);
}
.hero-badge {
  display: inline-flex; align-items: center; gap: 6px; padding: 4px 12px; border-radius: 999px;
  background: var(--rust-soft); color: var(--rust); font-size: 12px; font-weight: 800; margin-bottom: 14px;
}
.hero h1 { font-size: clamp(1.85rem, 4vw, 2.85rem); line-height: 1.16; margin: 0 0 14px; letter-spacing: -0.025em; }
.hero p.lead { font-size: 1.03rem; color: var(--muted); margin: 0 0 18px; line-height: 1.65; }
.pill-row { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 22px; }
.pill {
  font-size: 12.5px; font-weight: 700; padding: 5px 11px; border-radius: 8px;
  background: var(--surface); border: 1px solid var(--border); color: var(--text);
}
.cta-row { display: flex; flex-wrap: wrap; gap: 10px; }
.btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  padding: 10px 17px; border-radius: 10px; font-weight: 700; font-size: 14px;
  border: 1px solid var(--border); background: var(--surface); color: var(--text);
}
.btn:hover { text-decoration: none; border-color: var(--teal); }
.btn-primary { background: var(--rust); border-color: var(--rust); color: #FFFFFF; }
.btn-primary:hover { filter: brightness(0.95); border-color: var(--rust); }
.btn-teal { background: var(--teal); border-color: var(--teal); color: #FFFFFF; }
.btn-teal:hover { filter: brightness(0.95); border-color: var(--teal); }

.install-box {
  background: var(--surface); border: 1px solid var(--border); border-radius: 16px;
  overflow: hidden; box-shadow: var(--shadow); min-width: 0; max-width: 100%;
}
.tab-bar { display: flex; border-bottom: 1px solid var(--border); background: var(--bg-alt); overflow-x: auto; -webkit-overflow-scrolling: touch; }
.tab-btn {
  flex: 1 0 auto; border: 0; background: transparent; color: var(--muted);
  padding: 11px 13px; font-size: 13px; font-weight: 700; cursor: pointer;
  border-bottom: 2px solid transparent; white-space: nowrap;
}
.tab-btn:hover { color: var(--text); }
.tab-btn.active { color: var(--teal); border-bottom-color: var(--rust); background: var(--surface); }
.tab-panel { display: none; padding: 16px; min-width: 0; }
.tab-panel.active { display: block; }
.tab-note { margin: 10px 0 0; font-size: 12.8px; color: var(--muted); }

.section { margin-top: 56px; }
.section-head { margin-bottom: 20px; }
.section-kicker {
  display: inline-block; font-size: 12px; font-weight: 800; letter-spacing: 0.05em;
  color: var(--rust); text-transform: uppercase; margin-bottom: 6px;
}
.section-head h2 { font-size: clamp(1.38rem, 2.5vw, 1.85rem); margin: 0 0 8px; letter-spacing: -0.02em; }
.section-head p { margin: 0; color: var(--muted); max-width: 72ch; }

.diagram-card {
  background: var(--surface); border: 1px solid var(--border); border-radius: 18px;
  padding: 20px; box-shadow: var(--shadow); max-width: 100%; overflow: hidden;
}
.diagram-card svg { display: block; width: 100%; max-width: 100%; height: auto; }
.only-desktop { display: block; }
.only-mobile { display: none; }
.mflow { flex-direction: column; align-items: stretch; gap: 6px; }
.mflow-step {
  padding: 11px 13px; border-radius: 11px; background: var(--bg-alt);
  border: 1.8px solid var(--teal); display: flex; flex-direction: column; gap: 2px;
}
.mflow-step.rust { border-color: var(--rust); }
.mflow-step.amber { border-color: var(--amber); border-style: dashed; }
.mflow-step.green { border-color: var(--green); }
.mflow-kicker { font-size: 10.5px; font-weight: 800; color: var(--teal); letter-spacing: 0.04em; }
.mflow-step.rust .mflow-kicker { color: var(--rust); }
.mflow-step.amber .mflow-kicker { color: var(--amber); }
.mflow-step.green .mflow-kicker { color: var(--green); }
.mflow-title { font-size: 14px; font-weight: 800; color: var(--text); }
.mflow-meta { font-size: 11.8px; color: var(--muted); font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
.mflow-arrow { text-align: center; font-size: 12px; font-weight: 700; color: var(--muted); line-height: 1.3; }
.mflow-note { margin-top: 8px; padding: 10px 12px; border-radius: 9px; background: var(--surface); border: 1px solid var(--border); font-size: 12.6px; color: var(--muted); }

.drift-strip {
  margin-top: 14px; display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 12px; align-items: center;
  padding: 13px 15px; border-radius: 12px; background: var(--amber-soft); border: 1px solid color-mix(in srgb, var(--amber) 35%, transparent);
  font-size: 13.5px;
}
.badge {
  display: inline-flex; align-items: center; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.2px; font-weight: 700; padding: 2px 7px; border-radius: 6px; white-space: nowrap; width: fit-content;
}
.badge-tool { background: var(--teal-soft); color: var(--teal); }
.badge-ok { background: var(--green-soft); color: var(--green); }
.badge-warn { background: var(--amber-soft); color: var(--amber); }
.badge-rust { background: var(--rust-soft); color: var(--rust); }

.explorer-card {
  background: var(--surface); border: 1px solid var(--border); border-radius: 18px;
  overflow: hidden; box-shadow: var(--shadow); max-width: 100%;
}
.explorer-grid { display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 0.95fr); gap: 20px; align-items: center; }
.explorer-grid svg { width: 100%; max-width: 100%; height: auto; display: block; }
.crud-wrap { overflow-x: auto; max-width: 100%; -webkit-overflow-scrolling: touch; }
.compare-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; }
.compare-card {
  border: 1px solid var(--border); border-radius: 16px; padding: 20px; background: var(--surface);
  display: flex; flex-direction: column; gap: 10px;
}
.compare-card.highlight { border: 2px solid var(--teal); background: var(--bg-alt); box-shadow: var(--shadow); }
.compare-card h3 { margin: 0; font-size: 1.12rem; }
.compare-card ul { margin: 0; padding-left: 18px; font-size: 14px; color: var(--muted); }
.compare-card li { margin-bottom: 5px; }

.compare-matrix-wrap {
  margin-top: 20px; max-width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch;
  border: 1px solid var(--border); border-radius: 16px; background: var(--surface); box-shadow: var(--shadow);
}
.compare-matrix { width: 100%; min-width: 760px; border-collapse: collapse; font-size: 13.5px; line-height: 1.5; }
.compare-matrix th, .compare-matrix td {
  padding: 12px 13px; border-bottom: 1px solid var(--border); border-right: 1px solid var(--border);
  text-align: left; vertical-align: top; color: var(--muted);
}
.compare-matrix th:last-child, .compare-matrix td:last-child { border-right: 0; }
.compare-matrix tbody tr:last-child th, .compare-matrix tbody tr:last-child td { border-bottom: 0; }
.compare-matrix thead th {
  background: var(--bg-alt); color: var(--text); font-weight: 800; font-size: 13px; vertical-align: middle;
}
.compare-matrix thead th small { display: block; font-weight: 600; color: var(--muted); font-size: 11.4px; margin-top: 2px; }
.compare-matrix tbody th { color: var(--text); font-weight: 700; background: var(--bg-alt); width: 155px; }
.compare-matrix .col-aw {
  background: color-mix(in srgb, var(--teal-soft) 68%, var(--surface)); color: var(--text); font-weight: 600;
  border-left: 2px solid var(--teal);
}
.compare-matrix thead th.col-aw {
  background: var(--teal-soft); color: var(--teal); border-top: 0;
}
.compare-matrix thead th.col-aw small { color: var(--text); opacity: 0.85; }
.compare-scroll-hint { display: none; margin: 8px 4px 0; font-size: 12px; color: var(--muted); }
.tradeoff-box {
  margin-top: 16px; padding: 16px 20px; border-radius: 14px;
  border: 1px solid var(--border); background: var(--bg-alt); font-size: 13.5px; line-height: 1.6;
}
.tradeoff-box strong { color: var(--text); }
.tradeoff-box ul { margin: 8px 0 0; padding-left: 18px; color: var(--muted); }
.tradeoff-box li { margin-bottom: 4px; }
@media (max-width: 820px) {
  .compare-scroll-hint { display: block; }
}

.arch-embed-wrap {
  margin-top: 18px; border: 1px solid var(--border); border-radius: 16px; overflow: hidden;
  background: var(--surface); box-shadow: var(--shadow);
}
.arch-frame { display: block; width: 100%; height: auto; aspect-ratio: 1101 / 558; border: 0; }
.arch-mobile-cta { display: none; padding: 20px; text-align: center; background: var(--bg-alt); }
.arch-mobile-cta p { margin: 0 0 12px; font-size: 13.5px; color: var(--muted); }

.role-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; }
.diataxis-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }
@media (max-width: 720px) { .diataxis-grid { grid-template-columns: 1fr; } }
.role-card {
  display: flex; flex-direction: column; gap: 10px; padding: 20px;
  border: 1px solid var(--border); border-radius: 16px; background: var(--surface);
}
.role-card:hover { border-color: var(--teal); box-shadow: var(--shadow); }
.role-card h3 { margin: 0; font-size: 1.06rem; }
.role-card p { margin: 0; font-size: 14px; color: var(--muted); flex: 1; }
.role-links { display: flex; flex-direction: column; gap: 4px; font-size: 13.5px; font-weight: 600; }

.stack-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-top: 18px; }
.stack-card { padding: 15px; border: 1px solid var(--border); border-radius: 14px; background: var(--bg-alt); }
.stack-card h4 { margin: 0 0 6px; font-size: 12.5px; color: var(--teal); text-transform: uppercase; letter-spacing: 0.03em; }
.stack-card p { margin: 0; font-size: 13.2px; color: var(--text); line-height: 1.55; }

.site-footer {
  margin-top: 56px; padding: 24px 18px 36px; border-top: 1px solid var(--border);
  text-align: center; font-size: 13px; color: var(--muted);
}

/* Search Modal */
.modal-backdrop {
  position: fixed; inset: 0; background: rgba(15, 22, 32, 0.55);
  display: none; align-items: flex-start; justify-content: center; padding-top: 10vh; z-index: 60;
}
.modal-backdrop.open { display: flex; }
.search-modal {
  width: min(640px, 92vw); max-height: 74vh; display: flex; flex-direction: column;
  background: var(--surface); border: 1px solid var(--border); border-radius: 14px; overflow: hidden;
  box-shadow: 0 22px 54px rgba(0, 0, 0, 0.3);
}
.search-input {
  width: 100%; border: 0; border-bottom: 1px solid var(--border); padding: 14px 16px;
  font-size: 15px; background: var(--surface); color: var(--text); outline: none;
}
.search-results { overflow-y: auto; padding: 8px; }
.search-item { display: block; padding: 10px 12px; border-radius: 8px; color: var(--text); }
.search-item:hover { background: var(--bg-alt); text-decoration: none; }
.search-item-meta { font-size: 12px; color: var(--muted); }
.search-item-snippet { font-size: 12.5px; color: var(--muted); margin-top: 2px; }
.search-empty { padding: 20px; text-align: center; color: var(--muted); font-size: 14px; }

/* Responsive Breakpoints */
@media (max-width: 1120px) {
  .layout { grid-template-columns: var(--sidebar-w) minmax(0, 1fr); }
  .toc { display: none; }
  details.mobile-toc { display: block; }
  .hero, .explorer-grid { grid-template-columns: minmax(0, 1fr); }
  .stack-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 1040px) {
  .topbar { flex-wrap: wrap; padding: 6px 10px; gap: 4px; }
  .topbar-links {
    display: flex; flex: 1 0 100%; flex-wrap: wrap; align-items: center; gap: 4px; order: 2;
  }
  .topbar-nav { flex: 1 1 auto; flex-wrap: wrap; margin-left: 0; }
  .topbar-nav a { font-size: 12px; padding: 6px; }
  .theme-btn { order: 1; }
  .topbar .lang-select, .topbar .gh-link { font-size: 12px; padding: 6px; }
  .brand { font-size: 15px; gap: 6px; }
  .search-trigger { min-width: 0; width: 34px; height: 34px; padding: 0; justify-content: center; }
  .search-trigger .search-label, .search-trigger kbd { display: none; }
  .lang-quick { padding: 0 8px; height: 34px; font-size: 12px; font-weight: 800; }
  .theme-btn { width: 34px; height: 34px; padding: 0; display: inline-flex; align-items: center; justify-content: center; }
  .theme-label-desktop { display: none; }
  .theme-icon-mobile { display: inline; font-size: 15px; line-height: 1; }
}
@media (max-width: 860px) {
  .menu-btn { display: inline-flex; }
  .layout { grid-template-columns: minmax(0, 1fr); }
  .sidebar, body.is-landing > .sidebar {
    display: block;
    position: fixed; left: 0; top: var(--topbar-h); height: calc(100vh - var(--topbar-h));
    width: min(286px, 84vw); z-index: 50;
    transform: translateX(-105%); transition: transform 0.18s ease;
    box-shadow: 10px 0 28px rgba(0, 0, 0, 0.24);
  }
  .sidebar.open, body.is-landing > .sidebar.open { transform: translateX(0); }
  .sidebar-mobile-head { display: flex; }
  .content { padding: 18px 16px 52px; max-width: 100%; }
  .landing-main { padding: 16px 14px 56px; }
  .hero { padding: 20px 16px; gap: 18px; border-radius: 16px; }
  .cta-row .btn { flex: 1 1 100%; }
  .section { margin-top: 40px; }
  .diagram-card { padding: 14px; border-radius: 14px; }
  .compare-grid, .role-grid, .guide-pager, .anatomy-grid { grid-template-columns: minmax(0, 1fr); }
  .stack-grid { grid-template-columns: minmax(0, 1fr); }
  .drift-strip { grid-template-columns: minmax(0, 1fr); gap: 8px; }
  .step-bar { display: flex; overflow-x: auto; gap: 6px; padding: 8px; -webkit-overflow-scrolling: touch; }
  .step-item { flex: 0 0 auto; white-space: nowrap; font-size: 12px; padding: 5px 8px; }
  .arch-mobile-cta { display: block; }
}
@media (max-width: 720px) {
  .only-desktop { display: none !important; }
  .only-mobile { display: flex !important; }
}
""".strip()

JS_TEMPLATE = """
(function() {
  var root = document.documentElement;
  var topbar = document.querySelector('.topbar');
  if (topbar && typeof ResizeObserver !== 'undefined') {
    new ResizeObserver(function() {
      root.style.setProperty('--topbar-h', topbar.offsetHeight + 'px');
    }).observe(topbar);
  }
  var saved = localStorage.getItem('aw-theme');
  if (saved === 'dark' || saved === 'light') { root.setAttribute('data-theme', saved); }
  else if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) { root.setAttribute('data-theme', 'dark'); }
  var themeBtn = document.getElementById('theme-toggle');
  function syncThemeLabel() {
    var dark = root.getAttribute('data-theme') === 'dark';
    var desk = themeBtn.querySelector('.theme-label-desktop');
    var mob = themeBtn.querySelector('.theme-icon-mobile');
    if (desk) desk.textContent = dark ? 'Light' : 'Dark';
    if (mob) mob.textContent = dark ? '☀' : '☾';
  }
  syncThemeLabel();
  themeBtn.addEventListener('click', function() {
    var next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    localStorage.setItem('aw-theme', next);
    syncThemeLabel();
  });
  document.querySelectorAll('.lang-select').forEach(function(sel) {
    sel.addEventListener('change', function() { if (sel.value) location.href = sel.value; });
  });
  var menuBtn = document.getElementById('menu-btn');
  var sidebar = document.getElementById('sidebar');
  var backdrop = document.getElementById('sidebar-backdrop');
  function setDrawer(open) {
    if (!sidebar) return;
    sidebar.classList.toggle('open', open);
    if (backdrop) backdrop.classList.toggle('open', open);
  }
  if (menuBtn && sidebar) {
    menuBtn.addEventListener('click', function() { setDrawer(!sidebar.classList.contains('open')); });
  }
  if (backdrop) {
    backdrop.addEventListener('click', function() { setDrawer(false); });
  }
  if (sidebar) {
    sidebar.querySelectorAll('a').forEach(function(a) {
      a.addEventListener('click', function() { setDrawer(false); });
    });
  }
  document.querySelectorAll('[data-tab-group]').forEach(function(group) {
    var btns = group.querySelectorAll('.tab-btn');
    var panels = group.querySelectorAll('.tab-panel');
    btns.forEach(function(btn) {
      btn.addEventListener('click', function() {
        var target = btn.getAttribute('data-tab');
        btns.forEach(function(b) { b.classList.toggle('active', b === btn); });
        panels.forEach(function(p) { p.classList.toggle('active', p.getAttribute('data-panel') === target); });
      });
    });
  });
  document.querySelectorAll('.copy-btn').forEach(function(btn) {
    btn.addEventListener('click', function() {
      var code = btn.parentElement.querySelector('code');
      if (!code || !navigator.clipboard) return;
      navigator.clipboard.writeText(code.textContent).then(function() {
        btn.textContent = 'Copied';
        setTimeout(function() { btn.textContent = 'Copy'; }, 1200);
      });
    });
  });
  var modal = document.getElementById('search-modal-backdrop');
  var input = document.getElementById('search-input');
  var results = document.getElementById('search-results');
  var trigger = document.getElementById('search-trigger');
  var base = root.getAttribute('data-base') || '';
  var indexData = null;
  function loadIndex() {
    if (indexData) return Promise.resolve(indexData);
    return fetch(base + 'search-index.json').then(function(r) { return r.json(); }).then(function(d) { indexData = d; return d; });
  }
  function openSearch() { modal.classList.add('open'); input.focus(); loadIndex().then(renderResults); }
  function closeSearch() { modal.classList.remove('open'); }
  function renderResults() {
    if (!indexData) return;
    var q = (input.value || '').trim().toLowerCase();
    var terms = q ? q.split(/\\s+/) : [];
    var hits = indexData.filter(function(item) {
      if (!terms.length) return true;
      var hay = (item.title + ' ' + item.section + ' ' + item.text).toLowerCase();
      return terms.every(function(t) { return hay.indexOf(t) !== -1; });
    }).slice(0, 20);
    results.innerHTML = '';
    if (!hits.length) {
      results.innerHTML = '<div class="search-empty">검색 결과가 없습니다. / No results found.</div>';
      return;
    }
    hits.forEach(function(item) {
      var a = document.createElement('a');
      a.className = 'search-item';
      a.href = base + item.url;
      var title = document.createElement('div');
      title.innerHTML = '<strong></strong>';
      title.firstChild.textContent = item.title;
      var meta = document.createElement('div');
      meta.className = 'search-item-meta';
      meta.textContent = item.section + ' · ' + item.lang.toUpperCase();
      var snip = document.createElement('div');
      snip.className = 'search-item-snippet';
      snip.textContent = (item.text || '').slice(0, 120);
      a.appendChild(title);
      a.appendChild(meta);
      if (q) a.appendChild(snip);
      results.appendChild(a);
    });
  }
  trigger.addEventListener('click', openSearch);
  modal.addEventListener('click', function(e) { if (e.target === modal) closeSearch(); });
  input.addEventListener('input', renderResults);
  document.addEventListener('keydown', function(e) {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openSearch(); }
    else if (e.key === '/' && !['INPUT', 'TEXTAREA', 'SELECT'].includes((document.activeElement || {}).tagName)) { e.preventDefault(); openSearch(); }
    else if (e.key === 'Escape') { closeSearch(); setDrawer(false); }
  });
})();
""".strip()

MERMAID_SCRIPT = """
<script type="module">
  if (document.querySelector('pre.mermaid')) {
    import('https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs').then(({ default: mermaid }) => {
      const dark = document.documentElement.getAttribute('data-theme') === 'dark';
      mermaid.initialize({ startOnLoad: true, theme: dark ? 'dark' : 'default' });
    }).catch(() => {});
  }
</script>
""".strip()


def rel_href(from_out: str, target_out: str) -> str:
    from_dir = posixpath.dirname(from_out) or "."
    return posixpath.relpath(target_out, start=from_dir)


def base_prefix(out_path: str) -> str:
    return "../" * out_path.count("/")


def _quick_lang_pair(out_path: str, lang: str) -> tuple[str, str]:
    if lang == "ko":
        return "EN", _PAIR_KO_TO_EN.get(out_path, "en/index.html")
    if lang == "en":
        return "KO", _PAIR_EN_TO_KO.get(out_path, "index.html")
    return "EN", "en/index.html"


def render_sidebar_nav(out_path: str, lang: str) -> str:
    if lang == "ko":
        nav = KO_NAV
    else:
        home_out = f"{lang}/index.html"
        readme_out = "en/overview.html" if lang == "en" else f"docs/i18n/README.{lang}.html"
        nav = tuple(
            (
                group_title,
                tuple(
                    (
                        lbl,
                        home_out if tgt == "en/index.html" else (readme_out if tgt == "en/overview.html" else tgt),
                    )
                    for lbl, tgt in items
                ),
            )
            for group_title, items in EN_NAV
        )
    lang_opts = "".join(
        f'<option value="{html.escape(rel_href(out_path, target), quote=True)}"'
        f'{" selected" if code == lang else ""}>{html.escape(label)}</option>'
        for code, label, target in LANG_LINKS
    )
    chunks: list[str] = [
        '<div class="sidebar-mobile-head">'
        f'<select class="lang-select" aria-label="Language">{lang_opts}</select>'
        f'<a class="gh-link" href="{REPO_URL}" target="_blank" rel="noopener noreferrer">GitHub ↗</a>'
        '</div>'
    ]
    for group_title, items in nav:
        chunks.append(f'<div class="nav-group"><div class="nav-title">{html.escape(group_title)}</div>')
        for label, target_out in items:
            cls = "nav-link active" if target_out == out_path else "nav-link"
            chunks.append(f'<a class="{cls}" href="{html.escape(rel_href(out_path, target_out), quote=True)}">{html.escape(label)}</a>')
        chunks.append("</div>")
    return "\n".join(chunks)


def render_step_bar(out_path: str, lang: str) -> str:
    steps = EN_GUIDE_STEPS if lang == "en" else KO_GUIDE_STEPS
    idx = next((i for i, (_, _, path) in enumerate(steps) if path == out_path), None)
    if idx is None:
        return ""
    items = []
    for i, (num, label, target) in enumerate(steps):
        state = "done" if i < idx else ("current" if i == idx else "")
        href = html.escape(rel_href(out_path, target), quote=True)
        items.append(
            f'<a class="step-item {state}" href="{href}">'
            f'<span class="step-num">{num}</span><span>{html.escape(label)}</span></a>'
        )
    return f'<nav class="step-bar" aria-label="Guide steps">{"".join(items)}</nav>'


def render_guide_pager(out_path: str, lang: str) -> str:
    steps = EN_GUIDE_STEPS if lang == "en" else KO_GUIDE_STEPS
    idx = next((i for i, (_, _, path) in enumerate(steps) if path == out_path), None)
    if idx is None:
        return ""
    prev_html, next_html = "<div></div>", "<div></div>"
    if idx > 0:
        num, label, target = steps[idx - 1]
        lbl = "← Previous" if lang == "en" else "← 이전 단계"
        prev_html = (
            f'<a class="pager-card prev" href="{html.escape(rel_href(out_path, target), quote=True)}">'
            f'<span class="pager-label">{lbl}</span><span class="pager-title">{num}. {html.escape(label)}</span></a>'
        )
    if idx < len(steps) - 1:
        num, label, target = steps[idx + 1]
        lbl = "Next →" if lang == "en" else "다음 단계 →"
        next_html = (
            f'<a class="pager-card next" href="{html.escape(rel_href(out_path, target), quote=True)}">'
            f'<span class="pager-label">{lbl}</span><span class="pager-title">{num}. {html.escape(label)}</span></a>'
        )
    return f'<nav class="guide-pager" aria-label="Step navigation">{prev_html}{next_html}</nav>'


def render_topbar(out_path: str, lang: str, *, active_top: str = "") -> str:
    home_out = "index.html" if lang == "ko" else f"{lang}/index.html"
    guide_out = "docs/guide/start-a-team-kb.html" if lang == "ko" else "docs/guide/en/start-a-team-kb.html"
    lang_opts = "".join(
        f'<option value="{html.escape(rel_href(out_path, target), quote=True)}"'
        f'{" selected" if code == lang else ""}>{html.escape(label)}</option>'
        for code, label, target in LANG_LINKS
    )
    quick_label, quick_target = _quick_lang_pair(out_path, lang)
    logo_href = html.escape(rel_href(out_path, "docs/assets/logo.svg"), quote=True)
    if lang == "ko":
        nav_items = (
            ("소개", home_out, "home"),
            ("안내서", guide_out, "guide"),
            ("작업 일지", "docs/work-log.html", "work"),
            ("상세 규격", "docs/reference.html", "ref"),
        )
        search_label = "문서 검색..."
    else:
        nav_items = (
            ("Home", home_out, "home"),
            ("Guides", guide_out, "guide"),
            ("Work Log", "docs/guide/en/work-log.html", "work"),
            ("Reference (KO)", "docs/reference.html", "ref"),
        )
        search_label = "Search docs..."
    top_links = "".join(
        f'<a class="{"active" if key == active_top else ""}" href="{html.escape(rel_href(out_path, tgt), quote=True)}">{html.escape(lbl)}</a>'
        for lbl, tgt, key in nav_items
    )
    return (
        '<header class="topbar">'
        '<button class="menu-btn" id="menu-btn" type="button" aria-label="Menu">☰</button>'
        f'<a class="brand" href="{html.escape(rel_href(out_path, home_out), quote=True)}">'
        f'<img class="brand-icon" src="{logo_href}" width="24" height="24" alt=""><span>{SITE_TITLE}</span></a>'
        '<div class="topbar-spacer"></div>'
        f'<button class="search-trigger" id="search-trigger" type="button" aria-label="{html.escape(search_label, quote=True)}">'
        f'<span class="search-icon" aria-hidden="true">⌕</span><span class="search-label">{html.escape(search_label)}</span><kbd>/</kbd></button>'
        f'<a class="lang-quick" href="{html.escape(rel_href(out_path, quick_target), quote=True)}" aria-label="Switch language">{quick_label}</a>'
        '<button class="theme-btn" id="theme-toggle" type="button" aria-label="Toggle theme">'
        '<span class="theme-label-desktop">Dark</span><span class="theme-icon-mobile" aria-hidden="true">☾</span></button>'
        '<div class="topbar-links">'
        f'<nav class="topbar-nav" aria-label="Primary">{top_links}</nav>'
        f'<select class="lang-select" aria-label="Language">{lang_opts}</select>'
        f'<a class="gh-link" href="{REPO_URL}" target="_blank" rel="noopener noreferrer">GitHub</a>'
        '</div>'
        '</header>'
    )


def render_shell(
    out_path: str,
    title: str,
    lang: str,
    main_html: str,
    *,
    is_landing: bool = False,
    sidebar_html: str = "",
    toc_html: str = "",
    active_top: str = "",
) -> str:
    base = base_prefix(out_path)
    favicon_href = html.escape(rel_href(out_path, "docs/assets/favicon.svg"), quote=True)
    search_label = "Search docs..." if lang == "en" else "문서 검색..."
    desc = "Every answer, pinned to its source. Zero vector DB, zero API key local KAG knowledge base."
    body_cls = ' class="is-landing"' if is_landing else ""
    nav_html = sidebar_html or render_sidebar_nav(out_path, lang)
    if is_landing:
        body_inner = (
            f'<nav class="sidebar" id="sidebar" aria-label="Navigation">{nav_html}</nav>'
            f'<div class="landing-main">{main_html}</div>'
        )
    else:
        body_inner = (
            f'<div class="layout">'
            f'<nav class="sidebar" id="sidebar" aria-label="Navigation">{nav_html}</nav>'
            f'<main class="content">{main_html}</main>'
            f'<aside class="toc" aria-label="Table of contents">{toc_html}</aside>'
            f'</div>'
        )
    return f"""<!doctype html>
<html lang="{html.escape(lang, quote=True)}" data-base="{html.escape(base, quote=True)}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)} · {SITE_TITLE}</title>
  <meta name="description" content="{html.escape(desc, quote=True)}">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{html.escape(title, quote=True)} · {SITE_TITLE}">
  <meta property="og:description" content="{html.escape(desc, quote=True)}">
  <meta property="og:image" content="{OG_IMAGE_URL}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:image" content="{OG_IMAGE_URL}">
  <link rel="icon" type="image/svg+xml" href="{favicon_href}">
  <link rel="stylesheet" href="{html.escape(base, quote=True)}assets/site.css">
</head>
<body{body_cls}>
  {render_topbar(out_path, lang, active_top=active_top)}
  <div class="sidebar-backdrop" id="sidebar-backdrop"></div>
  {body_inner}
  <footer class="site-footer">
    Gungye Wiki · Elastic License 2.0 · <a href="{REPO_URL}" target="_blank" rel="noopener noreferrer">github.com/ko-itbuddy/gungye-wiki</a>
  </footer>
  <div class="modal-backdrop" id="search-modal-backdrop" role="dialog" aria-modal="true" aria-label="Search">
    <div class="search-modal">
      <input class="search-input" id="search-input" type="search" placeholder="{html.escape(search_label, quote=True)}" autocomplete="off">
      <div class="search-results" id="search-results"></div>
    </div>
  </div>
  <script src="{html.escape(base, quote=True)}assets/site.js"></script>
  {MERMAID_SCRIPT}
</body>
</html>
"""
