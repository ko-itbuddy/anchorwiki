---
name: log
description: Work log: done, put off, lessons. "오늘 한 일 적어 둬", "지난주에 뭐 했지?", "what did I do?".
---

**First look whether the working folder has `scripts/answer.py`.** If not, do nothing else and ask nothing else. Tell the person in one sentence, in their language: the plugin does not work alone, it needs a clone of https://github.com/ko-itbuddy/anchorwiki, and the agent has to be started in that folder. Do not search other folders for the scripts and do not clone it yourself.

# log

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

The work log is the user's private knowledge base of what they did, decided, put off, wait for and learned, one line each. You add lines and ask. Making the log (`log.py init`), confirming a line (`log.py confirm`) and changing the file of a day are for the user: show the command and let them run it in their own terminal window.

`@work` below is the name that the log has unless the user chose another one; `uv run scripts/peers.py list` shows it.

## Write down

1. Draft one line for each thing, from what the user said or what happened in this session. Do not make up a result, a reason, a day or a person: leave out what you do not know. Passwords and tokens stay out.
2. Show the lines and add them after a yes. What the user dictated needs no second yes.
   ```bash
   uv run scripts/log.py add <type> '[<project>] <text> (<key>: <value>)' '[<project>] <next line>'
   ```
   | Type | For | Useful keys |
   |---|---|---|
   | `done` | what was done | `result`, `ticket`, `ends: ^<id>` when it finishes a `todo` or `waiting` line |
   | `decision` | what was decided | `why`, `decided_by`, `rejected`, `replaces: ^<id>` |
   | `todo` | what was put off | `due: YYYY-MM-DD` |
   | `waiting` | a question without an answer | `whom`, `default` (what holds until then) |
   | `lesson` | `<what happened> -> <what to do next time>`, both sides | `when` (where it applies), `from: ^<id>` |

   Another day than today: `--day YYYY-MM-DD`. The program marks your lines `by: agent`; never write `by: person`.
3. `uv run scripts/log.py index`, then `uv run scripts/build.py --kb @work`. Exit 5: some lines were left out; tell the user each one with its reason.
4. Say that the lines stay `미확인` until the user confirms them, and give the command with the ids that `add` printed: `uv run scripts/log.py confirm <id> <id>`.

Exit 4 means that a person has to do something first, such as `init`: pass on the message with its command.

## Ask

`uv run scripts/answer.py --kb @work` with:

| Asked | Options |
|---|---|
| "지난주에 shop에서 뭐 했지?" | `--type done --where 'done_on >= last-week' --where 'done_on <= last-week' --where 'project = shop'` |
| "어제 뭐 했지?" | `--type done --where 'done_on = yesterday'` |
| "답 기다리는 거 뭐 있어?" | `--type waiting --where 'status = open'` |
| "사흘 안에 끝낼 거 있어?" | `--type todo --where 'status = open' --where 'due <= YYYY-MM-DD'` |
| "왜 7일로 했지?" | `--type decision '7일'`; a decision that was replaced is no longer the reason |
| "환불에서 배운 거 있어?" | `--type lesson '환불'` |

- Work out a day that lies ahead and write it in full: `3d` means three days ago.
- Cite file and line for each thing and keep the marks. `tool-checked` says that the log says so, not that it is true.
- No row: say that the log holds nothing on it. Do not fill the gap from memory or from git.
- Before you begin a larger piece of work in a project, ask once for its lessons: `--type lesson --where 'project = <project>'`.
- The log is private: never carry its text into another knowledge base, a commit or a message to others unless the user says so for that text.
