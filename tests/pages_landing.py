"""Visual product showcase landing pages (Korean & English) with desktop SVG + mobile vertical flow diagrams."""

from __future__ import annotations

import sys
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from pages_theme import REPO_URL, rel_href, render_shell  # noqa: E402


def _code_block(code: str, lang: str = "bash") -> str:
    return f'<div class="code-wrap"><button class="copy-btn" type="button">Copy</button><pre><code class="language-{lang}">{code}</code></pre></div>'


def _flow_diagram(lang: str) -> str:
    if lang == "en":
        policy_t, policy_b, foot_k, foot_v = (
            "7-day refund rule", "heuristic:unverified",
            "Principle:", "Never guesses links from similar names. Unlinked hops stay listed as gaps with the reason.",
        )
        m_labels = ("requests", "routes", "creates", "doc link")
        aria = "Screen to DB table provenance flow"
    else:
        policy_t, policy_b, foot_k, foot_v = (
            "환불 기간 7일", "heuristic:미확인",
            "근거 원칙:", "이름이 비슷하다고 억지로 잇지 않습니다. 못 이은 연결은 gap 목록에 이유와 함께 남깁니다.",
        )
        m_labels = ("requests (요청)", "routes (연결)", "creates (생성)", "정책 문서")
        aria = "화면에서 테이블까지 근거 연결 흐름도"
    svg = f"""<svg class="only-desktop" viewBox="0 0 980 230" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{aria}">
  <defs>
    <marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#2B7A9B"/></marker>
    <marker id="arr-rust" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#D95D2E"/></marker>
  </defs>
  <rect x="8" y="34" width="170" height="110" rx="14" fill="var(--bg-alt)" stroke="#2B7A9B" stroke-width="2"/>
  <text x="93" y="60" text-anchor="middle" font-size="11" font-weight="800" fill="#2B7A9B">SCREEN · TS/REACT</text>
  <text x="93" y="88" text-anchor="middle" font-size="15" font-weight="800" fill="var(--text)">placeOrder()</text>
  <text x="93" y="110" text-anchor="middle" font-size="11.5" font-family="ui-monospace,monospace" fill="var(--muted)">web/src/api.ts:10</text>
  <rect x="46" y="122" width="94" height="16" rx="4" fill="#E6F2F7"/><text x="93" y="134" text-anchor="middle" font-size="9.5" font-weight="700" fill="#2B7A9B">tool-checked</text>
  <line x1="178" y1="89" x2="218" y2="89" stroke="#2B7A9B" stroke-width="2.5" marker-end="url(#arr)"/>
  <text x="198" y="79" text-anchor="middle" font-size="10" font-weight="700" fill="var(--muted)">requests</text>
  <rect x="220" y="34" width="170" height="110" rx="14" fill="var(--bg-alt)" stroke="#2B7A9B" stroke-width="2"/>
  <text x="305" y="60" text-anchor="middle" font-size="11" font-weight="800" fill="#2B7A9B">API ROUTE</text>
  <text x="305" y="88" text-anchor="middle" font-size="14" font-weight="800" fill="var(--text)">POST /api/orders</text>
  <text x="305" y="110" text-anchor="middle" font-size="11.5" font-family="ui-monospace,monospace" fill="var(--muted)">OrderController:18</text>
  <rect x="252" y="122" width="106" height="16" rx="4" fill="#E6F6EA"/><text x="305" y="134" text-anchor="middle" font-size="9.5" font-weight="700" fill="#1A7F37">confirmed:model</text>
  <line x1="390" y1="89" x2="430" y2="89" stroke="#2B7A9B" stroke-width="2.5" marker-end="url(#arr)"/>
  <text x="410" y="79" text-anchor="middle" font-size="10" font-weight="700" fill="var(--muted)">routes</text>
  <rect x="432" y="34" width="170" height="110" rx="14" fill="var(--bg-alt)" stroke="#2B7A9B" stroke-width="2"/>
  <text x="517" y="60" text-anchor="middle" font-size="11" font-weight="800" fill="#2B7A9B">SERVICE · JAVA</text>
  <text x="517" y="88" text-anchor="middle" font-size="14.5" font-weight="800" fill="var(--text)">OrderStore.save()</text>
  <text x="517" y="110" text-anchor="middle" font-size="11.5" font-family="ui-monospace,monospace" fill="var(--muted)">OrderStore.java:14</text>
  <rect x="470" y="122" width="94" height="16" rx="4" fill="#E6F2F7"/><text x="517" y="134" text-anchor="middle" font-size="9.5" font-weight="700" fill="#2B7A9B">tool-checked</text>
  <line x1="602" y1="89" x2="642" y2="89" stroke="#D95D2E" stroke-width="2.5" marker-end="url(#arr-rust)"/>
  <text x="622" y="79" text-anchor="middle" font-size="10" font-weight="700" fill="#D95D2E">creates</text>
  <rect x="644" y="34" width="160" height="110" rx="14" fill="var(--bg-alt)" stroke="#D95D2E" stroke-width="2.5"/>
  <text x="724" y="60" text-anchor="middle" font-size="11" font-weight="800" fill="#D95D2E">DB TABLE</text>
  <text x="724" y="88" text-anchor="middle" font-size="15" font-weight="800" fill="var(--text)">orders</text>
  <text x="724" y="110" text-anchor="middle" font-size="11.5" font-family="ui-monospace,monospace" fill="var(--muted)">schema.sql:42</text>
  <rect x="671" y="122" width="106" height="16" rx="4" fill="#FDEEE8"/><text x="724" y="134" text-anchor="middle" font-size="9.5" font-weight="700" fill="#D95D2E">CRUD tracked</text>
  <rect x="826" y="34" width="146" height="110" rx="14" fill="var(--bg-alt)" stroke="#9A6700" stroke-width="2" stroke-dasharray="6 4"/>
  <text x="899" y="60" text-anchor="middle" font-size="11" font-weight="800" fill="#9A6700">POLICY · DOC</text>
  <text x="899" y="86" text-anchor="middle" font-size="13.5" font-weight="800" fill="var(--text)">{policy_t}</text>
  <text x="899" y="110" text-anchor="middle" font-size="11" font-family="ui-monospace,monospace" fill="var(--muted)">policy.md:12</text>
  <rect x="838" y="122" width="122" height="16" rx="4" fill="#FFF5D8"/><text x="899" y="134" text-anchor="middle" font-size="9.2" font-weight="700" fill="#9A6700">{policy_b}</text>
  <line x1="804" y1="89" x2="826" y2="89" stroke="#9A6700" stroke-width="2" stroke-dasharray="4 3"/>
  <rect x="8" y="168" width="964" height="44" rx="10" fill="var(--surface)" stroke="var(--border)" stroke-width="1.5"/>
  <text x="26" y="195" font-size="12.5" font-weight="700" fill="var(--text)">{foot_k}</text>
  <text x="108" y="195" font-size="12.3" fill="var(--muted)">{foot_v}</text>
</svg>"""
    mobile = f"""<div class="only-mobile mflow">
  <div class="mflow-step"><span class="mflow-kicker">SCREEN · TS/REACT</span><span class="mflow-title">placeOrder()</span><span class="mflow-meta">web/src/api.ts:10 · tool-checked</span></div>
  <div class="mflow-arrow">↓ {m_labels[0]}</div>
  <div class="mflow-step"><span class="mflow-kicker">API ROUTE</span><span class="mflow-title">POST /api/orders</span><span class="mflow-meta">OrderController:18 · confirmed:model</span></div>
  <div class="mflow-arrow">↓ {m_labels[1]}</div>
  <div class="mflow-step"><span class="mflow-kicker">SERVICE · JAVA</span><span class="mflow-title">OrderStore.save()</span><span class="mflow-meta">OrderStore.java:14 · tool-checked</span></div>
  <div class="mflow-arrow">↓ {m_labels[2]}</div>
  <div class="mflow-step rust"><span class="mflow-kicker">DB TABLE</span><span class="mflow-title">orders</span><span class="mflow-meta">schema.sql:42 · CRUD tracked</span></div>
  <div class="mflow-arrow">↕ {m_labels[3]}</div>
  <div class="mflow-step amber"><span class="mflow-kicker">POLICY · DOC</span><span class="mflow-title">{policy_t}</span><span class="mflow-meta">policy.md:12 · {policy_b}</span></div>
  <div class="mflow-note"><strong>{foot_k}</strong> {foot_v}</div>
</div>"""
    return svg + mobile


def _storage_diagram(lang: str) -> str:
    if lang == "en":
        t1, s1, t2, s2, t3, s3, foot = (
            "1. Source Repos", "Code & doc text stay local",
            "2. Git SQL Text", "IDs · lines · SHA-256 · summary",
            "3. Local SQLite DB", "FTS5 + graph index (kb.db)",
            "Original text is never pushed into dumps/*.sql — only locations, hashes, and short summaries.",
        )
    else:
        t1, s1, t2, s2, t3, s3, foot = (
            "1. 원본 저장소", "코드·문서 본문은 로컬에만",
            "2. Git 공유 SQL 텍스트", "위치·줄 번호·SHA-256·짧은 요약",
            "3. 내 컴퓨터 SQLite DB", "FTS5 + 그래프 색인 (kb.db)",
            "원문 본문은 Git SQL 파일에 올리지 않습니다. 위치·줄 번호·SHA-256 해시·짧은 요약만 공유합니다.",
        )
    svg = f"""<svg class="only-desktop" viewBox="0 0 980 185" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Storage architecture diagram">
  <rect x="14" y="22" width="275" height="92" rx="14" fill="var(--bg-alt)" stroke="#2B7A9B" stroke-width="2"/>
  <text x="151" y="54" text-anchor="middle" font-size="15" font-weight="800" fill="var(--text)">{t1}</text>
  <text x="151" y="80" text-anchor="middle" font-size="12.5" fill="var(--muted)">{s1}</text>
  <text x="151" y="100" text-anchor="middle" font-size="11" font-family="ui-monospace,monospace" fill="#2B7A9B">git · local · Figma · Jira</text>
  <line x1="289" y1="68" x2="350" y2="68" stroke="#2B7A9B" stroke-width="2.5"/><polygon points="350,62 362,68 350,74" fill="#2B7A9B"/>
  <text x="325" y="56" text-anchor="middle" font-size="10.5" font-weight="700" fill="var(--muted)">anc update</text>
  <rect x="362" y="22" width="265" height="92" rx="14" fill="var(--bg-alt)" stroke="#D95D2E" stroke-width="2.2"/>
  <text x="494" y="54" text-anchor="middle" font-size="15" font-weight="800" fill="var(--text)">{t2}</text>
  <text x="494" y="80" text-anchor="middle" font-size="12.5" fill="var(--muted)">{s2}</text>
  <text x="494" y="100" text-anchor="middle" font-size="11" font-family="ui-monospace,monospace" fill="#D95D2E">dumps/*.sql (git tracked)</text>
  <line x1="627" y1="68" x2="688" y2="68" stroke="#1A7F37" stroke-width="2.5"/><polygon points="688,62 700,68 688,74" fill="#1A7F37"/>
  <text x="663" y="56" text-anchor="middle" font-size="10.5" font-weight="700" fill="var(--muted)">anc build</text>
  <rect x="700" y="22" width="266" height="92" rx="14" fill="var(--bg-alt)" stroke="#1A7F37" stroke-width="2"/>
  <text x="833" y="54" text-anchor="middle" font-size="15" font-weight="800" fill="var(--text)">{t3}</text>
  <text x="833" y="80" text-anchor="middle" font-size="12.5" fill="var(--muted)">{s3}</text>
  <text x="833" y="100" text-anchor="middle" font-size="11" font-family="ui-monospace,monospace" fill="#1A7F37">zero vector DB · zero server</text>
  <rect x="14" y="132" width="952" height="38" rx="9" fill="var(--surface)" stroke="var(--border)" stroke-width="1.5"/>
  <text x="490" y="156" text-anchor="middle" font-size="12.5" fill="var(--muted)">{foot}</text>
</svg>"""
    mobile = f"""<div class="only-mobile mflow">
  <div class="mflow-step"><span class="mflow-kicker">{t1}</span><span class="mflow-title">{s1}</span><span class="mflow-meta">git · local · Figma · Jira</span></div>
  <div class="mflow-arrow">↓ anc update</div>
  <div class="mflow-step rust"><span class="mflow-kicker">{t2}</span><span class="mflow-title">{s2}</span><span class="mflow-meta">dumps/*.sql (git tracked)</span></div>
  <div class="mflow-arrow">↓ anc build</div>
  <div class="mflow-step green"><span class="mflow-kicker">{t3}</span><span class="mflow-title">{s3}</span><span class="mflow-meta">zero vector DB · zero server</span></div>
  <div class="mflow-note">{foot}</div>
</div>"""
    return svg + mobile


def _impact_svg() -> str:
    return """<svg viewBox="0 0 460 220" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Blast radius multi-hop graph">
  <rect x="12" y="83" width="132" height="54" rx="11" fill="#FDEEE8" stroke="#D95D2E" stroke-width="2.5"/>
  <text x="78" y="106" text-anchor="middle" font-size="10" font-weight="800" fill="#D95D2E">CHANGED TARGET</text>
  <text x="78" y="125" text-anchor="middle" font-size="12.5" font-weight="800" fill="#16202E">check_refund()</text>
  <line x1="144" y1="97" x2="194" y2="44" stroke="#2B7A9B" stroke-width="2"/>
  <line x1="144" y1="110" x2="194" y2="110" stroke="#2B7A9B" stroke-width="2"/>
  <line x1="144" y1="123" x2="194" y2="176" stroke="#9A6700" stroke-width="2" stroke-dasharray="4 3"/>
  <rect x="194" y="20" width="118" height="48" rx="9" fill="var(--bg-alt)" stroke="#2B7A9B" stroke-width="1.8"/>
  <text x="253" y="40" text-anchor="middle" font-size="9.5" font-weight="700" fill="#2B7A9B">1-HOP API</text>
  <text x="253" y="57" text-anchor="middle" font-size="11.5" font-weight="700" fill="var(--text)">POST /refund</text>
  <rect x="194" y="86" width="118" height="48" rx="9" fill="var(--bg-alt)" stroke="#2B7A9B" stroke-width="1.8"/>
  <text x="253" y="106" text-anchor="middle" font-size="9.5" font-weight="700" fill="#2B7A9B">1-HOP BATCH</text>
  <text x="253" y="123" text-anchor="middle" font-size="11.5" font-weight="700" fill="var(--text)">@Scheduled</text>
  <rect x="194" y="152" width="118" height="48" rx="9" fill="var(--bg-alt)" stroke="#9A6700" stroke-width="1.8"/>
  <text x="253" y="172" text-anchor="middle" font-size="9.5" font-weight="700" fill="#9A6700">1-HOP RULE</text>
  <text x="253" y="189" text-anchor="middle" font-size="11.5" font-weight="700" fill="var(--text)">refund-policy</text>
  <line x1="312" y1="44" x2="348" y2="44" stroke="#2B7A9B" stroke-width="2"/>
  <line x1="312" y1="110" x2="348" y2="110" stroke="#2B7A9B" stroke-width="2"/>
  <rect x="348" y="20" width="98" height="48" rx="9" fill="var(--surface)" stroke="#D95D2E" stroke-width="1.8"/>
  <text x="397" y="40" text-anchor="middle" font-size="9.5" font-weight="700" fill="#D95D2E">2-HOP UI</text>
  <text x="397" y="57" text-anchor="middle" font-size="11.5" font-weight="700" fill="var(--text)">OrderPage</text>
  <rect x="348" y="86" width="98" height="48" rx="9" fill="var(--surface)" stroke="#D95D2E" stroke-width="1.8"/>
  <text x="397" y="106" text-anchor="middle" font-size="9.5" font-weight="700" fill="#D95D2E">2-HOP QUEUE</text>
  <text x="397" y="123" text-anchor="middle" font-size="11.5" font-weight="700" fill="var(--text)">refund.jobs</text>
</svg>"""


def _worklog_svg() -> str:
    return """<svg viewBox="0 0 460 210" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Work log and lesson feedback loop">
  <rect x="16" y="24" width="186" height="62" rx="12" fill="var(--bg-alt)" stroke="#2B7A9B" stroke-width="2"/>
  <text x="109" y="49" text-anchor="middle" font-size="11" font-weight="800" fill="#2B7A9B">1. RECORD</text>
  <text x="109" y="70" text-anchor="middle" font-size="12.5" font-weight="700" fill="var(--text)">anc log add done/decision</text>
  <line x1="202" y1="55" x2="250" y2="55" stroke="#2B7A9B" stroke-width="2.5"/><polygon points="250,49 262,55 250,61" fill="#2B7A9B"/>
  <rect x="262" y="24" width="182" height="62" rx="12" fill="var(--bg-alt)" stroke="#D95D2E" stroke-width="2"/>
  <text x="353" y="49" text-anchor="middle" font-size="11" font-weight="800" fill="#D95D2E">2. LEARN</text>
  <text x="353" y="70" text-anchor="middle" font-size="12.5" font-weight="700" fill="var(--text)">anc log learn --files</text>
  <line x1="353" y1="86" x2="353" y2="118" stroke="#D95D2E" stroke-width="2.5"/><polygon points="347,118 353,130 359,118" fill="#D95D2E"/>
  <rect x="262" y="130" width="182" height="60" rx="12" fill="var(--surface)" stroke="#1A7F37" stroke-width="2"/>
  <text x="353" y="154" text-anchor="middle" font-size="11" font-weight="800" fill="#1A7F37">3. RECALL</text>
  <text x="353" y="175" text-anchor="middle" font-size="12.5" font-weight="700" fill="var(--text)">anc log lessons --files</text>
  <line x1="262" y1="160" x2="214" y2="160" stroke="#1A7F37" stroke-width="2.5"/><polygon points="214,154 202,160 214,166" fill="#1A7F37"/>
  <rect x="16" y="130" width="186" height="60" rx="12" fill="var(--surface)" stroke="#2B7A9B" stroke-width="2"/>
  <text x="109" y="154" text-anchor="middle" font-size="11" font-weight="800" fill="#2B7A9B">4. REPORT</text>
  <text x="109" y="175" text-anchor="middle" font-size="12.5" font-weight="700" fill="var(--text)">anc log report --week</text>
  <line x1="109" y1="130" x2="109" y2="94" stroke="#2B7A9B" stroke-width="2" stroke-dasharray="4 3"/>
</svg>"""


def _hub_svg() -> str:
    return """<svg viewBox="0 0 460 226" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Cross-wiki links and multi-source hub">
  <defs>
    <marker id="hub-arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#D95D2E"/></marker>
  </defs>
  <rect x="18" y="18" width="166" height="82" rx="13" fill="var(--bg-alt)" stroke="#2B7A9B" stroke-width="2.2"/>
  <text x="101" y="42" text-anchor="middle" font-size="10.5" font-weight="800" fill="#2B7A9B">TEAM-CODE KB</text>
  <text x="101" y="63" text-anchor="middle" font-size="12" font-weight="700" fill="var(--text)">rule.refund_api</text>
  <text x="101" y="83" text-anchor="middle" font-size="10" fill="var(--muted)">code · DDL · git</text>
  <rect x="276" y="18" width="166" height="82" rx="13" fill="var(--bg-alt)" stroke="#1A7F37" stroke-width="2.2"/>
  <text x="359" y="42" text-anchor="middle" font-size="10.5" font-weight="800" fill="#1A7F37">TEAM-DOCS KB</text>
  <text x="359" y="63" text-anchor="middle" font-size="12" font-weight="700" fill="var(--text)">rule.refund_policy</text>
  <text x="359" y="83" text-anchor="middle" font-size="10" fill="var(--muted)">read-only · zero copy</text>
  <line x1="184" y1="59" x2="274" y2="59" stroke="#D95D2E" stroke-width="2.4" marker-end="url(#hub-arr)"/>
  <rect x="192" y="34" width="76" height="19" rx="5" fill="#FDEEE8"/>
  <text x="230" y="47" text-anchor="middle" font-size="9.5" font-weight="800" fill="#D95D2E">refers_to</text>
  <text x="230" y="76" text-anchor="middle" font-size="9.5" font-weight="700" fill="var(--muted)">same | changed | gone</text>
  <rect x="18" y="124" width="424" height="36" rx="10" fill="#16202E" stroke="#D95D2E" stroke-width="2"/>
  <text x="230" y="146" text-anchor="middle" font-size="11.5" font-weight="700" fill="#FFFFFF">anc answer --every-kb · anc link scan (Jira / Confluence / Figma)</text>
  <rect x="18" y="174" width="134" height="36" rx="8" fill="var(--surface)" stroke="var(--border)" stroke-width="1.5"/>
  <text x="85" y="196" text-anchor="middle" font-size="10.5" font-weight="700" fill="var(--teal)">same_as (key match)</text>
  <rect x="163" y="174" width="134" height="36" rx="8" fill="var(--surface)" stroke="var(--border)" stroke-width="1.5"/>
  <text x="230" y="196" text-anchor="middle" font-size="10.5" font-weight="700" fill="var(--green)">C20_links check</text>
  <rect x="308" y="174" width="134" height="36" rx="8" fill="var(--surface)" stroke="var(--border)" stroke-width="1.5"/>
  <text x="375" y="196" text-anchor="middle" font-size="10.5" font-weight="700" fill="var(--amber)">anc split / move_wiki</text>
</svg>"""


def render_landing(lang: str = "ko") -> tuple[str, str]:
    if lang == "en":
        return _landing_en(), "AnchorWiki Every answer pinned to its source Why KAG RAG CAG KAG impact analysis CRUD work log anc log Figma Confluence Jira guides"
    return _landing_ko(), "AnchorWiki 모든 답에 근거를 걸어 둡니다 벡터 DB 없음 API 키 없음 화면에서 테이블 영향 추적 CRUD 빈 값 작업 일지 anc log 교훈 다중 위키 Figma Confluence Jira 안내서"


def _landing_ko() -> str:
    out = "index.html"
    install_guide = rel_href(out, "docs/guide/install.html")
    g1 = rel_href(out, "docs/guide/start-a-team-kb.html")
    g2 = rel_href(out, "docs/guide/connect-repositories.html")
    g3 = rel_href(out, "docs/guide/fill-gaps.html")
    g4 = rel_href(out, "docs/guide/ask.html")
    g5 = rel_href(out, "docs/guide/update.html")
    badges = rel_href(out, "docs/guide/badges.html")
    worklog = rel_href(out, "docs/work-log.html")
    overview = rel_href(out, "overview.html")
    arch_html = rel_href(out, "docs/diagrams/kag-architecture.html")
    rag_doc = rel_href(out, "docs/rag-vs-cag-vs-kag.html")
    ref_doc = rel_href(out, "docs/reference.html")
    banner = rel_href(out, "docs/assets/banner.svg")

    install_oneline = _code_block("curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.sh | sh\nanc doctor")
    install_plugin = _code_block("# Claude Code\nclaude plugin marketplace add ko-itbuddy/anchorwiki\nclaude plugin install anchorwiki@anchorwiki-marketplace\n# Codex CLI\ncodex plugin marketplace add ko-itbuddy/anchorwiki\ncodex plugin add anchorwiki@anchorwiki-marketplace\n# Antigravity / Gemini CLI\nagy plugin install <폴더>\ngemini extensions install <폴더>\n# 공통: 파서 패키지 1회 설치\nanc install parsers --yes")
    install_clone = _code_block('git clone https://github.com/ko-itbuddy/anchorwiki.git\ncd anchorwiki\nuv run scripts/install.py --verify\nuv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"')
    feat_impact = _code_block('anc answer "check_refund_window 지우면 어디가 깨져?"\nanc answer "orders 테이블 바꾸면 뭐 봐야 해?"')
    feat_crud = _code_block('anc answer "orders"\nanc map --follow orders.receiver_name\nanc answer "orders.receiver_name 이 비면 어디서 문제가 돼?"')
    feat_log = _code_block('anc log add done "[pay] 결제 타임아웃 재시도 조건 정리"\nanc log learn "중복 수신으로 결제가 두 번 잡혔다" "외부 웹훅은 중복 수신 먼저 거르기" --project pay --when "결제 웹훅을 고칠 때" --files src/pay/webhook.py\nanc log lessons --files src/pay/webhook.py\nanc log ask --when 7d\nanc log report --week this')
    feat_multi = _code_block('anc answer --every-kb "환불 규정이 뭐야?"\nanc link find team-docs "환불"\nanc link add rule.refund_api team-docs rule.refund_policy --rel refers_to\nanc link scan team-docs --apply\nanc link list')

    main = f"""
<section class="hero">
  <div>
    <div class="hero-badge">v0.8.2 · 로컬 KAG 지식 베이스</div>
    <h1>모든 답에 근거를 <br>걸어 둡니다</h1>
    <p class="lead">AI 에이전트가 대화를 잊고 코드를 추측하지 않게 막습니다. 여러 저장소의 코드·정책 문서·Jira·Confluence·Figma·작업 일지를 <strong>내 컴퓨터 안에서 정적 분석으로 잇고</strong>, 모든 답에 <strong>파일:줄 번호·커밋 해시</strong>를 겁니다. 모르는 것은 <strong>미확인</strong>으로 비워 둡니다.</p>
    <div class="pill-row">
      <span class="pill">서버·벡터DB·API 키 없음</span>
      <span class="pill">파일:줄·커밋 해시 고정</span>
      <span class="pill">Claude · Codex · Antigravity · Gemini</span>
    </div>
    <div class="cta-row">
      <a class="btn btn-primary" href="{g1}">1단계 안내서 시작하기 →</a>
      <a class="btn btn-teal" href="{install_guide}">한 줄로 설치하기</a>
      <a class="btn" href="{overview}">전체 개요 (README)</a>
    </div>
  </div>
  <div class="install-box" data-tab-group="install">
    <div class="tab-bar">
      <button class="tab-btn active" type="button" data-tab="one-line">한 줄 설치</button>
      <button class="tab-btn" type="button" data-tab="plugin">AI 플러그인</button>
      <button class="tab-btn" type="button" data-tab="clone">저장소 + 예제</button>
    </div>
    <div class="tab-panel active" data-panel="one-line">
      {install_oneline}
      <p class="tab-note">macOS · Linux에서 어느 폴더에서나 <code>anc</code>로 바로 묻습니다. <strong>Windows:</strong> 현재 <code>git clone</code> + <code>uv</code>를 사용하세요(한 줄 설치는 #220 예정).</p>
    </div>
    <div class="tab-panel" data-panel="plugin">
      {install_plugin}
      <p class="tab-note">자세한 설정은 <a href="{ref_doc}#플러그인으로-설치하기">플러그인 안내</a>에 있습니다.</p>
    </div>
    <div class="tab-panel" data-panel="clone">
      {install_clone}
      <p class="tab-note">지어낸 쇼핑몰 예제로 AI 없이 5분 안에 실제 근거 표 출력을 확인합니다.</p>
    </div>
  </div>
</section>

<section class="section">
  <div class="section-head">
    <span class="section-kicker">How Provenance Works</span>
    <h2>화면 버튼에서 DB 테이블까지, 단계마다 근거를 겁니다</h2>
    <p>정적 분석(언어 서버·트리시터·SQL 파서)이 먼저 정확한 호출과 테이블 접근을 찾고, AI는 그 근거를 읽어 설명합니다.</p>
  </div>
  <div class="diagram-card">
    {_flow_diagram("ko")}
    <div class="drift-strip">
      <span class="badge badge-warn">원본 변경 감지 (4b)</span>
      <div>기록한 뒤 파일의 SHA-256 해시가 달라지면 옛 근거를 표에서 자동으로 빼고, <strong>기록 당시 내용과 지금 내용을 나란히 비교</strong>해서 알려 줍니다.</div>
    </div>
  </div>
</section>

<section class="section">
  <div class="section-head">
    <span class="section-kicker">Interactive Feature Explorer</span>
    <h2>질문 하나로 어디까지 찾아 주나요?</h2>
    <p>탭을 눌러 변경 영향 추적, 테이블 CRUD·빈 값 추적, 비공개 작업 일지, 다중 위키 연결 흐름을 확인하세요.</p>
  </div>
  <div class="explorer-card" data-tab-group="features">
    <div class="tab-bar">
      <button class="tab-btn active" type="button" data-tab="impact">1. 영향 추적</button>
      <button class="tab-btn" type="button" data-tab="crud">2. CRUD·빈 값</button>
      <button class="tab-btn" type="button" data-tab="log">3. 작업 일지</button>
      <button class="tab-btn" type="button" data-tab="multi">4. 위키 간 연결</button>
    </div>
    <div class="tab-panel active" data-panel="impact">
      <div class="explorer-grid">
        <div>{feat_impact}<p class="tab-note">함수·API·테이블에서 시작해 몇 단계 떨어져 있든 이어진 화면, API, 예약 작업, 큐를 저장소별로 찾습니다. <a href="{g4}">4. 물어보기 →</a></p></div>
        <div>{_impact_svg()}</div>
      </div>
    </div>
    <div class="tab-panel" data-panel="crud">
      <div class="explorer-grid">
        <div>{feat_crud}<p class="tab-note">테이블 이름만 물으면 함수마다 한 줄씩 <strong>C/R/U/D</strong> 줄 번호 표가 나옵니다. 빈 값 여부는 <code>생길 수 있음</code> / <code>비는 경우를 찾지 못함</code> / <code>모름</code>으로 판정합니다.</p></div>
        <div class="crud-wrap">
          <table style="width:100%;border-collapse:collapse;font-size:13px;">
            <thead><tr><th style="border:1px solid var(--border);padding:7px;background:var(--bg-alt);">함수</th><th style="border:1px solid var(--border);padding:7px;background:var(--bg-alt);">C</th><th style="border:1px solid var(--border);padding:7px;background:var(--bg-alt);">R</th><th style="border:1px solid var(--border);padding:7px;background:var(--bg-alt);">U</th><th style="border:1px solid var(--border);padding:7px;background:var(--bg-alt);">D</th></tr></thead>
            <tbody>
              <tr><td style="border:1px solid var(--border);padding:7px;"><code>OrderStore.save</code></td><td style="border:1px solid var(--border);padding:7px;color:var(--rust);font-weight:700;">:14</td><td style="border:1px solid var(--border);padding:7px;"></td><td style="border:1px solid var(--border);padding:7px;">:41</td><td style="border:1px solid var(--border);padding:7px;"></td></tr>
              <tr><td style="border:1px solid var(--border);padding:7px;"><code>OrderQuery.find</code></td><td style="border:1px solid var(--border);padding:7px;"></td><td style="border:1px solid var(--border);padding:7px;color:var(--teal);font-weight:700;">:27</td><td style="border:1px solid var(--border);padding:7px;"></td><td style="border:1px solid var(--border);padding:7px;"></td></tr>
              <tr><td style="border:1px solid var(--border);padding:7px;"><code>OrderBatch.purge</code></td><td style="border:1px solid var(--border);padding:7px;"></td><td style="border:1px solid var(--border);padding:7px;">:18</td><td style="border:1px solid var(--border);padding:7px;"></td><td style="border:1px solid var(--border);padding:7px;">?</td></tr>
            </tbody>
          </table>
          <p class="tab-note">빈 칸 = 읽었고 없음 · <code>?</code> = 코드만으로 정하지 못함</p>
        </div>
      </div>
    </div>
    <div class="tab-panel" data-panel="log">
      <div class="explorer-grid">
        <div>{feat_log}<p class="tab-note">한 일·결정·교훈을 비공개로 남기고 수정 전 관련 교훈만 꺼냅니다. <a href="{worklog}">작업 일지 안내 →</a></p></div>
        <div>{_worklog_svg()}</div>
      </div>
    </div>
    <div class="tab-panel" data-panel="multi">
      <div class="explorer-grid">
        <div>{feat_multi}<p class="tab-note">GitHub·GitLab 무관(<code>kb.id</code> 식별, <code>--as</code> 중복 이름 구분). 원문을 복사하지 않고 <code>refers_to</code>·<code>same_as</code>로 잇고 <code>same</code>·<code>changed</code>·<code>gone</code>·<code>unchecked</code> 상태를 <code>C20_links</code>로 감시합니다. <a href="{ref_doc}#다른-kb의-항목과-잇기">위키 간 연결 안내 →</a></p></div>
        <div>{_hub_svg()}</div>
      </div>
    </div>
  </div>
</section>

<section class="section">
  <div class="section-head">
    <span class="section-kicker">Why KAG?</span>
    <h2>벡터 RAG, 전체 주입 CAG와 무엇이 다른가요?</h2>
    <p>문서가 바뀌면 바로 알아채고, 적은 토큰으로 정확한 파일·줄 번호만 넘깁니다. <a href="{rag_doc}">비교 문서 보기 →</a></p>
  </div>
  <div class="compare-grid">
    <div class="compare-card"><span class="badge badge-warn">벡터 RAG</span><h3>비슷한 조각을 가져옵니다</h3><ul><li>벡터 DB와 임베딩 API 비용이 계속 듭니다</li><li>다단계 호출·테이블 연결 고리가 쉽게 끊깁니다</li><li>원본이 바뀌어도 낡은 조각이 섞입니다</li></ul></div>
    <div class="compare-card"><span class="badge badge-warn">전체 주입 CAG</span><h3>자료를 통째로 넣습니다</h3><ul><li>문서·코드가 늘수록 토큰 비용이 급증합니다</li><li>관계가 복잡하면 누락과 환각이 생깁니다</li><li>저장소 여러 개를 한 번에 넣기 어렵습니다</li></ul></div>
    <div class="compare-card highlight"><span class="badge badge-ok">AnchorWiki (KAG)</span><h3>정적 분석으로 근거를 먼저 찾습니다</h3><ul><li>로컬 SQLite(FTS5) + Git SQL 파일만으로 동작</li><li>함수→API→테이블 멀티홉 경로와 CRUD 표 제공</li><li>SHA-256 해시로 바뀐 원본 즉시 분리·비교</li></ul></div>
  </div>
  <p class="compare-scroll-hint">← 표를 좌우로 밀어서 다른 도구와 비교해 보세요 →</p>
  <div class="compare-matrix-wrap">
    <table class="compare-matrix">
      <thead>
        <tr>
          <th>비교 항목</th>
          <th>수동 팀 위키<small>Notion · Confluence · GitHub Wiki</small></th>
          <th>클라우드 AI 코드 위키<small>DeepWiki · CodeWiki류</small></th>
          <th>벡터 코드 검색 · RAG<small>@Codebase · 임베딩 DB</small></th>
          <th>로컬 마크다운 기억<small>CLAUDE.md · Obsidian</small></th>
          <th class="col-aw">AnchorWiki<small>정적 분석 + Git SQL + SQLite KAG</small></th>
        </tr>
      </thead>
      <tbody>
        <tr><th>실행 위치·코드 보안</th><td>클라우드 서버 저장</td><td>외부 서버에 저장소 업로드·연동 필요</td><td>임베딩 API·벡터 DB 필요</td><td>내 컴퓨터 마크다운 파일</td><td class="col-aw">100% 내 컴퓨터 (서버·벡터 DB·API 키 0개, Git에는 위치·해시·짧은 요약만 공유)</td></tr>
        <tr><th>화면→API→함수→DB 추적</th><td>사람이 직접 그려야 함</td><td>AI가 읽고 설명 문장 생성</td><td>비슷한 조각만 검색(다단계 끊김)</td><td>연결 추적 없음</td><td class="col-aw">언어 서버·SQL 파서가 멀티홉 깨지는 곳 + 테이블별 C/R/U/D 줄 번호 + NULL 전파까지 정적 확정</td></tr>
        <tr><th>답변 근거·환각 통제</th><td>문서 링크 수동 관리</td><td>요약문 중심이라 추측 구분 어려움</td><td>“이 파일 근처” 청크 제시</td><td>프롬프트 지시에만 의존</td><td class="col-aw">모든 근거에 파일:줄·커밋 고정 + [tool-checked] / [confirmed] / [미확인] 강제 분리, 못 이은 곳은 gap</td></tr>
        <tr><th>변경 다음 날 (신선도)</th><td>사람이 안 고치면 즉시 낡음</td><td>재색인 전까지 옛 설명 유지</td><td>옛 청크와 새 코드가 섞여 나옴</td><td>직접 고치기 전까지 옛 규칙 유지</td><td class="col-aw">AI 호출 0회 SHA-256 비교로 바뀐 근거 즉시 격리 + 기록 당시·현재 원문 나란히 대조(4b)</td></tr>
        <tr><th>다중 저장소·기획·화면</th><td>문서만 따로 존재</td><td>주로 단일 저장소 요약</td><td>코드 청크 위주</td><td>폴더 안 메모 위주</td><td class="col-aw">다중 Git 저장소 + Figma + Confluence + Jira를 한 그래프로 연결 (--every-kb)</td></tr>
        <tr><th>작업 일지·교훈 기억</th><td>별도 페이지 수동 정리</td><td>없음</td><td>없음</td><td>길어질수록 매 턴 토큰 급증</td><td class="col-aw">anc log 내장 — 한 일·결정·교훈을 비공개로 쌓고 수정 파일(--files)에 맞는 교훈만 호출</td></tr>
        <tr><th>에이전트 호환·토큰 비용</th><td>본문 전체를 읽어 토큰 큼</td><td>주로 브라우저 열람용</td><td>매 질문 임베딩 + 다수 청크 투입</td><td>매 턴 긴 마크다운 반복 주입</td><td class="col-aw">Claude · Codex · Antigravity · Gemini 동시 지원 + 필요한 줄(--max-bytes)만 전달</td></tr>
        <tr><th>가장 잘 맞는 곳</th><td>긴 서사형 문서·전사 포털</td><td>공개 오픈소스 빠른 둘러보기</td><td>비슷한 코드 조각 찾기</td><td>짧은 고정 규칙 몇 줄</td><td class="col-aw">여러 저장소·문서·결정을 근거와 함께 팀·AI가 매일 정확히 조회·검증할 때</td></tr>
      </tbody>
    </table>
  </div>
  <div class="tradeoff-box">
    <strong>솔직한 한계와 함께 쓰는 법</strong>
    <ul>
      <li>긴 줄글 온보딩 문서나 비개발 직군용 자유 편집 포털은 Notion·Confluence가 더 편합니다. AnchorWiki는 그 문서와 Jira·Figma를 가져와 실제 코드·테이블과 이어 줄 때 진가를 발휘합니다.</li>
      <li>커밋된(원격 저장소 소스는 push된) 내용을 기준으로 읽으며, 정적 호출·테이블 지도를 그릴 때는 언어 서버(<code>anc install &lt;언어&gt;</code>)가 필요합니다.</li>
      <li>아직 지원하지 않는 언어나 실행 중에 조립되는 동적 SQL·주소는 억지로 추측하지 않고 <code>gap</code>(빈 곳) 또는 <code>모름</code>으로 남깁니다.</li>
    </ul>
  </div>
</section>

<section class="section">
  <div class="section-head">
    <span class="section-kicker">Architecture &amp; Storage</span>
    <h2>팀과 안전하게 공유하는 저장 구조</h2>
    <p>Git에는 본문 대신 위치·해시·짧은 요약만 올라가고, 빠른 검색은 각 컴퓨터의 SQLite DB가 맡습니다.</p>
  </div>
  <div class="diagram-card">{_storage_diagram("ko")}</div>
  <div class="arch-preview">
    <div class="arch-preview-bar"><span>헥사고날 전체 아키텍처 (대화형 다이어그램)</span><a href="{arch_html}" target="_blank" rel="noopener noreferrer">전체 화면으로 열기 ↗</a></div>
    <iframe src="{arch_html}?embed=1" title="AnchorWiki Hexagonal Architecture Diagram" loading="lazy"></iframe>
    <div class="arch-mobile-cta"><p>모바일에서는 전체 화면으로 열어 확대·이동하며 보는 것이 편합니다.</p><a class="btn btn-teal" href="{arch_html}" target="_blank" rel="noopener noreferrer">대화형 구조도 열기 ↗</a></div>
  </div>
</section>

<section class="section">
  <div class="section-head"><span class="section-kicker">Choose Your Path</span><h2>상황에 맞는 안내서부터 시작하세요</h2></div>
  <div class="role-grid">
    <div class="role-card"><span class="badge badge-tool">5분 시작</span><h3>이미 팀에 위키가 있어요</h3><p>합류해서 평소 말로 묻고 배지 뜻을 읽는 법만 보면 됩니다.</p><div class="role-links"><a href="{g1}#기존-팀-지식-베이스에-합류하기">기존 팀 위키에 합류하기 →</a><a href="{g4}">4. 물어보기·영향 추적 →</a><a href="{badges}">6. 답에 붙는 표시 읽기 →</a></div></div>
    <div class="role-card"><span class="badge badge-rust">1~5단계</span><h3>우리 팀 위키를 처음 만들어요</h3><p>서점 예제로 저장소 연결, 지도, 빈 곳 채우기, 맞추기까지 따라 합니다.</p><div class="role-links"><a href="{g1}">1. 팀 지식 베이스 시작하기 →</a><a href="{g2}">2. 저장소를 연결하고 지도 그리기 →</a><a href="{g3}">3. 빈 곳 채우기 · 5. 맞추기 →</a></div></div>
    <div class="role-card"><span class="badge badge-ok">개인·리더</span><h3>작업 일지와 교훈부터 쌓을래요</h3><p>오늘 한 일, 결정, 실수에서 배운 교훈을 비공개로 모아 꺼내 씁니다.</p><div class="role-links"><a href="{worklog}">작업 일지와 교훈 안내서 →</a><a href="{g5}">바뀐 뒤에 맞추기 →</a><a href="{ref_doc}">자세한 설정과 커넥터 →</a></div></div>
  </div>
  <div class="stack-grid">
    <div class="stack-card"><h4>AI 에이전트</h4><p>Claude Code, Codex CLI, Antigravity, Gemini CLI (플러그인·가드·스킬 호환)</p></div>
    <div class="stack-card"><h4>지도 · 언어 서버</h4><p>TypeScript/JS, Java, Spring, Python, Vue, Angular, PHP/Laravel</p></div>
    <div class="stack-card"><h4>DB · ORM · 큐</h4><p>MySQL, PostgreSQL, JDBC, JPA, MyBatis, Eloquent, Prisma, TypeORM, SQLAlchemy, RabbitMQ, Kafka, SQS</p></div>
    <div class="stack-card"><h4>외부 도구 연결</h4><p>Figma 화면, Confluence 페이지, Jira 티켓 (Git·문서·법령·논문 기본 지원)</p></div>
  </div>
  <div style="margin-top:24px;text-align:center;"><img src="{banner}" alt="AnchorWiki banner" style="max-width:100%;height:auto;border-radius:14px;border:1px solid var(--border);"></div>
</section>
"""
    return render_shell(out, "모든 답에 근거를 걸어 둡니다", "ko", main, is_landing=True, active_top="home")


def _landing_en() -> str:
    out = "en/index.html"
    install_guide = rel_href(out, "docs/guide/en/install.html")
    g1 = rel_href(out, "docs/guide/en/start-a-team-kb.html")
    g2 = rel_href(out, "docs/guide/en/connect-repositories.html")
    g3 = rel_href(out, "docs/guide/en/fill-gaps.html")
    g4 = rel_href(out, "docs/guide/en/ask.html")
    badges = rel_href(out, "docs/guide/en/badges.html")
    worklog = rel_href(out, "docs/work-log.html")
    overview = rel_href(out, "en/overview.html")
    arch_html = rel_href(out, "docs/diagrams/kag-architecture.html")
    rag_doc = rel_href(out, "docs/rag-vs-cag-vs-kag.html")
    banner = rel_href(out, "docs/assets/banner.svg")

    install_oneline = _code_block("curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.sh | sh\nanc doctor")
    install_plugin = _code_block("# Claude Code\nclaude plugin marketplace add ko-itbuddy/anchorwiki\nclaude plugin install anchorwiki@anchorwiki-marketplace\n# Codex CLI\ncodex plugin marketplace add ko-itbuddy/anchorwiki\ncodex plugin add anchorwiki@anchorwiki-marketplace\n# Antigravity / Gemini CLI\nagy plugin install <folder>\ngemini extensions install <folder>\n# Required once for all plugins\nanc install parsers --yes")
    install_clone = _code_block('git clone https://github.com/ko-itbuddy/anchorwiki.git\ncd anchorwiki\nuv run scripts/install.py --verify\nuv run scripts/answer.py --kb examples/shop/kb "refund policy"')
    feat_impact = _code_block('anc answer "what breaks if check_refund_window is removed?"\nanc answer "what should I check before changing the orders table?"')
    feat_crud = _code_block('anc answer "orders"\nanc map --follow orders.receiver_name\nanc answer "what if orders.receiver_name is empty?"')
    feat_log = _code_block('anc log add done "[pay] Document payment retry conditions"\nanc log learn "Duplicate webhook charged twice" "Filter duplicate webhooks first" --project pay --when "editing payment webhooks" --files src/pay/webhook.py\nanc log lessons --files src/pay/webhook.py\nanc log ask --when 7d\nanc log report --week this')
    feat_multi = _code_block('anc answer --every-kb "refund policy"\nanc link find team-docs "refund"\nanc link add rule.refund_api team-docs rule.refund_policy --rel refers_to\nanc link scan team-docs --apply\nanc link list')

    main = f"""
<section class="hero">
  <div>
    <div class="hero-badge">v0.8.2 · Local KAG Knowledge Base</div>
    <h1>Every answer, <br>pinned to its source</h1>
    <p class="lead">Stop AI agents from forgetting decisions or guessing links. AnchorWiki uses <strong>local static analysis</strong> to connect code across repositories with docs, Jira, Confluence, Figma and work logs—pinning every answer to a <strong>file:line and commit hash</strong>. Anything unverified stays marked <code>unverified</code>.</p>
    <div class="pill-row">
      <span class="pill">Zero vector DB · Zero API key</span>
      <span class="pill">File:line &amp; commit-pinned</span>
      <span class="pill">Claude · Codex · Antigravity · Gemini</span>
    </div>
    <div class="cta-row">
      <a class="btn btn-primary" href="{g1}">Start Step 1 Guide →</a>
      <a class="btn btn-teal" href="{install_guide}">One-line Install</a>
      <a class="btn" href="{overview}">Full README</a>
    </div>
  </div>
  <div class="install-box" data-tab-group="install">
    <div class="tab-bar">
      <button class="tab-btn active" type="button" data-tab="one-line">One-line Install</button>
      <button class="tab-btn" type="button" data-tab="plugin">AI Plugin</button>
      <button class="tab-btn" type="button" data-tab="clone">Clone &amp; Try</button>
    </div>
    <div class="tab-panel active" data-panel="one-line">
      {install_oneline}
      <p class="tab-note">Run <code>anc</code> from any folder on macOS and Linux. <strong>Windows:</strong> use <code>git clone</code> + <code>uv</code> today (one-line installer planned in #220).</p>
    </div>
    <div class="tab-panel" data-panel="plugin">
      {install_plugin}
      <p class="tab-note">Run <code>anc install parsers --yes</code> once after installing any plugin.</p>
    </div>
    <div class="tab-panel" data-panel="clone">
      {install_clone}
      <p class="tab-note">Verify the runtime and inspect a real provenance table on the sample shop KB (in Korean).</p>
    </div>
  </div>
</section>

<section class="section">
  <div class="section-head">
    <span class="section-kicker">How Provenance Works</span>
    <h2>From UI button to DB table, pinned at every hop</h2>
    <p>Static analysis (LSP, tree-sitter, SQL parser) discovers verified edges first. AI reads the evidence and explains it—never inventing links.</p>
  </div>
  <div class="diagram-card">
    {_flow_diagram("en")}
    <div class="drift-strip">
      <span class="badge badge-warn">Drift Detection (4b)</span>
      <div>Whenever an original file changes (SHA-256 mismatch), stale evidence is separated from the main table and shown <strong>side by side: recorded vs. current</strong>.</div>
    </div>
  </div>
</section>

<section class="section">
  <div class="section-head">
    <span class="section-kicker">Interactive Feature Explorer</span>
    <h2>What can one question uncover?</h2>
    <p>Switch tabs to inspect blast-radius tracing, table CRUD &amp; NULL flow, private work logs, and multi-wiki hub queries.</p>
  </div>
  <div class="explorer-card" data-tab-group="features">
    <div class="tab-bar">
      <button class="tab-btn active" type="button" data-tab="impact">1. Impact Tracing</button>
      <button class="tab-btn" type="button" data-tab="crud">2. CRUD &amp; NULL</button>
      <button class="tab-btn" type="button" data-tab="log">3. Work Log</button>
      <button class="tab-btn" type="button" data-tab="multi">4. Cross-Wiki Links</button>
    </div>
    <div class="tab-panel active" data-panel="impact">
      <div class="explorer-grid">
        <div>{feat_impact}<p class="tab-note">Follows links across any number of hops to list reachable screens, APIs, scheduled jobs and queues by repository. <a href="{g4}">Guide 4: Ask questions →</a></p></div>
        <div>{_impact_svg()}</div>
      </div>
    </div>
    <div class="tab-panel" data-panel="crud">
      <div class="explorer-grid">
        <div>{feat_crud}<p class="tab-note">Ask a table name alone for a per-function <strong>C/R/U/D</strong> line-number matrix. Column nullability reports <code>can happen</code>, <code>no case found</code>, or <code>unknown</code>.</p></div>
        <div class="crud-wrap">
          <table style="width:100%;border-collapse:collapse;font-size:13px;">
            <thead><tr><th style="border:1px solid var(--border);padding:7px;background:var(--bg-alt);">Function</th><th style="border:1px solid var(--border);padding:7px;background:var(--bg-alt);">C</th><th style="border:1px solid var(--border);padding:7px;background:var(--bg-alt);">R</th><th style="border:1px solid var(--border);padding:7px;background:var(--bg-alt);">U</th><th style="border:1px solid var(--border);padding:7px;background:var(--bg-alt);">D</th></tr></thead>
            <tbody>
              <tr><td style="border:1px solid var(--border);padding:7px;"><code>OrderStore.save</code></td><td style="border:1px solid var(--border);padding:7px;color:var(--rust);font-weight:700;">:14</td><td style="border:1px solid var(--border);padding:7px;"></td><td style="border:1px solid var(--border);padding:7px;">:41</td><td style="border:1px solid var(--border);padding:7px;"></td></tr>
              <tr><td style="border:1px solid var(--border);padding:7px;"><code>OrderQuery.find</code></td><td style="border:1px solid var(--border);padding:7px;"></td><td style="border:1px solid var(--border);padding:7px;color:var(--teal);font-weight:700;">:27</td><td style="border:1px solid var(--border);padding:7px;"></td><td style="border:1px solid var(--border);padding:7px;"></td></tr>
              <tr><td style="border:1px solid var(--border);padding:7px;"><code>OrderBatch.purge</code></td><td style="border:1px solid var(--border);padding:7px;"></td><td style="border:1px solid var(--border);padding:7px;">:18</td><td style="border:1px solid var(--border);padding:7px;"></td><td style="border:1px solid var(--border);padding:7px;">?</td></tr>
            </tbody>
          </table>
          <p class="tab-note">Empty = read and none · <code>?</code> = undecided from code alone</p>
        </div>
      </div>
    </div>
    <div class="tab-panel" data-panel="log">
      <div class="explorer-grid">
        <div>{feat_log}<p class="tab-note">Track work done, decisions and lessons privately; recall lessons matching edited files. <a href="{worklog}">Work log guide (KO) →</a></p></div>
        <div>{_worklog_svg()}</div>
      </div>
    </div>
    <div class="tab-panel" data-panel="multi">
      <div class="explorer-grid">
        <div>{feat_multi}<p class="tab-note">Works across GitHub &amp; GitLab (<code>kb.id</code> identity, <code>--as</code> alias for duplicate names). Connect via <code>refers_to</code> or <code>same_as</code> without copying content; <code>C20_links</code> flags <code>same</code>, <code>changed</code>, <code>gone</code>, or <code>unchecked</code> drift. Also supports <code>anc split</code> and <code>anc move_wiki</code>.</p></div>
        <div>{_hub_svg()}</div>
      </div>
    </div>
  </div>
</section>

<section class="section">
  <div class="section-head">
    <span class="section-kicker">Why KAG?</span>
    <h2>How is AnchorWiki different from RAG and CAG?</h2>
    <p>Detect stale originals instantly and pass only exact lines and file citations to your AI. <a href="{rag_doc}">Read comparison (KO) →</a></p>
  </div>
  <div class="compare-grid">
    <div class="compare-card"><span class="badge badge-warn">Vector RAG</span><h3>Fetches similar chunks</h3><ul><li>Ongoing vector DB and embedding API costs</li><li>Multi-hop call and table chains break easily</li><li>Stale chunks stay mixed in after edits</li></ul></div>
    <div class="compare-card"><span class="badge badge-warn">Full-Context CAG</span><h3>Stuffs everything into context</h3><ul><li>Token cost grows quickly as repos expand</li><li>Complex relations still trigger hallucinations</li><li>Hard to span multiple repositories at once</li></ul></div>
    <div class="compare-card highlight"><span class="badge badge-ok">AnchorWiki (KAG)</span><h3>Static analysis finds evidence first</h3><ul><li>Runs on local SQLite (FTS5) + Git SQL text only</li><li>Provides multi-hop paths and per-table CRUD</li><li>SHA-256 hashes isolate drifted originals at once</li></ul></div>
  </div>
  <p class="compare-scroll-hint">Scroll horizontally to compare all tools.</p>
  <div class="compare-matrix-wrap">
    <table class="compare-matrix">
      <thead>
        <tr>
          <th>Dimension</th>
          <th>Manual Team Wikis<small>Notion · Confluence · GitHub Wiki</small></th>
          <th>Cloud AI Code Wikis<small>DeepWiki / CodeWiki-style</small></th>
          <th>Vector Code Search · RAG<small>@Codebase · Embedding DB</small></th>
          <th>Local Markdown Memory<small>CLAUDE.md · Obsidian</small></th>
          <th class="col-aw">AnchorWiki<small>Static Analysis + Git SQL + SQLite KAG</small></th>
        </tr>
      </thead>
      <tbody>
        <tr><th>Where it runs &amp; privacy</th><td>Cloud servers</td><td>Repo uploaded or linked externally</td><td>Embedding API &amp; vector DB</td><td>Local Markdown files</td><td class="col-aw">100% local (zero servers, vector DBs, or API keys; Git shares locations, hashes &amp; short summaries only)</td></tr>
        <tr><th>UI→API→Function→DB trace</th><td>Drawn by hand</td><td>AI-generated prose summary</td><td>Similar chunks only (chains break)</td><td>No link tracing</td><td class="col-aw">LSP &amp; SQL parsers trace multi-hop blast radius, per-table C/R/U/D lines, and NULL flow deterministically</td></tr>
        <tr><th>Citations &amp; hallucination</th><td>Manual doc links</td><td>Prose blends facts and guesses</td><td>&ldquo;Near this file&rdquo; chunks</td><td>Prompt instructions only</td><td class="col-aw">Every claim pinned to file:line + commit; [tool-checked] / [confirmed] / [unverified] split; gaps stay open</td></tr>
        <tr><th>Day after edits (freshness)</th><td>Stale until edited by hand</td><td>Old summary until re-index</td><td>Old chunks mix with new code</td><td>Old rules until edited</td><td class="col-aw">Zero-AI SHA-256 check isolates drifted evidence and compares recorded vs. current excerpts (4b)</td></tr>
        <tr><th>Multi-repo + specs &amp; UI</th><td>Docs live separately</td><td>Mostly single-repo summary</td><td>Mostly code chunks</td><td>Folder-local notes</td><td class="col-aw">Links Git repos, Figma, Confluence &amp; Jira in one graph (--every-kb)</td></tr>
        <tr><th>Work log &amp; lessons</th><td>Manual separate pages</td><td>None</td><td>None</td><td>Long files inflate token cost</td><td class="col-aw">Built-in anc log stores decisions &amp; lessons privately and recalls matches by edited --files</td></tr>
        <tr><th>Agents &amp; token cost</th><td>Loads full pages</td><td>Browser-oriented reading</td><td>Embeddings + many chunks</td><td>Long Markdown every turn</td><td class="col-aw">Claude · Codex · Antigravity · Gemini supported; static filter + --max-bytes cap</td></tr>
        <tr><th>Best fit</th><td>Long narrative docs &amp; portals</td><td>Touring public OSS repos</td><td>Finding similar snippets</td><td>A few short static rules</td><td class="col-aw">Teams &amp; AI agents verifying code, docs and decisions every day with evidence</td></tr>
      </tbody>
    </table>
  </div>
  <div class="tradeoff-box">
    <strong>Honest trade-offs</strong>
    <ul>
      <li>For long narrative onboarding guides or freeform portals for non-engineering teams, Notion and Confluence are more comfortable. AnchorWiki shines when it pulls those docs, Jira tickets, and Figma screens in and links them to real code and tables.</li>
      <li>It reads committed code (pushed commits for remote repo sources), and static call/table maps require installing each language server once (<code>anc install &lt;language&gt;</code>).</li>
      <li>Unsupported languages and dynamic SQL/URLs built at runtime are never guessed—they stay explicitly reported as <code>gap</code> or <code>unknown</code>.</li>
    </ul>
  </div>
</section>

<section class="section">
  <div class="section-head">
    <span class="section-kicker">Architecture &amp; Storage</span>
    <h2>Git-shared knowledge without committing raw source text</h2>
    <p>Only locations, hashes and short summaries go into Git SQL dumps. Local SQLite handles fast FTS5 and graph lookup.</p>
  </div>
  <div class="diagram-card">{_storage_diagram("en")}</div>
  <div class="arch-preview">
    <div class="arch-preview-bar"><span>Hexagonal Architecture (Interactive Diagram, KO)</span><a href="{arch_html}" target="_blank" rel="noopener noreferrer">Open full screen ↗</a></div>
    <iframe src="{arch_html}?embed=1" title="AnchorWiki Hexagonal Architecture Diagram" loading="lazy"></iframe>
    <div class="arch-mobile-cta"><p>Open full screen on mobile to pan and zoom the interactive architecture map.</p><a class="btn btn-teal" href="{arch_html}" target="_blank" rel="noopener noreferrer">Open interactive diagram ↗</a></div>
  </div>
</section>

<section class="section">
  <div class="section-head"><span class="section-kicker">Choose Your Path</span><h2>Pick the guide that fits your task</h2></div>
  <div class="role-grid">
    <div class="role-card"><span class="badge badge-tool">5 min</span><h3>Join an existing team KB</h3><p>Attach to your team's wiki, ask grounded questions and read confidence badges.</p><div class="role-links"><a href="{g1}#join-an-existing-team-knowledge-base">Join a team KB →</a><a href="{g4}">4. Ask questions →</a><a href="{badges}">6. Read answer marks →</a></div></div>
    <div class="role-card"><span class="badge badge-rust">Steps 1–5</span><h3>Build a new team KB</h3><p>Walk through the bookshop example: connect repos, draw maps, fill gaps and keep up.</p><div class="role-links"><a href="{g1}">1. Start a team KB →</a><a href="{g2}">2. Connect repos &amp; map →</a><a href="{g3}">3. Fill the gaps →</a></div></div>
    <div class="role-card"><span class="badge badge-ok">Personal</span><h3>Start with a work log</h3><p>Record decisions, work done and lessons privately and retrieve them before editing.</p><div class="role-links"><a href="{worklog}">Work log guide (KO) →</a><a href="{overview}">Full README overview →</a><a href="{REPO_URL}" target="_blank" rel="noopener noreferrer">GitHub repository ↗</a></div></div>
  </div>
  <div class="stack-grid">
    <div class="stack-card"><h4>AI Agents</h4><p>Claude Code, Codex CLI, Antigravity, Gemini CLI (plugins, guard hooks, skills)</p></div>
    <div class="stack-card"><h4>Map · Language Servers</h4><p>TypeScript/JS, Java, Spring, Python, Vue, Angular, PHP/Laravel</p></div>
    <div class="stack-card"><h4>DB · ORM · Queues</h4><p>MySQL, PostgreSQL, JDBC, JPA, MyBatis, Eloquent, Prisma, TypeORM, SQLAlchemy, RabbitMQ, Kafka, SQS</p></div>
    <div class="stack-card"><h4>Connectors</h4><p>Figma screens, Confluence pages, Jira tickets (plus Git repos, docs, laws and papers)</p></div>
  </div>
  <div style="margin-top:24px;text-align:center;"><img src="{banner}" alt="AnchorWiki banner" style="max-width:100%;height:auto;border-radius:14px;border:1px solid var(--border);"></div>
</section>
"""
    return render_shell(out, "Every answer, pinned to its source", "en", main, is_landing=True, active_top="home")
