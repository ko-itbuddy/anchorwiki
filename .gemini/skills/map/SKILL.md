---
name: map
description: Show which screens and APIs connect and what is still unlinked. "지도 채워", "다 연결됐어?", "is everything connected?".
---

# map

The tool draws the map; you fill only what it could not decide. Never guess a relation.

1. Run the static map first, one `--source` per repository (a local checkout of its deployed branch, up to date with its remote):
   ```bash
   uv run scripts/map.py --source web=<dir> --source api=<dir> [--config <map.toml>] [--json]
   ```
   It only reads: nothing is written to the KB.
2. Tell the user the counts it printed: links, gaps by reason, uncalled routes, files not read. "Is everything connected?" is yes only with 0 gaps and no `not read` file that could hold calls or routes; a missing link means "not traced", not "does not exist".
3. Close gaps by configuration before anything else, then rerun step 1. One entry can close many rows:

   | Reason | Entry in `map.toml` |
   |---|---|
   | `unmapped_base_url` | `[base_urls]` `NAME = { prefix = "/api", source = "<server source>" }` |
   | `unmapped_route_prefix` | `[sources.<name>]` `file_prefixes = { "<route file>" = "/api" }` |

   Take each value from a setting you can cite as `file:line`, or ask the user. Always set `source`: without it a call may join a same-named route of another server.
4. Only for the gap rows still left, read the code at that row's `file:line` and what it directly refers to. Do not read files that have no gap row. With many rows, give one agent the rows of one source and nothing else.
   - `ambiguous_route`, `no_route`, `verb_mismatch`: findings for the user. Report the candidates; do not choose one.
   - Any other reason: state the target only when the code shows it, citing both the call line and the route line. Otherwise the row stays a gap.
5. Report what you filled as `미확인` with both citations, separate from the links the tool made, and list the gaps that remain.
