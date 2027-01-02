# Work Log and Self-Improving Lessons (`gye log`)

Stop burning a night's worth of tokens in the wrong direction. Reading **the right lesson first** beats wasting 100k+ tokens repeating last week's mistake overnight.

Gungye Wiki records what you did, decided, deferred, wait on, and learned—one line per entry in daily Markdown files—and `gye log` turns each line into a citable KB row (`file:line` + hash). It uses zero AI and zero network, and works even without Git.

## The 6-Stage Self-Improving Loop

```text
  Mistake or correction ("no, that is wrong" / "why again?")
          |
          v  1. Auto-capture (gye log learn) — stores & indexes immediately; dedups & blocks secrets
  Private lesson log (@work, [heuristic:unverified])
          |
          v  2. Independent verification (review / confirm) — writer cannot self-approve
  Recall before editing (gye log lessons --files <paths>)
          |
          +- 3. File-scoped recall — returns the matching lessons whole, not all of lessons.md
          +- 4. Commit-freshness check — warns when files changed after the lesson was written
          +- 5. Safe correction (--corrects) — proposes edits without overwriting human-confirmed rules
          |
          v  6. Team sharing (gye log share) — promotes verified, clean lessons to a private team KB
```

## Getting Started

If you upgraded from 0.9.5, [reconnect your existing log](update.md#from-095-to-0100) before adding an entry. If a new log already exists, keep both directories and check which one should receive new entries.

The very first entry creates a private KB named `work` at `~/gungye-wiki/work` automatically (owner-only permissions on macOS/Linux). If a wiki is still in the default log folder of 0.9.5 or in a folder below it, no new log is made; the command names how to connect that wiki. To pick a custom folder or name, run `gye log init --kb <dir> --name <name>` in your terminal and answer `y`. The first log is the default one. When there is a default log, this command only takes your yes for a log in that folder and leaves the default as it is: the yes is kept for each log, and lines go into that one only with `--kb`. `--as-default` moves the default, and from then on the lines of all projects go there. `add` and `learn` give each new line an ID such as `^k3f9` and leave existing unnumbered lines written by other tools alone. Run `gye log index --write-ids` to add IDs to those lines and make them searchable. This command changes the existing Markdown files.

```sh
gye log add done "[shop] Fix refund window calculation (result: 12 tests pass)"
```

The line is in the KB at once, so the next question finds it.

- Types after `add`: `done`, `decision`, `todo`, `waiting`, `lesson`.
- Use `--day 2026-12-14` to log an earlier date.
- You can pass multiple lines at once; if any line is invalid, or holds an email address or a phone number, nothing is written.
- You may edit daily files under `log/` (for example `2026-12-14.md`) directly in your editor; run `gye log index` afterwards.

If the log folder sits inside a Git repository with a remote, every command stops until you confirm in a terminal, and `push_check` is installed automatically to block accidental pushes to public repositories. When no default log exists on this computer yet, running `gye log init --kb <dir>` makes that wiki the default log for every folder; to keep a git-backed log scoped to a single project folder instead, register it with `gye log apart add '<folder>' --name <name> --kb <dir>`.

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
gye log confirm k3f9
```

Another AI session (never the writer session or its helper) can also review an entry via `gye review next --row-key 'node:log.2026-12-14.k3f9' --kb @work`. Changing a human decision via `replaces` or overriding a human-confirmed lesson always requires human `confirm`.

## Auto-Capture and File-Scoped Recall

Whenever you correct your AI agent, a failure repeats twice, or a workaround solves it, the agent logs the lesson immediately without waiting to be asked:

```sh
gye log learn "Refund window was 1 day short" "Test holiday weeks first" \
  --project shop --when "editing date math" --files src/refund.py
```

Before editing code, ask what was learned about its files. Each lesson that fits is shown whole, as it stands in its file, with the place of the original:

```sh
gye log lessons --files src/refund.py
gye log lessons "date math" --project shop
gye log lessons --id l2x6        # one lesson, also one that was overruled
gye log lessons --all            # every lesson in force
gye log lessons --never-shown    # those that nobody has seen on this computer
gye log lessons --clusters
```

- The first line reports how many lessons match, how many are shown, and how many a newer lesson overruled. Each page shows up to 50 lessons or 24,000 letters. It keeps each lesson whole and gives the `--limit` for seeing the rest.
- `0 of 5 lessons` is the result of a search by words and names of files, no proof that there is none. It also says what each of your words finds alone.
- A line that begins with `NOT read` names a file of lessons, or lines in it, that could not be read: those lessons are not in the answer.
- Which lessons were shown is noted for 90 days in `~/.cache/gungye-wiki/lessons/shown.tsv`, with the day and the id and none of their words. For a lesson that was listed for moving, one line stays however old it is.
- `--clusters` lists files and projects with 3 or more active lessons as candidates to graduate into a rule or skill.

- `learn` indexes immediately, deduplicates near-identical entries in the same project, and refuses lines containing obvious passwords, tokens, emails, or phone numbers.
- Register local repos once with `gye log repos add ~/code/shop --name shop` so `lessons` warns if the referenced file changed after the lesson was written. Without that, or when the registered folder is gone, the answer says that this was not compared and prints the command that registers the clone, also when no lesson fits. Names of files and words are compared either way.
- Lessons that you keep in a file (`lessons.md`, or one for each month such as `2026-12.md`) are read where they lie: `gye log files add ~/code/shop/.agents/lessons.md --project shop`, or a folder of them, or `--project all`. You say yes once in a terminal, because an AI follows what stands there. The wiki keeps their place and state, not their words. `gye log files list` shows them, and `gye log files remove shop-lessons` ends the reading and leaves the file, the rows and their reviews. From then on a lesson stands in that file alone. The question says how many lines and KB go from the log, and the same yes does it: copies of what the file says leave the day and the wiki, whatever a copying tool added to them (its date, the project as `when`), and lessons of that project that stood only in the log move into the file, with their day; the question shows each of them whole. A lesson with something that a file has no place for, such as a `ticket`, stays in the log, and the reason is told. The days as they were are kept in `.state/log-before-1` of the wiki: to undo it, put a line back into the day and run `restore.py 'node:log.<date>.<id>' --apply --kb @work`; `files remove` names the lines and the command. When copies come back later, the same `files add` asks about those lines alone. Where a line gives another reason or other `files`, or says nearly the same, nothing is deleted: `gye log index` shows the two side by side with the commands that make them one, and `lessons` and `check` count these `open doubles` until then.
- You may edit the file by hand at any time. `gye check` and `files list` say that it has changed, and `gye log index` reads it again. When you removed a lesson or worded it anew, its old row stays: `index` prints the command that takes it out, and `check` ends with 1 until then.
- A lesson can carry `held by: <skill>` when a skill or rule says the same. `gye check` names each mark whose skill it did not find among those that the AI tools load: in the home folder, in the project of the file, and in the projects that you registered with `gye log repos add`. Install the skill or correct the mark.
- From then on `learn` and `add lesson` write the lessons of that project into the registered file and not into the day: in a folder into the file of the month, or into `lessons.md` when that is the only one. They go along when you push the repository of the file. `--corrects <id>` marks a lesson of an AI there with `[overruled by <new id>]`, and only the new one is shown, without waiting for `confirm`. A line with a key that such a file has no place for, such as `check_on` or `ticket`, stays in the day, and so does a lesson learned while the file is not on this computer.
- A lesson that the user wrote (`· user`) or a person confirmed is not overruled by an AI alone. With `--corrects` only, it stays in force, the new one is marked `[proposed instead of <id>]`, and `lessons` shows the two together. When the user agrees, the AI runs it again with `--said "<what the user said>"`: then the new one holds, and the words stay in its `because:` line with the day. From then on that lesson needs the user's words too. The program cannot know whether the user really said it, so look at the words in the file. A lesson in the log itself is not overruled by `--said`; it needs `confirm`.
- Let only one program write to a registered file. Stop using any other tool that added lessons to it.
- Keep the work for one company apart: `gye log apart add ~/office --kb ~/office/log --name office`. Below `~/office`, and in worktrees of clones that lie there, every `gye log` command uses that log. No other log takes a file or a path from there (exit code `4`), and from other folders nothing of it is seen, not even a count. Your lessons for every project can still be read there. Sharing a lesson out of it always asks a person, and so does `gye log apart remove ~/office`. What somebody writes in plain words without a path is not noticed: put names that must not get out into `patterns` of `[personal_data]` in the `kb.toml` of your own log.
- Collect your own Git commits without network access via `gye log collect --since 2026-12-14 --write`.
- Share one clean lesson into a private, trusted team wiki (`packs/work-log`) via `gye log share l2x6 --to @team-lessons`.

### When hooks recall lessons

Lesson hooks run in Claude Code, Codex CLI, Antigravity, and Gemini CLI.

- After compaction or clear, `SessionStart` resets the session's `shown.tsv`. It asks for no file to be read again: one line says that the lessons that fit are shown whole again with the next work, and names the command that searches them.
- Prompt hooks show matching project and shared lessons verbatim. Inside a clone, they select the current project as the `--project` scope.
- `PreToolUse` / `BeforeTool` recalls file-scoped lessons before reads or edits. The hook respects `ApartLog` isolation and skips `shown.tsv` if it is a symbolic link.
- A lesson is shown once in a conversation. When the hook of a clone and the hook of the plugin both run, only one of them shows it. A subagent is counted on its own: what it was shown is shown to the main conversation too.
- When the skill or rule file that `held by:` names has the mark of the lesson (`<!-- lesson:abc123 -->`), the hooks show one line for each skill instead of the text: how many lessons it holds and which file to open. Without the mark the lesson is shown whole.
- When the file is surely in the conversation already, not even that line is shown. That is a skill opened with the `Skill` tool in Claude Code, and the instruction file of the home folder that a tool loads into every conversation (`CLAUDE.md` and the `rules/` without `paths:` for Claude Code, an `AGENTS.md` of at most 32 KiB for Codex, `GEMINI.md` for Gemini CLI). Where that cannot be told, it counts as unread: for a subagent, after compaction or clear, for a further page of a skill, where the line with the mark names another `.md` file, for a skill with `context: fork`, where one of the copies that could be opened under the name lacks the mark, and for a Codex `AGENTS.md` with an `AGENTS.override.md` beside it. A `CLAUDE.md` or rule file that `claudeMdExcludes` in the settings of Claude Code leaves out counts as unread too.
- When the lessons that stand in no skill hold more than 24,000 letters together, the hook tells the AI in one line, with a request of the user, to move a few into skills once that request is done. It says so once in a conversation and never to a subagent. After 3 conversations were told with not one more lesson moved, it says nothing until one is.
  - `gye log lessons --to-move` shows the next 10 whole, with what to do. Those listed longest ago come first, and before them those never listed: of these, first the ones that came up in the most different conversations on this computer, then the oldest.
  - `gye log lessons --moved ID [ID ...] SKILL` writes `held by:` only for a lesson whose `<!-- lesson:ID -->` stands in the source of that skill or rule. An installed plugin or extension, a skill that ships with an AI tool or is synced from an account, a cache, a copy that says it is generated and a copy that git ignores are no source.
  - The program takes nothing out of a file of the user and commits nothing. The AI edits an outdated instruction only in a file that git keeps, and the change stays in the work folder.

Where a lesson and an instruction of a skill say opposite things, evidence decides; being newer is no reason by itself. What can be checked (how the program behaves, a path, a command, a number) is checked now in the code, by a run or in the official documentation. For what you want (a rule of work, a preference) your own words count, as the lesson's `because` line, the instruction or the git history quotes them; only between two things you said does the later one count. Where nothing decides, nothing is changed and you are shown both texts with their evidence and asked one question. Once decided, the number of the lesson goes behind the instruction (which is changed where the lesson holds), the lesson counts as moved, and one line says what was decided and by which evidence.

On Windows the line `powershell … -File …/scripts/gye.ps1` that a notice names hands every value to the program as it is, but what the calling shell does to its own line stays: cmd replaces `%NAME%` even inside quotes and takes `>` `|` `&` outside quotes for itself. Typed in Windows PowerShell 5.1, the line loses double quotes inside a value, and empty values.

## Asking and Weekly Reports

```sh
gye log ask --type done --project shop --when last-week
gye log ask --type waiting --open
gye log ask --due-within 3
gye log ask --when 7d --type lesson --project shop
gye log report --week this
gye log report --week last --check report.md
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
