---
name: log
description: Work log, lessons. "what did I do?".
---

**`gye` below is short for `sh "<folder of this SKILL.md>/../../scripts/gye"`**, on Windows for `powershell -NoProfile -ExecutionPolicy Bypass -File "<folder of this SKILL.md>/../../scripts/gye.ps1"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`gye peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `gye` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `gye NAME` (for `scripts/gye.py VERB`, `gye VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of Gungye Wiki) by hand. What a message leaves to a person, above all `gye trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# log

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

The work log is the user's private knowledge base of what they did, decided, put off, wait for and learned, one line each. You add lines and ask; the first line you add can make a private log on this computer. After an upgrade from 0.9.5, check that the existing log is connected before writing the first line. If two logs exist, keep both and ask the user which should receive new entries. Choosing another folder for it (`gye log init`), the user's own yes to a line (`gye log confirm`) and changing the file of a day are for the user: show the command and let them run it in their own terminal window.

`@work` below is the name that the log has unless the user chose another one; `gye peers list` shows it.

## Write down

1. Draft one line for each thing, from what the user said or what happened in this session. Do not make up a result, a reason, a day or a person: leave out what you do not know. Passwords and tokens stay out.
2. Show the lines and add them after a yes. What the user dictated needs no second yes.
   ```bash
   gye log add <type> '[<project>] <text> (<key>: <value>)' '[<project>] <next line>'
   ```
   | Type | For | Useful keys |
   |---|---|---|
   | `done` | what was done | `result`, `ticket`, `ends: ^<id>` when it finishes a `todo` or `waiting` line |
   | `decision` | what was decided | `why`, `decided_by`, `rejected`, `replaces: ^<id>` |
   | `todo` | what was put off | `due: YYYY-MM-DD` |
   | `waiting` | a question without an answer | `whom`, `default` (what holds until then) |
   | `lesson` | `<what happened> -> <what to do next time>`, both sides | `when` (where it applies), `from: ^<id>` |

   `done` and `decision` take one sentence, 300 letters at most: details belong into the commit or a document, named with `commit:` or `link:`.
   Another day than today: `--day YYYY-MM-DD`. The program marks your lines `by: agent`; never write `by: person`.
3. `gye log index`, then `gye build --kb @work`. Exit 5: some lines were left out; tell the user each one with its reason.
4. Say that the lines stay unconfirmed until an AI of another session has checked them (see below) or the user confirms them: `gye log confirm <id> <id>` with the ids that `add` printed.
   - `ends` closes the other line at once. When the user wrote that one, put its id into the command too.
   - `replaces` changes a decision of the user only after that command, not after the check of an AI. Until then the old decision holds: say so.

Exit 3 means packages are missing (run `gye install parsers --yes`). Exit 4 means that a person has to do something first, such as `init`: pass on the message with its command.

## Check lines of another session

Lines that an AI wrote in an earlier session can be confirmed by you, with the `review` skill: `gye review next --row-key 'node:log.<date>.<id>' --kb @work`, then the commands it prints. Open what the line points to, a commit, a file or a ticket; when there is nothing to open, the verdict is `unresolved`. Lines of this session, also through a helper, are refused: leave them. An answer shows `[confirmed:model]`, never call that confirmed by the user.

## Learn at once

Unasked and without a yes, the moment the user corrects your work, a failure came twice and you found its cause, or another way solved it. Only what helps in later work, only what you know:

```bash
gye log learn '<what happened>' '<what to do next time>' --project '<project>' --when '<work it applies to>' --files '<file>,<file>'
```

- That is all: no `index`, no `gye build`. Leave `--files` out when it is about none. No names of people.
- Tell the user in one sentence what you stored, and that you take it out if they want: the printed command does.
- `nothing stored`: follow the lesson it names. That one is wrong: once more with `--corrects '<id>'`. `Missing: --said`: ask the user, and put in only what they really said.
- Exit 4, no log: go on and say nothing about it.

## Ask

`gye log ask` with:

| Asked | Options |
|---|---|
| "What did I do on shop last week?" | `--type done --project 'shop' --when last-week` |
| "What replies am I waiting for?" | `--type waiting --open` |
| "What is due within three days?" | `--due-within 3`; it shows what is overdue too |
| "Why did we choose seven days?" | `'seven days' --type decision`; a decision that was replaced is no longer the reason |
| "What did we learn on shop?" | `--type lesson --project 'shop'`; without `--type lesson` no lesson is shown |

- Cite file and line for each thing and keep the marks. `tool-checked` says that the log says so, not that it is true.
- When it names lines that are not in the index yet, run `index` and `gye build` as above and ask again.
- No row: say that the log holds nothing on it. Do not fill the gap from memory or from git.
- Before you change code, ask once what was learned about those files: `gye log lessons --files <file>[,<file>]`.
- The log is private: never carry its text into a commit, a message to others or another knowledge base. One lesson may go into another wiki with `gye log share '<id>' --to '<wiki>'`: it asks nobody when that wiki is private and the user's own and the lesson names no folder or server. Exit code 4: show the user the command to run in their own terminal window; never answer for them.
- A clone that a listed wiki reads already is added without a question: `gye log repos add '<folder>'`. Run it too when an answer says `NOT compared` and prints it. Exit code 4: as above.
- When one of these two is refused, a person has to say yes: show the user the command.

## Report

`gye log report --day YYYY-MM-DD`, or `--week this` or `--week last`, shows the lines by project. That table is often enough.

When the user wants it as a text:

1. Write it into a file outside every repository. Each line names the `log.<date>.<id>` it rests on, and says unconfirmed where the row does.
2. Run the same command with `--check '<file>'` added. Show the text only after exit 0; on exit 1 mend the lines it names.
3. The check does not see whether a sentence means what its line says: compare them yourself.
