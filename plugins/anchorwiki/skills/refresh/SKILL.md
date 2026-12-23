---
name: refresh
description: Re-check sources. "낡은 것 같아", "최신으로 맞춰", "looks outdated".
---

**First look whether the working folder has `scripts/answer.py`.** If not, do nothing else and ask nothing else. Tell the person in one sentence, in their language: the plugin does not work alone, it needs a clone of https://github.com/ko-itbuddy/anchorwiki, and the agent has to be started in that folder. Do not search other folders for the scripts and do not clone it yourself.

# refresh

1. Run `uv run scripts/update.py --kb <dir>`. It fetches, follows moved evidence, ingests, redraws the map, extracts, builds and checks, and reads only what changed. A source outside git (Confluence, Jira, Figma) is synced first with its own skill.
2. A failed source, file or text piece does not hold up the others. Tell the user every line under `NOT UP TO DATE`, one by one: each keeps the rows it had, names the command that shows more, and is read again at the next run.
   - `not checked, its latest state could not be read` (exit 4): never call that source current.
   - A missing language server needs the user's word before `uv run scripts/anc.py install <name> --yes`; `--no-map` leaves the map as it is.
   - `STOPPED at <step>: the KB itself is not sound`: running it again does not help. Show the user the `FAIL` line.
3. Tell the user these lines, whatever the exit code:
   - `refused <source>:<file>:<line>`: that content was left out of the KB. Do not edit the source to get it through.
   - `superseded: ...`
   - `its file is gone or moved: ...` (ids follow the path): rerun `uv run scripts/migrate.py --ids --kb <dir> --resolve-path <source>:<old>=<new>`, then with `--apply`. If it stops because of old-form ids (a KB from 0.1.0), run `uv run scripts/migrate.py --ids --kb <dir>`, show the user the `held`, `lowered` and `deleted` lines, then add `--apply`. Never pick a `--resolve` target without evidence.
4. The last line counts what is left: gaps a model may fill go to the `map` skill, when the user wants that.
5. When the output says that the knowledge base stores no dates and names `migrate.py --times`, pass that on once and ask; do not start it yourself. After the yes: all dumps committed first, then `uv run scripts/migrate.py --times --kb <dir>`, show the counts, and `--apply` after a second yes. Say before it that everybody who shares the knowledge base needs this version afterwards, and that dates which the git history does not tell exactly stay unknown.
6. Links to other knowledge bases ("이어 둔 거 그쪽에서 바뀌었어?"): `uv run scripts/link.py list --kb <dir>`; exit 1 and a failed `C20_links` mean that one was changed or is gone.
   - `changed`: show what the item says there now beside the row here, and ask whether the link still holds. Only after the yes the same `link.py add` again (with its `--rel`), which takes over what it says now; after a no, `link.py remove`.
   - `gone`: tell the user; `link.py remove` after their yes.
   - `unchecked`: not known, never "unchanged". Say the reason in brackets.
7. Send the rows named under `no longer confirmed` to `review`, rebuild with `uv run scripts/build.py --kb <dir>`, then run `uv run scripts/cache.py prune --kb <dir>`.
