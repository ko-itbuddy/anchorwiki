# One wiki in each project, or one for all

Either way starts with one sentence. In Claude Code, Codex CLI, Antigravity or Gemini CLI, say:

- "Make a wiki in this project": the wiki is made inside the repository.
- "Put these repositories into one wiki": one wiki reads several repositories.

Before making anything, the AI shows what it will make and where, and waits for your answer. When a folder has to be trusted, run the printed command in a terminal yourself. The AI does not do it for you.

## Which way is better

| | One in each project | One for all |
|---|---|---|
| Where the wiki is | `kb/` inside the repository, committed with the code | `~/gungye-wiki/<name>` if it is yours alone, the team's git repository if a team uses it |
| Fits when | each repository has its own owners, or changes of the wiki are reviewed with the code | you ask how repositories connect, such as screens and APIs, or want to ask several at once |
| What someone who gets it needs | that repository | the wiki, and the repositories it reads |

The SQL files of a wiki hold no text of the originals, only where it is. So someone who gets the wiki also needs the repositories it reads.

The work log goes into neither. It is a private wiki of its own, and `uv run scripts/log.py add done '[project] what you did'` writes into it ([Work log](../../work-log.md), in Korean).

Either way, a push that would bring a repository with a wiki into a public repository is stopped, in whatever folder of the repository the wiki is.

## Make it with commands

Run these in the Gungye Wiki folder. The example repositories are `$HOME/work/shop` and `$HOME/work/billing`, and both have commits. The commands work as they are in the shells of macOS and Linux and in PowerShell. `~` inside quotes does not become the home folder, so they say `$HOME`.

### One in each project

```bash
uv run scripts/init.py --pack code-repo --name shop --visibility private --kb "$HOME/work/shop/kb"
uv run scripts/add_source.py shop .. --kind code --kb "$HOME/work/shop/kb"
uv run scripts/peers.py add "$HOME/work/shop/kb"
uv run scripts/update.py --kb shop
uv run scripts/query.py 'late fee' --kb shop
git -C "$HOME/work/shop" add kb
git -C "$HOME/work/shop" commit -m "add the wiki"
```

For `billing`, do the same with its name.

### One for all

```bash
git init -b main "$HOME/gungye-wiki/all"
uv run scripts/init.py --pack code-repo --name all --visibility private --kb "$HOME/gungye-wiki/all"
uv run scripts/add_source.py shop "$HOME/work/shop" --kind code --kb "$HOME/gungye-wiki/all"
uv run scripts/add_source.py billing "$HOME/work/billing" --kind code --kb "$HOME/gungye-wiki/all"
uv run scripts/peers.py add "$HOME/gungye-wiki/all"
uv run scripts/update.py --kb all
uv run scripts/query.py 'late fee' --kb all
git -C "$HOME/gungye-wiki/all" add -A
git -C "$HOME/gungye-wiki/all" commit -m "add the wiki"
```

For a wiki that a team shares in a repository of its own, see [Start a team knowledge base](start-a-team-kb.md).

## Change later

### Move a wiki beside a repository into it

Say "move the wiki into the repository", or use these commands. The example is a `billing` wiki made earlier in `$HOME/gungye-wiki/billing`. The first line only shows what would happen.

```bash
uv run scripts/move_wiki.py --kb "$HOME/gungye-wiki/billing" --to "$HOME/work/billing/kb"
uv run scripts/move_wiki.py --kb "$HOME/gungye-wiki/billing" --to "$HOME/work/billing/kb" --apply
uv run scripts/peers.py add "$HOME/work/billing/kb"
uv run scripts/update.py --kb billing
uv run scripts/query.py 'late fee' --kb billing
git -C "$HOME/work/billing" add kb
git -C "$HOME/work/billing" commit -m "move the wiki in"
```

Reviews and records of deletions move as they are. If the new wiki reads a folder outside the repository, `update.py` asks for that folder to be trusted: run the printed command in a terminal yourself. The files of the old folder stay unchanged; only a mark with the new place is added. Move it to the trash yourself after the new wiki has answered you. If the old folder was a git repository of its own, its history is only there: keep it if you need that history.

### From one in each project to one for all

Do "One for all" above. What is read from code is read again. Facts written by hand, reviews and records of deletions do not come along. Old wikis that you keep can still be asked by name.

### From one for all to one in each project

Do "One in each project" for each repository. What is read from code is read again. To take decisions or rules written by hand with you, say "split this part off". The chosen items go into a new wiki of their own, and you read the texts that go over before it is made. Evidence and reviews do not go along, so every item is unconfirmed there. Items read from code cannot be moved this way.

## Link items across separate wikis

Separate per-project wikis do not stay isolated. You can link an item in your wiki to an item in any peer wiki listed by `gye peers list`:

- `gye link find <peer-wiki> "<words>"`: find the target item ID in the peer wiki.
- `gye link add <local-item> <peer-wiki> <peer-item> --rel refers_to`: record a one-way reference (`refers_to`) or identity (`same_as`). The link lives only in your wiki; raw content from the peer wiki is never copied.
- `gye link scan <peer-wiki>` / `--apply`: propose links by unique shared external keys (Jira ticket key, Confluence page ID, or Figma frame key).
- `gye link list`: report each link's live state (`same`, `changed`, `gone`, or `unchecked`). When a linked item changes or disappears, `gye check` (`C20_links`) flags it.

Links work across GitHub, GitLab, and self-hosted Git hosts using your local `gye peers` list and each wiki's unique `kb.id`. Two different wikis sharing the same name are distinguished with `--as <alias>`, and renames keep existing links intact.

Full details are in [Linking items across KBs][reference-다른-kb의-항목과-잇기] (Korean).

[reference-다른-kb의-항목과-잇기]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#다른-kb의-항목과-잇기
