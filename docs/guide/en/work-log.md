# Work Log and Self-Improving Lessons (`anc log`)

Stop burning a night's worth of tokens in the wrong direction. Reading **the right lesson first** beats wasting 100k+ tokens repeating last week's mistake overnight.

AnchorWiki records what you did, decided, deferred, wait on, and learned—one line per entry in daily Markdown files—and `anc log index` turns each line into a citable KB row (`file:line` + hash). It uses zero AI and zero network, and works even without Git.

## The 6-Stage Self-Improving Loop

```text
  Mistake or correction ("no, that is wrong" / "why again?")
          |
          v  1. Auto-capture (anc log learn) — stores & indexes immediately; dedups & blocks secrets
  Private lesson log (@work, [heuristic:unverified])
          |
          v  2. Independent verification (review / confirm) — writer cannot self-approve
  Recall before editing (anc log lessons --files <paths>)
          |
          +- 3. File-scoped recall — returns the matching lessons whole, not all of lessons.md
          +- 4. Commit-freshness check — warns when files changed after the lesson was written
          +- 5. Safe correction (--corrects) — proposes edits without overwriting human-confirmed rules
          |
          v  6. Team sharing (anc log share) — promotes verified, clean lessons to a private team KB
```

## Getting Started

The very first entry creates a private KB named `work` at `~/anchorwiki/work` automatically (owner-only permissions on macOS/Linux). To pick a custom folder or name, run `anc log init --kb <dir> --name <name>` in your terminal and answer `y`. Note that `anc log index` appends `^k3f9`-style IDs to the end of lines without one—if another program also reads those Markdown files, run against a copy. On the first index of an existing unnumbered log, `anc log index` stops after printing the affected file and line counts until you pass `--write-ids`.

```sh
anc log add done "[shop] Fix refund window calculation (result: 12 tests pass)"
anc log index
anc build --kb @work
```

- Types after `add`: `done`, `decision`, `todo`, `waiting`, `lesson`.
- Use `--day 2026-12-14` to log an earlier date.
- You can pass multiple lines at once; if any line is invalid, nothing is written.
- You may edit daily files under `log/` (for example `2026-12-14.md`) directly in your editor.

If the log folder sits inside a Git repository with a remote, every command stops until you confirm in a terminal, and `push_check` is installed automatically to block accidental pushes to public repositories.

## Line Format and Supported Keys

```markdown
# 2026-12-14

## Done
- [shop] Fixed refund window calculation (result: 12 tests pass, by: person) ^k3f9

## Decision
- [shop] Keep refund window at 7 days (decided_by: Ops lead, why: 5 days caused complaints, rejected: 5 days (too tight for delayed shipping))

## Todo
- [library] Tighten overdue reminder copy (due: 2026-12-18) ^t5m1

## Waiting
- [shop] Should partial refunds be accepted? (whom: Ops lead, default: no)

## Lesson
- [shop] Forgot public holidays so the window was 1 day short -> Test holiday weeks first (when: editing date math, from: ^k3f9)
```

| Section | Optional keys |
|---|---|
| All lines | `by`, `on`, `ticket`, `link`, `repo`, `commits`, `files`, `sessions`, `from` |
| `done` | `result`, `ends` (closes a `todo` or `waiting` entry by `^id`) |
| `decision` | `decided_by`, `why`, `rejected`, `replaces`, `state`, `question`, `owner`, `default` |
| `todo` | `due`, `remind_on` |
| `waiting` | `whom`, `default` |
| `lesson` | `when`, `check_on`, `corrects` (supersedes an earlier lesson without deleting history) |

## Authorship and Confidence Badges

When `by` is omitted, `add` marks lines `by: agent` (in a human terminal it asks before writing `by: person`). Non-terminal `by: person` exits with code `4`.

| `by` | Badge shown in answers |
|---|---|
| `person` | `[tool-checked]` |
| `git` | `[tool-checked]` if commit is verified in a registered repo, else `unverified` |
| `agent` | `[heuristic:미확인]` until another session reviews (`[confirmed:model]`) or a human confirms (`[confirmed:person]`) |

Confirm agent-written lines in your own terminal:

```sh
anc log confirm k3f9
```

Another AI session (never the writer session or its helper) can also review an entry via `anc review next --row-key 'node:log.2026-12-14.k3f9' --kb @work`. Changing a human decision via `replaces` or overriding a human-confirmed lesson always requires human `confirm`.

## Auto-Capture and File-Scoped Recall

Whenever you correct your AI agent, a failure repeats twice, or a workaround solves it, the agent logs the lesson immediately without waiting to be asked:

```sh
anc log learn "Refund window was 1 day short" "Test holiday weeks first" \
  --project shop --when "editing date math" --files src/refund.py
```

Before editing code, ask what was learned about its files. Each lesson that fits is shown whole, as it stands in its file, with the place of the original:

```sh
anc log lessons --files src/refund.py
anc log lessons "date math" --project shop
anc log lessons --id l2x6        # one lesson, also one that was overruled
anc log lessons --all            # every lesson in force
anc log lessons --never-shown    # those that nobody has seen on this computer
anc log lessons --clusters
```

- The first line counts: how many of all lessons fit, how many are shown and how many were overruled by a newer one. Up to 12 lessons or 6,000 letters are shown; beyond that no lesson is cut, and the line names the `--limit` that shows the rest.
- `0 of 5 lessons` is the result of a search by words and names of files, no proof that there is none. It also says what each of your words finds alone.
- A line that begins with `NOT read` names a file of lessons, or lines in it, that could not be read: those lessons are not in the answer.
- Which lessons were shown is noted for 90 days in `~/.cache/kag-harness/lessons/shown.tsv`, with the day and the id and none of their words.
- `--clusters` lists files and projects with 3 or more active lessons as candidates to graduate into a rule or skill.

- `learn` indexes immediately, deduplicates near-identical entries in the same project, and refuses lines containing obvious passwords, tokens, emails, or phone numbers.
- Register local repos once with `anc log repos add ~/code/shop --name shop` so `lessons` warns if the referenced file changed after the lesson was written.
- Lessons that you keep in a file (`lessons.md`, or one for each month such as `2026-12.md`) are read where they lie: `anc log files add ~/code/shop/.agents/lessons.md --project shop`, or a folder of them, or `--project all`. You say yes once in a terminal, because an AI follows what stands there. The wiki keeps their place and state, not their words. `anc log files list` shows them, and `anc log files remove shop-lessons` ends the reading and leaves the file, the rows and their reviews.
- Collect your own Git commits without network access via `anc log collect --since 2026-12-14 --write`.
- Share one clean lesson into a private, trusted team wiki (`packs/work-log`) via `anc log share l2x6 --to @team-lessons`.

## Asking and Weekly Reports

```sh
anc log ask --type done --project shop --when last-week
anc log ask --type waiting --open
anc log ask --due-within 3
anc log ask --when 7d --type lesson --project shop
anc log report --week this
anc log report --week last --check report.md
```

- `--when` accepts exact days (`2026-12-14`), months (`2026-12`), `yesterday`, `this-week`, `last-month`, and ranges like `7d`.
- Lessons stay separated from facts/decisions unless you pass `--type lesson`.
- `report --check` verifies that every line cites a real `log.<date>.<id>` and marks unverified rows accurately.

## Exit Codes

| Code | Meaning |
|---|---|
| `0` | All lines indexed and succeeded |
| `5` | A file of lessons could not be read, or some lines, commits or lessons were skipped (secret-like text or malformed syntax); the rest succeeded |
| `4` | Human terminal action required (`init`, Git remote confirmation, `by: person`, `confirm`, unknown repo, `files add`, non-private `share`) |
| `1` | Nothing written (non-private KB, merge conflict markers, missing file, concurrent edit) |
