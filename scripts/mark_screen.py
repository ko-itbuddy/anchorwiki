"""Create a screen-change page from a screen spec or unified impact JSON."""

from __future__ import annotations

import argparse
import base64
import html
import json
import struct
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("mark_screen")

from gungye_wiki.domain.redaction import mask_output  # noqa: E402
from scripts._output import plain_output  # noqa: E402

KINDS = ("code", "hit", "data", "wait", "none")


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as stream:
        header = stream.read(24)
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError(f"{path.name} is not a PNG with an IHDR header")
    return struct.unpack(">II", header[16:24])


def _screen(spec: dict[str, Any], wanted: str | None) -> dict[str, Any]:
    if "screens" not in spec:
        return spec
    missing = [str(item.get("id", "<missing id>")) for item in spec.get("items", []) if item.get("kind") not in KINDS]
    if missing:
        raise ValueError("items missing explicit kind: " + ", ".join(missing))
    screens = spec["screens"]
    if wanted is None:
        if len(screens) != 1:
            raise ValueError("unified JSON has multiple screens; pass --screen ID")
        return {**screens[0], "title": spec.get("title", screens[0].get("title", "화면 바뀜")),
                "way_in": next((item.get("way_in") for item in spec.get("items", []) if item.get("screen") == screens[0].get("id")), None)}
    found = next((screen for screen in screens if screen.get("id") == wanted), None)
    if found is None:
        raise ValueError(f"screen not found: {wanted}")
    item: dict[str, Any] = next((item for item in spec.get("items", []) if item.get("screen") == wanted), {})
    return {**found, "title": item.get("name", spec.get("title", "화면 바뀜")), "way_in": item.get("way_in")}


def _validate(spec: dict[str, Any], base: Path) -> None:
    if not spec.get("way_in"):
        raise ValueError("no way_in: a reader cannot find the screen without it")
    for field in ("marks", "cards"):
        missing = [str(row.get("id", row.get("mark", "<missing id>"))) for row in spec.get(field, []) if row.get("kind") not in KINDS]
        if missing:
            raise ValueError(f"{field} missing explicit kind: " + ", ".join(missing))
    for view in ("now", "after"):
        said = spec.get("size", {}).get(view)
        if said is None:
            continue
        measured = png_size(base / spec[view])
        if list(measured) != list(said):
            raise ValueError(f"size.{view} is {said}, but {spec[view]} is {list(measured)}")


def _way_markup(steps: list[dict[str, Any]]) -> str:
    parts = []
    for step in steps:
        small = f'<small>{_esc(step.get("small", ""))}</small>' if step.get("small") else ""
        parts.append(f'<span>{_esc(step.get("text", ""))}{small}</span>')
    return "<b>들어가는 길</b>" + "<i> → </i>".join(parts)


def render(spec: dict[str, Any], base: Path) -> str:
    _validate(spec, base)
    images = {view: "data:image/png;base64," + base64.b64encode((base / spec[view]).read_bytes()).decode("ascii") for view in ("now", "after")}
    way = _way_markup(spec["way_in"])
    marks_html = []
    for mark in spec.get("marks", []):
        for view in ("now", "after"):
            pos = mark.get(view)
            if not pos:
                continue
            style = ";".join(f"{key}:{pos[key]}%" for key in ("left", "top", "width", "height") if key in pos)
            marks_html.append(f'<div class="mark {mark["kind"]}" data-view="{view}" style="{_esc(style)}"><span>{_esc(mark.get("label", {}).get(view, ""))}</span></div>')
    cards = []
    for card in spec.get("cards", []):
        files = "".join(f"<code>{_esc(path)}</code>" for path in card.get("code", []))
        evidence = "".join(f"<li>{_esc(value)}</li>" for value in card.get("evidence", []))
        cards.append(f'<article class="{card["kind"]}"><h2>{_esc(card.get("title", ""))}</h2><p>{_esc(card.get("text", ""))}</p>{files}<ul>{evidence}</ul></article>')
    body = "".join(f'<button data-view="{view}">{label}</button>' for view, label in (("now", "지금 화면"), ("after", "고친 뒤 화면")))
    data = json.dumps(images, ensure_ascii=False).replace("<", "\\u003c")
    return f'''<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{_esc(spec.get("title", "화면 바뀜"))}</title><style>
body{{font:15px system-ui;margin:0;background:#eef0f3;color:#19212a}}header{{background:white;padding:16px;position:sticky;top:0}}.way span{{display:inline-block;padding:7px;background:#f1f3f5;border-radius:6px}}main{{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:16px;padding:16px}}.shot{{position:relative;background:white}}img{{width:100%;display:block}}.mark{{position:absolute;border:3px solid #ff1fa8;background:#ff1fa844}}.mark.hit{{border:3px dashed #0a7cff;background:#0a7cff33}}.mark span{{position:absolute;top:-24px;left:0;background:#ff1fa8;color:white;padding:2px 6px}}article{{background:white;padding:12px;margin-bottom:10px;border-left:6px solid #ff1fa8}}article.hit{{border-color:#0a7cff}}code{{display:block}}@media(max-width:800px){{main{{grid-template-columns:1fr}}header{{position:static}}}}</style>
<header><h1>{_esc(spec.get("title", "화면 바뀜"))}</h1><div class="way">{way}</div><p>{_esc(spec.get("note", ""))}</p>{body}</header><main><div class="shot"><img id="screen"><div id="marks">{"".join(marks_html)}</div></div><aside>{"".join(cards)}</aside></main><script type="application/json" id="images">{data}</script><script>const I=JSON.parse(document.querySelector('#images').textContent),img=document.querySelector('#screen');function show(v){{img.src=I[v];document.querySelectorAll('.mark').forEach(m=>m.hidden=m.dataset.view!==v)}}document.querySelectorAll('button[data-view]').forEach(b=>b.onclick=()=>show(b.dataset.view));show('after')</script></html>'''


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", help="screen.json or unified impact JSON")
    parser.add_argument("output")
    parser.add_argument("--screen", help="screen id in unified JSON")
    args = parser.parse_args(argv)
    try:
        path = Path(args.spec)
        spec = _screen(json.loads(path.read_text(encoding="utf-8")), args.screen)
        Path(args.output).write_text(mask_output(render(spec, path.parent)), encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"FAIL mark_screen {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
