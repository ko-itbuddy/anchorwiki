---
name: map
description: Show which screens and APIs connect and what is still unlinked. "지도 채워", "다 연결됐어?", "is everything connected?".
---

# map

The tool draws the map; you fill only what it could not decide. Never guess a relation.

1. Run the static map first. It reads each source's deployed branch at `origin`, not the local folder.
   - With a knowledge base, store the map in it:
     ```bash
     uv run --extra map scripts/map.py --kb <dir>
     ```
     Afterwards `scripts/map.py --kb <dir> --status` shows what is indexed and linked, and `--gaps [--reason <code>]` lists the open gaps with their ids.
   - Without one, preview only (nothing is written):
     ```bash
     uv run --extra map scripts/map.py --source web=<dir> --source api=<dir> [--config <map.toml>] [--json]
     ```
   Exit 1: the map is not complete; tell the user which source and why. Causes:
   - A language server it needs is missing, failed, or is not the pinned version. That source is not stored. `uv run scripts/anc.py doctor` shows which server does not answer. `uv run scripts/anc.py install <name>` shows source, size and license; show that to the user and add `--yes` once they agree, then rerun. Do not switch to `--servers off` or add `[fallback_ok]` to `kb.toml` to get past this: parsing alone in its place is the user's decision.
   - The parsers are missing (the command needs `--extra map`), or a source could not be read or nothing in it was recognised.

   Exit 4: `origin` unreachable; fetch and rerun.
2. Tell the user the counts it printed: links, gaps by reason, uncalled routes, files not read. "Is everything connected?" is yes only with 0 gaps and no unread file that could hold calls or routes. A missing link means "not traced", not "does not exist".
3. Close base-address gaps before anything else (`base-unbound`; `unbound_base` in the preview), then rerun step 1: one binding can close many rows. Take the server from a setting you can cite as `file:line`, or ask the user. The printed candidates are not proof.
   - Knowledge base: record a `binding` node with `--gap` as in step 5.
   - Preview: `[sources.<client>.bindings]` `"<base>" = { server = "<server source>", prefix = "/api" }` in the config file.
4. Only for the gap rows still left, read the code at that row's `file:line` and what it directly refers to. Do not read files that have no gap row. With many rows, give one agent the rows of one source and nothing else.
   - No route, wrong method, or an ambiguous base address: findings for the user. Report the candidates; do not choose one.
   - Any other reason: name the target only when the code shows it, citing both the call line and the route line. Otherwise the row stays a gap.
5. Write what you filled, one row per gap; the gateway refuses a relation without its open gap:
   ```bash
   uv run scripts/record.py edge --kb <dir> --gap "<gap id>" --json '{...}' --evidence '[...]'
   ```
   Use `confidence: "heuristic"`, then rebuild, run `check.py` and hand the rows to `review`. In a preview, only report them.
6. Report filled rows as `미확인` with both citations, separate from the links the tool made, and list the gaps that remain.
