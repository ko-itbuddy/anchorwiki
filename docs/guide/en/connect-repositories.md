# Connect repositories and draw the map

Register a screen repository and a server repository in the knowledge base, and draw the path a request from the screen takes through the server to a table. This path is called the "map".

This page continues with the `team-wiki` made in [Start a team knowledge base](start-a-team-kb.md). The example is a made-up bookshop (`examples/bookshop`); the screen is in TypeScript and the server uses Spring.

## 1. Prepare the language servers

The map is drawn by language servers. They are the same programs an editor uses for "go to definition". First see what is installed.

```bash
uv run scripts/anc.py list
```

The bookshop example needs `typescript`, `java` and `spring`. The command below only shows the source and size and downloads nothing.

```bash
uv run scripts/anc.py install typescript java spring
```

If that is fine, add `--yes` to download. Together they are about 165 MB, and you need Node 20 or later and Java 21 or later. Spring needs both `java` and `spring`.

```bash
uv run scripts/anc.py install typescript java spring --yes
```

They are installed only under `~/.local/share/anchorwiki/` in your home folder. To remove one, use `uv run scripts/anc.py uninstall <name>`.

### When you only read Python code

You need no language server. Register the repository as in [step 2](#2-register-the-repositories), then run this command.

```bash
uv run scripts/update.py --no-map --kb ../team-wiki/kb
```

Within it, `extract.py` finds the functions and classes of Python and the calls between functions. Functions in other languages, and the path from a screen through the server to a table, appear only when you draw the map.

## 2. Register the repositories

`../../anchorwiki` is a `git clone` of AnchorWiki. After a one-line install, get [anchorwiki-examples](https://github.com/ko-itbuddy/anchorwiki-examples) and write the paths of its `bookshop/` instead.

```bash
uv run scripts/add_source.py web ../../anchorwiki/examples/bookshop/web --kind code --branch main --kb ../team-wiki/kb
uv run scripts/add_source.py api ../../anchorwiki/examples/bookshop/api --kind code --branch main --settings '{"ddl":{"dialect":"mysql","schema":"bookshop"}}' --kb ../team-wiki/kb
uv run scripts/fetch.py --kb ../team-wiki/kb
```

- `web` and `api` are the names given to the repositories. These names appear in answers.
- Write the location as a path seen from the knowledge base folder. You can register a subfolder of a repository, as in the example.
- `ddl` is the setting that says to read table definitions too. For a repository with no tables, leave out `--settings`.

### When you register your own repositories

Change the names (`web`, `api`), the locations and the branch name. If you cloned `my-api` next to `team-wiki`, the location is `../../my-api`.

- **The location is a folder cloned onto your computer.** A web address cannot be used. If `git fetch` works in that folder, private repositories are read too. Team members must also clone the same repositories in the same relative positions.
- **Only what has been pushed to the remote is read.** Code that is not committed or not pushed is not read, and you get a warning.
- **No build is needed.** The public Spring example was also read as downloaded, without building.

If a repository holds another one (a submodule), register that folder as a source of its own. `update.py` names each submodule that is not registered, with the command that registers it.

- **The commit that the outer repository pins is read**, not the newest of the submodule. A `--branch` of the submodule is not used.
- **A submodule that is not cloned is not fetched.** You get the `git submodule update --init` command. If the clone does not have the pinned commit, it is fetched with your usual git login.
- **A call from the outer code to a function of the submodule is not linked yet.**

`ddl` takes the items below. All of them can be omitted.

| Item | Meaning |
|---|---|
| `dialect` | `mysql` or `postgres` |
| `schema` | The name to use when the SQL has no schema name |
| `paths` | Folders to read. Example: `["db/migration"]` |

It reads `.sql` files (including Flyway) and Laravel migrations. It does not read Liquibase XML or YAML. It does not connect to the DB. If there is only JPA code and no table definition, functions and tables are not linked. If the definitions are in another repository, register that repository too.

## 3. Draw the map

```bash
uv run --extra map --extra ddl scripts/map.py --kb ../team-wiki/kb
uv run scripts/build.py --kb ../team-wiki/kb
```

The bookshop example takes about 20 seconds the first time. Look at these two lines in the result.

```text
ok map calls=2 routes=2 links=0 open_gaps=1 ...
ok tables table=2 column=4 references=1 reads=0 creates=0 updates=0 deletes=0 writes=0 open_gaps=1 ...
```

It found 2 requests from the screen, 2 APIs the server receives and 2 tables. But the number of links made (`links`) is 0. The screen code says only `/api`, so the tool cannot be sure which server the request goes to. `reads` is the number of links where a function reads a table; `creates`, `updates` and `deletes` count those where it adds, changes or removes rows. `writes` counts those where the code does not say which, such as `save`. They are 0 because which DB it is has not been decided yet.

## 4. See what was not linked

```bash
uv run scripts/map.py --kb ../team-wiki/kb --gaps
```

```text
open gaps (2)
  [base-unbound] api:src/main/java/bookshop/BookStore.java:14 db:default (needs binding, closed by model, waits 2) candidates: schema.api/bookshop
  [base-unbound] web:src/api.ts:6 /api (needs binding, closed by model, waits 2) candidates: api:src/main/java/bookshop/BookController.java:19, ...
```

Two places are empty. The first line means it does not know which schema the server's DB is, and the second that it does not know which server the screen's `/api` is. `closed by model` means it can be given to an AI, not that it has already been filled. `candidates` are the possible answers, and `waits 2` means that 2 places will be resolved once this one is decided.

## 5. Link to the wiki of another team

Get the knowledge base of the other team onto your computer and put it on your list. `scan` looks for Jira tickets, wiki pages and Figma screens with the same number in both wikis. It only shows them; with `--apply` it stores the links.

```bash
uv run scripts/peers.py add <kb folder of the other wiki>
uv run scripts/link.py scan <name of the other wiki> --kb ../team-wiki/kb
uv run scripts/link.py scan <name of the other wiki> --kb ../team-wiki/kb --apply
```

Or tell the AI "link this wiki with another wiki": it shows what could be linked first and stores it after your yes. After "bring it up to date" it also tells you when there is something to link.

Run `build.py` after storing. A link made this way counts only after a review.

When the other item changes or is gone, answers show `changed` or `gone` and `check.py` fails. Look at it, then run `link.py add` again to match what it says now. When the other wiki is not on your computer, the state is `unchecked`. The [reference](../../reference.md) tells how to link by hand.

Next: [Fill the gaps](fill-gaps.md)
