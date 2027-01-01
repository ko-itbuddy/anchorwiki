"""Data-driven 6-language showcase landing pages (ko, en, ja, zh-CN, es, de).

Plugin-first onboarding, self-improving `gye log` loop front and center,
desktop SVG + mobile vertical flow fallbacks, dynamic version from pyproject.toml,
5-way comparison matrix, and Diataxis 4-quadrant navigation hub.
"""

from __future__ import annotations

import html
import sys
import tomllib
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from pages_theme import REPO_URL, rel_href, render_shell  # noqa: E402


def _version() -> str:
    try:
        data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        return str(data["project"]["version"])
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return "0.8"


def _code_block(code: str, lang: str = "sh") -> str:
    return (
        f'<div class="code-wrap"><button class="copy-btn" type="button">Copy</button>'
        f'<pre><code class="language-{lang}">{html.escape(code)}</code></pre></div>'
    )


def _flow_diagram(d: dict[str, Any]) -> str:
    p_title, p_badge, fk, fv = d["flow_policy"], d["flow_badge"], d["flow_foot_k"], d["flow_foot_v"]
    ml1, ml2, ml3, ml4 = d["flow_mobile_labels"]
    aria = d["flow_aria"]
    svg = f"""<svg class="only-desktop" viewBox="0 0 980 230" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{html.escape(aria)}">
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
  <text x="724" y="88" text-anchor="middle" font-size="16" font-weight="800" fill="var(--text)">orders</text>
  <text x="724" y="110" text-anchor="middle" font-size="11" font-family="ui-monospace,monospace" fill="var(--muted)">CREATE · READ</text>
  <rect x="668" y="122" width="112" height="16" rx="4" fill="#FDEEE8"/><text x="724" y="134" text-anchor="middle" font-size="9.5" font-weight="700" fill="#D95D2E">SHA-256 pinned</text>
  <line x1="804" y1="89" x2="824" y2="89" stroke="#9A6700" stroke-width="2" stroke-dasharray="4 3"/>
  <rect x="826" y="34" width="146" height="110" rx="14" fill="var(--bg-alt)" stroke="#9A6700" stroke-width="2" stroke-dasharray="5 4"/>
  <text x="899" y="60" text-anchor="middle" font-size="11" font-weight="800" fill="#9A6700">POLICY DOC</text>
  <text x="899" y="88" text-anchor="middle" font-size="12.5" font-weight="700" fill="var(--text)">{html.escape(p_title)}</text>
  <text x="899" y="110" text-anchor="middle" font-size="11" font-family="ui-monospace,monospace" fill="var(--muted)">refund-policy.md:1</text>
  <rect x="844" y="122" width="110" height="16" rx="4" fill="#FFF5D8"/><text x="899" y="134" text-anchor="middle" font-size="9.5" font-weight="700" fill="#9A6700">{html.escape(p_badge)}</text>
  <rect x="8" y="168" width="964" height="44" rx="10" fill="var(--surface)" stroke="var(--border)" stroke-width="1"/>
  <text x="26" y="195" font-size="12.5" font-weight="700" fill="var(--text)">{html.escape(fk)} <tspan font-weight="500" fill="var(--muted)">{html.escape(fv)}</tspan></text>
</svg>"""
    mobile = f"""<div class="only-mobile mflow">
  <div class="mflow-step"><div class="mflow-head"><span class="badge badge-tool">SCREEN · TS</span><span class="badge badge-tool">tool-checked</span></div><strong>placeOrder()</strong><code>web/src/api.ts:10</code></div>
  <div class="mflow-arrow">↓ {html.escape(ml1)}</div>
  <div class="mflow-step"><div class="mflow-head"><span class="badge badge-tool">API ROUTE</span><span class="badge badge-ok">confirmed:model</span></div><strong>POST /api/orders</strong><code>OrderController.java:18</code></div>
  <div class="mflow-arrow">↓ {html.escape(ml2)}</div>
  <div class="mflow-step"><div class="mflow-head"><span class="badge badge-tool">SERVICE · JAVA</span><span class="badge badge-tool">tool-checked</span></div><strong>OrderStore.save()</strong><code>OrderStore.java:14</code></div>
  <div class="mflow-arrow is-rust">↓ {html.escape(ml3)}</div>
  <div class="mflow-step is-rust"><div class="mflow-head"><span class="badge badge-rust">DB TABLE</span><span class="badge badge-rust">SHA-256</span></div><strong>orders</strong><code>CREATE · READ</code></div>
  <div class="mflow-arrow">⋯ {html.escape(ml4)}</div>
  <div class="mflow-step is-warn"><div class="mflow-head"><span class="badge badge-warn">POLICY DOC</span><span class="badge badge-warn">{html.escape(p_badge)}</span></div><strong>{html.escape(p_title)}</strong><code>refund-policy.md:1</code></div>
  <div class="mflow-note"><strong>{html.escape(fk)}</strong> {html.escape(fv)}</div>
</div>"""
    return svg + mobile


def _worklog_svg() -> str:
    return """<svg viewBox="0 0 460 214" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Self-improving gye log loop">
  <rect x="16" y="20" width="186" height="62" rx="12" fill="var(--bg-alt)" stroke="#D95D2E" stroke-width="2.2"/>
  <text x="109" y="45" text-anchor="middle" font-size="11" font-weight="800" fill="#D95D2E">1. AUTO-CAPTURE</text>
  <text x="109" y="66" text-anchor="middle" font-size="12" font-weight="700" fill="var(--text)">gye log learn --files</text>
  <line x1="202" y1="51" x2="250" y2="51" stroke="#D95D2E" stroke-width="2.4"/><polygon points="250,45 262,51 250,57" fill="#D95D2E"/>
  <rect x="262" y="20" width="182" height="62" rx="12" fill="var(--bg-alt)" stroke="#2B7A9B" stroke-width="2.2"/>
  <text x="353" y="45" text-anchor="middle" font-size="11" font-weight="800" fill="#2B7A9B">2. VERIFY</text>
  <text x="353" y="66" text-anchor="middle" font-size="12" font-weight="700" fill="var(--text)">review / confirm</text>
  <line x1="353" y1="82" x2="353" y2="114" stroke="#2B7A9B" stroke-width="2.4"/><polygon points="347,114 353,126 359,114" fill="#2B7A9B"/>
  <rect x="262" y="126" width="182" height="64" rx="12" fill="var(--surface)" stroke="#1A7F37" stroke-width="2.4"/>
  <text x="353" y="151" text-anchor="middle" font-size="11" font-weight="800" fill="#1A7F37">3. RECALL</text>
  <text x="353" y="172" text-anchor="middle" font-size="12" font-weight="700" fill="var(--text)">gye log lessons --files</text>
  <line x1="262" y1="158" x2="214" y2="158" stroke="#1A7F37" stroke-width="2.4"/><polygon points="214,152 202,158 214,164" fill="#1A7F37"/>
  <rect x="16" y="126" width="186" height="64" rx="12" fill="var(--surface)" stroke="#9A6700" stroke-width="2"/>
  <text x="109" y="151" text-anchor="middle" font-size="11" font-weight="800" fill="#9A6700">4. DRIFT &amp; SHARE</text>
  <text x="109" y="172" text-anchor="middle" font-size="12" font-weight="700" fill="var(--text)">--corrects · log share</text>
  <line x1="109" y1="126" x2="109" y2="88" stroke="#9A6700" stroke-width="2" stroke-dasharray="4 3"/>
</svg>"""


def _impact_svg() -> str:
    return """<svg viewBox="0 0 460 220" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Blast radius multi-hop graph">
  <rect x="16" y="84" width="118" height="52" rx="10" fill="#FDEEE8" stroke="#D95D2E" stroke-width="2.5"/>
  <text x="75" y="106" text-anchor="middle" font-size="10" font-weight="800" fill="#D95D2E">TARGET</text>
  <text x="75" y="124" text-anchor="middle" font-size="12" font-weight="800" fill="var(--text)">orders table</text>
  <line x1="134" y1="110" x2="182" y2="48" stroke="#2B7A9B" stroke-width="2"/>
  <line x1="134" y1="110" x2="182" y2="110" stroke="#2B7A9B" stroke-width="2"/>
  <line x1="134" y1="110" x2="182" y2="172" stroke="#D95D2E" stroke-width="2"/>
  <rect x="182" y="24" width="118" height="46" rx="9" fill="var(--bg-alt)" stroke="#2B7A9B" stroke-width="1.8"/>
  <text x="241" y="43" text-anchor="middle" font-size="9.5" font-weight="700" fill="#2B7A9B">HOP 1 · API</text>
  <text x="241" y="60" text-anchor="middle" font-size="11.5" font-weight="700" fill="var(--text)">POST /orders</text>
  <rect x="182" y="87" width="118" height="46" rx="9" fill="var(--bg-alt)" stroke="#2B7A9B" stroke-width="1.8"/>
  <text x="241" y="106" text-anchor="middle" font-size="9.5" font-weight="700" fill="#2B7A9B">HOP 1 · JOB</text>
  <text x="241" y="123" text-anchor="middle" font-size="11.5" font-weight="700" fill="var(--text)">SettlementCron</text>
  <rect x="182" y="150" width="118" height="46" rx="9" fill="var(--bg-alt)" stroke="#D95D2E" stroke-width="1.8"/>
  <text x="241" y="169" text-anchor="middle" font-size="9.5" font-weight="700" fill="#D95D2E">HOP 1 · QUEUE</text>
  <text x="241" y="186" text-anchor="middle" font-size="11.5" font-weight="700" fill="var(--text)">order.created</text>
  <line x1="300" y1="47" x2="334" y2="47" stroke="#2B7A9B" stroke-width="2"/>
  <line x1="300" y1="173" x2="334" y2="173" stroke="#9A6700" stroke-width="2" stroke-dasharray="4 3"/>
  <rect x="334" y="24" width="110" height="46" rx="9" fill="var(--surface)" stroke="#1A7F37" stroke-width="1.8"/>
  <text x="389" y="43" text-anchor="middle" font-size="9.5" font-weight="700" fill="#1A7F37">HOP 2 · UI</text>
  <text x="389" y="60" text-anchor="middle" font-size="11.5" font-weight="700" fill="var(--text)">Checkout.tsx</text>
  <rect x="334" y="150" width="110" height="46" rx="9" fill="#FFF5D8" stroke="#9A6700" stroke-width="1.8"/>
  <text x="389" y="169" text-anchor="middle" font-size="9.5" font-weight="700" fill="#9A6700">HOP 2 · UNVERIFIED</text>
  <text x="389" y="186" text-anchor="middle" font-size="11.5" font-weight="700" fill="var(--text)">InvoiceWorker</text>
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
  <text x="230" y="146" text-anchor="middle" font-size="11.5" font-weight="700" fill="#FFFFFF">gye answer --every-kb · gye link scan (Jira / Confluence / Figma)</text>
  <rect x="18" y="174" width="134" height="36" rx="8" fill="var(--surface)" stroke="var(--border)" stroke-width="1.5"/>
  <text x="85" y="196" text-anchor="middle" font-size="10.5" font-weight="700" fill="var(--teal)">same_as (key match)</text>
  <rect x="163" y="174" width="134" height="36" rx="8" fill="var(--surface)" stroke="var(--border)" stroke-width="1.5"/>
  <text x="230" y="196" text-anchor="middle" font-size="10.5" font-weight="700" fill="var(--green)">C20_links check</text>
  <rect x="308" y="174" width="134" height="36" rx="8" fill="var(--surface)" stroke="var(--border)" stroke-width="1.5"/>
  <text x="375" y="196" text-anchor="middle" font-size="10.5" font-weight="700" fill="var(--amber)">kb.id · --as alias</text>
</svg>"""


def _storage_diagram(d: dict[str, Any]) -> str:
    b1, b2, b3, b4 = d["storage_boxes"]
    svg = f"""<svg class="only-desktop" viewBox="0 0 980 185" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Storage architecture diagram">
  <rect x="12" y="28" width="210" height="122" rx="14" fill="var(--bg-alt)" stroke="#2B7A9B" stroke-width="2"/>
  <text x="117" y="58" text-anchor="middle" font-size="11.5" font-weight="800" fill="#2B7A9B">{html.escape(b1[0])}</text>
  <text x="117" y="88" text-anchor="middle" font-size="13.5" font-weight="700" fill="var(--text)">{html.escape(b1[1])}</text>
  <text x="117" y="114" text-anchor="middle" font-size="11.5" fill="var(--muted)">{html.escape(b1[2])}</text>
  <line x1="222" y1="89" x2="262" y2="89" stroke="#2B7A9B" stroke-width="2.5"/><polygon points="262,83 274,89 262,95" fill="#2B7A9B"/>
  <rect x="274" y="28" width="210" height="122" rx="14" fill="var(--bg-alt)" stroke="#1A7F37" stroke-width="2"/>
  <text x="379" y="58" text-anchor="middle" font-size="11.5" font-weight="800" fill="#1A7F37">{html.escape(b2[0])}</text>
  <text x="379" y="88" text-anchor="middle" font-size="13.5" font-weight="700" fill="var(--text)">{html.escape(b2[1])}</text>
  <text x="379" y="114" text-anchor="middle" font-size="11.5" fill="var(--muted)">{html.escape(b2[2])}</text>
  <line x1="484" y1="89" x2="524" y2="89" stroke="#1A7F37" stroke-width="2.5"/><polygon points="524,83 536,89 524,95" fill="#1A7F37"/>
  <rect x="536" y="28" width="206" height="122" rx="14" fill="var(--bg-alt)" stroke="#D95D2E" stroke-width="2.2"/>
  <text x="639" y="58" text-anchor="middle" font-size="11.5" font-weight="800" fill="#D95D2E">{html.escape(b3[0])}</text>
  <text x="639" y="88" text-anchor="middle" font-size="13.5" font-weight="700" fill="var(--text)">{html.escape(b3[1])}</text>
  <text x="639" y="114" text-anchor="middle" font-size="11.5" fill="var(--muted)">{html.escape(b3[2])}</text>
  <line x1="742" y1="89" x2="778" y2="89" stroke="#D95D2E" stroke-width="2.5"/><polygon points="778,83 790,89 778,95" fill="#D95D2E"/>
  <rect x="790" y="28" width="178" height="122" rx="14" fill="#16202E" stroke="#D95D2E" stroke-width="2"/>
  <text x="879" y="58" text-anchor="middle" font-size="11.5" font-weight="800" fill="#F07B4E">{html.escape(b4[0])}</text>
  <text x="879" y="88" text-anchor="middle" font-size="13.5" font-weight="700" fill="#FFFFFF">{html.escape(b4[1])}</text>
  <text x="879" y="114" text-anchor="middle" font-size="11" fill="#A9B8CC">{html.escape(b4[2])}</text>
</svg>"""
    mobile = (
        '<div class="only-mobile mflow">'
        + '<div class="mflow-arrow">↓</div>'.join(
            f'<div class="mflow-step"><div class="mflow-head"><span class="badge badge-tool">{html.escape(b[0])}</span></div>'
            f'<strong>{html.escape(b[1])}</strong><code>{html.escape(b[2])}</code></div>'
            for b in (b1, b2, b3, b4)
        )
        + '</div>'
    )
    return svg + mobile


_PLUGIN_SNIPPET = """claude plugin marketplace add ko-itbuddy/gungye-wiki
claude plugin install gungye-wiki@gungye-wiki-marketplace
codex plugin marketplace add ko-itbuddy/gungye-wiki
codex plugin add gungye-wiki@gungye-wiki-marketplace
agy plugin install <plugin-folder>
gye install parsers --yes"""

_ONELINE_SNIPPET = """curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex
gye install parsers --yes
gye self update
gye self uninstall --dry-run"""

_CLONE_SNIPPET_KO = """git clone https://github.com/ko-itbuddy/gungye-wiki.git
cd gungye-wiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?" """

_CLONE_SNIPPET_EN = """git clone https://github.com/ko-itbuddy/gungye-wiki.git
cd gungye-wiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "check_refund_window" """

_FEAT_LOG = """gye log learn "Duplicate webhook" "Check idempotency key first" --files src/pay/webhook.py
gye log lessons --files src/pay/webhook.py
gye log add done "[pay] Timeout retry rules"
gye log ask --when 7d"""

_FEAT_IMPACT_KO = """gye answer "check_refund_window 지우면 어디가 깨져?"
gye answer "orders 테이블 바꾸면 뭐 봐야 해?" """

_FEAT_IMPACT_EN = """gye answer "what breaks if check_refund_window is removed?"
gye answer "orders" """

_FEAT_CRUD_KO = """gye answer "orders"
gye map --follow orders.receiver_name
gye answer "orders.receiver_name 이 비면 어디서 문제가 돼?" """

_FEAT_CRUD_EN = """gye answer "orders"
gye map --follow orders.receiver_name
gye answer "what if orders.receiver_name is NULL?" """

_FEAT_MULTI_KO = """gye answer --every-kb "환불 규정이 뭐야?"
gye link add rule.refund_api team-docs rule.refund_policy --rel refers_to
gye link scan team-docs --apply
gye link list"""

_FEAT_MULTI_EN = """gye answer --every-kb "refund policy"
gye link add rule.refund_api team-docs rule.refund_policy --rel refers_to
gye link scan team-docs --apply
gye link list"""


LANDINGS: dict[str, dict[str, Any]] = {
    "ko": {
        "out": "index.html",
        "title": "누가 근거 없이 말하였는가?",
        "section": "소개 · 빠른 시작",
        "badge_suffix": "로컬 KAG 지식 베이스 · 플러그인 우선",
        "slogan": "누가 근거 없이 말하였는가?",
        "sub": "출처가 있는 사실만 증명하고, 근거 없는 짐작은 관심법 <code>heuristic</code> 배지로 격리하는 제로 환각 위키입니다.",
        "cta_primary": ("AI 플러그인으로 시작하기 →", "docs/guide/install.html#ai-플러그인으로-설치하기"),
        "cta_secondary": ("전체 README 보기", "overview.html"),
        "install_tabs": ("AI 플러그인 (권장)", "한 줄 CLI", "저장소 + 예제"),
        "upgrade_link": ("0.9.5에서 올리기 →", "docs/guide/update.html#095에서-0100으로-올리기"),
        "install_notes": (
            ("Claude Code · Codex · Antigravity · Gemini CLI에서 어느 폴더에서나 바로 묻습니다. ", "플러그인 안내 →", "docs/guide/install.html#ai-플러그인으로-설치하기"),
            ("macOS·Linux(install.sh)와 Windows PowerShell(install.ps1) 자동 설치로 CLI와 AI 플러그인·훅을 한 번에 설정하고 업데이트·깔끔 삭제합니다. ", "설치 안내 →", "docs/guide/install.html"),
            ("지어낸 쇼핑몰 예제로 AI 없이 5분 안에 실제 5단 근거 출력을 확인합니다. ", "5분 체험 →", "overview.html"),
        ),
        "flow_kicker": "Screen to Table Provenance",
        "flow_h2": "화면 버튼에서 DB 테이블까지, 단계마다 근거를 겁니다",
        "flow_policy": "환불 기간 7일",
        "flow_badge": "heuristic:미확인",
        "flow_foot_k": "근거 원칙:",
        "flow_foot_v": "이름이 비슷하다고 억지로 잇지 않습니다. 못 이은 연결은 gap 목록에 이유와 함께 남깁니다.",
        "flow_mobile_labels": ("requests (요청)", "routes (연결)", "creates (생성)", "정책 문서"),
        "flow_aria": "화면에서 테이블까지 근거 연결 흐름도",
        "feat_kicker": "Interactive Explorer",
        "feat_h2": "질문 하나, 원문 그대로의 교훈으로 무엇까지 달라지나요?",
        "feat_tabs": ("1. 자가 발전 (gye log)", "2. 영향 추적", "3. CRUD·빈 값", "4. 위키 간 연결"),
        "feat_notes": (
            ("4개 CLI의 훅이 컨텍스트 압축 뒤와 파일 편집 전에 관련 교훈을 자동으로 불러옵니다. 최대 50건·24,000자. ", "작업 일지 안내 →", "docs/work-log.html"),
            ("1a는 직접 관계와 이 항목으로 들어오는 화면·API·작업을 보여 줍니다. impact-report의 mark_diagram과 mark_screen으로 HTML/SVG 보고서를 만듭니다. ", "4. 물어보기 →", "docs/guide/ask.html"),
            ("테이블 이름만 물으면 함수별 C/R/U/D 줄 번호 표와 NULL 전파 경로가 나옵니다. ", "4. 물어보기 →", "docs/guide/ask.html"),
            ("GitHub·GitLab 무관(kb.id 식별, --as 별칭). 원문 복사 없이 refers_to/same_as와 C20_links 상태를 감시합니다. ", "위키 간 연결 →", "docs/reference.html#다른-kb의-항목과-잇기"),
        ),
        "cmp_kicker": "Why KAG?",
        "cmp_h2": "다른 위키·코드 지식 도구와 무엇이 다른가요?",
        "cmp_headers": ("비교 항목", "수동 팀 위키", "클라우드 AI 위키", "벡터 RAG", "로컬 마크다운", "Gungye Wiki"),
        "cmp_rows": (
            ("실행 위치·보안", "클라우드", "외부 업로드", "임베딩 API·DB", "로컬 파일", "100% 로컬 · API 키 0"),
            ("화면→API→DB 추적", "수동 작성", "AI 요약 문장", "비슷한 조각", "없음", "멀티홉·CRUD·NULL 확정"),
            ("근거·환각 통제", "수동 링크", "추측 혼재 가능", "근처 청크", "프롬프트 의존", "파일:줄·커밋 + 미확인/gap"),
            ("변경 다음 날", "즉시 낡음", "재색인 전 구판", "신/구 혼재", "직접 수정 전 구판", "AI 0회 SHA-256 비교"),
            ("교훈·자가 발전", "수동 정리", "없음", "없음", "토큰 비대화", "맞는 교훈을 원문 그대로·유통기한 경고"),
        ),
        "storage_kicker": "Zero Server Architecture",
        "storage_h2": "팀과 안전하게 공유하는 저장 구조",
        "storage_boxes": (
            ("1. SOURCES", "Git · Docs · Design", "코드 · Figma · Confluence · Jira"),
            ("2. STATIC ENGINE", "LSP · SQL Parser", "AI 호출 0회 정적 추출"),
            ("3. GIT TEXT SOT", "dumps/*.sql", "위치·해시·요약만 공유"),
            ("4. LOCAL INDEX", "kb.db (SQLite)", "로컬 고속 FTS5 검색"),
        ),
        "arch_mobile": ("모바일에서는 전체 화면으로 열어 확대·이동하며 보는 것이 편합니다.", "대화형 구조도 열기 ↗"),
        "dx_kicker": "Documentation Hub",
        "dx_h2": "목적에 맞는 문서부터 바로 여세요",
        "dx_cards": (
            ("튜토리얼 (학습)", "5분·1-5단계 따라 하기", "처음 설치하고 서점 예제로 팀 위키를 만들어 봅니다.", [("AI 플러그인 설치 →", "docs/guide/install.html#ai-플러그인으로-설치하기"), ("1. 팀 위키 시작 →", "docs/guide/start-a-team-kb.html"), ("2. 저장소 연결·지도 →", "docs/guide/connect-repositories.html")]),
            ("가이드 (문제 해결)", "실전 과업 레시피", "지금 겪는 문제(영향 추적·교훈·보안·대용량 파일)를 바로 해결합니다.", [("4. 물어보기·영향 추적 →", "docs/guide/ask.html"), ("스킬·훅·프롬프트 가이드 →", "docs/guide/hooks-and-prompts.html"), ("작업 일지·자가 발전 루프 →", "docs/work-log.html"), ("회사·Git 서비스별 보안 →", "docs/guide/company-security.html"), ("대용량 파일 (git-annex·S3·NCP·Drive) →", "docs/guide/large-files.html")]),
            ("레퍼런스 (조회)", "명령·배지·설정 규격", "배지 뜻, 헥사고날 커넥터, 다중 위키 연결 규격을 빠르게 찾습니다.", [("답에 붙는 표시 (배지) →", "docs/guide/badges.html"), ("자세한 설정과 규격 →", "docs/reference.html"), ("영향 보고서 형식 →", "docs/impact-report-format.html"), ("변경 기록 (Changelog) →", "CHANGELOG.html")]),
            ("원리 (이해)", "왜 정적 KAG인가", "RAG·CAG와의 차이, 위키 분리 기준, 저장 구조를 이해합니다.", [("RAG vs CAG vs KAG →", "docs/rag-vs-cag-vs-kag.html"), ("아키텍처 설명 →", "docs/architecture.html"), ("프로젝트별 vs 통합 위키 →", "docs/guide/one-wiki-or-many.html")]),
        ),
        "search_plain": "Gungye Wiki 모든 답에 근거를 걸어 둡니다 AI 플러그인 자가 발전 루프 gye log 영향 추적 CRUD 위키 간 연결 대용량 파일 git-annex 보안 impact-report 영향 보고서 교훈 자동 조회 훅",
    },
    "en": {
        "out": "en/index.html",
        "title": "Who spoke without a source?",
        "section": "Start Here",
        "badge_suffix": "Local KAG Knowledge Base · Plugin-First",
        "slogan": "Who spoke without a source?",
        "sub": "The wiki keeps verified facts tied to their sources and marks unsupported guesses with the <code>heuristic</code> badge.",
        "cta_primary": ("Install AI Plugin →", "docs/guide/en/install.html#install-as-an-ai-plugin"),
        "cta_secondary": ("Full README", "en/overview.html"),
        "install_tabs": ("AI Plugin (Recommended)", "One-line CLI", "Clone & Example"),
        "upgrade_link": ("Upgrade from 0.9.5 →", "docs/guide/en/update.html#from-095-to-0100"),
        "install_notes": (
            ("Ask from any project folder in Claude Code, Codex, Antigravity, or Gemini CLI. ", "Plugin guide →", "docs/guide/en/install.html#install-as-an-ai-plugin"),
            ("Auto-install CLI plus AI plugins and hooks on macOS/Linux (install.sh) and Windows PowerShell (install.ps1), with one-command update and clean uninstall. ", "Install guide →", "docs/guide/en/install.html"),
            ("Try the built-in shop example in 5 minutes with zero AI calls. ", "Overview →", "en/overview.html"),
        ),
        "flow_kicker": "Screen to Table Provenance",
        "flow_h2": "From UI button to DB table, pinned at every hop",
        "flow_policy": "7-day refund rule",
        "flow_badge": "heuristic:unverified",
        "flow_foot_k": "Principle:",
        "flow_foot_v": "Never guesses links from similar names. Unlinked hops stay listed as gaps with the reason.",
        "flow_mobile_labels": ("requests", "routes", "creates", "doc link"),
        "flow_aria": "Screen to DB table provenance flow",
        "feat_kicker": "Interactive Explorer",
        "feat_h2": "One query, every fitting lesson in its own words: what changes?",
        "feat_tabs": ("1. Self-Improving (gye log)", "2. Impact Tracing", "3. CRUD & NULL", "4. Cross-Wiki Links"),
        "feat_notes": (
            ("Hooks in four CLIs automatically recall relevant lessons after compaction and before file edits, up to 50 lessons or 24,000 characters. ", "Work Log guide →", "docs/guide/en/work-log.html"),
            ("See direct relations and incoming entry points from screens, APIs, and jobs in 1a. Use impact-report to render HTML/SVG with mark_diagram and mark_screen. ", "4. Ask questions →", "docs/guide/en/ask.html"),
            ("Get per-function C/R/U/D line tables and deterministic NULL propagation without connecting to your live DB. ", "4. Ask questions →", "docs/guide/en/ask.html"),
            ("Works across GitHub, GitLab & self-hosted Git (kb.id identity, --as aliases). Zero private text copied; C20_links tracks drift. ", "Reference (KO) →", "docs/reference.html"),
        ),
        "cmp_kicker": "Why KAG?",
        "cmp_h2": "Why KAG? Compare with other wiki and code tools",
        "cmp_headers": ("Dimension", "Manual Wikis", "Cloud AI Wikis", "Vector RAG", "Local Markdown", "Gungye Wiki"),
        "cmp_rows": (
            ("Runtime & privacy", "Cloud", "External upload", "API + vector DB", "Local files", "100% local · 0 keys"),
            ("UI→API→DB trace", "Hand-drawn", "AI prose", "Similar chunks", "None", "Multi-hop · CRUD · NULL"),
            ("Citations & trust", "Manual links", "Guesses mixed", "Nearby chunks", "Prompt-only", "file:line · unverified/gap"),
            ("Next-day freshness", "Stale fast", "Until re-index", "Old/new mix", "Manual edit", "Zero-AI SHA-256 diff"),
            ("Self-improving log", "Manual", "None", "None", "Token bloat", "Every match whole + drift alert"),
        ),
        "storage_kicker": "Zero Server Architecture",
        "storage_h2": "Git-shared knowledge without committing raw source text",
        "storage_boxes": (
            ("1. SOURCES", "Git · Docs · Design", "Code · Figma · Confluence · Jira"),
            ("2. STATIC ENGINE", "LSP · SQL Parser", "Zero-AI static extraction"),
            ("3. GIT TEXT SOT", "dumps/*.sql", "Locations, hashes & summaries"),
            ("4. LOCAL INDEX", "kb.db (SQLite)", "Fast local FTS5 search"),
        ),
        "arch_mobile": ("Open full screen on mobile to pan and zoom the interactive architecture map.", "Open interactive diagram ↗"),
        "dx_kicker": "Documentation Hub",
        "dx_h2": "Pick the path that fits what you need right now",
        "dx_cards": (
            ("Tutorials (Learn)", "Start in 5 minutes", "Install the plugin and walk through the guided bookshop example.", [("Install AI Plugin →", "docs/guide/en/install.html#install-as-an-ai-plugin"), ("1. Start a team KB →", "docs/guide/en/start-a-team-kb.html"), ("2. Connect repos & map →", "docs/guide/en/connect-repositories.html")]),
            ("How-To Guides (Do)", "Task recipes", "Solve real jobs: impact analysis, work logs, security, and large files.", [("4. Ask & trace impact →", "docs/guide/en/ask.html"), ("Hooks, skills & prompts →", "docs/guide/en/hooks-and-prompts.html"), ("Work Log & lessons →", "docs/guide/en/work-log.html"), ("Company security by Git host →", "docs/guide/en/company-security.html"), ("Large files (git-annex, S3, NCP, Drive) →", "docs/guide/en/large-files.html")]),
            ("Reference (Look up)", "Specs & badges", "Check badge meanings, connector specs, and release history.", [("Read answer marks →", "docs/guide/en/badges.html"), ("Reference (KO) →", "docs/reference.html"), ("Impact report format (KO) →", "docs/impact-report-format.html"), ("Changelog →", "CHANGELOG.html")]),
            ("Explanation (Understand)", "Architecture & trade-offs", "See why static KAG beats pure RAG/CAG and how to split wikis.", [("One wiki or many →", "docs/guide/en/one-wiki-or-many.html"), ("RAG vs CAG vs KAG (KO) →", "docs/rag-vs-cag-vs-kag.html"), ("Architecture (KO) →", "docs/architecture.html")]),
        ),
        "search_plain": "Gungye Wiki Every answer pinned to its source Why KAG AI plugin Work Log gye log impact CRUD cross-wiki git-annex security impact-report automatic lesson retrieval hooks impact reports",
    },
    "ja": {
        "out": "ja/index.html",
        "title": "出典もなしに語ったのは誰だ？",
        "section": "Start Here",
        "badge_suffix": "ローカル KAG ナレッジベース · プラグイン優先",
        "slogan": "出典もなしに語ったのは誰だ？",
        "sub": "確認した事実に出典を結び付け、裏付けのない推測には <code>heuristic</code> を付けます。",
        "cta_primary": ("AI プラグインで始める →", "docs/guide/en/install.html#install-as-an-ai-plugin"),
        "cta_secondary": ("日本語 README", "docs/i18n/README.ja.html"),
        "install_tabs": ("AI プラグイン（推奨）", "1 行 CLI", "Clone・サンプル"),
        "upgrade_link": ("0.9.5 から移行する →", "docs/guide/en/update.html#from-095-to-0100"),
        "install_notes": (
            ("Claude Code / Codex / Antigravity / Gemini CLI でどのフォルダーからでも質問できます。", "プラグイン案内 (EN) →", "docs/guide/en/install.html#install-as-an-ai-plugin"),
            ("macOS / Linux (install.sh) と Windows PowerShell (install.ps1) で CLI と AI プラグイン・フックを一括設定し、更新・クリーン削除も 1 行で行えます。", "インストール (EN) →", "docs/guide/en/install.html"),
            ("AI なしで内蔵ショップサンプルを 5 分で試せます。", "日本語 README →", "docs/i18n/README.ja.html"),
        ),
        "flow_kicker": "Screen to Table Provenance",
        "flow_h2": "画面ボタンから DB テーブルまで各段階に根拠を固定",
        "flow_policy": "返金期間 7 日",
        "flow_badge": "heuristic:unverified",
        "flow_foot_k": "原則:",
        "flow_foot_v": "似た名前で推測接続しません。未接続の箇所は理由付きで gap に残します。",
        "flow_mobile_labels": ("requests", "routes", "creates", "doc link"),
        "flow_aria": "Screen to DB table provenance flow",
        "feat_kicker": "Interactive Explorer",
        "feat_h2": "1つの質問、原文のままの教訓で何が変わる？",
        "feat_tabs": ("1. 自己改善 (gye log)", "2. 影響追跡", "3. CRUD・NULL", "4. Wiki 間リンク"),
        "feat_notes": (
            ("4 つの CLI のフックが、コンテキスト圧縮後とファイル編集前に関連する教訓を自動で取得します。最大 50 件・24,000 文字。 ", "Work Log (EN) →", "docs/guide/en/work-log.html"),
            ("1a で直接の関係と画面・API・ジョブからの入口を確認できます。impact-report の mark_diagram と mark_screen で HTML/SVG のレポートを作成します。 ", "4. Ask (EN) →", "docs/guide/en/ask.html"),
            ("関数ごとの C/R/U/D 行表と NULL 伝播を本番 DB 接続なしで判定します。", "4. Ask (EN) →", "docs/guide/en/ask.html"),
            ("GitHub・GitLab 混在でも kb.id で安全に参照し、C20_links で変化を検知します。", "Reference (KO) →", "docs/reference.html"),
        ),
        "cmp_kicker": "Why KAG?",
        "cmp_h2": "他の Wiki・コード検索ツールとの比較",
        "cmp_headers": ("項目", "手動 Wiki", "クラウド AI", "ベクトル RAG", "ローカル MD", "Gungye Wiki"),
        "cmp_rows": (
            ("実行場所", "クラウド", "外部送信要", "API + DB", "ローカル", "100% ローカル"),
            ("UI→API→DB", "手描き", "AI 要約", "類似断片", "なし", "静的マルチホップ"),
            ("根拠・幻覚対策", "手動リンク", "推測混在", "付近断片", "プロンプト", "ファイル:行・gap"),
            ("鮮度検知", "陳腐化", "再索引待ち", "新旧混在", "手動更新", "AI 0 回 SHA-256"),
            ("教訓ループ", "手動", "なし", "なし", "肥大化", "該当教訓を全文表示"),
        ),
        "storage_kicker": "Zero Server Architecture",
        "storage_h2": "原文を入れずにチーム共有する保存構造",
        "storage_boxes": (
            ("1. SOURCES", "Git · Docs · Design", "Code · Figma · Confluence · Jira"),
            ("2. STATIC ENGINE", "LSP · SQL Parser", "Zero-AI static extraction"),
            ("3. GIT TEXT SOT", "dumps/*.sql", "Locations, hashes & summaries"),
            ("4. LOCAL INDEX", "kb.db (SQLite)", "Fast local FTS5 search"),
        ),
        "arch_mobile": ("モバイルでは全画面で拡大・移動して確認できます。", "構成図を開く ↗"),
        "dx_kicker": "Documentation Hub",
        "dx_h2": "目的に合わせたガイドから始めましょう",
        "dx_cards": (
            ("チュートリアル", "学習", "プラグイン導入と 1-5 ステップの案内です。", [("AI プラグイン導入 (EN) →", "docs/guide/en/install.html#install-as-an-ai-plugin"), ("1. チーム KB 開始 (EN) →", "docs/guide/en/start-a-team-kb.html")]),
            ("ガイド", "実践", "影響追跡・自己改善ログ・セキュリティ・大容量ファイル。", [("Work Log (EN) →", "docs/guide/en/work-log.html"), ("セキュリティ (EN) →", "docs/guide/en/company-security.html"), ("大容量ファイル (EN) →", "docs/guide/en/large-files.html")]),
            ("リファレンス", "参照", "バッジ・設定・変更履歴。", [("バッジ (EN) →", "docs/guide/en/badges.html"), ("Changelog →", "CHANGELOG.html")]),
            ("解説", "理解", "設計思想と Wiki 分割の考え方。", [("分割か統合か (EN) →", "docs/guide/en/one-wiki-or-many.html"), ("Architecture (KO) →", "docs/architecture.html")]),
        ),
        "search_plain": "Gungye Wiki 日本語 ローカル KAG プラグイン 自己改善 gye log 影響追跡 CRUD Wiki 間リンク 大容量ファイル impact-report 影響レポート 教訓の自動取得フック",
    },
    "zh-CN": {
        "out": "zh-CN/index.html",
        "title": "谁在没有出处的情况下发言？",
        "section": "Start Here",
        "badge_suffix": "本地 KAG 知识库 · 插件优先",
        "slogan": "谁在没有出处的情况下发言？",
        "sub": "核实的事实附上出处，缺乏依据的推测标为 <code>heuristic</code>。",
        "cta_primary": ("安装 AI 插件开始 →", "docs/guide/en/install.html#install-as-an-ai-plugin"),
        "cta_secondary": ("简体中文 README", "docs/i18n/README.zh-CN.html"),
        "install_tabs": ("AI 插件（推荐）", "一行 CLI", "克隆与示例"),
        "upgrade_link": ("从 0.9.5 升级 →", "docs/guide/en/update.html#from-095-to-0100"),
        "install_notes": (
            ("在 Claude Code、Codex、Antigravity、Gemini CLI 的任意项目目录直接提问。", "插件指南 (EN) →", "docs/guide/en/install.html#install-as-an-ai-plugin"),
            ("在 macOS/Linux (install.sh) 与 Windows PowerShell (install.ps1) 一键安装 CLI 与 AI 插件·钩子，并支持统一更新和干净卸载。", "安装指南 (EN) →", "docs/guide/en/install.html"),
            ("无需 AI，5 分钟体验内置商城示例。", "简体中文 README →", "docs/i18n/README.zh-CN.html"),
        ),
        "flow_kicker": "Screen to Table Provenance",
        "flow_h2": "从界面按钮到数据库表，每一跳都有据可查",
        "flow_policy": "7 天退款规则",
        "flow_badge": "heuristic:unverified",
        "flow_foot_k": "原则:",
        "flow_foot_v": "绝不因名称相似乱连；未连通之处附原因保留在 gap 列表。",
        "flow_mobile_labels": ("requests", "routes", "creates", "doc link"),
        "flow_aria": "Screen to DB table provenance flow",
        "feat_kicker": "Interactive Explorer",
        "feat_h2": "一个查询、原文完整的教训：能改变什么？",
        "feat_tabs": ("1. 自我进化 (gye log)", "2. 影响追踪", "3. CRUD·NULL", "4. 跨 Wiki 链接"),
        "feat_notes": (
            ("四种 CLI 的钩子会在压缩上下文后和编辑文件前自动检索相关教训，每次最多 50 条、24,000 字符。 ", "Work Log (EN) →", "docs/guide/en/work-log.html"),
            ("1a 显示直接关系及来自页面、API 和任务的入口。用 impact-report 的 mark_diagram 和 mark_screen 生成 HTML/SVG 报告。 ", "4. Ask (EN) →", "docs/guide/en/ask.html"),
            ("无需直连数据库，获取函数级 C/R/U/D 行号表与 NULL 流向。", "4. Ask (EN) →", "docs/guide/en/ask.html"),
            ("兼容 GitHub/GitLab 混合，通过 kb.id 关联并由 C20_links 监测漂移。", "Reference (KO) →", "docs/reference.html"),
        ),
        "cmp_kicker": "Why KAG?",
        "cmp_h2": "与其他 Wiki 及代码工具对比",
        "cmp_headers": ("维度", "手动 Wiki", "云端 AI", "向量 RAG", "本地 MD", "Gungye Wiki"),
        "cmp_rows": (
            ("运行与隐私", "云端", "需上传", "API + 向量库", "本地", "100% 本地"),
            ("UI→API→DB", "手绘", "AI 摘要", "相似片段", "无", "静态多跳确定"),
            ("证据控制", "人工", "易混猜测", "附近片段", "提示词", "文件:行·gap"),
            ("次日新鲜度", "迅速过期", "待重建", "新旧混杂", "手改", "零 AI SHA-256"),
            ("教训闭环", "手动", "无", "无", "文件臃肿", "按文件完整显示"),
        ),
        "storage_kicker": "Zero Server Architecture",
        "storage_h2": "不提交源码全文的团队共享存储",
        "storage_boxes": (
            ("1. SOURCES", "Git · Docs · Design", "Code · Figma · Confluence · Jira"),
            ("2. STATIC ENGINE", "LSP · SQL Parser", "Zero-AI static extraction"),
            ("3. GIT TEXT SOT", "dumps/*.sql", "Locations, hashes & summaries"),
            ("4. LOCAL INDEX", "kb.db (SQLite)", "Fast local FTS5 search"),
        ),
        "arch_mobile": ("移动端建议全屏打开以缩放查看架构图。", "打开交互式架构图 ↗"),
        "dx_kicker": "Documentation Hub",
        "dx_h2": "按目标选择指南",
        "dx_cards": (
            ("教程", "学习", "安装插件并跟随 1–5 步示例。", [("AI 插件安装 (EN) →", "docs/guide/en/install.html#install-as-an-ai-plugin"), ("1. 启动团队 KB (EN) →", "docs/guide/en/start-a-team-kb.html")]),
            ("实践指南", "操作", "影响分析、自我进化日志、安全与大文件。", [("Work Log (EN) →", "docs/guide/en/work-log.html"), ("企业安全 (EN) →", "docs/guide/en/company-security.html"), ("大文件 (EN) →", "docs/guide/en/large-files.html")]),
            ("参考", "查询", "徽章说明、规格与更新日志。", [("徽章说明 (EN) →", "docs/guide/en/badges.html"), ("Changelog →", "CHANGELOG.html")]),
            ("原理解析", "理解", "静态 KAG 设计与分库/合库权衡。", [("分库还是合库 (EN) →", "docs/guide/en/one-wiki-or-many.html"), ("Architecture (KO) →", "docs/architecture.html")]),
        ),
        "search_plain": "Gungye Wiki 简体中文 本地 KAG 插件 自我进化 gye log 影响追踪 CRUD 跨 Wiki 大文件 impact-report 影响报告 教训自动检索钩子",
    },
    "es": {
        "out": "es/index.html",
        "title": "¿Quién habló sin citar una fuente?",
        "section": "Start Here",
        "badge_suffix": "Base KAG local · Plugin primero",
        "slogan": "¿Quién habló sin citar una fuente?",
        "sub": "Los hechos verificados van acompañados de sus fuentes. Las conjeturas sin respaldo llevan la etiqueta <code>heuristic</code>.",
        "cta_primary": ("Instalar plugin de IA →", "docs/guide/en/install.html#install-as-an-ai-plugin"),
        "cta_secondary": ("README en español", "docs/i18n/README.es.html"),
        "install_tabs": ("Plugin de IA (Rec.)", "CLI 1 línea", "Clonar + Ejemplo"),
        "upgrade_link": ("Actualizar desde 0.9.5 →", "docs/guide/en/update.html#from-095-to-0100"),
        "install_notes": (
            ("Pregunta desde cualquier carpeta en Claude Code, Codex, Antigravity o Gemini CLI.", "Guía plugin (EN) →", "docs/guide/en/install.html#install-as-an-ai-plugin"),
            ("Instalación automática de CLI, plugins y hooks en macOS/Linux (install.sh) y Windows PowerShell (install.ps1), con actualización y desinstalación limpia.", "Instalación (EN) →", "docs/guide/en/install.html"),
            ("Prueba el ejemplo sin IA en 5 minutos.", "README en español →", "docs/i18n/README.es.html"),
        ),
        "flow_kicker": "Screen to Table Provenance",
        "flow_h2": "Del botón de pantalla a la tabla BD, paso a paso",
        "flow_policy": "Reembolso 7 días",
        "flow_badge": "heuristic:unverified",
        "flow_foot_k": "Principio:",
        "flow_foot_v": "Nunca enlaza nombres parecidos por suposición. Los huecos quedan en gap con su motivo.",
        "flow_mobile_labels": ("requests", "routes", "creates", "doc link"),
        "flow_aria": "Screen to DB table provenance flow",
        "feat_kicker": "Interactive Explorer",
        "feat_h2": "Una consulta, cada lección con sus propias palabras: ¿qué cambia?",
        "feat_tabs": ("1. Automejora (gye log)", "2. Impacto", "3. CRUD · NULL", "4. Entre wikis"),
        "feat_notes": (
            ("Los hooks de cuatro CLI recuperan automáticamente las lecciones al compactar el contexto y antes de editar archivos, con un máximo de 50 lecciones y 24.000 caracteres. ", "Work Log (EN) →", "docs/guide/en/work-log.html"),
            ("1a muestra relaciones directas y entradas desde pantallas, API y tareas. Genera informes HTML/SVG con mark_diagram y mark_screen de impact-report. ", "4. Ask (EN) →", "docs/guide/en/ask.html"),
            ("Tabla C/R/U/D por función y propagación NULL sin tocar la BD en vivo.", "4. Ask (EN) →", "docs/guide/en/ask.html"),
            ("Funciona entre GitHub y GitLab por kb.id; C20_links vigila cambios.", "Reference (KO) →", "docs/reference.html"),
        ),
        "cmp_kicker": "Why KAG?",
        "cmp_h2": "Comparativa frente a otras herramientas",
        "cmp_headers": ("Criterio", "Wiki manual", "IA en nube", "RAG vectorial", "MD local", "Gungye Wiki"),
        "cmp_rows": (
            ("Privacidad", "Nube", "Subida ext.", "API + BD", "Local", "100% local"),
            ("UI→API→DB", "Manual", "Prosa IA", "Similares", "No", "Multi-hop"),
            ("Citas", "Manuales", "Conjeturas", "Cercanos", "Prompt", "archivo:línea"),
            ("Actualidad", "Obsoleta", "Reindex", "Mezcla", "Manual", "SHA-256 sin IA"),
            ("Lecciones", "Manual", "No", "No", "Crece", "Cada coincidencia completa"),
        ),
        "storage_kicker": "Zero Server Architecture",
        "storage_h2": "Conocimiento compartido en Git sin subir el código fuente",
        "storage_boxes": (
            ("1. SOURCES", "Git · Docs · Design", "Code · Figma · Confluence · Jira"),
            ("2. STATIC ENGINE", "LSP · SQL Parser", "Zero-AI static extraction"),
            ("3. GIT TEXT SOT", "dumps/*.sql", "Locations, hashes & summaries"),
            ("4. LOCAL INDEX", "kb.db (SQLite)", "Fast local FTS5 search"),
        ),
        "arch_mobile": ("Ábrelo a pantalla completa en móvil para hacer zoom.", "Abrir diagrama ↗"),
        "dx_kicker": "Documentation Hub",
        "dx_h2": "Elige la guía que necesitas ahora",
        "dx_cards": (
            ("Tutoriales", "Aprender", "Instala el plugin y sigue los pasos 1–5.", [("Plugin IA (EN) →", "docs/guide/en/install.html#install-as-an-ai-plugin"), ("1. Iniciar KB (EN) →", "docs/guide/en/start-a-team-kb.html")]),
            ("Guías", "Hacer", "Impacto, registro de lecciones, seguridad y archivos grandes.", [("Work Log (EN) →", "docs/guide/en/work-log.html"), ("Seguridad (EN) →", "docs/guide/en/company-security.html"), ("Archivos grandes (EN) →", "docs/guide/en/large-files.html")]),
            ("Referencia", "Consultar", "Etiquetas, especificaciones y cambios.", [("Etiquetas (EN) →", "docs/guide/en/badges.html"), ("Changelog →", "CHANGELOG.html")]),
            ("Explicación", "Entender", "Por qué KAG estático y cómo dividir wikis.", [("Una wiki o varias (EN) →", "docs/guide/en/one-wiki-or-many.html"), ("Architecture (KO) →", "docs/architecture.html")]),
        ),
        "search_plain": "Gungye Wiki Español KAG local plugin gye log impacto CRUD enlaces entre wikis archivos grandes impact-report informes de impacto hooks de recuperación automática de lecciones",
    },
    "de": {
        "out": "de/index.html",
        "title": "Wer hat ohne Quellenbeleg gesprochen?",
        "section": "Start Here",
        "badge_suffix": "Lokales KAG · Plugin zuerst",
        "slogan": "Wer hat ohne Quellenbeleg gesprochen?",
        "sub": "Geprüfte Fakten erhalten einen Quellenbeleg. Unbelegte Vermutungen kennzeichnet das Wiki mit <code>heuristic</code>.",
        "cta_primary": ("KI-Plugin installieren →", "docs/guide/en/install.html#install-as-an-ai-plugin"),
        "cta_secondary": ("Deutsches README", "docs/i18n/README.de.html"),
        "install_tabs": ("KI-Plugin (Empf.)", "1-Zeilen-CLI", "Clone & Beispiel"),
        "upgrade_link": ("Von 0.9.5 umsteigen →", "docs/guide/en/update.html#from-095-to-0100"),
        "install_notes": (
            ("Aus jedem Projektordner in Claude Code, Codex, Antigravity oder Gemini CLI fragen.", "Plugin-Anleitung (EN) →", "docs/guide/en/install.html#install-as-an-ai-plugin"),
            ("Auto-Installation von CLI, Plugins und Hooks unter macOS/Linux (install.sh) und Windows PowerShell (install.ps1), samt Update und sauberer Deinstallation.", "Installation (EN) →", "docs/guide/en/install.html"),
            ("Beispiel-Shop in 5 Min. ohne KI testen.", "Deutsches README →", "docs/i18n/README.de.html"),
        ),
        "flow_kicker": "Screen to Table Provenance",
        "flow_h2": "Vom Button bis zur DB-Tabelle, an jedem Schritt belegt",
        "flow_policy": "7-Tage-Erstattung",
        "flow_badge": "heuristic:unverified",
        "flow_foot_k": "Prinzip:",
        "flow_foot_v": "Keine Vermutungen bei ähnlichen Namen. Offene Stellen bleiben als gap mit Grund gelistet.",
        "flow_mobile_labels": ("requests", "routes", "creates", "doc link"),
        "flow_aria": "Screen to DB table provenance flow",
        "feat_kicker": "Interactive Explorer",
        "feat_h2": "Eine Anfrage, jede passende Lehre im Wortlaut: was ändert sich?",
        "feat_tabs": ("1. Lern-Schleife (gye log)", "2. Impact", "3. CRUD · NULL", "4. Cross-Wiki"),
        "feat_notes": (
            ("Hooks in vier CLIs rufen nach der Kontextkomprimierung und vor Dateiänderungen passende Lehren automatisch ab, bis zu 50 Lehren und 24.000 Zeichen. ", "Work Log (EN) →", "docs/guide/en/work-log.html"),
            ("1a zeigt direkte Beziehungen und Einstiegspunkte aus Screens, APIs und Jobs. impact-report erzeugt mit mark_diagram und mark_screen HTML/SVG-Berichte. ", "4. Ask (EN) →", "docs/guide/en/ask.html"),
            ("C/R/U/D-Zeilentabelle und NULL-Verlauf ohne Live-DB-Zugriff.", "4. Ask (EN) →", "docs/guide/en/ask.html"),
            ("Über GitHub & GitLab per kb.id verknüpfen; C20_links erkennt Drift.", "Reference (KO) →", "docs/reference.html"),
        ),
        "cmp_kicker": "Why KAG?",
        "cmp_h2": "Vergleich mit anderen Wissens- und Code-Tools",
        "cmp_headers": ("Kriterium", "Manuell", "Cloud-KI", "Vektor-RAG", "Lokales MD", "Gungye Wiki"),
        "cmp_rows": (
            ("Datenschutz", "Cloud", "Upload nötig", "API + DB", "Lokal", "100% lokal"),
            ("UI→API→DB", "Manuell", "KI-Prosa", "Ähnliches", "Nein", "Multi-Hop"),
            ("Belege", "Manuell", "Vermutungen", "Nahe Chunks", "Prompt", "Datei:Zeile"),
            ("Aktualität", "Veraltet", "Re-Index", "Gemischt", "Manuell", "SHA-256 ohne KI"),
            ("Lernkurve", "Manuell", "Nein", "Nein", "Bläht auf", "Jeder Treffer vollständig"),
        ),
        "storage_kicker": "Zero Server Architecture",
        "storage_h2": "In Git geteiltes Wissen ohne vollständigen Quellcode",
        "storage_boxes": (
            ("1. SOURCES", "Git · Docs · Design", "Code · Figma · Confluence · Jira"),
            ("2. STATIC ENGINE", "LSP · SQL Parser", "Zero-AI static extraction"),
            ("3. GIT TEXT SOT", "dumps/*.sql", "Locations, hashes & summaries"),
            ("4. LOCAL INDEX", "kb.db (SQLite)", "Fast local FTS5 search"),
        ),
        "arch_mobile": ("Auf Mobilgeräten im Vollbild zoomen und verschieben.", "Diagramm öffnen ↗"),
        "dx_kicker": "Documentation Hub",
        "dx_h2": "Direkt zur passenden Anleitung",
        "dx_cards": (
            ("Tutorials", "Lernen", "Plugin installieren und Schritt 1–5 folgen.", [("KI-Plugin (EN) →", "docs/guide/en/install.html#install-as-an-ai-plugin"), ("1. Team-KB starten (EN) →", "docs/guide/en/start-a-team-kb.html")]),
            ("Anleitungen", "Machen", "Impact, Lern-Schleife, Sicherheit und große Dateien.", [("Work Log (EN) →", "docs/guide/en/work-log.html"), ("Sicherheit (EN) →", "docs/guide/en/company-security.html"), ("Große Dateien (EN) →", "docs/guide/en/large-files.html")]),
            ("Referenz", "Nachschlagen", "Markierungen, Spezifikation und Changelog.", [("Markierungen (EN) →", "docs/guide/en/badges.html"), ("Changelog →", "CHANGELOG.html")]),
            ("Erklärung", "Verstehen", "Statisches KAG und Wiki-Aufteilung.", [("Ein Wiki oder mehrere (EN) →", "docs/guide/en/one-wiki-or-many.html"), ("Architecture (KO) →", "docs/architecture.html")]),
        ),
        "search_plain": "Gungye Wiki Deutsch lokales KAG Plugin gye log Impact CRUD Cross-Wiki große Dateien impact-report Auswirkungsberichte Hooks zum automatischen Abruf von Lehren",
    },
}


def _render_one(lang: str, release_html: str) -> str:
    d = LANDINGS[lang]
    out = d["out"]
    ver = _version()
    h = lambda target: html.escape(rel_href(out, target), quote=True)  # noqa: E731
    banner = h("docs/assets/banner.svg")
    clone_snip = _CLONE_SNIPPET_KO if lang == "ko" else _CLONE_SNIPPET_EN
    feat_impact = _FEAT_IMPACT_KO if lang == "ko" else _FEAT_IMPACT_EN
    feat_crud = _FEAT_CRUD_KO if lang == "ko" else _FEAT_CRUD_EN
    feat_multi = _FEAT_MULTI_KO if lang == "ko" else _FEAT_MULTI_EN
    arch_html = h("docs/diagrams/kag-architecture.html")
    arch_embed = f"{arch_html}?embed=1"
    cta1_lbl, cta1_tgt = d["cta_primary"]
    cta2_lbl, cta2_tgt = d["cta_secondary"]
    upgrade_label, upgrade_target = d["upgrade_link"]
    it1, it2, it3 = d["install_tabs"]
    in1, in2, in3 = d["install_notes"]
    ft1, ft2, ft3, ft4 = d["feat_tabs"]
    fn1, fn2, fn3, fn4 = d["feat_notes"]
    ch = d["cmp_headers"]
    cmp_body = "".join(
        f'<tr><th>{html.escape(r[0])}</th><td>{html.escape(r[1])}</td><td>{html.escape(r[2])}</td>'
        f'<td>{html.escape(r[3])}</td><td>{html.escape(r[4])}</td><td class="col-aw"><strong>{html.escape(r[5])}</strong></td></tr>'
        for r in d["cmp_rows"]
    )
    dx_html = "".join(
        f'<div class="role-card"><span class="badge badge-tool">{html.escape(k)}</span>'
        f'<h3>{html.escape(t)}</h3><p>{html.escape(desc)}</p>'
        f'<div class="role-links">'
        + "".join(f'<a href="{h(tgt)}">{html.escape(lbl)}</a>' for lbl, tgt in links)
        + '</div></div>'
        for k, t, desc, links in d["dx_cards"]
    )
    main = f"""
<section class="hero">
  <div>
    <div class="hero-badge">v{html.escape(ver)} · {html.escape(d["badge_suffix"])}</div>
    <h1>{html.escape(d["slogan"])}</h1>
    <p class="hero-sub">{d["sub"]}</p>
    <div class="hero-actions">
      <a class="btn btn-primary" href="{h(cta1_tgt)}">{html.escape(cta1_lbl)}</a>
      <a class="btn" href="{h(cta2_tgt)}">{html.escape(cta2_lbl)}</a>
      <a class="btn" href="{h(upgrade_target)}">{html.escape(upgrade_label)}</a>
    </div>
  </div>
  <div class="install-box" data-tab-group="install">
    <div class="tab-bar">
      <button class="tab-btn active" type="button" data-tab="plugin">{html.escape(it1)}</button>
      <button class="tab-btn" type="button" data-tab="one-line">{html.escape(it2)}</button>
      <button class="tab-btn" type="button" data-tab="clone">{html.escape(it3)}</button>
    </div>
    <div class="tab-panel active" data-panel="plugin">
      {_code_block(_PLUGIN_SNIPPET)}
      <p class="tab-note">{html.escape(in1[0])}<a href="{h(in1[2])}">{html.escape(in1[1])}</a></p>
    </div>
    <div class="tab-panel" data-panel="one-line">
      {_code_block(_ONELINE_SNIPPET)}
      <p class="tab-note">{html.escape(in2[0])}<a href="{h(in2[2])}">{html.escape(in2[1])}</a></p>
    </div>
    <div class="tab-panel" data-panel="clone">
      {_code_block(clone_snip)}
      <p class="tab-note">{html.escape(in3[0])}<a href="{h(in3[2])}">{html.escape(in3[1])}</a></p>
    </div>
  </div>
</section>

<div class="banner-wrap"><img src="{banner}" alt="" width="100%"></div>

<section class="section release-overview">
  {release_html}
</section>

<section class="section">
  <div class="section-head"><span class="section-kicker">{html.escape(d["flow_kicker"])}</span><h2>{html.escape(d["flow_h2"])}</h2></div>
  <div class="diagram-card">{_flow_diagram(d)}</div>
</section>

<section class="section">
  <div class="section-head"><span class="section-kicker">{html.escape(d["feat_kicker"])}</span><h2>{html.escape(d["feat_h2"])}</h2></div>
  <div class="explorer-card" data-tab-group="features">
    <div class="tab-bar">
      <button class="tab-btn active" type="button" data-tab="log">{html.escape(ft1)}</button>
      <button class="tab-btn" type="button" data-tab="impact">{html.escape(ft2)}</button>
      <button class="tab-btn" type="button" data-tab="crud">{html.escape(ft3)}</button>
      <button class="tab-btn" type="button" data-tab="multi">{html.escape(ft4)}</button>
    </div>
    <div class="tab-panel active" data-panel="log">
      <div class="explorer-grid">
        <div>{_code_block(_FEAT_LOG)}<p class="tab-note">{html.escape(fn1[0])}<a href="{h(fn1[2])}">{html.escape(fn1[1])}</a></p></div>
        <div>{_worklog_svg()}</div>
      </div>
    </div>
    <div class="tab-panel" data-panel="impact">
      <div class="explorer-grid">
        <div>{_code_block(feat_impact)}<p class="tab-note">{html.escape(fn2[0])}<a href="{h(fn2[2])}">{html.escape(fn2[1])}</a></p></div>
        <div>{_impact_svg()}</div>
      </div>
    </div>
    <div class="tab-panel" data-panel="crud">
      <div class="explorer-grid">
        <div>{_code_block(feat_crud)}<p class="tab-note">{html.escape(fn3[0])}<a href="{h(fn3[2])}">{html.escape(fn3[1])}</a></p></div>
        <div class="diagram-card" style="padding:14px;">
          <table style="width:100%;border-collapse:collapse;font-size:13px;">
            <thead><tr style="border-bottom:2px solid var(--border);text-align:left;"><th style="padding:6px;">Function</th><th style="padding:6px;">C</th><th style="padding:6px;">R</th><th style="padding:6px;">U</th><th style="padding:6px;">D</th></tr></thead>
            <tbody>
              <tr style="border-bottom:1px solid var(--border);"><td style="padding:6px;"><code>OrderStore.save</code></td><td style="padding:6px;color:var(--rust);font-weight:700;">:14</td><td style="padding:6px;"></td><td style="padding:6px;"></td><td style="padding:6px;"></td></tr>
              <tr style="border-bottom:1px solid var(--border);"><td style="padding:6px;"><code>OrderStore.find</code></td><td style="padding:6px;"></td><td style="padding:6px;color:var(--teal);font-weight:700;">:28</td><td style="padding:6px;"></td><td style="padding:6px;"></td></tr>
              <tr><td style="padding:6px;"><code>DynamicRepo.run</code></td><td style="padding:6px;">?</td><td style="padding:6px;">?</td><td style="padding:6px;">?</td><td style="padding:6px;">?</td></tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
    <div class="tab-panel" data-panel="multi">
      <div class="explorer-grid">
        <div>{_code_block(feat_multi)}<p class="tab-note">{html.escape(fn4[0])}<a href="{h(fn4[2])}">{html.escape(fn4[1])}</a></p></div>
        <div>{_hub_svg()}</div>
      </div>
    </div>
  </div>
</section>

<section class="section">
  <div class="section-head"><span class="section-kicker">{html.escape(d["cmp_kicker"])}</span><h2>{html.escape(d["cmp_h2"])}</h2></div>
  <div class="compare-matrix-wrap">
    <table class="compare-matrix">
      <thead><tr><th>{html.escape(ch[0])}</th><th>{html.escape(ch[1])}</th><th>{html.escape(ch[2])}</th><th>{html.escape(ch[3])}</th><th>{html.escape(ch[4])}</th><th class="col-aw">{html.escape(ch[5])}</th></tr></thead>
      <tbody>{cmp_body}</tbody>
    </table>
  </div>
</section>

<section class="section">
  <div class="section-head"><span class="section-kicker">{html.escape(d["storage_kicker"])}</span><h2>{html.escape(d["storage_h2"])}</h2></div>
  <div class="diagram-card">{_storage_diagram(d)}</div>
  <div class="arch-embed-wrap">
    <iframe class="arch-frame" src="{arch_embed}" width="1101" height="558" title="Gungye Wiki Architecture" loading="lazy"></iframe>
    <div class="arch-mobile-cta"><p>{html.escape(d["arch_mobile"][0])}</p><a class="btn btn-teal" href="{arch_html}" target="_blank" rel="noopener noreferrer">{html.escape(d["arch_mobile"][1])}</a></div>
  </div>
</section>

<section class="section">
  <div class="section-head"><span class="section-kicker">{html.escape(d["dx_kicker"])}</span><h2>{html.escape(d["dx_h2"])}</h2></div>
  <div class="diataxis-grid">{dx_html}</div>
</section>
"""
    return render_shell(out, d["title"], lang, main, is_landing=True, active_top="home")


def render_landing(lang: str, release_html: str) -> tuple[str, str]:
    key = lang if lang in LANDINGS else "en"
    return _render_one(key, release_html), LANDINGS[key]["search_plain"]
