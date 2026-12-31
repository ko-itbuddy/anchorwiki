"""Render an impact map from unified JSON or an architecture and marks pair."""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("mark_diagram")

from gungye_wiki.domain.redaction import mask_output  # noqa: E402
from scripts._output import plain_output  # noqa: E402

KINDS = ("code", "hit", "data", "wait", "none")
COLORS = {"code": "#ff1fa8", "hit": "#0a7cff", "data": "#ff8a00", "wait": "#7a3ff2", "none": "#7a828b"}
BADGES = {"code": "코드 수정", "hit": "영향", "data": "행 추가", "wait": "확인 필요", "none": "영향 없음"}


def _load(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _items(data: dict[str, Any], marks: dict[str, Any] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if "items" in data:
        items = [dict(item) for item in data["items"]]
        edges = list(data.get("edges", []))
    else:
        items = [dict(item) for item in data.get("components", [])]
        edges = list(data.get("connections", []))
        if marks is not None:
            known = {str(item["id"]) for item in items}
            unknown = sorted(set(marks) - known)
            if unknown:
                raise ValueError("marks reference unknown ids: " + ", ".join(unknown))
            for item in items:
                item.update(marks.get(str(item["id"]), {}))
    missing = [str(item.get("id", "<missing id>")) for item in items if item.get("kind") not in KINDS]
    if missing:
        raise ValueError("items missing explicit kind: " + ", ".join(missing))
    lost = [str(item["id"]) for item in items if item.get("type") == "frontend" and not item.get("way_in")]
    if lost:
        raise ValueError("frontend items missing way_in: " + ", ".join(lost))
    return items, edges


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _way_text(value: object) -> str:
    if isinstance(value, list):
        return " → ".join(str(step.get("text", "")) if isinstance(step, dict) else str(step) for step in value)
    return str(value)


def _position(item: dict[str, Any], index: int) -> tuple[float, float, float, float]:
    pos = item.get("pos", [40 + (index % 3) * 270, 45 + (index // 3) * 120])
    size = item.get("size", [210, 72])
    return float(pos[0]), float(pos[1]), float(size[0]), float(size[1])


def render(data: dict[str, Any], marks: dict[str, Any] | None = None) -> str:
    items, edges = _items(data, marks)
    positions = {str(item["id"]): _position(item, i) for i, item in enumerate(items)}
    view = data.get("meta", {}).get("viewBox", data.get("viewBox", [1000, max(300, ((len(items) + 2) // 3) * 130)]))
    width, height = int(view[0]), int(view[1])
    lines = []
    for edge in edges:
        if edge.get("from") in positions and edge.get("to") in positions:
            x1, y1, w1, h1 = positions[edge["from"]]
            x2, y2, _, h2 = positions[edge["to"]]
            lines.append(f'<line x1="{x1+w1/2}" y1="{y1+h1/2}" x2="{x2+w1/2}" y2="{y2+h2/2}" stroke="#68717c" stroke-width="2"/><text x="{(x1+x2)/2+w1/2}" y="{(y1+y2)/2+12}" class="edge">{_esc(edge.get("label", ""))}</text>')
    boxes = []
    for index, item in enumerate(items):
        x, y, w, h = positions[str(item["id"])]
        kind = item["kind"]
        badge = item.get("badge") or BADGES[kind]
        color = COLORS[kind]
        dash = ' stroke-dasharray="8 5"' if kind == "hit" else ""
        boxes.append(f'<g class="node k-{kind}" data-id="{_esc(item["id"])}"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" stroke="{color}" stroke-width="4" fill="{color}" fill-opacity=".12"{dash}/><rect x="{x+8}" y="{y-13}" width="{max(85, len(str(badge))*14)}" height="22" rx="5" fill="{color}"/><text x="{x+15}" y="{y+3}" class="badge">{_esc(badge)}</text><text x="{x+12}" y="{y+31}" class="label">{_esc(item.get("name", item.get("label", item["id"])))}</text><text x="{x+12}" y="{y+53}" class="sub">{_esc(item.get("source", item.get("sublabel", "")))}</text></g>')
    counts = {kind: sum(item["kind"] == kind for item in items) for kind in KINDS}
    controls = "".join(f'<button data-kind="{kind}" aria-pressed="true" style="--c:{COLORS[kind]}">{_esc(BADGES[kind])} {counts[kind]}</button>' for kind in KINDS if kind != "none")
    sections = []
    for kind in KINDS:
        grouped = [item for item in items if item["kind"] == kind]
        if not grouped:
            continue
        rows = []
        for item in grouped:
            evidence = "".join(f'<li>{_esc(value)}</li>' for value in item.get("evidence", []))
            way = f'<p>들어가는 길: {_esc(_way_text(item["way_in"]))}</p>' if item.get("way_in") else ""
            rows.append(f'<article><b>{_esc(item.get("name", item.get("label", item["id"])))}</b><small>{_esc(item.get("source", item.get("sublabel", "")))}</small><p>{_esc(item.get("what", ""))}</p>{way}<ul>{evidence}</ul></article>')
        sections.append(f'<section><h2 style="--c:{COLORS[kind]}">{_esc(BADGES[kind])}</h2>{"".join(rows)}</section>')
    return f'''<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{_esc(data.get("title", data.get("meta", {}).get("title", "영향 지도")))}</title>
<style>body{{font:15px system-ui;margin:0;background:#f3f5f7;color:#19212a}}header{{position:sticky;top:0;background:white;padding:14px;z-index:2}}button{{border:2px solid var(--c);background:white;border-radius:7px;padding:8px;margin:3px;cursor:pointer}}button[aria-pressed=true]{{background:var(--c);color:white}}svg{{display:block;width:100%;height:auto;background:white}}.edge{{font-size:12px;fill:#333}}.badge{{fill:white;font-size:13px;font-weight:bold}}.label{{font-weight:bold;font-size:16px}}.sub{{font-size:12px;fill:#555}}.k-none{{opacity:.25}}.off{{display:none}}.lists{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;padding:16px}}section,article{{background:white;padding:12px;border-radius:8px;margin:5px}}h2{{border-left:6px solid var(--c);padding-left:8px}}small{{display:block;color:#58616b}}</style>
<header><h1>{_esc(data.get("title", data.get("meta", {}).get("title", "영향 지도")))}</h1>{controls}</header><svg viewBox="0 0 {width} {height}" role="img" aria-label="영향 도면">{"".join(lines)}{"".join(boxes)}</svg><div class="lists">{"".join(sections)}</div>
<script>document.querySelectorAll('button[data-kind]').forEach(b=>b.onclick=()=>{{b.setAttribute('aria-pressed',b.getAttribute('aria-pressed')!=='true');document.querySelectorAll('.k-'+b.dataset.kind).forEach(n=>n.classList.toggle('off',b.getAttribute('aria-pressed')!=='true'))}});</script></html>'''


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("architecture", help="unified JSON or architecture.json")
    parser.add_argument("paths", nargs="+", help="OUT.html, marks.json OUT.html, or diagram.html marks.json OUT.html")
    args = parser.parse_args(argv)
    try:
        data = _load(args.architecture)
        if len(args.paths) == 1:
            marks, output = None, args.paths[0]
        elif len(args.paths) == 2:
            marks_path, output = args.paths
            marks = _load(marks_path)
        elif len(args.paths) == 3:
            _, marks_path, output = args.paths
            marks = _load(marks_path)
        else:
            parser.error("use architecture.json [marks.json] OUT.html")
        Path(output).write_text(mask_output(render(data, marks)), encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"FAIL mark_diagram {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
