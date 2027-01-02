# Start a team knowledge base

Make a knowledge base for the team to share, add one document to it and ask a question. The knowledge base is stored in one of the team's Git repositories.

## Join an existing team knowledge base

If your team already has a knowledge base, do only what is below and skip the sections after it. If setting it up yourself is hard, ask a developer on your team, including for installing the AI agent.

1. Install [Git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/).
2. Clone `gungye-wiki` and `team-wiki` side by side in one folder. Skip what you already have. Get the team repository address from your team.

   ```bash
   git clone https://github.com/ko-itbuddy/gungye-wiki.git
   git clone <team repository address> team-wiki
   ```

3. Also clone every code repository registered in the knowledge base. They must sit in the same relative positions as for the person who built the knowledge base, so ask your team about the folder layout. If a repository is missing, `answer.py` still answers from what the knowledge base has stored. The text of passages is read from the repositories, so without one it is not searched, and the answer says so. It names the repository that is not on this computer and the place where it belongs. Nobody checked then whether the original has changed since.
4. [Ask your question](ask.md) from the `gungye-wiki` folder. Open your AI agent in this folder too. If you [installed the plugin][reference-플러그인으로-설치하기] (Korean), any folder will do. The first time it can stop with `names places outside its own repository`. It asks once per computer whether the knowledge base may read the code repositories beside it. Check that the folders in the message are the repositories you cloned in step 3, then run `uv run scripts/trust.py --kb ../team-wiki/kb` yourself in a terminal window. It shows each folder and asks yes or no. Then ask your question again. Your agent does not answer for you.
5. You need neither `build.py` nor a language server. Get new knowledge with `git -C ../team-wiki pull`, and new versions of Gungye Wiki with `git pull`. Upgrade versions together as a team. If there is something to do after upgrading, it is written in the [changelog](https://github.com/ko-itbuddy/gungye-wiki/blob/main/CHANGELOG.md).

## 1. Make the repository and the knowledge base

From here on, this is for the person making a new knowledge base. Start after cloning `gungye-wiki` as described in the [README](../../i18n/README.en.md#try-it-in-5-minutes). Run every command in the `gungye-wiki` folder and open your AI agent there too.

Create a new `team-wiki` repository next to `gungye-wiki` and put the knowledge base inside it.

```bash
git init -b main ../team-wiki
uv run scripts/init.py --pack packs/code-repo --kb ../team-wiki/kb
```

`packs/code-repo` is the basic template for handling code and documents together.

### One per repository, or one for several

- **One per repository:** when the questions are about the code and documents of one repository, keep the knowledge base inside it.
- **One for several:** when questions cross repositories, such as a screen and its server, keep a wiki repository of its own beside them.

Inside a repository:

```bash
uv run scripts/init.py --pack code-repo --name <name> --visibility private --kb <repository folder>/kb
uv run scripts/add_source.py <name> .. --kind code --branch main --kb <repository folder>/kb
```

Beside the repositories. `<folder>` is the name of a repository folder that lies next to the wiki folder; run `add_source.py` once for each repository.

```bash
git init -b main ../<name>-wiki
uv run scripts/init.py --pack code-repo --name <name> --visibility private --kb ../<name>-wiki/kb
uv run scripts/add_source.py <folder> ../../<folder> --kind code --branch main --kb ../<name>-wiki/kb
```

The folder that you give to `add_source.py` is seen from the knowledge base folder (`kb`). Either way you commit the files of `kb/`. Inside a repository they go into the same repository as the code, so whoever reads it reads the wiki too. Beside the repositories they go into the wiki repository only, and nothing is made in the code repositories. Either way Gungye Wiki stops a push to a public repository. With `uv run scripts/peers.py add <kb folder>` the wiki is on your list, and its name can stand after `--kb` in place of the folder.

### Change your mind later

A wiki that lies beside its repositories can move into one of them, and a wiki inside a repository can move out. Without `--apply` the command only shows what it would do.

```bash
uv run scripts/move_wiki.py --kb <kb folder now> --to <new kb folder>
uv run scripts/move_wiki.py --kb <kb folder now> --to <new kb folder> --apply
```

- It copies facts, ids, reviews, deletions and times, and compares the two. A source written as a relative path is changed so that it still means the same folder.
- The new folder has to be empty. A wiki is not moved into a repository that is public, or of which that cannot be told.
- The old wiki is not deleted. Check the new one, then move the old folder to the trash yourself. Its git history stays in the old repository.
- A mark in the old folder says where the wiki is now. From then on a command that would change the old folder names the new place and stops, and one that reads names it first. The mark is in the folder `.state`, which git leaves out, so it counts on this computer only. To use the old folder again, take the mark away with `uv run scripts/move_wiki.py --kb <old kb folder> --use-again`.
- Your list of wikis and your accepted folders are not changed. The command says what to run.

### Take a chosen part into a new wiki

For a part that goes to another team or to a public wiki. First every text that would go over is written into one file. After you have read it, the new wiki is made from that file.

```bash
uv run scripts/split.py --type policy_rule --out ~/chosen.md --kb <kb folder now>
uv run scripts/split.py --apply ~/chosen.md --to <new kb folder> --kb <kb folder now>
```

1. Choose, with the filters of `query.py` such as `--type`, `--state` and `--where`, or with `--row <id or name>`. Relations between chosen items come along.
2. Read `chosen.md` to the end, as plain text. Correct a text, or delete an item whole, from its `## ` heading on. With a decision that replaces an older one, delete the older one too. Keep the file outside of any wiki and any git repository.
3. Make the wiki with `--apply`. What is not in the file does not go: no old id, evidence, review, source name, path or time.
4. The new folder starts as a git repository of its own, with a first commit and no remote. The commit has the name and the e-mail address that your git is set to. If they are not set, or if you use commit hooks or signed commits, the command only makes the files and prints the lines to run yourself. A folder that is already inside a git repository gets none of its own. Nothing is pushed.
5. Run `update.py`, then ask a question.

- Every item of the new wiki is unconfirmed, and its source is that file, headed `From another wiki, not checked here`.
- Attributes that are no text for a reader stay, and are told by name. Add `--attribute <name>` for one that you need. Those that say where the original lies, such as `doc_id`, `section` and `path`, do not go even then.
- Items known by the place of their original, such as functions and screens, items that tools wrote, items with personal data such as an e-mail address or with a password, and an old decision chosen without the one that replaced it do not go. The command tells why. An item whose original has changed, or that a review refuted, goes, and the command names it.
- The new wiki starts private. `--visibility public` has to be answered by a person in a terminal.
- Only your own list of wikis on this computer says which wiki it came from. The new wiki is not told when an original changes.

## 2. Know what goes into the repository

The originals are the SQL files in `kb/dumps/`. `kb.db` can be rebuilt from those files at any time, so it is not committed. The `kb/.gitignore` that `init.py` made leaves out `kb.db` and the `.state/` folder, which is only for this computer.

These SQL files hold where each passage stands, its checksum and a summary. A summary can be the first sentence of the original (up to 200 letters). The text of passages does not go in. Each computer reads it from the original, so whoever takes this wiki needs the originals too. When they cannot be read, the answer and `check.py` say that passages have no text here, with the sources and the reason.

A table of more than 8 MiB is divided into several files in `dumps/<table>/`; commit the whole folder.

An old wiki of the format `sqldump-4` (`codec` in `kb.toml`) holds the text of documents and code too. [Moving it](update.md#move-a-knowledge-base-of-an-older-format) takes it out.

Besides that, these files hold the following of what you register.

- **Code:** file paths and line numbers; names of functions, APIs, tables, columns and message queues; column types; the full comments of tables and columns; addresses of servers that the code calls; short summaries; commit numbers and checksums.
- **The place of a source:** the folder as you wrote it when you registered it. A full path can show the user name on your computer, so write a relative one such as `../docs`, as in step 3 below.
- **Links to another KB:** the name and id of that KB, whether it is public, and when it last changed; where known, also the address, branch and folder of the repository it lies in. Of the linked item: its id, type, name, web address if it has one, and checksum. This is so for a private KB too.
- **What is recorded by hand:** what a person or an AI writes goes in as written. A new item or relation needs evidence at a registered source: what nothing says yet goes into a document in a git folder first, which you commit, register and cite.

Do not give access to `team-wiki` to anyone who must not read this.

## 3. Add a document

Create a `team-wiki/docs/orders.md` file and put the content below in it.

```markdown
# 주문 규칙

## 취소

주문은 출고 전까지만 취소할 수 있다.
```

The example is in Korean. It is titled "Order rules", has a section "Cancellation", and says "An order can be cancelled only until it is shipped."

Commit it, then register the document folder and read it. Of a git folder only what is committed is read. What goes in and who sees it is decided by the person who puts it in, and is their responsibility ([disclaimer](../../i18n/README.en.md#disclaimer)).

```bash
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "Add the order rules"
uv run scripts/add_source.py rules ../docs --kind doc --kb ../team-wiki/kb
uv run scripts/fetch.py --kb ../team-wiki/kb
uv run scripts/ingest.py --kb ../team-wiki/kb
uv run scripts/build.py --kb ../team-wiki/kb
```

`rules` is the name given to this document folder. `../docs` is its location as seen from the knowledge base folder (`team-wiki/kb`). Written this way, it also works unchanged on other team members' computers.

## 4. Ask a question

```bash
uv run scripts/answer.py --kb ../team-wiki/kb "주문은 언제까지 취소할 수 있어?"
```

The question means "Until when can an order be cancelled?"

It worked if the answer shows the place in the document and its sentence, as below.

````text
- **`orders.md#주문 규칙 > 취소:1`** (`sha:0d411c17c3c1`):
  > ```
  > 주문은 출고 전까지만 취소할 수 있다.
  > ```
````

The table marks it `[heuristic:미확인]` ("미확인" means unverified). This means it was taken straight from the document, but nobody has reviewed it yet. If you want to keep it as a confirmed fact, tell the agent "Record this rule as a fact and get it reviewed too."

## 5. Share with the team

```bash
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "Start the team wiki"
```

Make an empty **private** repository on the Git server your team uses and push to its address.

```bash
git -C ../team-wiki remote add origin <team repository address>
git -C ../team-wiki push -u origin main
```

If the repository is public, Gungye Wiki stops the push and says what to do. `init.py` has put this check in; on a team member's computer it comes with the first run of `update.py`. The push also stops when nobody can find out whether the repository is public. If you know that it is private, run the command from the message once in a terminal and answer it. The check is on by default. To switch it off, run `uv run scripts/push_check.py --off --kb ../team-wiki/kb` in a terminal; it is then off only for you on this computer and stays on for your team. [The reference][reference-공개-저장소에-올라가지-않게-막기] (Korean) says what this cannot stop: a clone without the check, files uploaded on the web page, a repository made public later, and a knowledge base that is only in the history.

What team members need to prepare is in [Join an existing team knowledge base](#join-an-existing-team-knowledge-base).

If you check now with `uv run scripts/check.py --kb ../team-wiki/kb`, you get several `NOT YET` lines and exit code 0. Nothing was recorded or reviewed yet, so those checks had nothing to look at. The next step is shown beside each.

## Lightweight CI and operational sources

`gye init --ci github` and `gye init --ci gitlab` configure the lightweight check by default. Add `--full` to rebuild the KB. For operational evidence, see `ops_facts` and `packs/marketing`. Jira and Confluence MCP access is read-only. The marketing pack connects Amplitude and Braze evidence.

## 6. Let the server check before a merge

The server can check each request to change the wiki (a pull request on GitHub, a merge request on GitLab) before it reaches `main`. This uses no AI and no API key.

```bash
uv run scripts/init.py --ci github --kb ../team-wiki/kb
```

For GitLab, write `--ci gitlab`. The command makes only the file for the check. Commit it and push it. It is `.github/workflows/gungye-wiki.yml` on GitHub and `.gitlab/gungye-wiki.yml` on GitLab. A `.gitlab-ci.yml` that is already there is not changed; the command tells you the line to add. After an update of Gungye Wiki, run the same command again, and the check uses the new version too.

The check looks at the request joined with `main`.

1. It makes a new SQLite from the SQL files alone. If a row breaks a rule, such as a relation to an item that is not there, the check fails and names the file and the line.
2. It compares the files that the new SQLite writes with the files as they are.
3. It runs the other checks of `check.py --gate merge`.

`check.py --gate merge` also fails when the wiki is behind its originals: a code source changed after it was read, a document source (`doc`) has committed new or changed documents that the wiki has not read, or the wiki still holds passages of a document whose deletion was committed. For documents it names the source and counts the new and the changed ones, and names the deleted files. Run `update.py` and commit, and the check passes. Without `--gate merge` it only warns.

- A document that is not committed does not count. In another repository that has a remote, only what was pushed counts. A document inside the folder of the wiki is read before a commit too, as `update.py` does.
- A folder that git does not keep, and a source that this computer cannot look at, are not compared and do not make the check fail for this. The C15 line names the source.
- A file that cannot be read is named on the C15 line with the reason. The other documents are still counted.
- A deleted document does not count when a person reviewed all of its passages: `update.py` keeps those.
- When the folder of a source is not there or is empty, nothing counts as deleted: that looks the same as a disk that is not connected.
- One run reads at most 200 documents and 32 MB of all sources together. A PDF or Office file counts with its size as a file. The documents over that are not compared; the C15 line counts and names them, and they do not make the check fail.
- A PDF whose pages hold more than 16 MB of content when unpacked is not read, and the reason is told.
- A Markdown file with `secret` or `credential` in its name is not opened. A person who has read the files can allow one source: `[[open_by_name]]` with `source` and `reason` in `kb.toml`. The guards refuse an AI tool that tries to change these lines. The guards are a fence only: they do not recognise `cp` or `mv` of a prepared file, `python -c`, or a file name made in the shell, so a permission that stands there is no proof that a person gave it (the same goes for `defer_promotion`). The check does not find every password written in prose.
- When a Markdown file opened that way comes to hold a value, `update.py` has to take its passages out, so it counts as changed and the check fails.

For a wiki where nothing is to be confirmed for now, a person writes `[check]` with `defer_promotion = "why"` in `kb.toml`. C9, which says that no fact is confirmed, then is a warning instead of a failure, and it names the reason and how many passed a review. The guards refuse an AI tool that tries to change that line.

To run the same check on your own computer, merge `main` into your branch first, then run this.

```bash
uv run scripts/check.py --as-merged --kb ../team-wiki/kb
```

### When a request has a conflict

When two requests add the same kind of content and one of them is merged, GitHub may report a conflict for the other one. Merge `main` into the branch of that request, run `update.py`, commit and push.

```bash
git -C ../team-wiki fetch origin
git -C ../team-wiki switch <your branch>
git -C ../team-wiki merge origin/main
uv run scripts/update.py --kb ../team-wiki/kb
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "Update after the merge"
git -C ../team-wiki push
```

`update.py` puts lines back in order that the merge has mixed. It does so also when an original is missing or there is no network. If no file has changed, leave out the commit. After the push the check runs again, and the request can be merged when it passes.

If the third command stops with `CONFLICT`, use [the command that joins the rows one by one](update.md#when-the-merge-button-reports-a-conflict).

### Settings for the owner of the repository

With the file alone, a request can be merged although its check failed. These settings stop that.

- **GitHub:** in Settings > Rules > Rulesets, make a rule for `main` and turn on three things.
  - Require a pull request before merging
  - Require status checks to pass. The name of the check is `gungye-wiki`.
  - Require branches to be up to date before merging. This stops two requests that each passed but do not fit together.
- **GitLab:** in Settings > Repository > Protected branches, let No one push to `main`. In Settings > Merge requests, turn on Pipelines must succeed and choose Fast-forward merge as the merge method. A request must then be rebased when `main` has changed, and the check runs again.

A request can change the file of the check too. Read such a request yourself before you merge it.

### When the server cannot read an original

An original outside the repository of the wiki is not on the server. Its evidence does not count as passed: `NOT LOOKED AT` gives the number, the name of the source and the reason. The check then fails.

If you decide that the server need not see that source, add `--may-be-unread <source name>` to the end of the `check.py` line in the file. The check no longer fails because of this source, and it still tells how much evidence it did not look at. Check that evidence with `check.py` on a computer that has the original. What you added stays when you run `init.py --ci` again.

Next: [Connect repositories and draw the map](connect-repositories.md)\n\n## A wiki just made\n\nWhere `init` finds that your yes is needed, it prints one line, `gye trust --kb <folder>`, for you to run in a terminal. On a wiki that holds nothing yet, `check` says in one line what comes next and ends with exit code `1`.\n

A folder whose command was refused is written down on this computer. `gye trust` alone, in a terminal of your own, goes through them one by one; no answer accepts all at once. An AI session can see what waits (`gye doctor`) and cannot answer.

[reference-플러그인으로-설치하기]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#플러그인으로-설치하기
[reference-공개-저장소에-올라가지-않게-막기]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#공개-저장소에-올라가지-않게-막기
