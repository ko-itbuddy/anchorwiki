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
2. Tell the user the counts it printed: links, gaps by reason, uncalled routes, files not read. "Is everything connected?" is yes only with 0 gaps and no unread file that could hold calls or routes. A missing link means "not traced", not "does not exist". For a question like that, stop here.
3. To fill the map, take the open gaps you may fill, a batch at a time:
   ```bash
   uv run scripts/map.py --kb <dir> --gaps --fillable --limit 10 [--after <next>] [--reason <code>]
   ```
   It prints JSON. These rows are the whole job: a gap that is not listed is for a person or a tool, so name it in the report and leave it. A source under `not_listed` needs the command given there first; do not work around it. Exit 4: `origin` unreachable; fetch and rerun.
   Start with `--reason base-unbound`: one server found closes many calls. Then rerun step 1.
4. For each row, read the code at its `at` line, at its `candidates`, and at what those lines directly refer to. Nothing else: do not look for links in other files. With many rows, start `kb-writer` with the rows of one source, ids included.
   - Evidence decides the target: write it with the row's own `fill`, setting only its empty fields.
     ```bash
     uv run scripts/record.py <fill.table> --kb <dir> --gap '<id>' --json '<fill.row>' [--evidence '[...]']
     ```
     The gateway cites the statement and the target by itself. Add `--evidence` for the further line that decided it, such as the declaration of the field's type. Its two JSON values are strings, and `sha256` is the hash of the cited lines without the last line break:
     `[{"kind": "code", "source": "<source>", "locator_json": "{\"path\": \"a.py\", \"line\": 10, \"line_end\": 10}", "anchor_json": "{\"commit\": \"<the row's commit>\", \"sha256\": \"<hash>\"}"}]`
     For a call, the target is one of `candidates` and never one in `refuted`. For a base address, `server` comes from a setting you can cite, and `prefix` is the whole path of the base URL as the server's route ids start, context path included: base `http://host/shop/api/` and route `GET /shop/api/carts` give `/shop/api`, not `/api`. Rerun step 1 before any review: if `--gaps --reason target-not-indexed` now lists that client's calls, the binding is probably wrong; do not send it to review until that is explained.
   - Not enough evidence: write nothing. The gap stays open; go on to the next row. A candidate is only a definition with the called name, even when it is the only one: if the code does not show that the receiver's type is the candidate's class, as with most library calls, leave the gap open.
5. When `next` is null, or the user's limit is reached, rebuild with `uv run scripts/build.py --kb <dir>` and have only the filled rows reviewed: `review` skill, `uv run scripts/review.py next --filled --kb <dir>`. Never review rows you filled yourself.
6. Report: links the tool made, rows filled and confirmed, rows filled but still `미확인`, and gaps left open with the reason, each kind apart.

Without a knowledge base there is nothing to fill: report the gaps. A base address can be tied in the config file, `[sources.<client>.bindings]` `"<base>" = { server = "<server source>", prefix = "/api" }`, with a setting you can cite as `file:line`.
