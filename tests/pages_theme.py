"""Design system, navigation trees, CSS, and interactive JS for AnchorWiki GitHub Pages."""

from __future__ import annotations

import html
import posixpath

REPO_URL = "https://github.com/ko-itbuddy/anchorwiki"
SITE_TITLE = "AnchorWiki"

# User-first Korean navigation (keeps internal maintainer guides out of the main sidebar).
KO_NAV: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("소개 · 빠른 시작", (
        ("홈 · 제품 소개", "index.html"),
        ("전체 개요 (README)", "overview.html"),
        ("한 줄로 설치하기", "docs/guide/install.html"),
    )),
    ("차례대로 따라 하기 (1~5단계)", (
        ("1. 팀 위키 시작·합류", "docs/guide/start-a-team-kb.html"),
        ("2. 저장소 연결·지도 그리기", "docs/guide/connect-repositories.html"),
        ("3. 빈 곳 채우기", "docs/guide/fill-gaps.html"),
        ("4. 물어보기·영향 추적", "docs/guide/ask.html"),
        ("5. 바뀐 뒤 맞추기", "docs/guide/update.html"),
    )),
    ("더 잘 쓰기", (
        ("답에 붙는 표시 (배지)", "docs/guide/badges.html"),
        ("작업 일지와 교훈 (anc log)", "docs/work-log.html"),
        ("프로젝트별 vs 통합 위키", "docs/guide/one-wiki-or-many.html"),
        ("다른 도구에서 옮겨 오기", "docs/guide/import-items.html"),
    )),
    ("원리와 상세 설정", (
        ("RAG vs CAG vs KAG", "docs/rag-vs-cag-vs-kag.html"),
        ("구조와 저장 원리", "docs/architecture.html"),
        ("대화형 구조 다이어그램", "docs/diagrams/kag-architecture.html"),
        ("자세한 설정·플러그인·커넥터", "docs/reference.html"),
        ("묶음 계산 (grouper)", "docs/grouper.html"),
        ("변경 기록 (Changelog)", "CHANGELOG.html"),
    )),
)

EN_NAV: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("Start Here", (
        ("Home · Showcase", "en/index.html"),
        ("Overview (README)", "en/overview.html"),
        ("Install with one line", "docs/guide/en/install.html"),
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
        ("Work log & lessons (KO)", "docs/work-log.html"),
        ("One wiki or many", "docs/guide/en/one-wiki-or-many.html"),
        ("Import from another tool", "docs/guide/en/import-items.html"),
    )),
    ("How It Works & Reference", (
        ("RAG vs CAG vs KAG (KO)", "docs/rag-vs-cag-vs-kag.html"),
        ("Architecture (KO)", "docs/architecture.html"),
        ("Interactive diagram", "docs/diagrams/kag-architecture.html"),
        ("Reference & connectors (KO)", "docs/reference.html"),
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
    ("ja", "日本語", "docs/i18n/README.ja.html"),
    ("zh-CN", "简体中文", "docs/i18n/README.zh-CN.html"),
    ("es", "Español", "docs/i18n/README.es.html"),
    ("de", "Deutsch", "docs/i18n/README.de.html"),
)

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
  --topbar-h: 60px;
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
.topbar {
  position: sticky; top: 0; z-index: 40;
  height: var(--topbar-h);
  display: flex; align-items: center; gap: 12px;
  padding: 0 20px;
  background: color-mix(in srgb, var(--bg) 92%, transparent);
  backdrop-filter: blur(10px);
  border-bottom: 1px solid var(--border);
}
.menu-btn {
  display: none; border: 1px solid var(--border); background: var(--surface); color: var(--text);
  border-radius: 7px; padding: 5px 10px; cursor: pointer; font-size: 15px;
}
.brand { display: flex; align-items: center; gap: 9px; font-weight: 800; font-size: 16px; color: var(--text); white-space: nowrap; }
.brand:hover { text-decoration: none; }
.brand img { height: 28px; width: auto; display: block; }
.topbar-nav { display: flex; align-items: center; gap: 4px; margin-left: 12px; }
.topbar-nav a {
  color: var(--muted); font-size: 13.5px; font-weight: 600; padding: 6px 10px; border-radius: 7px; white-space: nowrap;
}
.topbar-nav a:hover, .topbar-nav a.active { color: var(--text); background: var(--bg-alt); text-decoration: none; }
.topbar-spacer { flex: 1; }
.search-trigger {
  display: inline-flex; align-items: center; gap: 8px;
  border: 1px solid var(--border); background: var(--bg-alt); color: var(--muted);
  border-radius: 8px; padding: 6px 12px; cursor: pointer; font-size: 13px; min-width: 170px;
}
.search-trigger:hover { border-color: var(--teal); color: var(--text); }
.search-trigger kbd {
  margin-left: auto; font-size: 11px; padding: 1px 5px;
  border: 1px solid var(--border); border-radius: 4px; background: var(--surface);
}
.lang-select, .theme-btn, .gh-link {
  border: 1px solid var(--border); background: var(--surface); color: var(--text);
  border-radius: 8px; padding: 6px 10px; font-size: 13px; cursor: pointer; white-space: nowrap;
}
.gh-link { display: inline-flex; align-items: center; font-weight: 600; }
.gh-link:hover { text-decoration: none; border-color: var(--teal); }
.layout {
  display: grid;
  grid-template-columns: var(--sidebar-w) minmax(0, 1fr) var(--toc-w);
  max-width: 1460px;
  margin: 0 auto;
}
.sidebar {
  position: sticky; top: var(--topbar-h); height: calc(100vh - var(--topbar-h));
  overflow-y: auto; padding: 22px 14px 40px; border-right: 1px solid var(--border);
  background: var(--bg);
}
.nav-group { margin-bottom: 20px; }
.nav-title { font-size: 11.5px; font-weight: 800; letter-spacing: 0.03em; color: var(--muted); padding: 0 10px 6px; }
.nav-link {
  display: block; padding: 6px 10px; border-radius: 7px; color: var(--text);
  font-size: 13.5px; line-height: 1.4; margin-bottom: 2px;
}
.nav-link:hover { background: var(--bg-alt); text-decoration: none; }
.nav-link.active { background: var(--teal-soft); color: var(--teal); font-weight: 700; }
.content { padding: 30px 44px 72px; min-width: 0; max-width: 900px; }
.content img { max-width: 100%; height: auto; border-radius: 10px; }
.content h1 { font-size: 2rem; line-height: 1.25; margin: 0.2em 0 0.6em; border-bottom: 1px solid var(--border); padding-bottom: 0.3em; }
.content h2 { font-size: 1.42rem; line-height: 1.3; margin: 1.8em 0 0.55em; border-bottom: 1px solid var(--border); padding-bottom: 0.22em; }
.content h3 { font-size: 1.14rem; margin: 1.4em 0 0.45em; }
.content blockquote {
  margin: 1em 0; padding: 8px 16px; border-left: 4px solid var(--teal); color: var(--muted); background: var(--bg-alt); border-radius: 0 8px 8px 0;
}
.content code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.87em; background: var(--code-bg); color: var(--code-fg);
  padding: 0.14em 0.4em; border-radius: 5px;
}
.code-wrap { position: relative; margin: 1em 0; }
.code-wrap pre {
  margin: 0; padding: 14px 16px; overflow-x: auto; background: var(--code-bg);
  border: 1px solid var(--border); border-radius: 10px; line-height: 1.52;
}
.code-wrap pre code { background: none; padding: 0; font-size: 13px; }
.copy-btn {
  position: absolute; top: 8px; right: 8px; border: 1px solid var(--border);
  background: var(--surface); color: var(--muted); border-radius: 6px; padding: 3px 9px;
  font-size: 11px; font-weight: 600; cursor: pointer;
}
.copy-btn:hover { border-color: var(--teal); color: var(--text); }
.content table { width: 100%; border-collapse: collapse; margin: 1em 0; display: block; overflow-x: auto; }
.content th, .content td { border: 1px solid var(--border); padding: 8px 12px; text-align: left; font-size: 14px; }
.content th { background: var(--bg-alt); font-weight: 700; }
pre.mermaid {
  background: var(--bg-alt); border: 1px solid var(--border); border-radius: 10px;
  padding: 16px; overflow-x: auto; text-align: center;
}
.toc {
  position: sticky; top: var(--topbar-h); height: calc(100vh - var(--topbar-h));
  overflow-y: auto; padding: 24px 16px; font-size: 13px;
}
.toc-title { font-size: 12px; font-weight: 800; color: var(--muted); margin-bottom: 8px; }
.toc a { display: block; color: var(--muted); padding: 3px 0; line-height: 1.4; }
.toc a.lvl-3 { padding-left: 12px; font-size: 12.5px; }
.toc a:hover { color: var(--teal); text-decoration: none; }

/* Guide Step Progress & Pager */
.step-bar {
  display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px;
  margin: 0 0 24px; padding: 12px; background: var(--bg-alt); border: 1px solid var(--border); border-radius: 12px;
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
  display: grid; grid-template-columns: 1fr 1fr; gap: 14px;
}
.pager-card {
  display: flex; flex-direction: column; gap: 3px; padding: 14px 16px;
  border: 1px solid var(--border); border-radius: 12px; background: var(--surface); color: var(--text);
}
.pager-card:hover { border-color: var(--teal); text-decoration: none; box-shadow: var(--shadow); }
.pager-card.next { text-align: right; }
.pager-label { font-size: 11.5px; font-weight: 700; color: var(--muted); }
.pager-title { font-size: 14.5px; font-weight: 700; color: var(--teal); }

/* Landing Showcase */
.landing-main { max-width: 1160px; margin: 0 auto; padding: 36px 24px 80px; }
.hero {
  display: grid; grid-template-columns: 1.08fr 0.92fr; gap: 32px; align-items: center;
  padding: 40px; border-radius: 22px; background: var(--bg-alt);
  border: 2px solid var(--teal); box-shadow: var(--shadow);
}
.hero-badge {
  display: inline-flex; align-items: center; gap: 6px; padding: 4px 12px; border-radius: 999px;
  background: var(--rust-soft); color: var(--rust); font-size: 12px; font-weight: 800; margin-bottom: 14px;
}
.hero h1 { font-size: clamp(2rem, 4vw, 2.95rem); line-height: 1.16; margin: 0 0 14px; letter-spacing: -0.025em; }
.hero p.lead { font-size: 1.08rem; color: var(--muted); margin: 0 0 20px; line-height: 1.65; }
.pill-row { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 24px; }
.pill {
  font-size: 12.5px; font-weight: 700; padding: 5px 11px; border-radius: 8px;
  background: var(--surface); border: 1px solid var(--border); color: var(--text);
}
.cta-row { display: flex; flex-wrap: wrap; gap: 10px; }
.btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  padding: 11px 18px; border-radius: 10px; font-weight: 700; font-size: 14.5px;
  border: 1px solid var(--border); background: var(--surface); color: var(--text);
}
.btn:hover { text-decoration: none; border-color: var(--teal); }
.btn-primary { background: var(--rust); border-color: var(--rust); color: #FFFFFF; }
.btn-primary:hover { filter: brightness(0.95); border-color: var(--rust); }
.btn-teal { background: var(--teal); border-color: var(--teal); color: #FFFFFF; }
.btn-teal:hover { filter: brightness(0.95); border-color: var(--teal); }

.install-box {
  background: var(--surface); border: 1px solid var(--border); border-radius: 16px;
  overflow: hidden; box-shadow: var(--shadow);
}
.tab-bar { display: flex; border-bottom: 1px solid var(--border); background: var(--bg-alt); overflow-x: auto; }
.tab-btn {
  flex: 1 0 auto; border: 0; background: transparent; color: var(--muted);
  padding: 11px 14px; font-size: 13px; font-weight: 700; cursor: pointer;
  border-bottom: 2px solid transparent; white-space: nowrap;
}
.tab-btn:hover { color: var(--text); }
.tab-btn.active { color: var(--teal); border-bottom-color: var(--rust); background: var(--surface); }
.tab-panel { display: none; padding: 18px; }
.tab-panel.active { display: block; }
.tab-note { margin: 10px 0 0; font-size: 12.8px; color: var(--muted); }

.section { margin-top: 64px; }
.section-head { margin-bottom: 22px; }
.section-kicker {
  display: inline-block; font-size: 12px; font-weight: 800; letter-spacing: 0.05em;
  color: var(--rust); text-transform: uppercase; margin-bottom: 6px;
}
.section-head h2 { font-size: clamp(1.45rem, 2.5vw, 1.9rem); margin: 0 0 8px; letter-spacing: -0.02em; }
.section-head p { margin: 0; color: var(--muted); max-width: 72ch; }

.diagram-card {
  background: var(--surface); border: 1px solid var(--border); border-radius: 18px;
  padding: 22px; box-shadow: var(--shadow); overflow-x: auto;
}
.diagram-card svg { display: block; width: 100%; height: auto; min-width: 720px; }
.drift-strip {
  margin-top: 16px; display: grid; grid-template-columns: auto 1fr; gap: 14px; align-items: center;
  padding: 14px 18px; border-radius: 12px; background: var(--amber-soft); border: 1px solid color-mix(in srgb, var(--amber) 35%, transparent);
  font-size: 13.8px;
}
.badge {
  display: inline-flex; align-items: center; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.5px; font-weight: 700; padding: 2px 7px; border-radius: 6px; white-space: nowrap;
}
.badge-tool { background: var(--teal-soft); color: var(--teal); }
.badge-ok { background: var(--green-soft); color: var(--green); }
.badge-warn { background: var(--amber-soft); color: var(--amber); }
.badge-rust { background: var(--rust-soft); color: var(--rust); }

.explorer-card {
  background: var(--surface); border: 1px solid var(--border); border-radius: 18px;
  overflow: hidden; box-shadow: var(--shadow);
}
.explorer-grid { display: grid; grid-template-columns: 1.05fr 0.95fr; gap: 22px; align-items: center; }
.explorer-grid svg { width: 100%; height: auto; display: block; }
.compare-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 18px; }
.compare-card {
  border: 1px solid var(--border); border-radius: 16px; padding: 22px; background: var(--surface);
  display: flex; flex-direction: column; gap: 10px;
}
.compare-card.highlight { border: 2px solid var(--teal); background: var(--bg-alt); box-shadow: var(--shadow); }
.compare-card h3 { margin: 0; font-size: 1.15rem; }
.compare-card ul { margin: 0; padding-left: 18px; font-size: 14px; color: var(--muted); }
.compare-card li { margin-bottom: 5px; }

.arch-preview {
  margin-top: 18px; border: 1px solid var(--border); border-radius: 16px; overflow: hidden;
  background: var(--surface); box-shadow: var(--shadow);
}
.arch-preview-bar {
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  padding: 12px 16px; background: var(--bg-alt); border-bottom: 1px solid var(--border); font-size: 13.5px; font-weight: 700;
}
.arch-preview iframe { width: 100%; height: 420px; border: 0; display: block; background: var(--navy); }

.role-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 18px; }
.role-card {
  display: flex; flex-direction: column; gap: 10px; padding: 22px;
  border: 1px solid var(--border); border-radius: 16px; background: var(--surface);
}
.role-card:hover { border-color: var(--teal); box-shadow: var(--shadow); }
.role-card h3 { margin: 0; font-size: 1.08rem; }
.role-card p { margin: 0; font-size: 14px; color: var(--muted); flex: 1; }
.role-links { display: flex; flex-direction: column; gap: 4px; font-size: 13.5px; font-weight: 600; }

.stack-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-top: 18px; }
.stack-card {
  padding: 16px; border: 1px solid var(--border); border-radius: 14px; background: var(--bg-alt);
}
.stack-card h4 { margin: 0 0 8px; font-size: 13px; color: var(--teal); text-transform: uppercase; letter-spacing: 0.03em; }
.stack-card p { margin: 0; font-size: 13.5px; color: var(--text); line-height: 1.55; }

.site-footer {
  margin-top: 64px; padding: 26px 24px 40px; border-top: 1px solid var(--border);
  text-align: center; font-size: 13.5px; color: var(--muted);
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
  width: 100%; border: 0; border-bottom: 1px solid var(--border); padding: 15px 18px;
  font-size: 15px; background: var(--surface); color: var(--text); outline: none;
}
.search-results { overflow-y: auto; padding: 8px; }
.search-item { display: block; padding: 10px 12px; border-radius: 8px; color: var(--text); }
.search-item:hover { background: var(--bg-alt); text-decoration: none; }
.search-item-meta { font-size: 12px; color: var(--muted); }
.search-item-snippet { font-size: 12.5px; color: var(--muted); margin-top: 2px; }
.search-empty { padding: 20px; text-align: center; color: var(--muted); font-size: 14px; }

/* Responsive */
@media (max-width: 1120px) {
  .layout { grid-template-columns: var(--sidebar-w) minmax(0, 1fr); }
  .toc { display: none; }
  .hero, .explorer-grid { grid-template-columns: 1fr; }
  .stack-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 860px) {
  .topbar-nav { display: none; }
  .layout { grid-template-columns: 1fr; }
  .menu-btn { display: inline-flex; }
  .search-trigger { min-width: auto; }
  .search-trigger span, .search-trigger kbd { display: none; }
  .sidebar {
    position: fixed; left: -290px; top: var(--topbar-h); width: 280px; z-index: 50;
    transition: left 0.18s ease; box-shadow: 8px 0 24px rgba(0, 0, 0, 0.22);
  }
  .sidebar.open { left: 0; }
  .content { padding: 22px 18px 56px; }
  .hero { padding: 24px; }
  .compare-grid, .role-grid, .step-bar, .guide-pager { grid-template-columns: 1fr; }
  .stack-grid { grid-template-columns: 1fr; }
  .drift-strip { grid-template-columns: 1fr; }
}
""".strip()

JS_TEMPLATE = """
(function() {
  var root = document.documentElement;
  var saved = localStorage.getItem('aw-theme');
  if (saved === 'dark' || saved === 'light') { root.setAttribute('data-theme', saved); }
  else if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) { root.setAttribute('data-theme', 'dark'); }
  var themeBtn = document.getElementById('theme-toggle');
  function syncThemeLabel() { themeBtn.textContent = root.getAttribute('data-theme') === 'dark' ? 'Light' : 'Dark'; }
  syncThemeLabel();
  themeBtn.addEventListener('click', function() {
    var next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    localStorage.setItem('aw-theme', next);
    syncThemeLabel();
  });
  var langSel = document.getElementById('lang-select');
  if (langSel) {
    langSel.addEventListener('change', function() { if (langSel.value) location.href = langSel.value; });
  }
  var menuBtn = document.getElementById('menu-btn');
  var sidebar = document.getElementById('sidebar');
  if (menuBtn && sidebar) {
    menuBtn.addEventListener('click', function() { sidebar.classList.toggle('open'); });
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
  function openSearch() {
    modal.classList.add('open');
    input.focus();
    loadIndex().then(renderResults);
  }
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
    else if (e.key === 'Escape') { closeSearch(); }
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
    prev_html = "<div></div>"
    next_html = "<div></div>"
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


def render_topbar(out_path: str, lang: str, *, show_menu: bool, active_top: str = "") -> str:
    home_out = "en/index.html" if lang == "en" else "index.html"
    guide_out = "docs/guide/en/start-a-team-kb.html" if lang == "en" else "docs/guide/start-a-team-kb.html"
    ref_out = "docs/reference.html"
    work_out = "docs/work-log.html"
    logo_href = html.escape(rel_href(out_path, "docs/assets/logo.svg"), quote=True)
    lang_opts = "".join(
        f'<option value="{html.escape(rel_href(out_path, target), quote=True)}"'
        f'{" selected" if code == lang else ""}>{html.escape(label)}</option>'
        for code, label, target in LANG_LINKS
    )
    if lang == "en":
        nav_items = (("Home", home_out, "home"), ("Guides", guide_out, "guide"), ("Work Log", work_out, "work"), ("Reference", ref_out, "ref"))
        search_label = "Search docs..."
    else:
        nav_items = (("소개", home_out, "home"), ("안내서", guide_out, "guide"), ("작업 일지", work_out, "work"), ("상세 규격", ref_out, "ref"))
        search_label = "문서 검색..."
    top_links = "".join(
        f'<a class="{"active" if key == active_top else ""}" href="{html.escape(rel_href(out_path, tgt), quote=True)}">{html.escape(lbl)}</a>'
        for lbl, tgt, key in nav_items
    )
    menu = '<button class="menu-btn" id="menu-btn" type="button" aria-label="Menu">☰</button>' if show_menu else ""
    return (
        f'<header class="topbar">{menu}'
        f'<a class="brand" href="{html.escape(rel_href(out_path, home_out), quote=True)}">'
        f'<img src="{logo_href}" alt="{SITE_TITLE}"></a>'
        f'<nav class="topbar-nav" aria-label="Primary">{top_links}</nav>'
        f'<div class="topbar-spacer"></div>'
        f'<button class="search-trigger" id="search-trigger" type="button"><span>{html.escape(search_label)}</span><kbd>/</kbd></button>'
        f'<select class="lang-select" id="lang-select" aria-label="Language">{lang_opts}</select>'
        f'<button class="theme-btn" id="theme-toggle" type="button">Dark</button>'
        f'<a class="gh-link" href="{REPO_URL}" target="_blank" rel="noopener noreferrer">GitHub</a>'
        f'</header>'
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
    logo_href = html.escape(rel_href(out_path, "docs/assets/logo.svg"), quote=True)
    search_label = "Search docs..." if lang == "en" else "문서 검색..."
    if is_landing:
        body_inner = f'<div class="landing-main">{main_html}</div>'
    else:
        body_inner = (
            f'<div class="layout">'
            f'<nav class="sidebar" id="sidebar" aria-label="Navigation">{sidebar_html}</nav>'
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
  <meta name="description" content="AnchorWiki: Every answer pinned to its source. Zero vector DB, zero API key local KAG knowledge base.">
  <link rel="icon" type="image/svg+xml" href="{logo_href}">
  <link rel="stylesheet" href="{html.escape(base, quote=True)}assets/site.css">
</head>
<body>
  {render_topbar(out_path, lang, show_menu=not is_landing, active_top=active_top)}
  {body_inner}
  <footer class="site-footer">
    AnchorWiki · Elastic License 2.0 · <a href="{REPO_URL}" target="_blank" rel="noopener noreferrer">github.com/ko-itbuddy/anchorwiki</a>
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
