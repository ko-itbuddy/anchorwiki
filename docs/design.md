kag-harness-universal design (handoff)

# kag-harness-universal — design

A starter repository that turns any set of sources (code repositories, document folders, regulations, papers, web pages) into a small KAG-style knowledge base (KB). The user's own AI coding agent operates it. There is no API key, no embedding model, no server and no Docker. The tools are Python run through `uv`, a swappable store (SQLite by default) and git.

- **Universal (agents):** one source folder of skills, sub-agent roles and hooks, projected into the formats of Claude Code, OpenAI Codex CLI and Google Antigravity (`agy`).
- **Universal (domains):** the core knows nothing about code. Types, fields, evidence kinds, term seeds and reviewer checklists come from a **domain pack**, so a person in another field can adapt it without touching the core.
- **Audience:** individuals, including non-developers. Every user-facing text is in plain Korean. Agent-facing texts may be English or Korean, but all three projections say the same thing.

## 0. Ground rules

1. **No API key anywhere.** The thinking is done by the agent the user already runs. Scripts are deterministic: they parse, store, search, check and read. They never call a model.
2. **No vectors.** Retrieval is full-text search (BM25), graph traversal, then reading the real cited thing through its evidence adapter.
3. **One source of truth.** What git keeps and people share is line-oriented dump files, one row per line. That says where the data is kept, not how a program reaches it: see 4. The query store (`kb.db` for SQLite) is derived by `build` and gitignored.
4. **Every row is read, created, changed and deleted through SQLite.** Commands ask the port for rows (`codec.look`, `codec.change`); SQLite checks the rows, and the storage adapter alone exports the changed ones to the dumps and imports what others changed there. No use case and no script opens, parses, compares or writes a dump file. Rows of an agent pass one gateway before that, and a hook blocks the agent from editing the dumps.
5. **Every check fails on empty input.** A check that passes because it found nothing is a bug.
   `check.py` and `update.py` tell a KB that has not come that far from one that lost something: C3, C6, C7 and C8 without any evidence, C9 without any passed review and C10 without any `concept_rel` row, now or ever in the git history of the KB, are shown as `NOT YET` with the next step, never as ok. Outside of a repository the rows that are left tell of a loss: one that a tool or a person proved, a review, the stored time of a relation that is gone. A history that is cut off or cannot be read counts as a loss, and `check.py` says so. Both end with 0 when nothing else failed.
6. **Evidence or "unverified".** Every fact carries an evidence record from a registered evidence adapter (§4). A claim without one is `heuristic` and shown as unverified.
7. **Nothing hardcoded that a pack can declare.** Types, relations, fields and evidence kinds are data in the pack; the core and the checks read them.
8. **Self-contained.** A fresh clone plus `git`, `uv` and one supported agent is enough. Only the per-machine cache lives outside the repo (§8).

## 1. KAG in one page — what is kept, what is dropped

KAG (Knowledge Augmented Generation, Liang et al., arXiv 2409.13731) combines a knowledge graph with text chunks.

| KAG idea | Here | Dropped |
|---|---|---|
| Three layers: schema-checked knowledge, extracted knowledge, raw chunks | `confirmed` rows (independently reviewed), `heuristic` rows (extracted or proposed), and chunks (doc blocks, source lines, articles, paragraphs) reached through evidence | — |
| Mutual index between graph and chunks | `chunk_node` links (chunk ↔ node) and node evidence (node → locator) | Vector store |
| Knowledge alignment (synonyms, isA) | `term`, `concept`, `concept_rel`, exact-match query expansion | Vector similarity for terms |
| Logical-form solver | A JSON plan of operators run by a deterministic executor (§6) | Fine-tuned plan-writing model |
| Reflection | The agent may re-plan at most 3 rounds | — |
| Personalized PageRank | — | Dropped; BFS depth ≤ 2 suffices at personal scale |

The paper measured its gains with dense retrieval present; whether they carry over to text-only search is not known. The harness ships `eval.py` (§12) so each user can measure alignment on their own data.

Measured on the two examples with new questions (`eval.blind.json`) that a model wrote without seeing the search or the everyday words. The set has been run on several versions of the search since then, so it is no longer untouched. The 171 everyday words of the examples were judged by fresh reviewer agents, one for each row, told to refute them: 137 passed, 26 were refuted and 8 stayed unresolved. No person has looked at them. Of 45 questions with an answer the right row is in the answer for 37 (first for 29). Before the review it was there for 19 (first for 13), and for 19 more it was only named as a lead behind the answer; without everyday words it is there for 19 (first for 13). Of 32 questions without an answer, most of them close to a recorded row, 7 get an empty answer, 10 rows marked weak and 15 rows without a mark; before the review 11, 13 and 8. Words bring in more of the right rows and more of the wrong ones. A row that is found is not yet an answer. The `ask` skill therefore says when a weak row counts and that leads and open rows do not. With that text and without it, two models answered 80 fresh questions three times each, 14 of them both with reviewed and with unreviewed words: 7 of 324 replies without it and 2 of 324 with it stated something that is not recorded, and 210 and 205 of 240 gave the recorded answer; few questions, no proof. `eval.dev.json` holds the earlier questions; rules and weights were chosen with them, so they only show that nothing got worse.

## 2. Architecture — hexagonal (ports and adapters)

```
            ┌──────────────── cli (scripts/*.py: argument parsing, exit codes) ────────────────┐
            │                                                                                  │
            │   application (use cases: ingest, extract, build, check, query, review, project) │
            │        │ calls                                                                   │
            │   domain (pure: model, pack schema, logical form, alignment, checks, row hash)   │
            │        ▲ implements                                                              │
            │   ports (Protocols)  ◄── adapters (sqlite, jsonfile, git, fs, http-snapshot, …)  │
            └──────────────────────────────────────────────────────────────────────────────────┘
```

**Layers and allowed imports** (package `kagkit/`):

| Layer | May import | Must not import |
|---|---|---|
| `domain/` | stdlib pure modules (`dataclasses`, `json`, `re`, `hashlib`, `typing`, `enum`, `datetime`) | `os`, `pathlib` I/O, `subprocess`, `sqlite3`, `socket`, `urllib`, `http`, `shutil`, `tempfile`, any other layer |
| `ports/` | `domain`, `typing` | adapters, application, I/O modules |
| `application/` | `domain`, `ports` | adapters, `sqlite3`, `subprocess`, network modules |
| `adapters/` | anything | `application`, `cli` |
| `cli/` (`scripts/`) | everything; it is the composition root that picks adapters from `kb.toml` | — |

`tests/test_layers.py` parses every module with `ast` and **fails on a forbidden import**. It also fails if a layer folder is empty (empty input).

**Ports** (`kagkit/ports/`, each a `typing.Protocol`):

| Port | Methods (sketch) | Default adapter | Second adapter (proves the swap) |
|---|---|---|---|
| `KnowledgeStore` — graph, chunks, terms, reviews | `rebuild(rows, pack, fingerprint)`, `load_all(without) -> Rows`, `evidence(row_key)`, `search_nodes(q)`, `search_chunks(q)`, `neighbours(ids, rel, dir, depth)`, `fingerprint()` | `sqlite` (dumps → `kb.db`, FTS5) | `jsonfile` (dumps → in-memory dicts, BM25 in pure Python) |
| `DumpCodec` — canonical files | `read(dir) -> Rows`, `load(dir) -> DumpState` (rows, fingerprint and format errors from one read), `write(dir, rows)` | `sqldump` (one `INSERT` per line) | `jsonl` (one object per line) |
| `EvidenceAdapter` — the source reader: locate, read, anchor, drift (§4) | `parse`, `read`, `anchor`, `is_current`, `is_servable`, `cache_policy` | `code` | `doc`, `law`, `paper`, `web` |
| `VersionControl` | `fetch(source)`, `head(source, branch)`, `is_ancestor(sha, branch)`, `show(sha, path)`, `blob_sha(sha, path)` | `git` (subprocess) | `none` (plain folders, content hash as version) |
| `SourceCache` | `get(key)`, `put(key, text, meta)`, `prune(is_servable)`, `stats()` | `sqlite-cache` | `null` (no caching) |
| `Projection` — agent layer | `render(agent_src) -> files`, `diff(tree)` | `claude`, `codex`, `agy` | — |
| `Clock` | `now()` | system | fixed (tests) |
| `PackLoader` | `load(path) -> Pack` | `toml` files | — |

The application layer never names an adapter. `kb.toml` chooses them:

```toml
pack = "packs/code-repo"  # or a list of packs
store = "sqlite"        # or "jsonfile"
codec = "sqldump-5"     # `sqldump-4`, whose files hold the texts of passages, is read and written too; `migrate.py --format` moves both it and older ones
cache = "sqlite-cache"  # or "null"
```

**Swap proof.** `tests/test_store_contract.py` runs one contract suite (load, rebuild, refuse a bad row, search, neighbours, fingerprint, empty input fails) against **every** registered store adapter, and `test_e2e` runs the shop example once with `sqlite` and once with `jsonfile`; both must print the same evidence lines.

**Where the rules live.** In SQLite alone: the DDL is generated from the pack (§3), and `faults_of(rows, pack)` puts rows into a database in memory and tells each fault in a sentence of `domain/faults.py`. Use cases get it as the argument `check_rows`. Python keeps what SQLite cannot know: names with `|` or a line break, and small letters outside A to Z.

**Folder layout.**

```
kag-harness-universal/
  README.md                      # Korean, for non-developers (§13)
  pyproject.toml  .python-version  # requires-python >=3.11, stdlib only; tree-sitter is an optional extra
  kagkit/
    domain/       # model, pack schema, validator, logical form, alignment, checks, row hash — no I/O
    ports/        # Protocols listed above
    application/  # use cases
    adapters/     # store/{sqlite,jsonfile}, codec/{sqldump,jsonl}, evidence/{code,doc,law,paper,web},
                  # vcs/{git,none}, cache/{sqlite_cache,null}, projection/{claude,codex,agy}, clock, pack_toml
  scripts/        # thin CLIs = composition root (§5)
  agent-src/      # the ONE editable copy of the agent layer (§10)
    skills/<name>/SKILL.md  agents/<role>.md  hooks/guard.py  instructions.md
  packs/
    code-repo/  policy-docs/     # §3.2, §12
  kb/                            # the user's KB (any number of KBs; --kb selects)
    kb.toml                      # pack + adapter choice
    dumps/*.sql | dumps/*.jsonl  # canonical rows, committed; a large table as dumps/<table>/*.sql (§3.1)
    snapshots/                   # committed text snapshots for web sources
    kb.db                        # derived store, gitignored
    .state/                      # fetch stamp, gitignored
  examples/
    shop/          { docs/ code/ kb/ eval.json }
    town-library/  { regulations/ kb/ eval.json }
  tests/
  # generated by project.py and committed (§10.4):
  CLAUDE.md  AGENTS.md  .claude/  .codex/  .agents/
```

`.gitignore`: `kb.db*`, `.state/`, `__pycache__/`, `.venv/`. The cache lives outside the repo (§8).

## 3. Changeable schema — domain packs as data

### 3.1 Core tables (fixed, domain-neutral)

The core owns only the shapes every domain needs. Every type name, relation name, field and evidence kind is a vocabulary row filled from the pack.

```sql
-- vocabularies (rows come from the pack at build time)
vocab_node_type(key, label_ko, fields_json)      -- fields_json: declared extra fields and their types
vocab_rel(key, label_ko, src_types_json, dst_types_json)
vocab_concept_rel(key)                           -- synonym isA partOf causes (core default, pack may add)
vocab_evidence_kind(key, adapter, locator_schema_json)
vocab_confidence(key)                            -- heuristic tool-checked confirmed (fixed)
vocab_origin(key)                                -- extract agent owner (fixed)
vocab_verdict(key)                               -- pass refuted unresolved (fixed)

source(name PK, kind → vocab_evidence_kind.adapter, location, main_branch NULL, settings_json)
node(id PK, type → vocab_node_type, label, summary, attrs_json, origin, confidence)
edge(src → node, rel → vocab_rel, dst → node, origin, confidence, attrs_json NULL, PK(src, rel, dst), CHECK src<>dst)   -- attrs_json: what the relation says of itself, fields declared under `[rels.X]`; `sqldump-5` alone, and only in the line of a relation that has some (`domain/relation_values.py`)
evidence(row_key, seq, kind → vocab_evidence_kind, source → source, locator_json, anchor_json, PK(row_key, seq))
chunk(chunk_id PK, source → source, locator_json, anchor_json, parent_id NULL, text)   -- doc block, article clause, paper paragraph, web section, code symbol
chunk_node(chunk_id → chunk, node_id → node, origin, confidence, PK(chunk_id, node_id))
concept(key PK, phrase, confidence)
concept_rel(src → concept, rel → vocab_concept_rel, dst → concept, evidence, confidence, PK(src, rel, dst))
term(term PK1 lowercased, concept PK2 → concept, origin, evidence, confidence)
node_concept(node_id → node, concept → concept, evidence, confidence, PK)
review(row_key, round >= 1, verdict, row_sha256, reason, reviewer_checklist_version, reviewed_at, PK(row_key, round))  -- append-only (triggers)
schema_migration(version PK, pack, applied_at, sha256)
build_info(key PK, value)
```

**Where the text of a passage lives.** The files hold where a passage stands (source, place, commit, hash, number); the one-sentence
summary is that of its item. They have no `text` column and a file with one is refused (`domain/model.LOCAL_COLUMNS`):
the text stands in the local database only. A command that reads sources reads a missing text from its original and keeps it only when
the hash or the id proves it (`application/texts_uc.py`), so a clone has the texts after its first such command. What does not come back
(source not here or not accepted, original gone or another one now, personal data) stays missing; answers and checks name the sources
and the reason. `sqldump-4` holds the text in `chunk.sql` as well. Text that was committed once stays in the git history, which nothing
here rewrites. `check.py` and the push check name rows and pages that repeat an original (`domain/copied_text.py`).

**A large table lies in parts.** Git services warn about files above 50 MB and refuse them above 100 MB. A table of more
than 8 MiB (`domain/table_parts.LIMIT`) is therefore written as 16 files `dumps/<table>/<x>.sql`, and as 256 (`<xx>.sql`) when one of the 16
would pass the limit. `x` is the beginning of the SHA-256 of the key of the row; evidence, reviews, times and deletions go by the key of the
row they belong to. So one changed row changes one part of each table it is written to, and a new row moves no other. The table comes
together in one file again when all of it is less than 2 MiB. Every part is there, also an empty one, so a missing one is noticed.
Reading stops, and names the files, when a part is missing or when a table is there as one file and in parts at once. One write puts all
new files in their places and takes the old ones away last, through the journal in `.state/`: a run that was stopped half way is finished by
the next command. `dumps/.gitattributes` joins the parts of a table by the same rule as its one file. `sqldump-4` has no parts.

When a branch that divided a table is merged with one that changed the table in one file, git reports `CONFLICT (modify/delete)` and leaves
both forms. Do not delete either: each can hold rows that the other lacks. `migrate.py --merge` reads the rows of both commits and of the one that they come
from, joins them by their names (`domain/row_merge.py`), puts the result through SQLite in a folder of its own, and exchanges the files.

All SQLite tables are `STRICT`. Stored rows have their number `uid` as key and refer to each other by it; `edge`, `evidence`, `chunk`, `chunk_node`, `concept_rel`, `term`, `node_concept` and `review` are views that show names. `confirmed` rows need a review (C7). `attrs_json` is checked against the type's `fields_json` by a generated trigger (SQLite) or the validator (`jsonfile`).

Derived at build only: `node_fts` (node id pieces, label, summary) and a **separate** `chunk_fts` (title and body as two columns; a title word counts three times), so long prose does not drown short names. Korean is indexed as overlapping two-syllable pieces, so a word is found inside a compound (`환불` in `자동환불처리`). Groups (§3.5) are rows of `node` and `edge` as well, and no table is derived from them. Both hold no text of their own: `node_fts_key` and `chunk_fts_key` map their row numbers to ids. `edge_by_dst` serves lookups by edge destination. When any of this changes, raise `INDEX_VERSION` (`kagkit/domain/derived.py`) so older databases read as stale. Also derived: `term_rule` (identifier pieces from the pack's term rules); `chunk_node_rule` (pack-declared literal mentions).

**Row hash for review.** `row_sha256` = SHA-256 of the row (plus its evidence rows) as compact JSON with sorted keys, leaving out `confidence` and `origin`, followed by one newline. Because raising a row to `confirmed` touches only `confidence`, the hash a reviewer signed stays valid after the raise.

### 3.1b Deletion

`delete.py` takes a node or a relation out of the core files together with all that hangs on it: relations, evidence, reviews, words, links to text pieces, and the gaps that start there. It writes them into one line of `dumps/deleted_row.sql` (format `sqldump-3`). `restore.py` brings them back. The rules are in `domain/removal.py`, the only writer is `application/removal_uc.py`.

`deleted_row(row_key, n, deleted_at, restored_at, moved_at, reason, purged_at, created_at, updated_at, moves, content)`

- **A counter decides, never a clock.** Each deletion writes the next odd `n` of the key, each restore the next even one. A key is deleted when its highest `n` is odd, or when a line with an odd `n` has `purged_at`. An even line with `purged_at` takes only the older text of a row that is live. An even line with `moved_at` and no content says that a restored row went without a deletion of its own (a tool took it, or it hung on another deleted row): that is no loss. It has the count of the restore, so a person's deletion on another branch counts for more.
- **Git joins the lines of both sides** (`merge=union` in `dumps/.gitattributes`), so a line that was taken away can be back, and several lines with one `(row_key, n)` are normal. For that reason the lines stand beside the rows (`DumpState.deletions`) and not in `Rows`: a writer that hands in rows cannot drop or forge one.
- **No reader sees a row that is or hangs on a deleted key**, wherever it comes from. The reader of the SQL files (`state_in`) takes out what a merge brought beside a deletion, and the next write moves it into a further line with `moved_at`. A tool that draws such a row draws it in vain; a person who writes one gets an error that names `restore.py`.
- **Ids that moved:** `moves` names the `id-migration-*.json` files that were there at the deletion. The key and the content are read through the later ones, each once.
- **Definitions with a longer name** (`domain/renamed.py`): when a newer reader sees the component around a function, `save` becomes `Card.save`. `map.py` and `update.py` move its rows by themselves, with grade, evidence, reviews, filled gaps, relations and times, print `renamed`, and write the ids into an `id-migration-*.json`. A row moves only when the old name is gone from a file that was read, and its evidence still says the same on the line of the new name; all others stay as they are.
- **Files that moved:** `migrate.py --ids --resolve-path <source>:<old>=<new>` moves deleted ids as it moves live ones, takes out the row that was drawn at the new place meanwhile, and names it. Until somebody says so, nobody can know that a file moved: `extract.py`, `map.py` and C19 then name a drawn row of the same kind, source, name and text whose old file is gone (`application/drawn_again_uc.py`). For a purged row only the name is left to compare. Nothing is decided by that hint.
- **Restore** checks all named keys together, all or nothing. Content of an older pack goes through the pack steps it has not seen. An attached row that no longer fits stays in the line and is named; so does a relation that was deleted by itself. Refused are: a named row that does not fit, a relation whose end is held by another deletion (`add to the command: node:x`), and a decision whose `replaces` relation cannot come back with it, for then two decisions would be in force.
- **Reviews:** what comes back is `heuristic`. An old `pass` stays in the line, a refutation comes back with its row.
- **Decisions:** a deletion that puts a decision back into force needs `--reinstates <id>`.
- **Purge** (`delete.py --purge`) leaves the key and no text. When a merge brings text back beside the mark, nobody is shown it, and the next write destroys it. For a live row it takes the text of the earlier deletions only. It also clears the store and the kept answers of this computer, and names what it cannot reach: the history of git, clones, other computers.
- **A purge against another branch:** `moves` also names the purges of older text that were known when a line was written. A line with text, or a restore of a live row, that does not know such a purge may bring the purged text back. Nothing says whether it does, so C19 fails and names the command that settles it (`Deletions.revived`).
- **Rounds of two branches:** when both sides deleted or restored a key by themselves, the higher `n` counts, even if the other side did its step later. The preview of both commands says so, and also when the lines hold more than one text of the row.
- **Notes** (`note.sql`) hold no text. The note of a cited text goes when no live row cites it any more; after a restore the next refresh notes the change anew, with the date of that refresh.
- **Private text stays private:** `Deletions.held()` gives every text in the lines as rows. C14, C18 and the guard of other KBs all read it.

`git merge` in a work tree joins these lines without a hand edit. A server that merges by itself may not read `.gitattributes` (git 2.43 does in a bare repository, 2.56 does not) and then stops when both sides wrote at one place: merge locally then. A confirmed row that was deleted and restored on one side and deleted on the other is a conflict in the core file, because it came back unconfirmed.

### 3.2 Pack layout

```
packs/<name>/
  pack.toml          # name, version, description_ko, evidence kinds used, default operators budget
  types.toml         # node types, their fields (name, type, required), relations with allowed endpoint types
  evidence.toml      # which evidence adapters, and per-adapter settings (e.g. code extension allowlist)
  extract.toml       # deterministic extraction rules: file globs → chunker, regex for symbols/articles/headings
  terms.toml         # term seeds (term → concept) and term-rule kinds (identifier split, article titles, …)
  reviewer.md        # the reviewer checklist for this domain (what "refuted" means here)
  migrations/0001_init.toml, 0002_*.toml ...
  examples/          # small invented data + eval.json
```

`types.toml` example (policy pack):

```toml
[types.regulation]
label_ko = "규정"
fields = { effective_from = "date", owner_team = "text?" }   # "?" = optional

[types.article]
label_ko = "조항"
fields = { number = "text" }

[types.obligation]
label_ko = "의무"
fields = {}

[rels.contains]
src = ["regulation"]
dst = ["article"]

[rels.requires]
src = ["article"]
dst = ["obligation"]

[rels.amends]
src = ["regulation"]
dst = ["regulation"]
```

### 3.2b Decisions

`domain/decision.py` holds the rules. They follow marks in the pack, not names: `role = "decision"` on a node type, `role = "replaces"`, `"amends"` or `"same-subject"` on a relation between such types, `authority = <number>` on an evidence kind. `pack.py lint` checks the marks and the six fields.

- **Stored**: only `open` or `valid`. `open` needs `question`, `owner`, `default` (`none`: nothing is in use until then). `valid` needs `decided_on`, `decided_by` and evidence. `owner` and `decided_by` are roles; an e-mail address is a warning. The gateway refuses anything else; C17 finds it among stored rows. A row without a state, from before, stays readable as `[state not recorded]` and is a warning.
- **Worked out**: `replaced`, from `replaces` relations that go out from a valid decision, are in no circle and are not refuted themselves. A chain gives the newest decision and the way to it. Where the ways part, the decision with the latest date is taken as the newest, and the ends of all ways are shown as a conflict, also when one of them has a problem. The members of a circle count as valid and conflicting.
- **A changed part**: `amends` from a valid decision to an older one, which stays `valid`. The newer decision says in `changed`, one sentence, which part; the gateway refuses the relation without it, from a decision that is not valid, in a circle, and beside `replaces` between the same two. Both ends are shown with it, and the newer one is read with the older. `amends` between two regulations is no matter of these rules.
- **A problem with the newest** or with a step on the way to it (`newest_problem`: `refuted`, `quote changed`, `not checked`; `problem_at` names it) is said beside the old decision, which stays `replaced`. It is worked out in `build_view` from all rows, because the views leave refuted and changed rows out.
- **Order of reading**: what holds, then open ones, then replaced ones, then refuted ones (only with `--include-refuted`). A successor or the other side of a conflict that the search did not find is added. Of two that conflict the higher `authority` is first; neither replaces the other by itself. A conflict is known only where somebody linked the two, or decisions they replaced. `Filter`, `Sort` and `Count` on `state` use what was worked out, and a relation of a decision that is not in force says so.
- **Packet**: each fact has `decision` (null for other rows); `undecided` lists the open ones, which the text shows in section 2b. `answer.py --validate-file --against` refuses a reply that cites an open or replaced decision without saying so.

### 3.3 Versioned migrations

- A pack carries `migrations/NNNN_<slug>.toml`. Each holds declarative steps: `add_type`, `add_field` (with default), `rename_field`, `rename_type`, `add_rel`, `retire_type` (rows must be zero or re-typed in the same migration), `map_values`.
- `build` applies migrations in order to the stored rows through the gateway, so that they are exported to the dumps, records each in `schema_migration` with the file's sha256, then rebuilds the store.
- **Several packs in one KB.** `pack` in `kb.toml` may be a list. `domain/pack_merge.py` reads the packs as one; what two packs say differently is refused with both names. A relation then joins *pairs* of types: those that one pack names, and between types of two packs those whose roles fit in `packs/relations.toml`. Who may write is kept for each pair. One pack alone is used as it is, and its generated DDL is the same.
- **Numbers for each pack.** `version` is the key of `schema_migration` and every pack begins with `0001`, so one pack has the plain numbers and the others `<pack>/<number>`. The column `pack` says which one, never the order in `kb.toml`.
- **Order of writing.** `pack.py add` writes `kb.toml` first and the dumps last, `pack.py remove` the other way round. A pack whose changes are not recorded is only pending; a recorded change without its pack stops every command.
- **A row that stands twice.** Dumps are sorted, so a row can stand twice only where a merge kept both sides. Equal rows are read once, rows that differ are named and refused; `migrate.py --merge` shows both versions while the merge is open.
- **A two-way relation is one row.** `record` turns it to the way that is stored, else the smaller id is the source.
- A migration already recorded with a different sha256 → FAIL (history was edited). A gap in numbering → FAIL.
- `check` validates every row against the **current** pack: unknown type, unknown field, missing required field, wrong field type, relation endpoint not allowed → FAIL. The core has no type list of its own.

### 3.4 Code map: tools first, hands fill the gaps

- **Grade `tool-checked`**: running the tool again on the indexed commit gives the same row. Only a row with origin `extract` can have it. It is not a review: `review.py next` skips it, and `confirmed` and C9 mean what they meant.
- **`readable` in `types.toml`**: the fields of a node type that hold words for a person, such as `state` or `owner`. `split.py` takes these over into a new wiki by itself; of every other field it tells the name, and takes it only with `--attribute`. A field that is part of a place in `evidence.toml` (`locator_schema`) never goes over.
- **`writer` in `types.toml`**: `"tool"` marks relations and node types that tools draw; `"tool-only"` marks their bookkeeping (`gap`, `source_index`), which nobody writes by hand and no search offers. `source_index` is built in: a pack that knows code and lacks it gets it from the program (`domain/index_type.py`). Relations without it (`implements`, `documents`, …) are recorded as before.
- **Gap**: one node per statement a tool could not join, with a reason code from the pack's `[gap_reasons]`. The code maps to who may close it: `model`, `person` or `tool`. The id has the source, file, function and a hash of what is missing, not the line; statements of one function that miss the same thing are told apart by a hash of their text. States: `open`, `filled`, `contradicted` (a tool later joined the same statement to something else; the hand row drops to `heuristic`), `void` (the statement is no longer there), `none` (a model read an uncertain call: it means none of its candidates). A stored screen without code is asked for in the same way (`screen-ambiguous`): `map.py` stores `draws` by itself only when two facts that stand on this screen and in this file alone agree, not both of them names.
- **Hand rows**: origin `agent` needs `--gap` with an open gap of the same start and relation, and the same write marks it `filled`. Origin `owner` needs evidence from a registered document. Origin `extract` is refused.
- **Calls into a submodule** (`Submodules` in `application/map_uc.py`): a source that is read at the commit pinned in the folder of another source is that submodule, whatever its name. Its files are given to the reader and to the language server of the outer source under the path they have there, so a certain call leads to the id of the function in the source of the submodule; what is written in them is read with their own source only. A call that may lead there and is not certain stays uncertain and offers no candidates. A submodule that Python or TypeScript code imports by its folder and that no source reads is one gap (`submodule`, `target-not-indexed`); `map.py --gaps` prints the command that registers it. The submodule counts among the inputs of the calls of the outer source: a new pin reads them again. Only a submodule below the folder of the source is found.
- **Uncertain calls** (`application/gap_uc.py`) are not rows. `map.py --kb` keeps them on this machine in `<kb>/.state/open-calls.json`, valid only for the content and tools in the index row; another machine gets them with `map.py --full`. Each has a gap id (function, called name, text of the statement) and its candidates: what the server named, else the members of the receiver's class, else every definition of that name in the source that the reader can see. Definitions in test and stub files (`is_test_file`) are no candidates for production code. A candidate is a name, not proof: a library's method may have the same name, so one candidate alone settles nothing. Calls without candidates, and two calls of one name in one statement, are only counted (`call-unresolved`).
- **Calls to libraries** (`adapters/call_graph/receivers*.py`): when neither the server nor the text around a call gives its target, the reader looks at what the call is made on: a declared type, an import, an initial value, the return type of a method here. From outside the source, the call is a library's and no gap, unless a class of the source extends that type and has the member: then only those are candidates. A known class without such a member (generated code, an inherited library method) leaves the call counted but not offered. Anything the text does not settle (`any`, a type parameter, an element of a collection, a value handed through a library) stays an uncertain call. No link is ever made from this.
- **Parameters and types** (`adapters/call_graph/server_types.py`): names come from the text, types from the language server where it writes them as code. TypeScript and Intelephense are asked at each function (`hover`), JDT LS once for each file (`documentSymbol`). So a type that the text leaves out, as what a function of TypeScript gives back, is stored too, but not `any` and no type that repeats a value of the code. Where text and server mean the same, the words of the text stay; where they differ, the server counts and its line in the output of the map says so. Pyright writes types in a notation of its own (`Self@Price`, `Unknown`), so Python is read from the text alone. Nothing of a server that stops halfway is kept.
- **Base addresses** (`base_uc.py`): a map keeps the requests of each client, and the settings that put a path before a server's routes (Spring `server.servlet.context-path` and `spring.mvc.servlet.path`, the prefix under which Laravel mounts a route file), in `<kb>/.state/requests.json` on this machine. An unbound base address is listed with `prefixes`: server, prefix, how many of its calls have a route with it, and the settings lines that state a part of it; `record.py node --gap` adds those lines as evidence. `promote.py` tests a binding with these calls. A model's review is enough only when every call to the base has a route and no other server or prefix fits as well. A partial fit or a tie needs a person's verdict (`review.py add --by-person`). Refused for everyone: no call fits, another prefix fits more calls, the server has no index, or the requests are not known on this machine. Another prefix that fits only because a word of the call would be the value of a route parameter counts for a tie or a doubt, but not as a better one.
- **Lines a hand-written row must cite** (`domain/proof.py`, `proof_uc.py`): they make the reviewer read what the row rests on, and the row goes stale when that changes. A filled call needs a line, besides the call and its target, that names the receiver, the target's class or its file (declaration, assignment, import, setting); `record.py` refuses it otherwise. Only a call without a receiver to a definition in the same file needs none. A base address that names a host needs a cited line of the server that names this host (for this machine: sets the port), outside comments; without one only a person's verdict lets `promote.py` confirm it. For a call, a comment or what a string says is no such line: the parser of the language blanks them (`call_graph/plain_code.py`; the path of an import and the template of an Angular component stay; in markup, comments and plain attributes are blanked), without a parser only what is plainly a comment is refused. A line that names a host may still be about another server: the reviewer decides that. `check.py` C16 warns about rows stored without these lines.
- **What a relation rests on** (`domain/addresses.py`): a request, message or table use goes through a binding. As long as no person confirmed that binding, `query.py`, `answer.py` and the packet (`rests_on`) say beside the relation that its address was reviewed by a model only, or by nobody. This is worked out from the rows and not stored; the grade stays.
- **Evidence is given as a place** (`cite_uc.py`): `<source>:<path>:<line>[-<line>]`, or `<source>:<document>:<heading>[#<paragraph>]`; the path is stored in one spelling, and the adapter works out commit and hash from the pushed state. JSON as stored is still taken, and may leave out `kind` and `anchor_json`.
- **None of these**: `record.py none --gap ID` stores the gap row itself with state `none`, origin `agent`, `heuristic`, and the candidates that were looked at. It needs a cited line too, one that names what the call hangs on; only when no other line of the file does, the call itself is enough. `review.py next --filled` hands it out and `promote.py` confirms it like any row. The gap is not offered again until the statement changes (another id) or a map finds a candidate that is not in the list; `refuted` opens it at once, and the same answer to the same candidates is then refused.
- **Filling loop**: `map.py --gaps --fillable` lists, in batches, the open gaps a model may fill, each with the row to complete. `record.py --gap` writes it as `heuristic`, cites the statement and the target by itself, refuses a target that is no candidate of a call, and stores the gap row in the same write. `review.py next --filled` hands out only such rows. `refuted` opens the gap again and takes the target off the candidates; the refuted row stays with its reviews and no longer counts as drawn. The next map run keeps a filled relation while its statement and target exist, opens the gap when the target is gone, marks it `void` when the call is gone and `contradicted` when a tool proves another target.
- **Other tools** store relations of their own: a reader returns `uses` (`publishes`, `consumes` to a `queue`), a command is named in `AFTER_DRAW` of `scripts/map.py`. The map never touches gaps of kind `ddl`, `table`, `db` or `field`, nor definitions that relations of other tools rest on.
- **`write_map`** (`application/map_write_uc.py`) stores a `CodeMap` (`domain/code_map.py`) in one write: routes, links, gaps, and the index of each source that was read completely. Tool rows of those sources that were not found again are deleted; reviewed or still used ones drop to `heuristic`. A source missing from the indexes keeps its rows, and so do rows that rest on a file that could not be parsed.
- **`draw_map`** (`application/map_kb_uc.py`, `scripts/map.py --kb`) reads each registered source at one commit, joins calls to routes through the stored `binding` rows and hands the result to `write_map`. A link that rests on a binding without a passed review stays `heuristic`. Every call must end as a link or in a gap, or nothing is written. A source whose stored calls lead to one that fails keeps its rows too, or the links would be lost. A source fails, and keeps its rows, when it cannot be read, when a text search finds sites and the reader none, or when parsing stood in for a language server and `kb.toml` `[fallback_ok]` has no reason for that.
- **Routes by OWASP Noir** (`adapters/route_map/noir.py`, port `RouteProgram`): optional and never installed by us. It gets the committed files in a temporary folder with a home and an environment of its own, so no setting of the user can turn on AI or requests. The frameworks that a reader of ours reads are left out by name (`READ_BY_US`), and so is every route in a file or at an address that a reader of ours already has. Its routes and the requests to them stay `heuristic`, name the program in the summary, and leave the coverage of routes `partial`; an address that Noir could not resolve and a run with errors are gaps. The version is part of the inputs of the map, so a new Noir, or none, reads the sources again. What it found before stays as it is while it does not run, or not whole (`application/left_rows.py`), like the rows of a source whose language server is missing; the source itself is still stored, because our readers did read it. Such a row goes after a whole run that does not find it, or with its file.
- **Values that are followed** (`[values] follow` in `kb.toml`, `map.py --follow`): for the columns in this list only, `uses_value` and `sets_value` lead from a function to the column, with `if_empty` and, for a value that is set, `from`. `adapters/table_access/sql_values.py` reads the statement with sqlglot, `domain/value_use.py` holds the words, and `write_db` stores the rows, which need the format `sqldump-5`. A reader hands on a function that answers for its SQL text (`SqlAt`), never the text. Several statements of one function make one row, each cited with its own word. What was not proved is `unconfirmed`. Access without a readable SQL text makes no row, so a missing row proves nothing. The list is part of the inputs of the sources: a change of it reads them again, and the rows of a column that left it are deleted like other tool rows that were not found again.
- **Libraries that no reader reads** (`adapters/libraries`): a reader module says in `READS` which libraries it reads, `known.toml` lists libraries for routes, HTTP calls, databases, queues and schedules, and the map compares both with the imports of the code files and the dependencies of `package.json`, `composer.json`, `pyproject.toml` and `pom.xml` (other manifests are named as not read). A listed library that is used and not read is one open place of its source (`library-unread`), printed after the map and beside a list it could shorten; other declared libraries are only counted. `write_map` also says which kind of row fell by more than half since the last map.
- **Declared bodies** (`adapters/route_map/bodies.py`, port `BodyReader`): the items of a request or an answer, each one place in the code for a node `field`. It reads only the routes and requests it is asked for; asked for none, it opens no file. Read are Spring (`@RequestBody`, the result of the method, Jackson and Bean Validation), FastAPI with Pydantic, NestJS with DTO classes, Express and Next.js where a type is written at the handler, and requests in TypeScript with a type argument or a type for what `json()` or `.data` gives. A type that this source does not declare, `any`, a rule that makes the names in JSON and a body without a type are open places (`field-untyped`), never an empty list. `if_empty` is `refused` or `field-left-out` only where an annotation of the framework decides it and is surely looked at: `@NotNull` without `@Valid` on the way to it, or a decorator of class-validator without a certain `ValidationPipe`, stays `unconfirmed`. Settings that a server makes when it runs are not seen.
- **One value along a request** (`application/fields_uc.py`, a step of `map.py` after the tables): `domain/same_value.py` walks from the functions that use or set a followed value to their callers, the routes, and whoever requests those, with `rings` of `domain/reach.py`. The bodies of these routes and requests are read, and of the requests one call further, not deeper. A stored `requests` names one call of a function to a route, so a second call with another body is not seen. `same_value` leads from the item that is sent to the one that is read, joined on the place in the body (`at`), and cites the request and both declarations. It is `heuristic` when the request is, or when one end declares the place twice. A source whose newest state the map has not read keeps its items. The rows go through the drawer and the merge of `map_write_uc.py`; the map itself leaves them alone. The input `fields` of the source index holds the list, the routes and requests, and the content of every source on the way, so a change in one reads all of them again.
- **Who uses an item** (`application/field_uses_uc.py`): only for the items that are followed themselves and those that `same_value` ties to them. The language server is asked at the name in the declaration (`BodyField.named_at`), through `LanguageServer.if_empty`. The places are joined for each function with `together`, and stored as `uses_value` or `sets_value` to the `field`, each place cited with its own word. Where a rule of the framework decides for the whole body, its word counts for the function at the door. A function that the map lacks is added, and goes when nothing leads to it any more. A new use may lead to another route, so the way is walked again until nothing is added, five times at most. A missing server, a file that was not read and a place where the value may go unseen are open places (`field-use-open`). No tool proves which item holds a followed column, so each body on the way of a column says so (`field-not-tied`, with its items as candidates). The step of the tables leaves relations to a `field` alone.
- **Language servers first**: a reader names the servers it asks (`servers`) and parses only what they cannot answer. Each server reports what it did for a source (`ServerUse`). `missing`, `failed` and `off` (`map.py --servers off`) all count as not read by a server: exit 1 and nothing of that source stored, or, with a reason, method `parse`, coverage `partial` and one `no-analyzer` gap. A server in another version than `lsp-servers.toml` pins is refused even with a reason. The index names the servers as `lsp.<name>@<version>`.
- **Calls inside a source** (`ports/call_graph.py`): `calls` between functions, classes and files, and `overrides` from a method to the interface method it stands for (`implements` is about policy rules). Only certain ones are stored, as `tool-checked`; one `call-unresolved` gap per source counts the calls whose name exists there but whose target was not decided. A call written in an anonymous class or an object belongs to the definition around it. `extract.py` leaves the calls of content that the map has read.
- **React components behind `memo` and `forwardRef`** (`adapters/route_map/react.py`) are definitions under the name that others import: `const Card = memo(function Inner() {...})` is `Card`, a function inside it is `Card.save`, and a request in it belongs to it. `memo(Plain)` is another name for `Plain`: its users lead there, also through an import. Only names that the file imports from `react` count; a component that another library wraps stays open with its reason.
- **Screens of a React Native app** (`adapters/route_map/native_screens.py`, `expo_routes.py`) are routes with the verb `SCREEN`: `<Stack.Screen name="Order" component={Order}/>` or the object form of React Navigation gives `SCREEN /Order`, and a file below `app/` of Expo Router gives its address. `navigation.navigate("Order")`, `router.push("/orders/1")`, `<Link href>` and their kin are requests to such a route, joined inside the same source without a setting, and never to an address of a server. A name that is not written out is a gap. A call to a native module (`NativeModules.Printer.print()`) is the gap `target-not-indexed` with the name of the module. `onPress` and its kin are read as `onClick` is; what a component of `react-native` itself is given counts like a handler of an HTML tag. Screens alone never make the coverage of `routes` full.
- **What the comment above a definition says** (`adapters/call_graph/comments.py`, `domain/definition_text.py`) stands in the summary of its row: `function save in src/a.ts /** Stores the cart */`. The comment signs say whose words these are, and add no word that a search would find. Read are doc comments, docstrings and the summary of `@Operation`, up to the first tag; licences, linter lines and a comment with a value like a key are left out, a long one ends with `…`, and one that stands above more than eight definitions of a source is not stored. The grade of the row stays: the tool did read that the comment says this. A review holds for the words it saw, so a reviewed or refuted row gets the comment only when its code changes, and `map.py` counts those rows; a comment that changes after the review asks for a new one. A summary that a person or an AI wrote is never replaced. The signs stand only in rows that the map writes: `extract.py` stores the docstring of a Python definition as the whole summary, and the map leaves those rows alone.
- **Every call that is read is counted**: linked, uncertain, a name the source does not define, or a library's (says the language server, or the type it is called on). The reader counts the call sites by itself, so a call that is dropped on the way shows as a difference. That is a mistake of this program: the map is still stored, the files are named (`unaccounted` of `source_index`), the reading is not kept in the cache, and C16 fails until the source is drawn again without a difference.
- **Nothing is read twice**: the index keeps in `inputs` a hash of what its rows depend on besides the source's own files: reader and server versions, bindings, settings and the content of the other sources of the run. A run where nothing changed starts no server. Otherwise the routes and requests of all sources are joined anew, and the calls inside a source are taken up only when it changed; the next point says what is read for that. What parsing read in place of a server is always read again. `map.py --full` reads everything and gives the same rows.
- **Only what a change can touch is read again** (`readings_uc.py`): what each reader found in each source is kept on this machine in `$KAG_CACHE_DIR/readings`, never in the KB. The key is a hash of the files that reader wants, its version and the pinned servers, the reader settings and message bindings of the source, and this program. A reader sees nothing else, so with the same key it would find the same, and its server is not started. Joining calls to routes and writing always run on everything. Readings by parsing in place of a server are not kept; `--full` uses none; a KB with `cache = "null"` keeps none. `tests/test_map_reuse.py` compares the rows with those of `--full` after each kind of change.
- **Cited files are read together**: before citations are checked or written, `prefetch` reads the files of each commit with two git processes.
- **Reader settings** of a source are in its `settings_json`: `{"map": {"prefix": "/ctx", "file_prefixes": {"routes/api.php": "/api"}}}`.
- **`source_status`** (`application/index_uc.py`) gives, for each code source, the latest commit, the indexed commit, analyzer versions, method (`server`, `mixed`, `parse`, `none`) and coverage of each kind, links and open gaps by reason; `map.py --kb <dir> --status` prints it.
- **Database structure**: `database` → `schema` → `table` → `column` by `has`, foreign keys as `references` between columns. Structure only, never values.

### 3.5 Calculated groups

A grouper (`docs/grouper.md`) puts nodes that belong together into groups. `group.py` alone writes them (`application/group_uc.py`, `domain/grouping.py`): a node `cluster.<algorithm>/<key>` for each group, a relation `groups` for each member, and one node `grouping.<algorithm>/` with the version, a hash of the input, a hash of the result and both counts. All three are `tool-only` in the pack; in a pack where hands write a type of that name, its rows stay ordinary facts. `by-table` (a table with the code that reads or writes it) ships as the example; the default is `none`.

- **A group is a calculation, never a fact.** It has no evidence. The view that `answer.py` and `query.py` make, and the index of `eval.py`, are built without groups, so no search, filter, plan or path meets one; the reply check refuses a cited one. `record.py`, `review.py`, `promote.py` and `delete.py` refuse the rows and everything that would hang on one. The grade `tool-checked` only keeps them out of the review queue.
- **Shown beside an answer** (`domain/shown_groups.py`): the checked view keeps the groups apart from its stores, so a kept view has them without reading the dumps; the name in `kb.toml` is compared for each answer, since it can change while a view is kept. Below the excerpts (section 4c, `[groups]` of `query.py`, `groups` in the packet and never in `facts` or `leads`) stand at most 3 groups that hold rows of the answer, those with the most rows first, each with at most 5 members that the answer does not have. An old result is left out and one line says so (`groups_left_out`); `--include-stale` shows it, marked. A mixed one or one of another algorithm is never shown. With `none` nothing is said. `--group-of ID` lists all members, `--group KEY` is a filter like the others. The reply check refuses a cited row that only a group names.
- **A group holds nothing alive.** Extraction, the map and the table reader ignore memberships when they ask whether a row is still used, and a node that goes takes its memberships along (`drop_memberships` in the gateway). After a restore memberships stay behind until the next run.
- **Input:** nodes that `groups` may point to and the relations between them, only `tool-checked` or `confirmed` and not refuted.
- **Old or mixed** can be told without the algorithm (`look`). Old: the input hash differs, or members are missing, since rows only leave by themselves. Mixed: the result hash differs otherwise, a grouping row is missing, or `kb.toml` names another algorithm; a merge of two branches can do this without a conflict. Two branches that both ran the algorithm from different rows conflict in the one line of the `grouping` row; take either side. C21 tells of both. The cure is always to run `group.py`, which replaces the whole result.
- **The run:** the algorithm works in a child process with a time limit, twice, with the input in another order and another hash seed; both results have to be the same. The dumps are locked only for the write, which is refused when the input changed meanwhile. `kb.toml` holds a name from the list in `make_grouper()`, never a path or a module; only `group.py` loads it.

## 4. Pluggable evidence — the `EvidenceAdapter` port

Today's default is `path:line@commit`. The port generalises it into a **locator** (where) and an **anchor** (which version), and every freshness and drift check goes through the same port.

```python
class EvidenceAdapter(Protocol):
    kind: str
    def parse(self, text: str) -> Locator               # "refunds.py:42@<sha>" → structured locator
    def format(self, loc: Locator, anc: Anchor) -> str  # the citation printed in answers
    def read(self, src: Source, loc: Locator, anc: Anchor) -> Text   # the cited thing at the anchored version
    def anchor(self, src: Source, loc: Locator) -> Anchor            # pin the current version
    def is_current(self, src: Source, loc: Locator, anc: Anchor) -> Drift  # same | moved(new_loc) | superseded(new_anc) | changed | gone
    def is_servable(self, src: Source, anc: Anchor, as_of: date | None = None) -> bool  # may this version still be shown?
    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy # allowed? key? (§8)
```

| Adapter | Locator | Anchor | How change is detected (`is_current`) | Servable |
|---|---|---|---|---|
| `code` (default) | `path`, `line`, `line_end`, optional `symbol` | commit sha (+ blob sha, sha256 of the cited lines) | Lines at the main-branch tip hash the same → `same`; same text found at other lines in the file → `moved`; file exists, text differs → `changed`; file gone → `gone` | Commit is an ancestor of the registered main branch |
| `doc` | `doc_id`, `section` heading path, `paragraph` index | content sha256 of the block, or a git revision when the folder is a repo | Block hash present in the current doc → `same`/`moved`; heading present but text differs → `changed` | Revision reachable, or hash still present |
| `doc_lines` | `doc_id`, `section` heading path, `line` (and `line_end` when an item has more than one) | content sha256 of the block | As `doc`. One item of a list with what stands indented below it is one block, so an edit of a neighbour changes nothing. The pack asks for it with this adapter and the chunker strategy `list_lines`; `pack.py lint` refuses one without the other. No other pack is cut differently |
| `law` | `act`, `article`, `clause`, `item` | `effective_from` date + version label (+ text sha256) | The anchored version's text still hashes the same in the supplied source → `same`; a newer version of the same article exists → `superseded(new anchor)`; the anchored version's text differs → `changed`; article gone from every version → `gone` | The anchored version exists in the supplied source. `as_of` does not make an old version unservable; it only decides which version `Filter`/`Drift` call in force on that date |
| `paper` | `doi` (or arXiv id), `page`, `paragraph` / `figure` | version (`v3`), file sha256 of the stored PDF/text | A newer version exists → `superseded`; file hash differs → `changed` | Always, but the version is printed |
| `web` | `url`, CSS-free text fragment (first 80 chars of the cited paragraph) | `retrieved_at` + sha256 of the stored snapshot text | Re-fetch only when the user runs `refresh`; fragment absent → `changed`; 404 → `gone` | Snapshot exists in the KB's snapshot folder |

Rules:
- Every `evidence` row names its `kind`; the pack decides which kinds are legal for which node types (`evidence.toml`).
- `check` C5/C6 call `is_current` / `is_servable` per evidence row through the port. The `moved` result is fixed mechanically by `refresh` (re-anchor, same text); `changed` and `gone` turn the row back to `heuristic` and list it for review.
- `superseded` is **not** a failure. A citation to a past version that still exists is legitimate history (an old rule, an earlier paper version). `query` prints it with the newer anchor next to it, and `Drift` reports it, so the agent can say "this was the rule until 2025-03-01".
- The web adapter never fetches during `query`. Snapshots are taken by `add_source`/`refresh` into `kb/snapshots/` (committed text, so the KB stays reproducible offline). `law` and `paper` sources are local files the user supplied; the harness does not scrape.

### 4.1 Revisioned `doc` sources (addendum, 2026-12-21)

- The `doc` evidence adapter also supports sources that expose a per-document revision number (such as remote document tools with page versions or design files with version IDs) through the `RevisionedDocPort` (`current_revision(src, doc_id)`, `fetch_doc(src, doc_id, revision)`).
- For revisioned documents, the anchor is `{doc_id, revision, sha256}` (block SHA-256).
- `refresh` checks `current_revision(src, doc_id)` once per document before fetching (no model call): unchanged revision skips the document; changed revision re-fetches only that document, re-splits deterministically, and diffs block hashes so only links to changed/removed blocks drop to `heuristic` while unchanged blocks stay `confirmed`.
- Remote document content is cached only under §8 rules and is never committed to git or dumps.

## 5. Scripts

All `uv run scripts/<name>.py [--kb FOLDER|NAME] ...`. Exit 0 ok, 1 failed check, 2 bad usage, 4 stale fetch.

**Which KB** (`adapters/which_kb.py`, `resolve_kb` and `add_kb_option` in `scripts/_wiring.py`). An argument that cannot be a name, or a folder with `kb.toml`, is a folder; anything else, and always `@name`, is looked up on the user's own list and nowhere else, since anyone can copy a name and an id. A folder and another listed KB of one name: exit 2 with both ways to write it. A listed KB that calls itself something else now is used with a note; one whose folder is gone or holds another id is not. Without `--kb`, `./kb` as in 0.2.0. Only `ask`, `answer` and `query` go on: the KB of the repository around the current folder (outside a repository only the folder itself, never above the home folder), then `[here]` and `default` in `defaults.toml` in the settings folder. That is a file of its own because 0.2.0 refuses `knowledge-bases.toml` with anything but KBs in it. `tests/test_which_kb.py` builds the parser of every script and fails for a `--kb` that does not come from `add_kb_option`, and for a script beside these three that takes the default.

**Seen KBs** (`adapters/seen_kbs.py`): `resolve_kb` notes the KB a command runs in, one file for each folder in `<cache>/seen/`, so parallel commands lose nothing, and once a day looks at up to 300 folders beside its repository, never into the home folder or above it. Every entry is read again before it is named: a folder that is gone is dropped, another KB there is noted as that one. It is a hint: messages and `peers.py list --copies` show it, but no name is resolved from it, `PeersOfThisMachine` does not read it, and git is not started for it. Further folders are searched only below those in `search-folders.txt` in the settings folder, which a person fills by a yes in a terminal (`peers.py find`): five levels, own folders on the same disk, no links; by itself only when a named KB is missed, at most once an hour and for 3 seconds.

| Script | Does | Refuses / fails |
|---|---|---|
| `init.py --pack packs/<name> [--name N] [--visibility private\|public]` | Creates `kb/` with `kb.toml` and empty dumps, in the format `sqldump-5` (`domain/model.DEFAULT_FORMAT`). `[kb] id` is random and stays with `--force`, and so does the format; name and visibility are written only when given. A pack in the repository of the KB is written as seen from the KB or the folder around it, so that it is found on every computer; `resolve_pack_path` looks from the program's folder first, then from those two, then from the current folder. Any other pack is written with its whole path | Unknown pack; an unreadable `[kb]` with `--force` |
| `peers.py name\|add\|list\|remove` | `name` gives an existing KB its id and states its name and visibility; the others keep the user's own list `~/.config/anchorwiki/knowledge-bases.toml` (name → path, id, `trust`) | A value that is not allowed; a KB without id or name; a name taken by another id; a list that others can write or that cannot be read (never taken for an empty one) |
| `add_source.py NAME LOCATION --kind <evidence kind> [--branch main]` | Registers a source through the gateway | Kind not allowed by the pack; location missing; a name that begins with `kb.`; a registered name with another location, without `--move` |
| `fetch.py` | `VersionControl.fetch` for each source; writes `kb/.state/fetch-stamp.json` | Any failure → 1; zero sources → 1 |
| `ingest.py` | Pack `extract.toml` chunkers: markdown/text → sections + blocks; law text → articles/clauses; paper text → pages/paragraphs; web snapshot → sections. A paragraph without any letter or digit (`---`, a table's separator line alone) is counted, so no citation moves, but it is not stored or searched. Stable `chunk_id` when text is unchanged | Zero chunks → 1 |
| `extract.py` | Code is read through the `CodeAnalyzer` port (Python `ast`; pack regex rules for other files); law text by article rules. Node ids come from source, path and full name; a call edge exists only for a confirmed target. Each source that was read gets a `source_index` row, also one that holds files but no program code (nothing to extract, exit 0). Hand-edited, confirmed or reviewed rows are not overwritten | Stale fetch → 4; zero matches or unused old-form ids → 1 |
| `record.py <table> --json '{...}' [--gap ID]` | The gateway for agent-written rows. A new or changed node or edge needs evidence at a registered source. A relation the pack leaves to tools needs the open gap it fills (§3.4). Checks the rows in SQLite and writes the SQL dumps only; the store is produced from the dumps by `build.py` | Any violation → 1 with the reason |
| `review.py next [--filled \| --row-key KEY]` / `review.py add` | Hands the next unreviewed row (with evidence only, no writer note) to the reviewer; `--filled` only rows that fill a gap; appends a verdict. `next` prints the hash of the row and its evidence and the commands that follow; a model's `pass` needs that hash (`--sha256`), and a row that has changed since takes no verdict | — |
| `promote.py ROW_KEY` | `confirmed` if the latest round is `pass` and the hash matches | Otherwise → 1; also a binding that no call of its client fits (§3.4), and a node or relation without evidence that no person passed |
| `delete.py ROW_KEY... --reason TEXT [--reinstates ID\|none] [--apply]` / `delete.py --purge ROW_KEY... [--apply]` / `delete.py --list [--limit N]` | Shows what would go, `--apply` does it and builds the store (§3.1b); `--list` shows key, time, committer, reason and whether it can be restored, newest first | Row not there, no reason, a decision back in force that is not named, a gap of the map, a KB of an older format → 1, in the preview too |
| `restore.py ROW_KEY... [--apply]` | Shows what would come back and what stays behind; `--apply` does it and builds the store | A named row that does not fit any more, or needs another one in the same command → 1 |
| `migrate.py` | Applies pending pack migrations to the dumps. `--merge` finishes a merge that git has stopped, row by row: what both sides changed differently is shown until `--take <row>=ours` or `=theirs` says which holds, and `--apply` writes. Rows that were written into the files since git stopped are in neither branch: they are named and nothing is written, judged by the tree that git 2.34 or newer notes in `.git/AUTO_MERGE`. `--format` moves a KB of an older format to `sqldump-5`, whose files hold no text of passages: it copies the old files to `.state/backup/`, reads every line, numbers every row that has no number, puts the texts into the database of this computer, reads each again from its original and stops when one does not come back equal, unless `--without-text-of <source>` names its source; it lays out a large table in parts (§3.1); it reads the staged files back and compares them with the old ones line by line before it exchanges them; a line it cannot read, a file in `dumps/` it does not know or a difference leaves everything as it was. `--merge-lines` only fills in the missing lines of `dumps/.gitattributes`, which C19 asks for. `--ids [--apply]` carries rows along when code node ids change and writes `id-migration-*.json`, which names in `after` the files that were there before it; a row without exactly one target is held under the old id, and its line shows the ids to choose from (for code `extract.py` does not read, those of the map's readers, with `--extra map`). A relation follows the choices made for its functions, also those of earlier runs: the file lists under `copies` the old nodes that moved and stay only for a held relation. Where rows merge, a passed row wins over a hand edit, then the newest commit; two different passed rows are both held. The written dumps are read back and compared with the plan | Edited or missing migration → 1; recorded commits not readable → 4 |
| `group.py [--dry-run \| --status \| --clear] [--json] [--timeout S]` | Runs the algorithm that `grouper` in `kb.toml` names and stores its groups (§3.5). `--status` runs nothing | The algorithm fails, breaks its contract or runs out of time, or the rows changed meanwhile → 1 and nothing is written; a name that is not on the list of this installation → 2 |
| `log.py index` | Each line of `log/YYYY-MM-DD.md` in a private KB with the pack `work-log` becomes its rows (`docs/work-log.md`). A line without `by: person` is never better than `heuristic`. No git, no network | Some lines left out and named, the others in → 5; nothing written → 1 |
| `log.py init [--kb DIR] [--name N]` | `add` and `learn` make the usual log by themselves when there is none, never over a folder that exists nor in a repository with a remote. With `init`, after a person's yes in a terminal: a private KB with the pack `work-log` (default `~/anchorwiki/work`), files and folders for the user alone, on their list, and named in `~/.config/anchorwiki/work-log.toml`, which the other verbs read when no `--kb` is given. In a repository with a remote it asks once more and keeps a hash of the remotes; all verbs stop when they are others | No yes, no terminal → 4, nothing made; a folder or KB that does not fit → 1 |
| `log.py add TYPE LINE... [--day D]` | Writes the lines below their heading in the file of the day, all or none; every other byte stays. `by: person` only after a yes in a terminal, else `by: agent`; never `by: git` | A line that `index` would leave out → 1; `by: person` without a person, no `init` yet → 4 |
| `log.py ask [WORDS] [--type --project --when --since --until --open --due-within]` | `answer.py` with these conditions on the log's KB; `--due-within N` counts from today on and includes what is overdue. Names lines that are not indexed yet; writes nothing | As `answer.py`; nothing asked for → 1 |
| `log.py report [--day D \| --week W] [--check FILE]` | The rows of these days by project and type, with grade, line and version, the days without any, and changed lines apart. `--check` holds that each line of a text names rows of the report and says when one is unconfirmed, then runs the check of `answer.py --against` | A line without such a name → 1 |
| `log.py confirm ID...` | Indexes, shows each line, and with its id typed in a terminal stores a person's verdict (`review_uc`) and promotes the row | Not typed, no terminal → 4 |
| `build.py` | Store rebuild from dumps + derived tables; stores the fingerprint | Missing pack or dumps → 1 |
| `update.py` | The steps a KB needs, in one process: fetch, evidence (`refresh_uc`), ingest, map with tables, extract, group, build, check. Every step reads the dumps anew and the same commit of each source. For each source a hash of its content, registration, pack, program and stored rows is kept with the map's readings, in the user's cache folder and bound to the KB's path, never in the KB; a source where it is the same is not read again (with `cache = "null"` all are). The map runs when the KB has one, holds table definitions, or has web, Java or PHP code. The groups (§3.5) are calculated when `kb.toml` names an algorithm and they are old, of another version of it, or with `--full`; a failure there is named, stops nothing and makes no source count as unread. A source, file or text piece that fails keeps its stored rows and gets no hash; the others go on. A source whose origin cannot be reached is not opened by any step, and C7 and C15 name it as not checked. It confirms, reviews and deletes nothing a person wrote | 4 when a source could not be fetched, 1 when something else failed, otherwise `check.py`'s. Dumps that cannot be read or written, or a failed build, stop it at once |
| `check.py` | §11 | Any FAIL → 1 |
| `ask.py [--json] "question"` | `answer.py`, with the KB and why it was taken in the first line and the version and kind of the program in the last; with `--json` both on stderr | No KB named, near or set as default → 2 |
| `default.py [NAME \| --none] [--here]` | Shows or sets which KB answers when none is named | A name that is not on the list or cannot be used now → 2 |
| `query.py "question"` / `--plan plan.json` | §6 | Stale store → 1; stale fetch for `Source` → 4 |
| `cache.py stats\|prune\|purge` | §8 | — |
| `eval.py` | Scores `eval.json` and every `eval.*.json` beside the KB four ways: as it is, as if a review had passed every everyday word, without these words, and without word groups. Counted: expected row first, in the first 5 and 20 of the answer, only named as a lead (`leads`), right empty results, citations. A set may be `blind` (its questions are not printed; a warning once it met 4 versions of the words or the program on this machine) and have a `floor`. An index older than the dumps is reported; the scores are of the dumps | Below a floor, empty set, or an expected row that is gone → 1 |
| `words.py` | Everyday words of single rows: `--row ID --add "a; b"`, `--file`, `--missing`. Keywords: `--ask` lets the program join the certain words, then Jev if the user turned it on (`keyword-chooser.toml` in their own settings, `TYPESAFE_API_KEY`; only for a KB that is public; only words of names and names of keywords are sent), and prints the rest; `--answers`, `--decisions` | Unknown row or empty word → 1, nothing written |
| `import_items.py` | Items and relations of another tool from one JSON file (`adapters/store/foreign_items.py`, `domain/imported.py`, `application/import_items_uc.py`), all in one unit of work. Each cites its line of code as it stands now, or its own place in the committed file. The lines have to be those of the function or class it names, and those of a call lie in its caller. `revision` in the anchor keeps the mark `imported from <tool>`: C16 tells of such relations as unchecked, and no model writes, cites or confirms them (`import_problem`); the map draws over them, or a person confirms. All is stored unconfirmed; `--with-reviews` takes the reviews that are whole and saw the lines of today, after one yes in a terminal |
| `read_documents.py` | What documents lay down becomes items (`domain/document_items.py`). Alone it says how many documents wait, `--next` writes the next ones into private files for `kb-part-reader`, `--document SOURCE:PATH` takes one again, `--answers FILE` records what came back through the gateway of `record.py`, each good line although others are refused. The reader gives a type, a name, a sentence and the code of a passage; id, place, origin and `heuristic` are the program's. Which passages were read stands as a hash in the evidence of the document's own row (`items_read`), so it is shared and moves with a renamed document; a review of that row does not see it. Starts no model | Nothing recorded and nothing remembered → 1 |
| `project.py [--check]` | Generates agent projections (§10) | Drift → 1 |
| `pack.py new NAME` / `pack.py lint PATH` | Scaffolds a pack; validates one (types, rels, evidence kinds, migrations, reviewer checklist, example present) | Lint error → 1 |

## 6. Logical-form operators

Plan: `{"question": "...", "steps": [{"op": "Seed", "args": {...}, "out": "s1"}, ...]}`. The executor rejects unknown operators or variables, runs in order, stops at the pack budget (default 12 steps, 200 rows), and prints every row with its formatted evidence.

| Operator | Args | Returns |
|---|---|---|
| `Seed` | `text`, `types?`, `where?`, `limit` | `where` is a list of conditions, such as `["decided_on >= 2026-12-01"]`. Nodes from node search after term expansion (§7), plus nodes linked from the top chunk hits |
| `Expand` | `var`, `rel?`, `dir`, `depth` ≤ 2 | Neighbours by BFS, with edge evidence |
| `Path` | `a`, `b`, `max` ≤ 4 | Shortest edge path |
| `Chunks` | `var` | Linked chunks; falls back to chunk search on the labels |
| `Filter` | `var`, `field`, `op`, `value` | Subset (fields from the pack, e.g. `effective_from <= 2026-01-01`). `op`: `==`, `!=`, `<`, `<=`, `>`, `>=`, `in` (a list), `contains` or `~` |
| `Sort` / `Count` | `var`, `field` / `by?` | Ordered rows / counts. Numbers are ordered as numbers |
| `Source` | `var`, `context` | The real cited text through the evidence adapter and the cache |
| `Drift` | `var` | `is_current` for each evidence row |
| `Output` | `vars` | Final evidence bundle |

A `Filter`, `Sort` or `Count` on a field that no row in hand has, and that the pack declares for none of their types, fails (exit 2) and names the fields there are; so does a comparison of unlike values, such as a number with a text. A row without a value for the field matches only `== null` and `!= <value>`. With no row in hand the step gives an empty result.

**Filters of a search** (`--type`, `--source`, `--confidence`, `--reviewed`, `--state`, `--in-force`, `--where`, `--group`; `domain/filters.py`): all of them must hold, values joined by a comma are alternatives. They are part of the statement that ranks, so a match that ranks low is found; a `Filter` step sees only what the search brought. They hold for every search of a question: rows, passages and unreviewed everyday words. A passage is found for the matching rows that it is linked to; by itself it is judged by what it has: its source (`--source`), when its lines last changed in the original (`--updated-*`) and when it was put into the wiki (`--created-*`). What only a row has (type, grade, review, state, a field) cannot judge it: such passages are left out, and the answer says how many match the question (`passages`). The result is then `weak`, also with no row at all: `nothing` means that nothing matches the question, or that all that matches was judged and fell out. A list without a question says how many passages fit (`texts`). There is no bound on how many are judged, because the only one that fits may rank last. Relations and neighbours follow the rows found and may be others. A row without a value for a field of `--where` does not match. `--state` and `--in-force` use the state worked out for this answer, since a store has only what is recorded. The derived tables are `node_attr`, `node_source` and `node_review`. A mistake ends with exit 2 and names what is allowed.

**Dates in a search** (`domain/asked_dates.py`). `--created-since`, `--created-until`, `--updated-since` and `--updated-until` compare the stored times of a row (§3.1), `--sort created` and `--sort updated` order by them, the newest first; a list without a question starts with what changed last. A date is `2026`, `2026-12`, `2026-12-01`, a full time with its zone, `today`, `yesterday`, `7d`, `2w`, `3m`, `1y`, or `this-` and `last-` with `week` (from Monday), `month` or `year`. `since` begins with the first moment of what is named, `until` ends with its last. Fields of the kind `date` in `--where` and in the `where` of a plan take the same words and are compared as days: `= last-month` means inside it. Whose day it is: `--tz`, else `timezone` under `[kb]` in `kb.toml`, else the zone of the computer. There is one "now" for a command, and the answer shows each date as it was read and as it was asked. A KB in a format without times refuses these options with 2 and names `migrate.py --times`; a row without a stored time is counted, not hidden. The times lie in `node_attr` under `@created` and `@updated`, names that no attribute of a pack can have; they are worked out when the view is built, so a kept view needs nothing more. In the steps of a plan the same dates are `recorded_at` (last change) and `first_recorded_at`; a `Filter` compares them by `>=`, `>`, `<=` and `<` with the same words.

**Deletions by day** (`application/deleted_list_uc.py`). `--deleted`, `--deleted-since` and `--deleted-until` list deletions instead of rows, in `query.py` and in `answer.py`: row key, name, time, reason, how many rows went along, and whether it can come back. The list is that of `delete.py --list` with the dates of a search and pages. Nothing that chooses live rows goes with it, so the two never stand in one answer. Only `--deleted-*` and `--tz`, `--limit`, `--after` are taken, all else ends with 2.

**Words that the KB does not have** (`names_in` in `domain/alignment.py`, `missing` in the packet). When a word of the question that can be a name is nowhere in the KB, neither in a row, a passage nor a reviewed term, one line above the answer says so. It marks and moves no row. An unreviewed everyday word does not take the line away, as it changes nothing of an answer; the lead then says which word led to it. A word counts as known when a shorter form of it is known (`환불했던` by `환불`, `refunds` by `refund`). Only what looks like a name is said: a Korean word of four syllables or more without an ending of a verb, or a word in Latin letters in a Korean question or with a capital inside an English one. Naming every missing word put the line above 145 of 204 answered questions, with words such as `처음` and `들어오면`; now it stands above 4 of them, and above 24 of 130 without an answer. The endings were chosen on these questions. A short name (`나무사`) is not named.

With a filter the question may be left out: the rows are then listed by id or by `--sort FIELD`. A page has `--limit` rows (20); `--after ID` gives what comes behind that row in the order of (no value, value, id), so equal and missing values lose no row. A search by rank has its pages within its first 200 hits of each kind; a sorted one goes on behind them. The answer says the conditions, how many rows match them, how many would match but for a value that nobody recorded, and where the next page starts (`filter` in the packet).

`Deduce` is not code: the agent writes the answer from the printed outputs and cites them. Default plan for `query.py "question"`: `Seed → Expand(2) → Chunks → Source(top 5) → Output`. Reflection: at most 3 plans; the third answer must state what stayed unverified.

## 7. Term alignment (no vectors)

1. **Rule terms (derived, never committed).** Pack `terms.toml` declares rule kinds — `identifier_split` (camelCase/snake_case pieces of code names), `title_words` (article or section titles), `field_value` (e.g. an obligation's name). Rebuilt each build, so renames need no term edit.
2. **Seed terms** from the pack (`terms.toml [seed]`) enter as `owner` rows.
3. **Agent-proposed terms** (`build-terms` skill): `term → concept`, and `synonym`/`isA`/`partOf`/`causes` between concepts, as `heuristic` until reviewed.
4. **Matching a question.** Terms of several words are matched whole, longest first, whatever the spacing, particles or Korean endings (`부분환불은` names `부분 환불`); a word names only the longest term it is part of. A named concept adds its terms, its synonyms and its isA children, and lifts the rows that `node_concept` links to it.
   - **Score.** Words of the question count 1.0, added words 0.7, a named row 0.4, each measured against its best hit. Letter pairs shared with the question (rare ones more, by BM25 over the pairs in the index) order the rows that were found and add none. A confirmed row wins only among rows that fit about as well. Superseded and refuted rows stay last.
   - **Minimum.** A row is an answer when it holds about one rare word of the question, two common ones, or every word it has. Of a question with three or more content words a single word is enough only when it is really rare. A row holds a word itself, or by a concept that the word names. A Korean word of one syllable that a row holds only inside another word (`비` in `배송비`) makes it a weak row at most; the order is as if the word counted. Words of asking (`어디서`, `how`) do not count.
   - **Words that only carry a question** (`일`, forms of `하다`, `있다` and `되다`, `알려 줘`, `관련`, `대해`; `did`, `with`) say nothing of its subject. They are left out while another word of the question is known to the KB (`telling`): `나무소프트에서 무슨 일을 했어?` was answered with a paragraph that holds 무슨 and 일 and not the name. When the KB knows none of the others, the rows that hold the carrying words are shown and all are weak. When there are no others, they count (`일`).
   - **Longer questions.** A row is weak when it holds less than half of what the KB knows of the question, each word by its rarity, or only one word while the KB knows others. A row that a concept names is exempt, and so are leads. This holds without the list above. The weak rows stay in the list, by how much they hold, because the right one in other words is often among them. A row that does not hold the whole question says which words it holds: a weak one in its mark, a sound one as a plain statement (`[holds ...]`, `[맞는 낱말: ...]`), once for each row. So a question that names two things marks the rows of the one that it says less about.
   - **Two words.** When no row holds both words of a question of two, every row that holds one is weak, and the few that are shown hold a row for each word. The rarer word alone was enough before, but in a KB about one subject that subject is the common word: `크롤러 성능` was answered with the library app whose heading says 성능. Each weak row says which words it holds and which not (`holds`, `lacks`). A row that a concept of the question names is exempt: somebody has said what the word means. So are leads.
   - **Passages** that hold most of the question come first, then the others; in each part a hit in the text goes before a hit in the heading alone. Of the passages below one heading that only this heading brought, one is shown, the one with the most letters, with the number of the others (`same_heading`).
   - **Names in one piece** (`domain/names.py`): what a question joins with `-`, `_`, `.`, `::`, a hump or the slashes of a path, puts between quotes, or writes as letters with digits (`copper-anchor`, `src/a.py`, `Foo::bar`, `AB-12`, `v2`), of any length, is one word of the question and not several. A text holds it when its parts stand side by side, with a sign, a space or nothing between them: `real time` is `real-time`, `NodeJS` is `Node.js`, `Python 3` is `python3`; what is written as typed counts more. Here and there is not held, `AB-12` is held neither by `AB-123` nor by `XAB-12`, and beside a single letter a space is too little (`a 1 day` is no `A-1`). When the KB writes it only in another way, or knows it by another word through a term, that counts as held and the answer says so. A name that is not held makes no row strong. `A/B` of two plain words means A or B: two words, and a text that has it as typed holds them best. A Korean word of four to ten syllables that the KB does not have as typed may be several words written together: side by side in a text (`예약 서버` for `예약서버`) it is held, here and there it is not, and the line of missing words then names its parts (`조각으로만 있음`, `only in parts`).
   - **Order of documents** (`spread` in `domain/passages.py`): first the document with the passage that holds most of the question, then the one that holds most of it in all its passages, each word by its rarity among the documents found. A file has three places until the others had theirs, and among these one for each word it holds; the last one says how many more of the file fit. No source with a passage that fits is shut out by a bigger one. When some passage fits by itself, the weak ones keep the order of the search. When no passage holds a name of the question together with its other words, both sides take turns, all are weak, and one line says which words stand where (`stands` in the packet).
   - **Weak rows** miss that, but hold one fairly rare word or are linked to a named concept. They come after the others, are marked `[weak]`, and are shown only while fewer than 5 rows are listed. How many matches were left out is printed.
   - **Everyday words of one row** (`words.py`): a concept `say.<node id>` whose terms are what people call this row. They are matched in a pass of their own, so they take no word from a term, and they are never listed or suggested as known words.
     - *Unreviewed*, a word changes nothing of an answer. Rows, order, marks and result are worked out without it, and are equal to those of the same KB without such words (`tests/test_leads.py` checks this on random KBs). The words are indexed apart (`said_fts`). A row that passes the minimum only with them is named behind the answer as a *lead*, at most 3, with the words that led to it: the part `[leads]` of `query.py`, section 6 of the table, `leads` and `leads_left_out` in the packet. A lead brings no neighbours or passages into the answer, and does not change `nothing` or `weak`. One that stands in the answer anyway, beside another row, says so (`in_answer`); replaced rows come last. A plan with a `Filter` gets none.
     - *Reviewed*: `words.py --review` prints a row with its words and the rows beside it for an independent reviewer (is this what people call THIS thing, and does it not fit another row better?), `--judge` records the verdicts. A word that passes counts like a term; a refuted one leads nowhere, also when it is written with other spaces or signs.
     - `words.py` refuses a word that is a term or a word of another row, unless `--reason` says why both have it.
   - **Four results**, also as `result` in the packet: `found`; `weak` (only weak rows); `nothing`, with the known words that look alike; `undecided` when the best row in force, by rank, is an open decision (§3.2b) and not a weak row. Every open decision carries its own mark, also when it is not the first (`decision` of the fact, `undecided` of the packet), and so do its excerpts, the passages it brings in and the relations that go to it. The order of §3.2b holds among the answers and among the weak rows, never across the two; a decision that is added counts like the row that led to it (`weak`). Widened words are listed (`searched "X" as Y`).
   - **Measured on a KB of only documents:** 4 invented documents (63 headings) and 60 questions by an agent that saw only them (`tests/fixtures/doc_search`), 44 with an answer. The rules were chosen on 30 of the questions; the other 30 were used only to check them. Right paragraph first: 25 before, 28 now (chosen on: 11 to 13 of 21, the rest: 14 to 15 of 23); in the first five 37 and 37. Rows shorter than 25 characters: 25 before, 9 now. Of 16 questions without an answer, 14 were answered without a mark, now 6. The price: 4 right rows were marked weak, all for two words that stand in different sections. On the 234 open questions about the two examples no right first row was lost, one is marked weak now, one more question without an answer is marked.
   - **Measured for whole sentences:** 40 more questions about the same documents, typed as people do, by an agent that saw only them (`sentences.json`); the rules were chosen on 20, the other 20 were run once. Before and after, chosen on and held back: right paragraph shown 13 and 13 of 13, 12 and 12 of 13; first 8 and 8, 8 and 8; wrong rows without a mark 69 to 4, 60 to 12; such rows for the 7 and 7 questions without an answer 21 to 10, 39 to 10. On the 60 questions above 177 to 80, on the 134 open questions about the examples with an answer 189 to 153. The price: right rows that are marked weak, 0 to 4 and 0 to 2, on the 60 questions 4 to 8, on the open ones 31 to 36. Counting also the words that the KB does not know marked every row for 11 more of the 24 questions without an answer in one open set, but there also 8 more right rows, and 9 and 6 more in the other two; it was not taken.
   - **Passages beside rows:** up to three passages of documents that hold enough of the question are shown although rows were found, unless a shown row brings their text; weak ones stay out. A passage stands before extracted code that nobody confirmed and that holds no word of the question more than it does, never before a confirmed row or a row recorded from a document. When the question asks for code (`asks_for_code`: a word such as `함수` or `file`, or a name such as `refund_window`) it stands behind the functions. **Measured** on the two examples with documents and extracted code and nothing recorded (`tests/fixtures/docs_beside_code`, 54 questions, invented code for the library): right passage shown for 6 of 18 questions before, 18 now, first for 6, then 12, now 18. Without the exception for code the right function lost the first place in 3 of 22 questions. The price: 27 unmarked passages that are not the answer, most of them about the same thing, 19 for the 22 questions that ask for code and 2 for the 14 without an answer.
   - **Tried and not taken:** naming the words of the question that no shown row holds. On 80 new questions it named the detail that is not recorded in 11 of 15 questions without an answer, but in 19 of 30 with the right row it named a word that this row says in other words.
   - **Missed questions.** Off by default, because the list holds what people asked. With `missed = "on"` in `kb.toml` a question with the result `nothing` is kept in `kb/.state/missed/questions.json`, at most 500, and the output says where. Only this user can read the file (0600 in a 0700 folder), git ignores it, and it is sent nowhere. AWS and GitHub keys and passwords in web addresses are masked; a password typed as a plain word is not recognized.
5. **Korean tokens.** Space-split tokens keep attached particles, so seed queries use prefix terms (`word*`) for every question word.

## 8. Source cache

- **Where.** One SQLite file per machine, `~/.cache/kag-harness/cache.db` (`KAG_CACHE_DIR` overrides). Directory 0700, file 0600. Never in a repo, never committed.
- **Keys.** Only immutable anchors: `(source, kind, anchor id, locator)` → text, e.g. `(shop-code, code, <commit sha>, refunds.py:40-48)`. A moving name (branch → commit, URL → today's page) is **never** cached; it is resolved after the freshness check.
- **Admission — the adapter's `cache_policy`, three filters before a write; 2 and 3 again before a serve:**
  1. **Allowlist by extension** (code pack default: `.py .js .jsx .ts .tsx .java .kt .go .rs .rb .php .swift .c .h .cpp .cs .sql .md .txt`). Anything else is read through the adapter each time, never stored.
  2. **Deny by name** even if the extension matched: `.env*`, `*.yml`, `*.yaml`, `*.properties`, `*.ini`, `*.toml` outside `packs/`, `*.pem`, `*.key`, `*.p12`, `*.jks`, `*.keystore`, `id_rsa*`, `*secret*`, `*credential*`, any `.json` under `config/`, `conf/`, `settings/`.
  3. **Scan the whole file for secrets.** The cited lines may look harmless while a key sits fifty lines lower, so the regex set is applied to the complete file content first: PEM private-key headers, `password|passwd|secret|token|api_key` given a quoted literal, SQL `IDENTIFIED BY '…'`, `AKIA[0-9A-Z]{16}`-style keys, URLs carrying `user:password@`. One match and no part of that file enters the cache. `cache.py stats` counts such files as `refused_secret`; the matched text is never written to any log.
  - Files over 2 MB are not cached.
- **Prune.** `cache.py prune` deletes every entry whose anchor fails `is_servable` (for code: the commit is no longer an ancestor of the main branch after a reset or history rewrite). It runs automatically when the cache opens and the fetch stamp is newer than the last prune.
- **Size.** Entries never expire by age, since an immutable key can never become wrong. When the file grows past a cap (default 512 MB, `--cap`), the least recently read entries are dropped first; this trim happens each time the cache is opened.

## 9. Fetch-freshness rule

**Git sources with an `origin` remote in a repository other than the KB's** (every kind except `web`):

- `load_kb_context` is the single choke point. Each command asks every `origin` for its tips and fetches `<source branch>` (the remote default branch when the source names none) if the tip is not the commit already here, adds a detached worktree of the fetched commit in a fresh temporary directory, redirects the source path there, and removes it when the command ends. There is no TTL and no `manual` bypass. All remotes are asked at the same time (at most 6), once per repository, and `query.py` and `answer.py` print which commit of each source was read and how old it is. `build.py`, `migrate.py`, `add_source.py` and `record.py` without evidence open no source and skip this.
- In the snapshot, the source branch name means the fetched commit, not the user's local branch. A recorded commit that is no longer an ancestor of it (force push) is `changed`.
- Fetch, branch or path failure → exit 4 before anything is refreshed or written. No fallback to local content.
- `record.py` with evidence or a chunk, `review.py add --verdict pass` and `promote.py` refuse evidence that is `changed`, `gone` or could not be checked, and chunk text that is not the text at its locator.
- The user's checkout is never changed; uncommitted or unpushed changes produce a warning and are not read. A source in a submodule is read at the commit that the outer repository pins (the state of that repository as a source in it is read, its branch included); `source.settings_json` keeps `submodule_path`. A submodule without a source is named with the command that registers it, and one that is not cloned is never fetched. Without an origin, and in the KB's own repository, the commit that is checked out (or of the branch the source names) is read the same way. A folder without git is read as it is and marked `추적 안 함`. Commands that write unit files (`connect.py sync`, `design_unit.py save` / `import-dir`) fetch, then write to the real folder.

**What a recorded path names.** A path is relative to the source folder. Old KBs may hold paths from the root of the repository, so with the source folder `code` the path `code/app.py` could name `code/code/app.py` or `code/app.py`. `VersionControl.resolve(source, commit, path)` is the only place that decides: the file of the source wins, and the path from the root counts only at a commit where the source has no such file. Every read goes through it. If the path names one file at the recorded commit and another one now, the citation is changed or gone, never the same. Earlier versions took the outer file. `check.py` finds what they stored in two ways: C7 compares the recorded blob with the file the path names at the recorded commit (evidence and chunks), and C15 requires a `nested.<kind>=1` note among the inputs of the index of every source that has such files. Without that note `map.py` and `ddl.py` read the source again.

**The KB's own repository** needs no fetch for its sources: they move with the KB and are read at the commit that is checked out (from a temporary copy when the folder differs from that commit). If the current branch has an upstream, it is fetched and one warning (also an answer note) says how many commits the checkout is behind, or that the remote could not be checked. It never refuses, pulls or changes the checkout.

**Reads never write.** `answer.py`, `query.py` and the other read commands never write dumps or `kb.db`. They build the current view in memory (re-chunked and re-anchored from what they read), load it into a temporary store and search that. Dumps change only through explicit write commands.

**The checked view is reused while nothing behind it has changed.** Checking every piece of evidence and building the store takes longer the more evidence there is, so the last result is kept per KB in `~/.cache/kag-harness/views/` (`KAG_CACHE_DIR` overrides; directory 0700; a KB with `cache = "null"` keeps nothing; the folder may be deleted at any time). Of a KB whose folder is not here, on a disk that is not connected for example, the made copies go at once; its database stays until 30 days after its last write, because where the dumps hold no texts it may have the only copy of them.

- It is used only when all of these are equal: the dumps, the pack, the program files (`kagkit/`, `scripts/`) and Python version, and the state of every source that evidence was read from. For git code that state is the commit just fetched and the subfolder read from it (git runs without replaced objects and grafts, so a commit id always means the same files and history); for a snapshot or plain folder it is the hash of all file contents. There is no age limit. Fetching still happens on every command.
- `EvidenceAdapter.state` returns None when a source has no such state (shallow clone, folder with a symbolic link in it, folder over 64 MB, remote document tool, unreadable file). Then nothing is kept and every search checks everything. The same holds when some evidence could not be checked, a source changed during the check, or the view holds text that the dumps would refuse.
- It is never read from the KB folder: a KB from someone else cannot bring its own "checked" answers. A cache folder that belongs to someone else, or that others can write to, is neither read nor written.
- **The first search after a change** builds the store again but checks again only what may have changed (`application/proven_uc.py`). Evidence is grouped by source, file and table. A group is taken over only when all of it was `same` in the last kept check, its locators, anchors and source row are unchanged, pack and program are the same, and one of these holds:
  - the state of the whole source is the same;
  - code: the same subfolder is read, the commit of that check is an ancestor of the one read now, every recorded commit was in its history, and the path names the same file of the repository (`VersionControl.resolve`), with the same mode and content id;
  - documents: the file and `.revisions.json` have the same content hash.
  Everything else is checked in full, always: every group with a `moved`, `changed`, `gone` or `superseded` piece, and law, paper, design and web sources whose state changed (a new version of one file can supersede another).
- Tests: `tests/test_view_reuse.py`; `tests/test_first_search_*.py` compare the whole view with a full check after each kind of change.

**Dates.** `query.py` and `answer.py` say when the information was made. The dates of originals are read while answering, for the shown items only; the dates of the rows are stored with them. Every date from git is the date of the *commit*, not the one its author wrote it: an amended or cherry-picked old patch would otherwise look older than it is here. A rebase therefore makes dates younger. A commit dated in the future gives no date.

*When the original last changed*, next to each citation (`application/source_dates_uc.py`, optional adapter method `source_dates`):

- Code: the newest date that `git blame` gives for the cited lines, asked at the tip of the branch the source reads, where the text stands now. A text that was changed and put back has the date when it was put back. Documents in git: the same for the lines of the cited block at `HEAD`.
- A citation that no longer holds (changed, superseded, not checked) has no date, only the reason.
- `date_precision` is `exact`, `or_earlier` or `unknown`. Lines that came with the first commit, or with the last commit a shallow clone has, are `or_earlier`. The date means "in this repository"; copied code may be older too.
- `date_meaning` says what `source_date` is the date of: `lines_changed` (the commit that last changed the cited lines), `in_force_from` (law), `ticket_updated` (Jira), `page_updated` (Confluence) or `file_updated` (Figma). The last three are dates of the whole ticket, page or file, so `or_earlier`. Confluence and Figma dates are kept in the anchor as `changed_at`, only in KBs of the format `sqldump-3`; they do not count for the review hash.
- `date_unknown_reason`: not in git, the commit is not on the branch this source reads, shallow clone, not committed yet, the original has changed since or could not be checked, a date in the future, the service's date is not stored (Figma, Confluence), a saved page or a paper has no date, git's setting `blame.ignoreRevsFile` names a file that is missing or outside the repository, or git could not tell. A failure to read a date never fails the answer. A repository that was not accepted (`trusted-folders.txt`) is no such failure: the command ends with 4.
- A web anchor has `retrieved_at` only when the source settings give one.

*When it was written down*, for each node and relation, from the table `row_time` (`domain/row_time.py`, `domain/record_date.py`):

- One line per row beside the rows: `row_key`, `created_at`, `updated_at`, `said`. The rows themselves keep their bytes, so a KB of an older format, its fingerprint and every review stay as they are. Timed are nodes, relations, sources, words and links; evidence, chunks, reviews and pack migrations are not.
- A write alone sets the times (`SqlDumpCodec.beside`), by the clock of the computer (UTC, whole seconds). A caller cannot hand one in, except through `moved` (a row got a new key: its times go along, of joined rows the oldest `created_at` and the newest `updated_at`) and `restored`.
- `updated_at` moves exactly when `said` changes: a hash over what the row and its evidence say, in the sense of the review hash. Promotion, re-anchoring of evidence that has a `sha256`, and renumbered evidence do not move it. The same content again changes no byte. The hash lies in the dumps, so a test holds its value; another way to work it out needs a prefix.
- **A date belongs to the content it was written for.** When the row says something that no line knows (a hand edit, a conflict solved by hand, a branch from before the times), `created_at` stays and `updated_at` is unknown until the next change.
- Two people write the same row at two moments: git keeps both lines (`merge=union` in `dumps/.gitattributes`), and a reader settles them: the oldest `created_at`, the newest `updated_at` of the present content. Neither order nor repeats matter. The next write that changes something leaves one line and drops those without a row. A bare repository does not read `.gitattributes`, so a merge button may report a conflict in `row_time.sql` or `note.sql`; a local `git merge` ends it.
- A row without a line in `row_time` has unknown times and stays so until it changes. The line `kb:times_since` holds the newest date that was taken from the git history: a time up to it is shown as `commit_date`, a later one as `exact`.
- In `sqldump-5`, `said` of a row with the origin `agent` goes on after the hash of its content: `.<writer>`, then `.<reviewer>` (`domain/who_wrote.py`). Each is 12 digits of a hash of the id of the wiki and the session number that the AI tool gives its commands: `CLAUDE_CODE_SESSION_ID`, `CODEX_THREAD_ID`, `ANTIGRAVITY_CONVERSATION_ID`; Gemini CLI gives none. The number itself is never stored, and a session has another hash in another wiki. Unknown sessions, a wiki without an id and rows of programs add nothing. `review.py add` and `promote.py` say when both are the same; `promote.py` also says when only the reviewer is unknown. A helper agent of Claude Code has the number of the session that started it, and in the `review` skill the writer records what the helper found: so the same hash is a question for a person, no refusal, and it is no evidence of anything.
- Passages (`domain/passage_time.py`, in `sqldump-5` only) have few lines, for a line for each would be the largest part of the file. `passages:<source>|<document>` holds the day a document was put in. A passage has a line of its own, `chunk:<id>`, only where that day is not true of it: it came later, or its text changed. A text that stands below another heading or in a renamed document is found again by its hash and keeps its times; another text at the same place keeps the day it was put in and gets a day of change. `gone:<source>|<document>` holds when a document went, with `|<id>` behind it a single passage. A document gets its line only when the times of all its passages are known, so passages that were stored before stay unknown. An answer shows this day apart from the one on which the original last changed.
- `recorded_at` in the packet is `updated_at`, `first_recorded_at` is `created_at`; `recorded_unknown_reason` says why there is none. A KB of an older format has no such dates. A time more than five minutes in the future is not shown.
- An answer reads only the lines of the rows it shows. Git is started for all dates by `adapters/vcs/git_env.py` only. `tests/test_date_options.py` takes away each option and setting in turn: a date has to change, or the table there says why it cannot.

*Since when it is outdated*: `outdated_since` of a changed item is the date of the commit since which the cited text is nowhere in the file (method `outdated_since` of the code and document adapters). It is empty when nobody can tell, and when that commit is dated before the last one that has the text. For originals outside git, `refresh.py` notes in the table `note` when it first saw that a cited text had changed (`domain/stale_note.py`), and the answer shows it as `outdated_noticed_at`, "first noticed": the original may have changed earlier. The note goes when the text is back, is cited anew or is cited no more; one from before the row was written is not shown.

The answer packet (`schema_version` 3) has these fields and `answered_at`; `leads` have them like facts. `kbs` lists the KBs an answer is from as `name`, `id` and `visibility`, the one that answers first. Each fact, lead, relation, changed original, count and drift, and each piece of evidence, has the name of its KB in `kb`. Until a KB can state who it is, the list and the names are empty. The top-level `kb` stays the text given to `--kb`.

**Changed originals:** items whose evidence is `changed`, `gone` or "could not check" are left out of the facts table, relation paths and verified excerpts (`--include-stale` lists them, labelled). Changed items appear in a "changed originals" section with the item id, the full line range and recorded next to current text; gone items are one count line. `gone` means the file, or a symbol that existed in the recorded version, is missing. Items that could not be checked are counted apart, with the reason, in a section of their own and in the JSON field `unchecked`; `stale` holds the changed ones only.

**Quoted originals** (`domain/told.py`, `quotation`): the excerpts and changed originals of `answer.py` and the excerpts of `query.py` stand word for word in a fence of backticks, inside a quote. The fence is longer than every row of backticks in the lines that are shown, so no text ends it, and a renderer finds no Markdown or HTML in it. The mark `> ` before each line is for whoever reads the text without a renderer, a terminal or a model. Our own words for a text that is missing stand outside the fence.

**Who confirmed it:** `[confirmed:model]` means another model passed the row, `[confirmed:person]` that a person did (`confirmed_by` in the JSON packet). A person's verdict is a review whose `reviewer_checklist_version` is `person`; `review.py add --by-person` writes it only after the row key is typed in a terminal, which is a barrier and not a proof of who typed. It counts while the row says the same and the latest verdict is a pass. The gateway refuses that word from every other caller, a pack that names its checklist so does not load, and `record.py` takes no row of `review` or `schema_migration`. A person's `refuted` holds while the row and its evidence say the same: no model's pass counts against it (`row_hash.deciding`), only a person's later verdict. Every other confirmed row is shown as a model's. The limit of three rounds does not bind a person.

**Without evidence only a person confirms** (`review_uc.py`): a node or relation that cites nothing gives a model nothing to check, so `review.py add --verdict pass` and `promote.py` refuse it, tool rows and bindings included. A person's own pass may confirm it. The packet then has `no_source: true`, `answer.py` and `query.py` say that a person said so and that no source is given, and `answer.py --validate-file --against` wants a reply to say it too. Rows that a model confirmed so in an older version stay as they are stored: C9 warns and names them, and answers show them as unconfirmed. Words, concepts and passage links are no facts of their own: they rest on the row or passage they lead to, and this rule leaves them alone.

**Refuted rows:** a row of any reviewable table whose latest review refuted exactly its current content is left out before anything is searched, and so is what rests on it: relations and links of a refuted node, words of a refuted concept, links a tool drew through a refuted binding (`domain/refuted.py`). The row and its reviews stay stored. `query.py` and `answer.py` list refuted nodes and relations only with `--include-refuted`, graded `[refuted]`; that view is neither taken from the cache nor kept. No path goes through them, even then, and `ddl.py --touched-by` and the bindings of the map skip them too. New content or evidence makes the row an unreviewed one again.

**Writing safely.**

- SQL dumps are the source of truth; SQLite is only ever produced from them by `build.py`.
- **A stored anchor stays while its file is the same** (`application/keep_anchors.py`). `ingest`, `extract`, `map` and `ddl` make their anchors at the latest commit; before saving, an anchor takes the stored commit of the same source, path and `blob_sha`, unless that commit is known to be outside the history. So a commit rewrites only the evidence of the files it changed, plus the one index row of the source.
- An anchor with nothing to keep takes the commit that last changed the file, along the first parents (`last_changes`), when that commit holds exactly this content. The line then depends on the file alone: two people who read the same change at different times write the same line. In a shallow clone it stays the latest commit.
- Each dump format has its own list of tables (`DUMP_FORMATS`). A dump file of a table the program or the format does not know stops every read and write. `migrate.py` never sets `codec` back to an older format. In `sqldump-4` every line but those of `row_time` ends with the number of its row (`uid`, `domain/row_uids.py`).
- Every write command takes an exclusive lock, checks that the rows survive a round trip and add no broken references, skips unchanged files, and replaces the changed files as one set (staged, committed by one rename, finished by the next lock holder after a crash). Commands that only read share the lock: they wait for a write, not for each other. Whether an unfinished write of someone else waits is asked under the lock too, so a write that goes on now is not taken for one. A reader without the right to write into the folder takes the lock on the files that are there. Where there are none, a write in that time is noticed at the end, and the reader is told to run again.
- `build.py` stores a hash of the database's own core tables. If an existing database no longer matches it, something wrote to it directly: it is copied to a recovery file and not replaced (`--discard-db-changes` overrides). A database without a hash is copied aside once and rebuilt with a warning. Deletions and pulls do not trigger this.

**Stamp rule (all sources):**

- `fetch.py` writes `kb/.state/fetch-stamp.json`: UTC time per source. Who may only read the folder of the KB has these times in the cache folder (`notes/`); of two times the later one counts.
- `extract.py`, `refresh`, and every `Source`/`Drift` step call `require_fresh_fetch(sources)`: a missing stamp or one older than 30 minutes for any listed source → one stderr line, exit 4.
- **An empty source list is an error, not a pass.**
- No bypass flag or variable for this stamp; the only way through is running `fetch.py`.
- Sources with no remote (plain folders, local PDFs) are stamped too, so the rule is uniform. `web` sources are not re-fetched by `fetch.py`; their freshness is the snapshot's `retrieved_at`, shown in every citation.

## 10. Agent layer — one source, three projections

`agent-src/` is the only editable copy: `skills/<name>/SKILL.md`, `agents/<role>.md`, `hooks/guard.py`, `instructions.md`. `project.py` renders the per-agent files; `project.py --check` (run by `check.py` and the tests) fails when a committed projection differs.

### 10.1 Skills

| Skill | When | Steps |
|---|---|---|
| `ask` | Any question about the sources | `answer.py` (remote sources are re-read every time; others if older than 30 min) → `build.py` if dumps changed → `query.py` (default plan, then written plans, ≤ 3 rounds) → answer citing evidence; anything without evidence is "미확인" |
| `map` | "지도 채워", "다 연결됐어?" | `map.py` first → counts and gaps to the user → `map.py --gaps --fillable` gives the only rows an agent may fill → code is read at those rows → `record.py --gap`, or nothing when the evidence does not decide → `review.py next --filled` hands just those rows to the reviewer |
| `record` | A fact worth keeping was learned | `record.py` as `heuristic` with an evidence record → `check.py`. Never edit `kb/` dumps by hand |
| `add-source` | "이 폴더/규정/논문도 넣어줘" | `add_source.py` → `fetch.py` → `ingest.py` / `extract.py` → `build.py` → `check.py` |
| `build-terms` | After new sources, or when answers miss everyday words | Read chunks and labels → propose terms and concept relations → `record.py` → hand to `review` |
| `review` | Before trusting agent-written rows | Reviewer role per `heuristic` row with the pack's `reviewer.md` → `review.py add` → `promote.py` on passes |
| `refresh` | "최신으로 맞춰줘" | `fetch.py` → `extract.py` / `ingest.py` → `check.py`; `moved` evidence re-anchored, `changed`/`gone` sent to `review` → `cache.py prune` |

`new-pack` guides a person through writing a domain pack (§13.3). `figma-read`, `confluence-read` and `jira-read` read those services; `collab-space` hands work to a separate agent space.

`agent-src/triggers.toml` holds the everyday phrases for every skill, in Korean and English. The descriptions quote the same phrases (`tests/test_skill_triggers.py`). `tests/test_skill_static_first.py` fails when a skill starts an agent or has code read before `map.py` (`review`: before `review.py next`).

### 10.2 Sub-agent roles

| Role | Can | Cannot |
|---|---|---|
| `kb-reader` | `query.py`, `check.py`, read files | Write anything |
| `kb-part-reader` | Read the one file it was given | Run a command (Codex has no other way to read a file), write anything |
| `kb-finder` | Search and read the originals of the folders it was given, give back places | Run a command (Codex has no other way to read a file), write anything, give back sentences |
| `kb-writer` | Gateway scripts | Edit dumps directly; review its own rows |
| `kb-reviewer` | Read the cited thing through `query.py --plan` with `Source`/`Drift`; read the pack's `reviewer.md` | Write; see the writer's explanation. It gets only the row and its evidence and tries to **refute** it. Verdict per row: `pass` / `refuted` / `unresolved` with a reason |

Promotion needs a `pass` from a reviewer that is not the writer, with a matching `row_sha256`. A content (`row_sha256`) that a review found `refuted` or `unresolved` is not handed out again, and no model's `pass` is taken for it: new evidence, a corrected row or a person's verdict decides. A model gives at most 3 verdicts per content. An answer shows a row as `confirmed` only when the review that counts passed exactly its present content.

### 10.3 Guard hook (`agent-src/hooks/guard.py`)

One script; stdin is the tool call as JSON.
- **Blocks writes** to `kb/**/dumps`, the store file, `packs/*/migrations/*` already applied, by file-editing tools and by shell commands that write (`>`, `>>`, `tee`, `sed -i`, `cp`, `mv`, `rm`). The gateway scripts are the only writers.
- **Blocks reading secret files**, for read and search tools and shell readers (`cat`, `head`, `tail`, `less`, `grep`, `rg`, `sed -n`, `awk`), and shell commands that write, copy or remove such a file by name. A gateway script in the same command changes nothing. This list is **narrower** than the §8 cache deny list, so the agent can still read `kb.toml`, pack `.toml` files, `pyproject.toml` and the generated agent files: `.env*` (except `.env.example`), `*.pem`, `*.key`, `*.p12`, `*.jks`, `*.keystore`, `id_rsa*`, `id_ed25519*`, `.netrc`, `.npmrc`, `.pypirc`, and any file whose name contains `secret` or `credential`. The broad list in §8 governs caching only.
- Fails closed: unparsable input → block with a reason.
- **Blocks** `review.py add --by-person` from an agent's shell: a person's verdict is typed by a person in their own terminal. It matches the command text, so it is a barrier, not a proof.
- **Blocks** `log.py init`, `confirm`, `share` and `repos add`, and a change by hand of `log/YYYY-MM-DD.md` in a KB with the pack work-log: nobody could tell an AI's line there from the user's own. It asks `plugin_guard.work_log`, so both guards judge alike, by the program that is started and the file that is changed and not by words in a text. `script`, `expect` and `unbuffer`, which stand in for a terminal, are looked into. A change through `python -c` or an editor's own file access is not seen.
- **Reports, never blocks**: a knowledge-base agent that is told to read code without the id of a gap, or a reviewer started without a row. Each start adds one line without prompt text (time, CLI, role, what would be blocked) to `$KAG_CACHE_DIR/guard-report.jsonl` (default `~/.cache/kag-harness/`). `guard.py --replay <file.jsonl>` runs the same rule over recorded hook inputs or transcript lines and prints line numbers, reasons and counts; exit 1 when the record starts no such agent. Development agents are not judged. The rule checks that a gap id is named, not that the gap is open: `record.py --gap` refuses a closed one.

**Prompt hook (`agent-src/hooks/skill_hint.py`)**: looks the user's message up in `triggers.toml` and adds one line naming at most one skill. It stores nothing and calls no model. It never blocks: any failure, also of `uv` or `git`, means no hint, because the registered command always exits 0. Registered as `UserPromptSubmit` (Claude Code [3], Codex CLI [6]) and `BeforeAgent` (Gemini CLI [13]). Not registered for Antigravity: its native hooks have no prompt event [10], and portable plugin hooks, documented for App 2.39.0 and later only, need another plugin manifest format [14]. There the skill descriptions do the work.

**Start folder.** The CLIs run hooks in the session's current folder, and their project variables name the folder the session was started in. The registered commands therefore find the root with `git rev-parse --show-cdup`; `tests/test_hook_commands.py` runs each one from a subfolder. Where the guard cannot start (another repository, no `uv`), its exit code is passed on unchanged. Claude Code (2.1.355) reads `.claude/settings.json` only from the folder it was started in: a session started in a subfolder runs neither hook.

**The plugin is the repository itself.** Each program copies only the folder of the plugin, and the skills need the program, so the marketplace names `./` and `plugin_proj.py` writes to the top what the programs look for: `skills/`, `agents/`, `rules/`, `hooks/hooks.json` (Claude Code, Codex CLI, Gemini CLI, each for the events it knows), `hooks.json` (Antigravity) and `.antigravity-plugin/plugin.json`. A session in the clone reads none of them.
- **Guard of the plugin (`guard.py --plugin`, `plugin_guard.py`)**: runs in every folder, so it refuses only what really touches a KB, a day of the work log, the user's lists, a person's answer or a file of keys, and whatever fails lets the call go on. The command ends with 0 by itself, because `uv` ends with 2 when it cannot open its cache; Antigravity ignores any other ending. It goes into the folder of the plugin before it starts anything: `uv` starts the Python of a `.venv` that lies in the folder of the session or above it, and that folder may be a stranger's (`tests/test_opened_folder.py`). `--folder` tells the hook where the session is. It starts only for the tools that it judges.
- **Hint of the plugin (`skill_hint.py --plugin`)**: names the skill of the plugin; silent in a clone, where the clone's own hook speaks.
- **Codex** skips both until the person has accepted them, and again after every update that changes them.
- **Texts of the plugin**: `agent-src/` is written for a clone. `plugin_proj.py` turns every `uv run scripts/NAME.py` into `anc NAME`, puts lines on top of each skill and agent that say how to start `scripts/anc` by its path, and replaces what holds in a clone only (`CLONE_ONLY`; it stops when such a line is gone). The rules that matter for writing stand in those lines too, since Claude Code and Codex do not read `rules/`. Gemini's extension names `rules/AGENTS.md`.

Where an agent has no blocking hook, the projection puts the same rules into that agent's instructions file, and the gateway plus `check.py` remain the hard floor.

### 10.4 Projection per agent

Read from each agent's public docs on 2026-12-21 by a research helper; the URLs were not re-opened by the author of this file. Re-read them before implementing; formats move. Every command in this design uses `uv run` rather than a bare `python3`, so the same line works on macOS, Linux and Windows. Items marked UNVERIFIED were seen only in search snippets or not found at all.

| Piece | Claude Code | Codex CLI | Antigravity (`agy`) |
|---|---|---|---|
| Skills | `.claude/skills/<name>/SKILL.md`; frontmatter `name` (defaults to folder), `description` (recommended); unknown fields ignored. [1] | `.agents/skills/<name>/SKILL.md` (searched from cwd up to repo root); required `name`, `description`; optional `agents/openai.yaml` (`policy.allow_implicit_invocation`). [4] | `.agents/skills/<name>/SKILL.md`; required `description`, optional `name`; skills become slash commands in `agy`. [8] |
| Sub-agents | `.claude/agents/<role>.md`, YAML frontmatter `name`, `description` (required), `tools`, `model`, …; body = system prompt. [2] | `.codex/agents/<role>.toml`, one agent per file; required `name`, `description`, `developer_instructions`; optional `model`, `model_reasoning_effort`. Sandbox and approval fields in the file do not change the parent's. [5] | `.agents/agents/<role>.md` (or `<role>/agent.md`), YAML frontmatter `name`, `description` (required), `tools`, `model`, `skills`, `rules`, `hooks`. [9] |
| Pre-tool hook config | `.claude/settings.json` → `hooks.PreToolUse[]` with `matcher` (exact name, `a\|b` list, or regex) and `{"type":"command","command":…}`. [3] | `.codex/hooks.json` (trusted project) or `[hooks]` in `config.toml`; `PreToolUse` with a regex matcher on the tool name; non-managed hooks must be trusted via `/hooks` before they run. [6] | `.agents/hooks.json`; `PreToolUse` with a regex matcher on the tool name. [10] |
| Hook input | JSON on stdin: `tool_name`, `tool_input`. [3] | JSON on stdin; matcher examples `Bash`, `^apply_patch$`, `Edit\|Write`. [6] Stdin field names were **not** confirmed in this research (UNVERIFIED) — read [6] before writing the codex input normaliser. | camelCase JSON: `toolCall.name`, `toolCall.args`. [10] The full tool-name list (beyond `run_command`, `read_file` in the matcher example) is UNVERIFIED. |
| How to block | exit 2 + stderr reason, or exit 0 + `{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":…}}`. Other exit codes and timeouts do **not** block by default. [3] | `permissionDecision:"deny"` JSON, or `{"decision":"block","reason":…}`, or exit 2 + stderr. [6] | **Only** exit 0 + stdout `{"decision":"deny","reason":…}`. A crash, timeout or bad JSON is logged and ignored (fail-open). [10] |
| Instructions file | `CLAUDE.md` or `.claude/CLAUDE.md`; `.claude/rules/*.md`. `AGENTS.md` is read only when no `CLAUDE.md` exists. [7] | `AGENTS.md` (or `AGENTS.override.md`) per directory from root to cwd, merged up to 32 KiB by default. [11] | `AGENTS.md` / `GEMINI.md`, `.agents/rules/*.md` with required frontmatter `trigger` (`always_on` / `model_decision` / `glob` / `manual`); a rule without a valid `trigger` is silently dropped; 24,000 bytes per file. [12] |
| Commands / workflows | `.claude/commands/*.md` still works; skills are preferred. [1] | `~/.codex/prompts/` is deprecated in favour of skills (UNVERIFIED). | `.agents/workflows/*.md` is deprecated in favour of skills (UNVERIFIED). |

**What `project.py` writes from `agent-src/`:**

| Source | Claude Code | Codex CLI | Antigravity |
|---|---|---|---|
| `skills/<name>/SKILL.md` | copy to `.claude/skills/<name>/SKILL.md` | copy to `.agents/skills/<name>/SKILL.md` | same `.agents/skills/` copy serves both (one file, two readers) |
| `agents/<role>.md` (neutral frontmatter: `name`, `description`, `may_write: false\|gateway`, `model_tier: strong\|fast`, body) | `.claude/agents/<role>.md`; `may_write:false` → `tools: Read, Grep, Glob, Bash` and the guard; tier → `model` | `.codex/agents/<role>.toml`; body → `developer_instructions`; tier → `model_reasoning_effort` | `.agents/agents/<role>.md`; `tools` list; tier → `model: pro\|flash` |
| `hooks/guard.py` | `.claude/settings.json` `PreToolUse` matcher `*` (every tool; the guard decides) → `guard.py --agent claude`, started from the repository root (`adapters/projection/_hook_command.py`) | `.codex/hooks.json` `PreToolUse`, matcher `.*` → `… --agent codex`; README tells the user to trust it once in `/hooks` | `.agents/hooks.json` `PreToolUse`, matcher `.*` → `… --agent agy` |
| `instructions.md` | `CLAUDE.md` (short pointer + the rules) | `AGENTS.md` | `.agents/rules/kag.md` with `trigger: always_on` (the root `AGENTS.md` is shared with Codex) |

**Guard adapter per agent.** `guard.py --agent X` normalises input (`tool_name`/`tool_input` vs `toolCall.name`/`toolCall.args`) and output:
- `claude`, `codex`: print the deny JSON **and** exit 2, so either path blocks.
- `agy`: always exit 0 with `{"decision":"deny","reason":…}` or `{"decision":"allow"}`. The whole script body runs inside `try/except BaseException` that prints a deny, because a crash would otherwise be fail-open.
- `test_guard` runs every fixture through all three adapters and asserts the agent-specific block signal.

Sources:
[1] https://code.claude.com/docs/en/skills
[2] https://code.claude.com/docs/en/sub-agents
[3] https://code.claude.com/docs/en/hooks
[4] https://learn.chatgpt.com/docs/build-skills (redirected from developers.openai.com/codex)
[5] https://learn.chatgpt.com/docs/agent-configuration/subagents
[6] https://learn.chatgpt.com/docs/hooks
[7] https://code.claude.com/docs/en/memory
[8] https://antigravity.google/docs/skills.md
[9] https://antigravity.google/docs/subagents.md
[10] https://antigravity.google/docs/hooks.md
[11] https://learn.chatgpt.com/docs/agent-configuration/agents-md
[12] https://antigravity.google/docs/rules.md
[13] https://geminicli.com/docs/hooks/reference/
[14] https://antigravity.google/docs/build-plugins.md

## 11. Checks (`check.py`) — each fails on empty input

| # | Check | Fails when |
|---|---|---|
| C1 | Pack valid | `pack.py lint` fails; pack missing |
| C2 | Migrations | a recorded migration's sha differs, a number gap, or a pending migration, or an old-form code node id that no hand-edited, reviewed or held row needs |
| C3 | Inputs present | zero sources, also with rows written by hand (rows stored without evidence in a KB with sources are only a warning); a registered source of text (documents, designs, laws, pages) that gave no chunk; code sources that gave no node at all; nodes without evidence or rule terms; nothing recorded with evidence yet. A KB of code only needs no chunk |
| C4 | Store fresh | stored fingerprint ≠ dumps + pack fingerprint |
| C5 | Rows match the pack | unknown type/field/relation, missing required field, wrong field type, endpoint type not allowed |
| C6 | Referential integrity | any dangling reference in the store (`PRAGMA foreign_key_check`); one in the dumps is a fault of C5 |
| C7 | Evidence current | an evidence row whose adapter `is_current` is `changed` or `gone` on a `confirmed` row (a `heuristic` row only warns) |
| C8 | Evidence servable | an anchor the adapter calls not servable |
| C9 | Confirmed means reviewed | a `confirmed` row without a latest-round `pass` or with a hash mismatch; warns of nodes and relations that a model confirmed without evidence |
| C10 | No isA cycles | any cycle in `concept_rel` `isA` |
| C11 | Projection current | `project.py --check` fails |
| C12 | Dump format | not one row per line, or not sorted by primary key |
| C13 | Layers | `test_layers` rules (also run as a check so a user's pack edit cannot hide a core import) |
| C14 | Stored values | no password, token or key value in `dumps/` or `snapshots/`; locations only are printed |
| C15 | Sources indexed | a code source has no `source_index` row, its latest commit cannot be read, it was read by a language server in another version than the pinned one, or parsing stood in for a server and `[fallback_ok]` gives no reason. Files changed after the index or the map was made, or a map without the calls inside the source: a warning, and a failure with `check.py --gate merge`. A commit that changed none of its files does not count. No code source is not a failure |
| C16 | Hand relations | a relation or node the pack leaves to tools was written by hand, but no gap names it in `filled_by` and no document evidence backs an `owner` row. A row refuted as it is now does not count; a model's relation from before gaps (0.1.0) stays when it cites the line of the call inside the caller and passed review (`confirmed`); `record.py` and `promote.py` refuse a `calls` relation without that line, and other relations without a line of the caller's source. Stored lines that changed since leave the row when it is recorded again. A call that a stored gap stands for has no second answer beside the gap. Also: the map read calls of a source that are in none of its counts. None is not a failure. Warning: a filled call or a confirmed base address does not cite the line it rests on (§3.4) |
| C17 | Decisions | an open decision without question, owner or default, a valid one without date, role or evidence, a `replaces` or `amends` relation from one that is not valid, or a circle; a decision in force whose quoted original, or that of what it points to, is gone is named with the place (warning). None is not a failure. Warning: no state recorded; an e-mail address where a role belongs |
| C18 | Other KBs | `[kb]` in `kb.toml` has a mistake; or, unless this KB states `private`: a row names a KB that is not stated to be public by the row and by the user's list, a hand-written row or the evidence given with it holds something that identifies a private KB of the list (`domain/telling.py`), a KB of the list cannot be read, or the git history of the dumps names such a KB or holds its id. Without a private KB on the list the line says that text was not compared. Warning: a shallow clone, whose history was not looked through |
| C19 | Times and deletions | a row stands beside its deletion or a purge mark; text beside a purge mark; a branch that did not know a purge of older text deleted or restored the row; a key that its counter calls live is in no live table while a line holds it; `updated_at` before `created_at`; `dumps/.gitattributes` lacks a line. Warning with a count: lines of a merge that wait to be joined, a drawn row that looks like a deleted one whose file is gone, unknown times, a date of another content, a time in the future |
| C20 | Links to other KBs | an item that a link leads to says something else there now, was refuted, or is gone, or one name here stands for two KBs. Warning: one that could not be looked at. No link is not a failure |
| C21 | Groups | the stored groups are not the result of one run: their hash differs from the one in the `grouping` row, that row is missing, or `kb.toml` names another algorithm (§3.5). Warning, and a failure with `--gate merge`: they were made from other rows than there are now. Warning only: `kb.toml` names an algorithm that has not run. No groups and `grouper = "none"` is not a failure |
| C22 | Function names | one function has two rows, one with the types of its parameters in its name and one without |

**Links between KBs** (`domain/links.py`, `application/links_uc.py`, `scripts/link.py`) lie in one KB: a source of kind `ext.kb`, a stand-in node of type `ext.item`, a relation `ext.same_as` or `ext.refers_to`, and evidence of kind `ext.kb_item` with the hash of what the item said. No search, count or drawing sees them; an answer shows them beside its facts. The other KB is named as on the user's list, through `resolve_kb`. They have times and deletions like any row: `link.py remove` deletes the relation with a reason, `restore.py` brings it back, and the stand-in stays because a restore needs both ends. `delete.py --purge` of the last link takes the stand-in and the source row along, once no live row and no deletion needs them (`without_unused`).

The id says which KB a link means, its name never does. A KB that is linked again keeps the name it has here, also when it was renamed since; both names are shown (`kb_now`). `link.py add` refuses a name that stands for another id and names both ids; `--as` gives the new one a name of its own here. The stand-in holds the id too (`kb_id`), so that a merge of two branches in which one name meant two KBs is seen: such a link is `unchecked` and C20 fails with the repair.

The source row also says where the other KB is kept: `addresses` (a list), `folder` (inside the repository, "" = its top) and `branch` ("" = the one the server gives). The address is the origin in the settings file of that repository, read as a file, or what a person gives with `--address`. Its form is `https://host[:port]/path` or `ssh://host[:port]/path`, without user, password, question, fragment and `.git` (`stored_address`). Never stored: a folder of this computer, `file://`, `http://`, `git://`, and a host without a dot, which is a short name of one computer. What is stored stays until a person gives another one, because teammates write the address of one repository in different ways. The guard against naming a private KB refuses the whole link, so its address reaches no KB that others may read. Nothing uses the address yet.

**Where a source can be fetched** (`domain/repository.py`). The row of a code or document source keeps `{address, folder, public}` of its repository under `repository` in `settings_json`, so that two KBs can tell that they read the same one. The address is the `origin` as `stored_address` writes it: no login, and nothing for a folder of this computer. A KB that states that it is private keeps it when the source is registered. Any other keeps it only after `add_source.py <name> --address` asked its server, without a login, and was shown the repository; "not public" and "no clear answer" both take a stored one out. The writer refuses every other way, and C18 names what a KB kept before it became public, in its rows and in its git history. Nothing compares the addresses yet.

**What a stranger's KB can do.** An item whose id is longer than 300 characters or cannot be shown is not linked. The newest time of another KB counts at most as the moment of reading, and a stored one that is still to come says nothing, so neither turns "changed" into "older copy". Its words stay inside our quotes and bring no tag into an answer (`domain/told.py`).

**When a KB becomes private or this one public.** `review.py next` and `link.py list` then show nothing of the item, as an answer does. A purge leaves the row key, and in it the name of the KB and the id of the item: C18 looks at these keys as well, in the rows and in the git history.

**Finding links** (`link.py scan`, `domain/link_scan.py`, `application/link_scan_uc.py`). A link is found only by a key that a system outside both KBs gave: a ticket (`ticket_key` and the site of its `/browse/` address), a wiki page (`page_id` and the site of its address), a design frame (`file_key` and `node_id`). Both items must state it in an attribute of their own, on the same site, and be the only live item on their side that does. An empty value is no key, since a required text field without a value is stored as `""`; a text that mentions a key is no holder. A name, a slug, a path or a web address alone never makes a link.

What is only nearly so is a gap: several holders, no telling which site gave the key, a page whose id stands only in its address, or equal keys on two sites (one question for each pair of sites). A gap is no row, because a row would name an item of the other KB before anybody chose it. `--apply` keeps only their number for each KB, in `.state/link-gaps.json` on this machine and without a word of the other KB; `link.py list` shows it, and `link.py add --rel same_as` answers one.

**None of them** (`link.py none`). A person's "none" to a gap about items stores each pair as a removed link, so it is shared, has a reason and can be restored; no scan links or asks about these again, and a new holder of the key makes a new question. A "none" about two sites is one entry `{kind, here, there, reason}` under `other_systems` in the row of the other KB, for all keys of both, those to come included; `--ask-again` takes it back.

A link of the scan is an `ext.same_as` of origin `extract` and confidence `heuristic`. It counts only after a review (`Link.waits`): until then an answer shows it as not usable, and C20 warns of a change there but does not fail. `link.py add` on the same two items makes it the claim of whoever adds it. A later scan updates or removes only links that it wrote and no review names, without a record of a deletion, so that they may come back. It never touches what a person linked, removed or refuted. It writes nothing when the other KB is not on the list, cannot be read or does not fit together, and leaves links alone that were made from a newer copy. A KB that is not stated to be private learns nothing of one that is not stated to be public, not even a gap: that is asked before anything is compared.

**Names that begin with `ext.` are reserved** (`needs_newer` in `domain/disclosure.py`): for the kind of a source or evidence, the type of a node and the name of a relation. Version 0.2.0 knows none of them and opens no KB that has one. This one knows the five above; any other is of a later version. `load_kb_context` looks for such rows before a command does anything, and the codec refuses to read or write them. A pack that declares a name with that beginning is refused when it is loaded. Only a KB of the user's list that is read for comparison may hold them.

**What a KB may say of another one** (`domain/disclosure.py`, `domain/telling.py`, `adapters/peers.py`). An unstated visibility counts as public for the KB written to and as private for the one written about. The guard sits in `SqlDumpCodec.ruled`, which every change passes before it keeps anything, so every command passes it; `migrate` asks the same question through `screen` before it writes. Rows with origin `extract` and concepts with an extracted term are a tool's and are not compared, but a row that `record.py` writes always is, with every field of its evidence, whatever origin it gives. `extract` as origin is only what a row says of itself. In stored rows only one that is also `tool-checked` counts as a tool's, with its evidence; it and the text of chunks are what this KB knows from its own sources, and that is no news. C18 compares all others, and they make nothing known. For what no such row holds the source itself is asked: a file, a commit, the address of the repository, and a name or node id when the file that its evidence cites contains it (`adapters/own_source.py`). A unit is compared when `design_unit.py` saves it, since `ingest` would later take it for a source; what a connector fetched is not. A name or path made only of the words in `domain/common_words.py` identifies nothing. It holds words of programming only and none that a trade uses too: with a list of 2000 common words 5 of 25 private names like `net_asset_value` were missed, with this one none. The price is that a common name such as `PaymentService` is refused when the private KB has it as well. A listed KB with the id of this one is skipped as its clone only when both state the same visibility; otherwise one may be an open fork of the other. Another KB is recognized by the source kind `ext.kb`; an ordinary source that an older KB named `kb.<something>` stays ordinary. The other KB is read without a lock and left byte for byte as it was. The view leaves rows out that name a closed KB, and its cache key holds the answers of the list.

**Where another KB lies** is asked by its id in one place (`place_of` in `adapters/peer_folder.py`). The user's list goes first. Without an entry, one copy that was seen on this computer is read as data, and what is found there is `unchecked` at most: it may be old or planted. Among several copies none is chosen. A link is made only to a KB of the list, and only a trusted one has its sources opened.

**Reading another KB** (port `PeerKB`, `adapters/peer_folder.py`, `domain/peer_items.py`). A KB on this computer may come from anyone, so it is read as data: the files `kb.toml` and `node`, `evidence`, `review`, `source`, `row_time` and `deleted_row` of the dumps, nothing else. Nothing is locked, written or finished there, git is not started, no link is followed, not even one that stays inside the KB, a pipe does not make the program wait, and sizes are limited (64 KiB for `kb.toml`, 256 MiB for the dumps). The files must be of one moment: when a write waits in the journal or a file changes while it is read, it is tried again, and after five tries the KB counts as not read. What was not read is `unchecked` and never `gone`: a missing file, a conflict mark, rows in another order, a newer format, another id, dumps without a row. An item that is absent is `gone` only when the files fit together, that is when every node that evidence and reviews name is there, or when that KB holds its deletion, whose day is then named. When its `id-migration-*.json` files say that the id moved, the item is `unchecked` and the new id is named, but only a person follows it; a file of these that cannot be used makes it `unchecked` too. What stands beside its deletion is not there, as in that KB itself. A reason names a table and a line but repeats nothing from the file and no path, since an answer that quotes it may be passed on. An item is compared by the hash its reviews use; its confidence is only what that KB claims, next to why its own reviews do not back it. `same` says that the text there is the one that was recorded, not that its evidence still holds. A file cut exactly between two rows, with everything that names the lost rows cut as well, cannot be told from a KB where they were removed.

A refused value never stops the accepted items: the command writes them, prints `refused <source>:<file>:<line>` on stdout and exits 1 (a stale fetch still exits 4). `migrate` alone is all or nothing: one refused row and nothing is written or recorded as applied; library callers must check `outcome.refused` (ingest, extract, refresh, migrate, sync, unit save), since `ok` alone does not say so.

Each prints `ok <name> <count>` or `FAIL <name> <reason>`; any `FAIL` → exit 1. An empty input set prints `FAIL <name> empty input`.

## 12. Example data — two invented packs

**`packs/code-repo` + `examples/shop`** (invented online shop):
- `docs/`: `refund-policy.md` (Korean: 환불은 결제 후 7일 이내, 쿠폰 사용 주문은 부분 환불), `shipping.md`, `faq.md`.
- `code/` (Python): `orders.py` (`create_order`, `cancel_order`), `payments.py` (`charge`, `refund_payment`), `refunds.py` (`request_refund` → `check_refund_window` → `refund_payment`), `coupons.py`.
- Seed terms `환불 → refund`, `결제 → payment`, `주문 → order`; one reviewed `confirmed` term so C9 has work.
- `eval.json`: 10 Korean questions with expected citations, e.g. "환불 가능 기간은 어디서 검사해?" → `refunds.py` at `check_refund_window`.
- The example code lives inside this repository, so its anchors are commits of the harness and a fresh clone carries them.

**`packs/policy-docs` + `examples/town-library`** (invented town library rules, no code):
- `regulations/`: `이용규칙.md` (제1조 목적, 제3조 대출 권수 5권, 제4조 대출 기간 14일, 제7조 연체 시 대출 정지), `개정-2025.md` (제4조 기간을 21일로 바꾸는 개정, effective 2025-03-01).
- Types `regulation`, `article`, `obligation`, `penalty`; rels `contains`, `requires`, `penalises`, `amends`; evidence kind `law` (article + effective date).
- `eval.json`: "지금 대출 기간은 며칠이야?" must cite the amended article with `effective_from 2025-03-01`, and `Drift` on the old article must print `superseded` with the new anchor (not a failure; C7 and C8 stay green).

## 13. Korean README plan (for non-developers)

### 13.1 README sections
1. **이게 뭔가요** — 내 자료(코드·문서·규정·논문)에 AI 에이전트가 근거를 붙여 답하게 만드는 지식 창고. API 키·서버 필요 없음.
2. **준비물** — git, uv, 에이전트 하나(Claude Code·Codex·Antigravity 중). macOS/Windows 설치 명령 각 한 줄.
3. **처음 해 보기** — 복사해 붙일 명령: `git clone …`, `cd …`, `uv run scripts/fetch.py --kb examples/shop/kb`, `uv run scripts/build.py --kb examples/shop/kb`, `uv run scripts/check.py --kb examples/shop/kb`.
4. **에이전트에게 처음 할 말 세 가지**
   - 「예시 가게에서 환불 가능 기간을 어디서 검사하는지 근거와 함께 알려줘」
   - 「내 문서 폴더 ~/문서/메모 를 지식 창고에 넣어줘」
   - 「방금 넣은 자료에서 쓰는 말과 이름을 이어 주는 용어를 만들고 검토까지 해줘」
5. **답을 믿어도 되나요** — `confirmed`(다른 검토자가 반박해 보고 통과) 와 `heuristic`(아직 추정), 근거 없는 답은 「미확인」.
6. **막혔을 때** — 종료코드 4: 원격 저장소에 닿지 않았거나, 최신화가 30분 넘게 지남(fetch 다시). 1: 점검 실패, FAIL 줄을 에이전트에게 보여 주기.
7. **지우고 싶을 때** — 캐시 `uv run scripts/cache.py purge`, 지식 창고는 `kb/` 폴더 하나.

### 13.2 "내 분야로 바꾸기" (pack guide, written as prompts)
- 「내 분야는 ○○이야. 자료는 ○○ 형태야. new-pack 스킬로 팩을 만들어 줘」
- 「우리 분야에서 중요한 것(사람·문서·조항·장비 등)을 종류로 정리하고, 서로 어떤 관계인지 표로 보여 줘」
- 「근거를 어떻게 가리킬지 정해 줘 — 파일 줄, 조항 번호, 논문 쪽수, 웹 주소 중에서」
- 「검토자가 무엇을 보면 '틀렸다' 고 판단하는지 체크리스트를 써 줘」
- 「예시 자료 다섯 개와 질문 열 개로 시험해 보고 결과를 알려 줘」
- 「종류를 하나 더 넣고 싶어 — 마이그레이션으로 추가해 줘」

### 13.3 `new-pack` skill steps
Interview (field, sources, what counts as proof) → `pack.py new` → fill `types.toml`, `evidence.toml`, `extract.toml`, `terms.toml`, `reviewer.md` → put 5 invented example files and `eval.json` → `pack.py lint` → `init.py` on the example → `check.py` → `eval.py` → show the result to the user in plain Korean.

## 14. Tests (`uv run python -m unittest discover -s tests`)

- `test_layers`: forbidden imports per layer fail; an empty layer fails.
- `test_store_contract`: one suite over every store adapter (`sqlite`, `jsonfile`).
- `test_codec_contract`: `sqldump` and `jsonl` round-trip byte-identical after a second write.
- `test_evidence_contract`: one suite over every evidence adapter — parse/format round-trip, `read` at anchor, `is_current` returns `same`, `moved`, `changed`, `gone` on prepared fixtures, `is_servable` false after a branch reset (code) or for a superseded version (law, when asked about today).
- `test_pack_lint` and `test_migrations`: add a field, rename a type, retire a type with rows (fails), edited applied migration (fails).
- `test_gateway`: a bad row refused with the reason; dumps stay sorted.
- `test_ingest` / `test_extract`: shop code and library rules give the expected nodes and lines.
- `test_fetch_freshness`: missing stamp → 4, 31-minute-old → 4, empty list → error.
- `test_cache`: allowlist, deny list, whole-blob secret refusal counted, prune after reset, LRU under a tiny cap, modes 0700/0600.
- `test_check_empty`: empty KB fails C3; each check's empty input → `FAIL … empty input`.
- `test_review_promote`: refuted or hash-mismatched → promote fails; pass → `confirmed` and C9 passes.
- `test_projection`: `project.py --check` passes on the committed tree, fails after a hand edit.
- `test_guard`: blocks a dump write, `cat .env`, and passes a gateway call.
- `test_e2e`: both examples in temp git repos, with each store adapter → ingest/extract/build/check rc 0 → the eval questions return their expected citations; an empty KB → check rc 1.

## 15. Done when (record each command and its exit code)

| # | Command | Expected rc |
|---|---|---|
| D1 | `uv run scripts/fetch.py --kb examples/shop/kb` | 0 |
| D2 | `uv run scripts/build.py --kb examples/shop/kb` | 0 |
| D3 | `uv run scripts/check.py --kb examples/shop/kb` | 0 |
| D4 | `uv run scripts/query.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"` prints a `refunds.py:<line>@<sha>` citation | 0 |
| D5 | D1–D4 for `examples/town-library/kb`; the query "지금 대출 기간은 며칠이야?" cites the amended article with its effective date | 0 |
| D6 | D2–D4 with `store = "jsonfile"` in `kb.toml`; same citation lines as D4 | 0 |
| D7 | `uv run python -m unittest discover -s tests` | 0 |
| D8 | `uv run scripts/check.py --kb "$(mktemp -d)"` (empty KB) | 1 |
| D9 | `uv run scripts/project.py --check` and `uv run scripts/pack.py lint packs/code-repo` and `… packs/policy-docs` | 0 each |
| D10 | Fresh `git clone` into a new temp folder, then README §3 commands in order | all 0 |
| D11 | One README §4 prompt in each of the three agents; the skill is found and the answer cites evidence | manual; record agent version |
| D12 | Leak scan `grep -rinE '<publisher's own list of names and hosts>' .` | 1 (no hits) |

## 16. Order of work

1. Layers + `test_layers`; domain model, pack loader, row hash.
2. `KnowledgeStore` port, `sqlite` adapter, `sqldump` codec, gateway, `build`, `check` C1–C6, C12 → contract tests.
3. `code` evidence adapter, `git` VersionControl, fetch rule, `ingest`/`extract`, shop example → D1–D3.
4. Query operators and term alignment → D4.
5. Cache → `test_cache`.
6. Review and promotion → C9.
7. `jsonfile` store and `jsonl` codec → D6.
8. `doc` and `law` adapters, `policy-docs` pack, library example, migrations → D5; then `paper` and `web` adapters with fixtures.
9. `agent-src/`, `project.py`, guard → D9, D11.
10. README and pack guide → D10.
