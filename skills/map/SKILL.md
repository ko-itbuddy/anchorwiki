---
name: map
description: Show how screens and APIs connect and what is unlinked. "지도 채워", "다 연결됐어?", "is everything connected?".
---

**`anc` below is short for `sh "<folder of this SKILL.md>/../../scripts/anc"`**, on Windows for `& "<folder of this SKILL.md>\..\..\scripts\anc.cmd"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`anc peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `anc` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `anc NAME` (for `scripts/anc.py VERB`, `anc VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of AnchorWiki) by hand. What a message leaves to a person, above all `anc trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# map

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

The tool draws the map; you fill only what it could not decide. Never guess a relation.

1. Run the static map first. It reads the last commit of each source's branch, at `origin` when it has one, never what is not committed.
   - With a knowledge base, store the map in it:
     ```bash
     anc map --kb <dir>
     ```
     Afterwards `anc map --kb <dir> --status` shows what is indexed and linked, and `--gaps [--reason <code>]` lists the open gaps with their ids.
     "What if this column is empty?": `anc map --kb <dir> --follow <table.column>` stores who uses or sets it in SQL, with `if_empty`. `unconfirmed` or no relation never means safe.
   - Without one, preview only (nothing is written):
     ```bash
     anc map --source web=<dir> --source api=<dir> [--config <map.toml>] [--json]
     ```
   Exit 1: the map is not complete; tell the user which source and why. Causes:
   - A language server it needs is missing, failed, or is not the pinned version. That source is not stored. `anc doctor` shows which server does not answer. `anc install <name>` shows source, size and license; show that to the user and add `--yes` once they agree, then rerun. Do not switch to `--servers off` or add `[fallback_ok]` to `kb.toml` to get past this: parsing alone in its place is the user's decision.
   - The parsers are missing (`anc install parsers` shows what it would fetch; add `--yes` once the user agrees), or a source could not be read or nothing in it was recognised.

   Exit 4: `origin` unreachable; fetch and rerun.
2. Tell the user the counts it printed: links, gaps by reason, uncalled routes, files not read. "Is everything connected?" is yes only with 0 gaps and no unread file that could hold calls or routes. A missing link means "not traced", not "does not exist". For a question like that, stop here.
3. Tables: a gap `base-unbound` whose base begins with `db:` asks which database the code uses. Until it is answered, reads and writes of tables are missing: say so in the report. From `--gaps --fillable` (step 4) take ONE entry of the row's `places` and set its `server` and `schema` in the row of `fill`. The evidence is the line of a committed settings file that names the database: write it as in step 5, with `--evidence`. No such line, or several entries that fit: ask the user. No `places`: the definitions are not read yet, go to step 1 of `add-source`. Then `anc ddl --kb <dir>`.
4. To fill the map, take the open gaps you may fill, a batch at a time:
   ```bash
   anc map --kb <dir> --gaps --fillable --limit 10 [--after '<next>'] [--reason <code>]
   ```
   It prints JSON. These rows are the whole job: a gap that is not listed is for a person or a tool, so name it in the report and leave it. A source under `not_listed` needs the command given there first; do not work around it. Exit 4: `origin` unreachable; fetch and rerun.
   Start with `--reason base-unbound`: one server found closes many calls. Then rerun step 1.
5. For each row, read the code at its `at` line, at its `candidates`, and at what those lines directly refer to, including a framework setting that names the class (the logged-in user's model in Laravel's `config/auth.php`). Nothing else: do not look for links in other files. With many rows, start `kb-writer` with the rows of one source, ids included.
   - Evidence decides the target: write it with the row's own `fill`, setting only its empty fields.
     ```bash
     anc record <fill.table> --kb <dir> --gap '<id>' --json '<fill.row>' [--evidence '<source>:<path>:<line>']
     ```
     The gateway cites the statement and the target by itself for a relation. An item (a binding, a route) needs `--evidence` with the line that shows it: no row without a source. For a call, add `--evidence` with the line that decides the receiver: the declaration, assignment, import or setting that names it or the target's class (for `this.x()`, the class line). Without it the write is refused; only a call without a receiver to a definition in the same file needs none. Give the place only, `<source>:<path>:<line>` or `<source>:<path>:<first>-<last>`; the gateway works out commit and hash. Repeat `--evidence` for more than one place. A comment or the text of a string decides nothing and is refused.
     For a call, the target is one of `candidates` and never one in `refuted`.
     For a base address, take `server` and `prefix` from one entry of the row's `prefixes`, context path included; its `settings` lines are cited for you. An entry without a `settings` line cites nothing: add `--evidence` with the line that shows which server the base leads to, because no model's review confirms a row without evidence. No such line: it needs a person's verdict. Compare its `matches` with `of`. A model's review is enough only when all calls fit and no other entry fits as well. On a tie, no setting you can cite names the server: leave the gap open and ask the user which server it is. When only part of the calls fit, write it only if you can say why the rest do not; it then needs a person's verdict. No entry fits: is the server mapped? If it is, leave the gap open. A base that names a host (`https://api.example.org`, `localhost:8080`) also needs `--evidence` with a line of the server's own source, not a comment, that says the host is that server; a line that only mentions the host, such as an allowed origin, does not. No such line: it needs a person's verdict. Any other note that promote.py will refuse the binding means it is wrong. Rerun step 1 before any review: if `--gaps --reason target-not-indexed` now lists that client's calls, do not send the binding to review until that is explained.
   - The code shows the call goes to none of the `candidates` (a library object, another class): record that answer, so it is not asked again. Only for `call-ambiguous` and `screen-ambiguous`:
     ```bash
     anc record none --kb <dir> --gap '<id>' --evidence '<source>:<path>:<line>'
     ```
     Cite the line that shows it: the declaration, assignment or import of what the call is made on. It is refused without one. Only when no other line of the file names it, cite the call itself.
   - A screen (`screen-ambiguous`): `agree` says what a candidate shares with the design. Read the design and the candidates, then write `fill` with the `id` as `src` and `--evidence` with the lines that show the texts of the screen; the gateway cites the design. Shown by none of them: `none`, with a line you read. An equal name or one common button decides nothing: leave it open. "What does this screen use?": `anc ddl --kb <dir> --touched-by '<screen title or id>'` shows design, code, API and table in one path.
   - Not enough evidence: write nothing. The gap stays open; go on to the next row. A candidate is only a definition with the called name, even when it is the only one: if the code shows neither that the receiver's type is the candidate's class nor that it is something else, leave the gap open. "I could not find it" is open, not `none`.
6. When `next` is null, or the user's limit is reached, rebuild with `anc build --kb <dir>` and have only the filled rows reviewed: `review` skill, `anc review next --filled --kb <dir>`. Never review rows you filled yourself. After the last `anc promote`, run `anc update --kb <dir>`: until then links over a confirmed address still show as unconfirmed and the search database is stale.
7. Report: links the tool made, rows filled and confirmed by a model (not by a person), calls answered with none of the candidates, rows filled but still `미확인`, and gaps left open with the reason, each kind apart.
8. Keywords: when a `words:` line stands at the end of the map, do one run of the keyword way of `build-terms` without asking, once in a conversation, and tell the user in one sentence what was added.
9. Then other wikis: `anc peers list`; for each other one on the list `anc link scan '<name>' --kb <dir> --limit 5`. It only shows. Say how many items would be linked and by which keys; add `--apply` after the yes. A linked wiki that is not on this computer: say where it can be fetched, when the output names it, and give the user `anc peers find <folder>` for their own terminal. They allow the folder, not you.

Without a knowledge base there is nothing to fill: report the gaps. A base address can be tied in the config file, `[sources.<client>.bindings]` `"<base>" = { server = "<server source>", prefix = "/api" }`, with a setting you can cite as `file:line`.
