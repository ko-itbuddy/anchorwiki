# Catch up after changes

When code or documents change, bring the knowledge base up to date again. Only what changed is read again.

## If you ask before it is updated

If you only ask questions, you do not have to run the commands under "Update" below. Before answering, `answer.py` compares the latest content of the remote repository with the records.

- **If lines have only shifted,** it answers with the new line numbers.
- **If the content has changed,** it takes that evidence out of the table and shows both the content at the time of recording and the content now under "4b. 바뀐 원본" (changed originals), omitting the current text and naming only the file, line and kind when unallowed new personal data is present.
- **If the original cannot be opened,** it does not call it changed. It shows the evidence with the reason under "4d. 확인하지 못한 원본" (could not be checked). A folder on a drive that is not connected is one example.

Newly added functions and links appear only after the person who maintains the knowledge base updates it as below. If a recently built feature does not show up, ask that person to update it.

## Update

Several people can do this, each on their own. If Git stops with a conflict when you merge, [one command joins the rows one by one](#when-the-merge-button-reports-a-conflict).

Tell the agent "Bring the KB up to date. The KB folder is ../team-wiki/kb.", or run the commands yourself.

```bash
uv run scripts/update.py --kb ../team-wiki/kb
```

It looks for new commits, reads the documents, draws the map, prepares the search and runs the checks, and prints one line per step. Drawing the map again needs the language servers. To leave the map as it is, add `--no-map`. When `keyword-chooser.toml` enables `use = "jev"` or `auto_cli` (`codex` or `agy`), waiting words also continue automatically into classification (and with `auto_cli`, independent review).

At the end it shows how much is left for a person or an AI. When everything is fine the exit code is 0. A new knowledge base can show `NOT YET`: nothing was recorded or reviewed yet, so that check had nothing to look at. The exit code is still 0, and the next step is shown beside it. If `FAIL C3_inputs_present` names a source after `chunks=0 from` or `nodes=0 from`, nothing in that source could be read. Check its folder and the kind you registered it as.

If a repository or file cannot be read, the rest is still updated. What could not be read is listed under `NOT UP TO DATE`, one line each with the reason, and keeps what was stored before. Solve the reason and run the same command again. If it stops with `STOPPED at`, the files of the knowledge base itself have a problem, and running it again does not help. Show the `FAIL` line above it to your agent and ask it to find the cause.

When an original cited as evidence changes, a confirmed answer drops to `미확인` (unverified). The same goes for answers a person confirmed. Hand it to the AI again with the words in [Fill the gaps](fill-gaps.md), and leave the person's confirmation again too.

Add `--auto-commit` to `update.py` to commit document changes in local source folders where auto-commit is enabled before updating.

## Turn the rules and decisions in documents into items

When an update ends with a line `to read: ... document(s) ...`, there are documents that nobody has read for their meaning yet. Tell the AI to go on: a light model reads them part by part and writes each rule, duty and decision down as an item of one sentence. The text is not copied; the item points to the passage it rests on.

- A document is read once, and again only when its passages change. The wiki remembers it, so a teammate does not have the same document read again.
- Say "stop" at any time. The items written so far stay, and the other documents are read next time.
- A new item is `미확인` (unverified). It becomes a confirmed fact when another AI or a person has reviewed it.
- `uv run scripts/read_documents.py --kb ../team-wiki/kb` says how many are left. To have one read again, add `--document '<source>:<path>'`.

## Delete something wrong, and bring it back

Ask the agent in your own words.

```text
The deposit of 30,000 won was a mistake. Please remove it.
Bring back what I just deleted.
Who deleted this, and when?
```

- **Nothing is deleted at once.** The agent first shows what goes with it and deletes only after you agree. It also asks for the reason, which is kept with the deletion.
- **If things have changed, there is no need to delete.** When there is a new decision, ask the agent to write down the new one. The old one stays, marked as replaced.
- **What you bring back is unverified again.** It has to be reviewed anew, even if it was confirmed before.
- **The original document or code stays as it is.** If the document itself is wrong, correct it and then follow "Update" above.
- **The deleted text stays in the Git history and in the copies your teammates have.** If you wrote down a password or a token, deleting is not enough. Make that value invalid first.

A deletion reaches the others only when you share it, as described below. To do it with commands, see [the reference][reference-행을-지우고-되살리기] (Korean).

## Check that the usual questions are still answered

The more you record, the more rows share the same words, and an answer that used to come first can be pushed down. Write your usual questions and the rows they should find into a file, and one command checks them. To try it on the shop example that comes along, save this as `eval.try.json`.

```json
{
  "floor": {"first5": 2},
  "questions": [
    {"question": "where is apply_coupon?", "expected": ["fn.shop-code/coupons.py::apply_coupon"]},
    {"question": "where is cancel_order?", "expected": ["fn.shop-code/orders.py::cancel_order"]}
  ]
}
```

```bash
uv run scripts/build.py --kb examples/shop/kb
uv run scripts/eval.py --kb examples/shop/kb --eval eval.try.json
```

`expected` holds the ids of the rows to find (the second column of the evidence table in an answer). `"first5": 2` means that at least 2 questions must find their row within the first 5; `first` is place 1 and `first20` is within 20. A pass prints a line that starts with `ok eval` and the exit code is 0.

To see a failure, change `floor` to `{"first": 2}` and the `expected` of the first question to `["fn.shop-code/coupons.py::get_coupon_discount"]`, then run it again. The exit code is 1 and these lines appear.

```text
FAIL eval eval.try.json is below its floor: first 1 < 2
FAIL eval eval.try.json: "where is apply_coupon?" expected fn.shop-code/coupons.py::get_coupon_discount, now place 3 (needed 1)
```

The row is in place 3 and has to be in place 1. A row that is not within the first 20 is shown as `not among the first 20`. There are two ways to fix it.

- If the row you wrote down is the right answer, give it words. Tell the agent the question and the id and ask it to add words so that the question finds that row. New words count for the ranking only after they pass a review.
- If the answer has changed and another row is right now, correct `expected` in the file.

For your own knowledge base the question file is `eval.json` beside the KB folder (`../team-wiki/eval.json`). Run it before you commit, and fix things first if the exit code is not 0. We install nothing that runs it for you.

```bash
uv run scripts/eval.py --kb ../team-wiki/kb
```

## Share with the team

```bash
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "Update the team wiki"
git -C ../team-wiki push
```

Now team members only need to get it with `git -C ../team-wiki pull` and can ask right away.

### Auto-pull new commits (opt-in)

Off by default. When turned on, read and update commands check a behind team wiki repository and fast-forward validated commits automatically.

```bash
uv run scripts/fetch.py --auto-pull on --kb ../team-wiki/kb
uv run scripts/fetch.py --auto-pull status --kb ../team-wiki/kb
uv run scripts/fetch.py --auto-pull off --kb ../team-wiki/kb
```

- The switch lives only in this computer's settings folder (`auto-pull.toml`), never in `kb.toml` or Git. Turning it `on` requires a human terminal.
- Runs only when on a branch (not detached HEAD), the working tree is clean, and there are no unpushed commits or in-progress Git operations (merge/rebase, etc.).
- Accepts only commits that change the wiki's row files (`dumps/**/*.sql`) and `questions.jsonl`, all of them regular files. Changes to `kb.toml`, packs, links or any other file, or removing `dumps/`, are skipped with a notice to pull manually.
- Where the new rows name a source that you have not accepted, no source is read and the command ends with exit code `4`. The rows are already here by then.
- Builds SQLite end-to-end in a temporary folder before fast-forwarding, so an unbuildable wiki is never pulled. When it updates, it prints a one-line notice.

For periodic synchronization, use the scheduler recipe printed by `sync.py schedule`. On Windows it prints Task Scheduler commands (`schtasks`) for PowerShell.

### When the merge button reports a conflict

If the merge button of GitHub or a similar service reports a conflict in `deleted_row.sql`, `row_time.sql`, `note.sql` or `review.sql`, merge on your own computer. Git on your computer keeps both sides of these files.

```bash
git -C ../team-wiki fetch origin
git -C ../team-wiki switch <your branch>
git -C ../team-wiki merge origin/main
uv run scripts/update.py --kb ../team-wiki/kb
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "Update after the merge"
git -C ../team-wiki push
```

`update.py` puts lines back in order that the merge has mixed, and runs the checks. If no file has changed, leave out the commit. After the push the merge button works again.

If the third command stops with `CONFLICT`, do not repair the files by hand but run `migrate.py --merge`. The first command only shows the result; the one with `--apply` writes the files and runs the checks.
It joins by itself what one side changed, what both changed alike, and what one side deleted while the other left it alone.
A row that both changed differently is shown with both versions. In the command that it prints, choose `ours` (your branch) or `theirs` (the branch that comes in) for each row and run it again. The row is taken whole, with its evidence, and the reviews of both sides stay. Until all are chosen, nothing is written.

```bash
uv run scripts/migrate.py --merge --kb ../team-wiki/kb
uv run scripts/migrate.py --merge --apply --kb ../team-wiki/kb
git -C ../team-wiki add -A
git -C ../team-wiki commit --no-edit
git -C ../team-wiki push
```

If something was written into the wiki while the merge was open, the command writes nothing and names those rows. It also says how to keep them.

**Do not pick one side in the web editor.** The record of what the other person deleted would be gone without a trace: `restore.py` could no longer bring it back, and nobody could see who deleted it and why. The dates would be lost too.

## Local cache and source checks

Use `gye cache stats` to inspect cache usage and `gye cache prune` to clear entries. C8 warns when evidence exists only in a local commit. Use `gye answer --sync manual --offline` for previously fetched evidence, then run `gye check` when the originals are reachable.

## Move a knowledge base of an older format

A knowledge base of an older format has to move once. Every command says so and changes nothing until it has moved. Older versions of Gungye Wiki do not open the moved one, so everyone in the team updates first. Then one person runs these in a terminal.

A knowledge base of the format `sqldump-4` can be read and written without a move. Its files hold text copied from your originals, though, so `update.py` and `check.py` say in one line how to move it. Begin below at `migrate.py`.

```bash
printf '.state/\nkb.db\nkb.db-*\n' >> ../team-wiki/kb/.gitignore
git -C ../team-wiki/kb rm -r --cached --ignore-unmatch .state kb.db 'kb.db-*'
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "Keep the files of one computer out of git"
uv run scripts/migrate.py --format --kb ../team-wiki/kb
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "Move the knowledge base to the new format"
```

- **The first four lines take the files that each computer makes for itself out of Git.** These are the search file `kb.db` and the folder `.state`. The files stay on the computer. If they are out already, the fourth line can say that there is nothing to commit: go on with the next one.
- **Nothing is lost.** `migrate.py` copies the old files to `kb/.state/backup/`, reads every line, gives every row a number of its own and compares the new files with the old ones before it exchanges them. Its last line says `all N rows moved`.
- **The new files hold no text copied from your originals.** The command puts these texts into the database of this computer, reads each one again from its original and compares it with the old one. If one does not come back equal it stops and shows how many are missing, by source and file. Put the original back and run it again, or add `--without-text-of <source>` to move without them: they stay in the database and the backup of this computer then, and other computers do not get them. The old text is still in the Git history, which Gungye Wiki does not change.
- **When it stops, nothing is exchanged.** It says what stands in the way: a line that cannot be read, a file in `dumps/` that it does not know, or a backup that Git would take in (add the line `.state/` to `.gitignore`). Put that right and run the same command again.
- **A run that was broken off** needs no cleaning up: run the same command again.
- **From before version 0.2.0**, it is moved twice: first with Gungye Wiki 0.5.0, `uv run --extra map scripts/migrate.py --ids --apply --kb ../team-wiki/kb`, then with this version and the `--format` command above.
- **A knowledge base outside Git** has nothing to commit: leave out the `git` lines. `--format` keeps the old files in `kb/.state/backup/`, and a copy of the whole knowledge base folder made before the move is enough as a second safety.
- **With a pack of your own**, a line that begins with `note:` names the types and relations that this version can draw and your pack lacks, with the lines to copy. The knowledge base works without them.

### From 0.8.x to 0.9.0 (moving is optional)

> This section applies when upgrading from `0.8.x` to `0.9.0` or any `0.9.x` (`0.9.1+`). On an unmigrated `sqldump-5` wiki, `gye query` and `gye answer` work right away, whereas read-only `gye check` exits `1` on `C4_store_fresh` until you run `gye build --kb <dir>` (`uv run scripts/build.py --kb <dir>`) once to refresh the local SQLite store schema.

A wiki made with 0.8.x (`sqldump-5`) is read and written by 0.9.0 as it is, and 0.8.3 still reads it after 0.9.0 has written to it. A wiki made new by 0.9.0 has the new storage format `sqldump-6`. It does not pack the values that differ by type, the place and the original's marks of evidence and passages, or the settings of a source into one JSON column, but writes them to files of side tables.

**0.8.3 does not open a moved wiki, or one made new by 0.9.0.** It says `unknown codec adapter: 'sqldump-6'` and ends with `1`. When everybody who shares the wiki has updated Gungye Wiki, one person runs this, with nothing left uncommitted.

```bash
git -C ../team-wiki pull
uv run scripts/migrate.py --format --kb ../team-wiki/kb
uv run scripts/check.py --kb ../team-wiki/kb
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "Move the wiki to sqldump-6"
git -C ../team-wiki push
```

- **`migrate.py`** moves `sqldump-2` up to `sqldump-5` with this one command and ends with the search database built. Its last line is `all N rows moved`. The old files stay in the folder under `kb/.state/backup/` whose name ends in the old format (`-sqldump-5` and the like). Delete it when all is well: text that is removed from the wiki later stays in it.
- **A copy `kb.db-legacy-...` is made** only when the old database holds something that cannot be told from the files, or a text that was not taken over, and you are told then. Delete it when nothing is missing. With more than three copies `check.py` names their number and size. If you use 0.8.3 in turn with it, each build of 0.8.3 makes a copy.
- **For a wiki that you do not move,** run `build.py` once after updating to 0.9.0, too. The new version keeps the text of the passages that this computer had, and `build.py` reads what is still missing from the originals.
- **If you use 0.8.3 and 0.9.0 in turn on a wiki that was not moved,** run `build.py` once after each switch before `check.py` passes. Questions work either way.
- **Update every copy of Gungye Wiki on a computer together,** such as a clone and a plugin. With a private wiki of the new format on your list (moved, or made by 0.9.0, the work log too), 0.8.3 stops `add_source.py`, `update.py` and `check.py` of a public wiki with exit code `1`.
- **Everyone else** updates Gungye Wiki, runs `git -C ../team-wiki pull` and then `build.py` once.
- **On Windows** the git that Gungye Wiki starts is given `core.longpaths=true`. If a `git` that you run yourself says that a file name is too long, turn on `git config --global core.longpaths true`.
- **A script of yours that reads `kb.db`, and a `SELECT` of `--global-sql`,** cannot read the column `attrs_json`. The columns `locator_json`, `anchor_json` and `settings_json` are not in the database either. This holds for a wiki that was not moved, too.

### From 0.9.5 to 0.10.0

> [!IMPORTANT]
> Upgrade everyone and every automation that reads a shared wiki to 0.10.0 or later before running `gye update` with the new version. If 0.10.1 writes a new kind of data, such as a SQL stored procedure, build, check, answer, and update can fail with exit code 1 in 0.9.5.

You can keep using the existing KB format. Before your first `gye check` in the new version, rebuild the local search database once. After copying any settings, build and check by KB name or folder path.

```sh
old="$HOME/.config/anchorwiki"
new="$HOME/.config/gungye-wiki"
install -d -m 700 "$new"
for name in knowledge-bases.toml trusted-folders.txt; do
  if [ -f "$old/$name" ]; then
    if [ -e "$new/$name" ]; then
      printf 'Already exists; compare before merging: %s\n' "$new/$name"
    else
      cp "$old/$name" "$new/$name"
    fi
  fi
  if [ -f "$new/$name" ]; then chmod 600 "$new/$name"; fi
done
gye build --kb <name or path>
gye check --kb <name or path>
```

Missing files are skipped. If a file with the same name already exists in the new folder, do not overwrite it; compare the files and merge the settings you want to keep. The default `gye self uninstall` removes the new program, `gye` command, and AI integrations. It keeps the old program at `~/.local/share/anchorwiki/program/`, the old settings at `~/.config/anchorwiki/`, and the new settings at `~/.config/gungye-wiki/`. Check the copied settings and decide which files to keep. Keep the old program until you have migrated and verified the push check in each wiki.

- **Git push checks.** Version 0.10.0 does not automatically replace the hook installed by 0.9.5. If a wiki reports `WARN push check`, inspect its hook first. Preserve custom changes and integrations with other tools when updating a shared hook.
- **Work log.** Before your first `gye log add`, find the actual wiki folder with the existing `kb.toml` and run `gye log init --kb <existing wiki folder> --as-default` in a terminal. If the log is below the old default directory `~/anchorwiki/work`, use the subfolder. Version 0.10.1 can miss a log in a subfolder and create a new one. Check the connection even if you copied the settings. If a new log already exists, keep both directories and decide where to record new entries. See the [work log guide](work-log.md#getting-started).
- **Language servers and parsers.** The language server directory and receipt name changed. Reinstall each server you need with `gye install NAME --yes` before running `gye map`. If a corporate proxy causes a TLS certificate error during parser installation, retry with `gye install parsers --yes --system-certificates`.
- **Shared wikis.** Before disabling `[dumps] store_doc_passages` in an existing document wiki’s `kb.toml`, upgrade every reader first. Then have one person change the setting, run `gye update`, and commit both changes together. Version 0.9.5 can return zero document facts with exit code 0 in this mode.

### What changes in 0.10.1

- On a shared wiki, wait until all users and reader automation have upgraded before this step. Run `gye update --kb <name or path>` for each existing wiki. It replaces an unmodified push hook installed by 0.9.5 and preserves calls from other tools' hooks to the existing helper. Check with `gye push_check --status --kb <name or path>`. If you customized the hook, reconnect the check while keeping your changes.
- If no default is registered and the old default directory itself contains `kb.toml`, `gye log add` and `gye log learn` stop with exit code 4 and print the command to register it.
- If the parser download fails, the error includes a retry command for TLS certificate errors behind a corporate proxy.

### Connecting a custom push hook in 0.10.2

`gye check` and `gye doctor` show how to connect the check. Run `gye push_check --on --kb <name or path>` to install the local companion file. If the hook still needs the connection, the command prints the line to put immediately after the first line of the shell hook. On a fresh clone whose hook already contains that line, installing the companion file is enough. Verify with `gye push_check --status --kb <name or path>`.

### Work log behavior in 0.10.3

When no default log is registered, `gye log add` and `gye log learn` look for `kb.toml` in the old folder `~/anchorwiki/work` and the folders below it before making a new log (folders whose names start with `.` are skipped). If any is found, they write nothing, stop with exit code 4, and show a command to connect each wiki. Run the command of the log you want to go on with in a terminal, and its entries are found again. No log is chosen or moved for you. To start a new log and leave the old one, run `gye log init`. Versions up to 0.10.2 made a new log when the old one was only in a subfolder.

### Stopping before what an older version cannot read, in 0.10.3

When a wiki has a remote repository and a command would store its first record of a kind that 0.9.5 cannot read (a SQL stored procedure, for one), the command stops with exit code 1. `gye pack add` of a pack that 0.9.5 does not have (marketing, roblox-project, unity-project) stops too, before it writes anything. A stopped `gye update` puts the wiki back as it found it. If another command stored rows meanwhile, it puts nothing back and says so. A command such as `gye map`, which stores in several steps, can leave what it stored before, all of it readable by the older version.

Update every computer and automation that reads the wiki to 0.10.0 or later, then run the same command again with `--readers-updated`. A wiki that holds such a record is not asked about again. A wiki without a remote is not stopped.

### Several wikis at once

This moves the wikis on your list in one go. The first command only shows for each wiki its format, whether it can move, and what stops it.

```bash
uv run scripts/migrate.py --format --all
uv run scripts/migrate.py --format --all --apply
```

- Each wiki gets a backup, the move, a new search database and a check, in this order. One that fails is put back as it was, and the next one follows. A check that failed before the move does not count. For a wiki of 0.5.0 or older the originals may have to be read again: its line then names the `update.py` command to run.
- A wiki with changes in `dumps/` or `kb.toml` that are not committed does not move. Commit them first.
- **A wiki that others may share moves only when you name it.** Once the moved one is pushed, nobody with 0.8.3 or older can read it. That is any wiki whose repository has a remote, or whose `kb.toml` says `team`. The same holds for a wiki that git does not keep. Add `--also <name>` to move it.
- Nothing is committed or pushed. In the end there is one line for each wiki with the result, the place of the backup and the command that goes back.
- When it was broken off, run the same command again. A wiki that has moved is left alone.
- The exit code is 1 while a wiki on the list has not the new format.

### Go back to the state before the move

```bash
uv run scripts/migrate.py --back --kb ../team-wiki/kb
uv run scripts/migrate.py --back --kb ../team-wiki/kb --apply
```

- This puts `dumps/` and `kb.toml` of the backup in their old place, byte for byte. `--all` instead of `--kb` does it for every wiki on your list. The search database of the new version gets the name `kb.db-legacy-...`. Then run `update.py` with the version you had. If the move was committed, commit `dumps/` and `kb.toml` again.
- The backup does not hold what was written into the wiki after the move. When there is such a thing, the command stops and says so. To go back all the same, add `--without-later-rows <name>`: the state of now gets a backup of its own.

### From 0.5.0 to 0.8.0

From 0.9.0 a wiki of 0.2.0 to 0.5.0 is moved by one command too, with the [steps above](#from-08x-to-090-moving-is-optional). In place of `check.py`, run `uv run --extra map --extra ddl scripts/update.py --kb ../team-wiki/kb`, which reads the originals again. Before that `check.py` may fail with `C8_evidence_servable`.

### When updating Gungye Wiki stops

If `git pull` fails in the folder of Gungye Wiki, your clone may be on a branch such as `release/0.8.0`, which was used to make one version. That branch is deleted when the version is published. In the folder of Gungye Wiki run the lines below, one after the other. From then on `git pull` is enough.

```bash
git remote set-branches origin "*"
git fetch origin
git checkout main
git pull
```

Where a security program of your company inspects internet traffic, `migrate.py`, which you run after `git pull`, may end with `invalid peer certificate`: the packages it needs could not be fetched. In the folder of Gungye Wiki run `sh scripts/gye install parsers --yes --system-certificates` once. On Windows it is `scripts\gye.cmd install parsers --yes --system-certificates`. For this one download it uses the certificates that your computer trusts. It fetches from `pypi.org` and `files.pythonhosted.org`, also when your computer is set to a package server of your company.

### Scripts of your own

A script that imports the Python code of Gungye Wiki has to be changed for 0.8.0. Everything is now stored through SQLite, so `codec.read` and `codec.write` are gone. Without the change you see `'SqlDumpCodec' object has no attribute 'read'`.

| 0.5.0 | From 0.8.0 |
|---|---|
| `rows = codec.read(dump_dir)` | `rows, mark = look.everything(), look.mark()` inside `with codec.look(dump_dir) as look:` |
| `codec.write(dump_dir, rows)` | `unit.become(rows, of=mark)` and then `unit.keep(Why(whole=True))`, inside `with codec.change(dump_dir) as unit:` |

`mark` is the state that you read. When somebody changed the wiki between your reading and your writing, you get `ChangedMeanwhile` and nothing is stored. Read again from the start then.

Reading and changing only the rows you need is faster than reading and writing all of them. This script counts the rules and changes one row.

```python
import sys

sys.path.insert(0, "/work/gungye-wiki")  # the folder of Gungye Wiki
from gungye_wiki.ports.rows import Why
from scripts._wiring import load_kb_context

ctx = load_kb_context("../team-wiki/kb")
dump_dir = str(ctx.dump_dir)

with ctx.codec.look(dump_dir) as look:  # read
    print(len(look.find("node", type="policy_rule")))

with ctx.codec.change(dump_dir) as unit:  # change
    row = unit.get("node", ("rule.free_shipping",))
    unit.put("node", [{**row, "summary": "Orders over 50,000 won ship free."}])
    refused = unit.keep(Why(whole=True))

for one in refused:  # when a row was refused, nothing was stored
    print(one)
sys.exit(1 if refused else 0)
```

- **To run it**, use the packages of Gungye Wiki too: `uv run --project /work/gungye-wiki python my_script.py`.
- **Always look at what `keep` returns.** If it is not empty, some rows were refused. With `Why(whole=True)` one refused row means that nothing is stored.
- **After it has stored something**, run `build.py` and `check.py`.
- **A script may use** `load_kb_context`, `codec.look` and `codec.change`, inside them `get`, `find`, `everything`, `mark`, `put`, `take`, `become` and `keep`, and `Why`. When a version changes one of these, this guide says how to change your script. Anything else may change without notice.

## Common messages

| Message | Meaning |
|---|---|
| `... 커밋 안 한 ... 빠졌습니다` · `커밋 안 된 파일 N개는 빠졌습니다` · `커밋했지만 push 안 한 파일 N개는 빠졌습니다` | Only committed content is read (with a remote, only what is pushed). The names and the count take only files of a kind that the source reads. Commit, push if there is a remote, then update again. |
| `추적 안 함` | The folder is not in git. It is read, but changes and deletions are not followed. |
| Exit code `4` | A remote repository could not be checked. Check the connection and run again. |
| `git was not started` · `names places outside its own repository` | Settings or a folder that this computer has not accepted yet. See [Folders opened for the first time][reference-처음-여는-폴더와-받은-kb] (Korean). |
| `unknown codec adapter: 'sqldump-6'` | The Gungye Wiki of this computer is older than 0.9.0. Update it. |
| `FAIL C4_store_fresh` (right after `0.8.x → 0.9.x`) | The local `kb.db` of an unmigrated `sqldump-5` wiki still has the older schema. Run `gye build --kb <dir>` (`uv run scripts/build.py --kb <dir>`) once before running `gye check`. |
| `KB repository is behind` | The team repository has newer knowledge. Get it first with `git -C ../team-wiki pull`. (Or enable `dumps/`-only fast-forward updates with `fetch.py --auto-pull on`.) |

Next: [Read the marks on an answer](badges.md)

[reference-행을-지우고-되살리기]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#행을-지우고-되살리기
[reference-처음-여는-폴더와-받은-kb]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#처음-여는-폴더와-받은-kb
