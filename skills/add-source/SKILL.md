---
name: add-source
description: Make, split or move a wiki, add a repo or document. "위키 만들어 줘", "이 부분만 나눠 줘", "add this repo".
---

**`anc` below is short for `sh "<folder of this SKILL.md>/../../scripts/anc"`**, on Windows for `& "<folder of this SKILL.md>\..\..\scripts\anc.cmd"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`anc peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `anc` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `anc NAME` (for `scripts/anc.py VERB`, `anc VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of AnchorWiki) by hand. What a message leaves to a person, above all `anc trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# add-source

Not linked = not stored. An item you write gets a relation, everyday words and one question: see skill `record`; a line of `anc record many --file <file> --kb <dir>` takes `"say"`, `"ask"` and `"alone"`.

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

0. No knowledge base yet? Look first: `anc peers list`, and `kb/kb.toml` in the folder of the project. There is one for this project: use it, make no second.
   - Otherwise ask ONCE, all in one message, with a proposal for each: what goes in (code, documents, tickets, screens); one wiki per project (`<project>/kb`, committed with the code) or one for several repositories (one user: `~/anchorwiki/<name>`; a team: a folder of the team's git repository); its name; and that it is private. Before making anything, say what will be made and where. "This project": propose the first. Several repositories: the second. Which fits when: `docs/guide/one-wiki-or-many.md`.
   - For `~/anchorwiki/<name>`, first `git init -b main <dir>`, so that changes are kept, and give each source as a full path. Write the home folder out in every command: `~` inside quotes is not expanded.
   - After the yes: `anc init --pack <pack> --name <name> --visibility private --kb <dir>`. Code: `code-repo`. Rules and regulations: `policy-docs`. For the others `anc init --pack '?'` shows the list. More than one kind: the first with `anc init`, each further one with `anc pack add packs/<pack> --kb <dir>`. Then put it on the list, so that a later session finds it: `anc peers add <dir>`, never with `--trust`.
   - `public` is never chosen by you: when the user wants it, show them the command for their own terminal. Never run `anc trust`; its message goes to the user.
   - A wiki that exists is to go into the repository or out of it: `anc move_wiki --kb <dir> --to <new dir>` shows what happens; add `--apply` after the user's yes, then `anc peers add <new dir>` so that the name points there, and `anc update --kb <new dir>`. Never delete the old one.
   - A part is to become a wiki of its own: `anc split --type <t> --out <file> --kb <dir>` (or `--row`). The user reads and corrects the file, never you; after their yes run the printed `--apply`. A public one they make themselves in a terminal.
1. Register the source: `anc add_source '<name>' '<location>' --kind <kind> [--branch main] --kb <dir>`. A folder as `<location>` is seen from `<dir>`, not from where you are: the project around `<project>/kb` is `..`, a repository beside `../<name>-wiki/kb` is `../../<repo>`. A registered source whose folder is another one now: the same command with `--move`, after the user said so.
   - Only what the user says, never guessed from a branch name: the branch that runs `--running-branch <name>`, a service that has ended `--ended <YYYY-MM-DD>`. For a registered source give the same command again with them. With the running branch written, an answer marks the lines of code that this branch does not have yet, as this clone last fetched it (`git fetch` in the clone renews that).

   When it prints `note: ... Their tables are NOT read until the schema is named`, tell the user, ask in one question for the schema and for MySQL or PostgreSQL, and run the printed command with both, before step 2. Propose a value only from a committed file that you may read, and name that file. Never open `.env` files or other files with passwords for it. The user does not know: leave it, and say that tables are missing.
   A document that you wrote for the wiki: commit exactly that one file (`git add -- '<file>'`, then `git commit -s -m '<what it says>' -- '<file>'`), nothing else that lies changed or staged, then run `anc update`, because only committed content is read and AnchorWiki never commits a file of the user.
2. Read it: `anc update --kb <dir>`. In git the SQL files keep of a passage its place, hash and summary; its text is read from the original, so whoever shares the wiki needs the source too. Code that a web, Java or PHP project holds gets a map, which needs its language servers; `anc install <name>` shows source and size, and `--yes` needs the user's word. `--no-map` leaves the map out.

   A `refused <source>:<file>:<line>` line on stdout means that content was left out of the KB: tell the user each such line, whatever the exit code, and do not edit the source to get it through. The rest is stored. Pass on every other line under `NOT UP TO DATE` too.

3. For a code repository that calls or serves HTTP APIs, continue with the `map` skill to see what it connects to.
4. On a brand-new KB, `anc update` prints `NOT YET` for each check that has nothing to look at so far, with the next step, and ends with 0: nothing was checked there, so do not call it passed. `anc check` says the same. Before the first `anc update` it ends with 1 and `empty input`. `FAIL C3_inputs_present` with `chunks=0 from <source>` or `nodes=0 from <source>` in `anc update` is not: nothing in that source could be read. Look at its folder and its `--kind`, and tell the user.
5. Keywords: when `anc update` or `anc map` printed a `words:` line, do one run of the keyword way of `build-terms` without asking, once in a conversation, and tell the user in one sentence what was added. Words of a single row are for a row that a question has missed.
6. A `to read:` line of `anc update`: go on without asking. Tell the user how many documents a light model reads, and that "stop" ends it: what is recorded stays. `anc read_documents --next --kb <dir>`; give each file to a `kb-part-reader` of its own (its path, nothing else), put all lines they return into one file outside the KB and run the printed command. Correct `refused` lines once. Repeat until none waits or the same come back. Then say: read, items, nothing found, refused; items stay `미확인` until `review`.
7. Try it: one question of the user, or one on a name that was just read, with the `ask` skill. The wiki is ready when that gives a cited row.
8. A knowledge base of another tool: `anc import_items FILE --kb <dir>`, `--apply` after the user's yes, `--with-reviews` never. Format: `docs/guide/import-items.md`.
