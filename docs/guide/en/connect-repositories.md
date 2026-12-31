# Connect repositories and draw the map

Register a screen repository and a server repository in the knowledge base, and draw the path a request from the screen takes through the server to a table. This path is called the "map".

This page continues with the `team-wiki` made in [Start a team knowledge base](start-a-team-kb.md). The example is a made-up bookshop (`examples/bookshop`); the screen is in TypeScript and the server uses Spring.

## 1. Prepare the language servers

The map is drawn by language servers. They are the same programs an editor uses for "go to definition". First see what is installed.

```bash
uv run scripts/gye.py list
```

The bookshop example needs `typescript`, `java` and `spring`. The command below only shows the source and size and downloads nothing.

```bash
uv run scripts/gye.py install typescript java spring
```

If that is fine, add `--yes` to download. Together they are about 165 MB, and you need Node 20 or later and Java 21 or later. Spring needs both `java` and `spring`.

```bash
uv run scripts/gye.py install typescript java spring --yes
```

They are installed only under `~/.local/share/gungye-wiki/` in your home folder. To remove one, use `uv run scripts/gye.py uninstall <name>`.

### When you only read Python code

You need no language server. Register the repository as in [step 2](#2-register-the-repositories), then run this command.

```bash
uv run scripts/update.py --no-map --kb ../team-wiki/kb
```

Within it, `extract.py` finds the functions and classes of Python and the calls between functions. Functions in other languages, and the path from a screen through the server to a table, appear only when you draw the map.

## 2. Register the repositories

`../../gungye-wiki` is a `git clone` of Gungye Wiki. After a one-line install, get [examples](https://github.com/ko-itbuddy/gungye-wiki/tree/main/examples) and write the paths of its `bookshop/` instead.

```bash
uv run scripts/add_source.py web ../../gungye-wiki/examples/bookshop/web --kind code --branch main --kb ../team-wiki/kb
uv run scripts/add_source.py api ../../gungye-wiki/examples/bookshop/api --kind code --branch main --settings '{"ddl":{"dialect":"mysql","schema":"bookshop"}}' --kb ../team-wiki/kb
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

If a repository holds another one (a submodule), register that folder as a source of its own. `update.py` names each submodule that is not registered, with the command that registers it. Once it is registered and the map is drawn, calls from the outer code lead to the functions of the submodule. When the outer repository pins another commit, the next `update.py` links them anew.

- **The commit that the outer repository pins is read**, not the newest of the submodule. A `--branch` of the submodule is not used.
- **A submodule that is not cloned is not fetched.** You get the `git submodule update --init` command. If the clone does not have the pinned commit, it is fetched with your usual git login.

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

### When several servers share a database

Set the same `group` in each server source's `ddl` settings when those sources share a database. Use distinct groups for separate databases. The map excludes tables in other database groups from its candidates. After changing the settings, use `uv run --extra map --extra ddl scripts/ddl.py --kb ../team-wiki/kb --dry-run` to preview reassignment counts.

### More code and settings recognized in 0.9.5

- Java Lombok, lambdas, method references, custom `NamingStrategy`, JPA `cascade` and `orphanRemoval`, MyBatis `SqlSession` without mapper interfaces, and Spring `profiles.group` and `include`
- Laravel `Facade`, Python base-class `@property` and dependency injection
- `.tsx` template literals, Express `export namespace`, and `baseURL` from environment variables

### C# / Unity and Lua / Luau (Roblox)

- **C# / Unity:** run `gye install csharp --yes` to install `csharp-ls` (.NET 10+) and map C# calls and relationships.
- **Lua / Luau (Roblox):** run `gye install luau --yes` to install `luau-lsp` 1.71.0 (standalone binary, 4.3-7.9 MB) and read `.lua`/`.luau` calls, Rojo `default.project.json` trees, and Roblox `RemoteEvent`/`RemoteFunction`, `DataStoreService`, `MarketplaceService`, and `CollectionService` edges without regex code parsing.

### Code relations added in 0.10.0

The map includes Roblox and Unity 6 asset-to-script relations, server-template routes, `job` and `topic`, brokers, middleware, SQL routines and ORM DDL. It marks missing clones. Original excerpts can cite accepted comment lines.

### APIs of frameworks that Gungye Wiki does not read

Gungye Wiki itself reads the server APIs of Spring, Laravel, FastAPI, NestJS and Express. For other frameworks, such as Gin, Rails, Flask and Fastify, it uses [OWASP Noir](https://owasp.org/www-project-noir/) when that is installed. It was tried with 1.6.0. You install Noir yourself; without it, the map is drawn without these APIs.

Noir gets only committed files. Its features that use AI or send requests to a server stay off, and your own Noir settings file is not read. An API that Noir read is marked `read by OWASP Noir 1.6.0` and stays unconfirmed (`미확인`), because Noir has limits:

- It may list APIs that the server never registers.
- When the front of an address comes from an environment variable, that part may be missing. Where Noir says so, the address is left as a gap and not stored as an API.
- Finding none does not mean that there is no API. After an error, the map says `could not read all of it` and keeps one gap.

When the map is drawn again on a computer without Noir, the APIs that Noir found before stay as they are, and a note says that they were not looked at again. The same holds when Noir stops with an error. Such an API leaves the map when Noir read everything and no longer finds it, or when its file is gone. To leave Noir out, set the environment variable `GUNGYE_WIKI_NOIR=off`.

### Follow one value

Name a column when you want to know what is affected if it is empty (NULL). Run this after its table has been read.

```bash
uv run --extra map --extra ddl scripts/map.py --kb <dir> --follow orders.receiver_name
```

For each SQL text in the code, the map stores the function that uses the value (`uses_value`) or sets it (`sets_value`), and writes what happens to an empty one in `if_empty`.

| `if_empty` | When the value is empty |
|---|---|
| `refused` | the database refuses to store it |
| `passed-on` | the empty value is passed on as it is |
| `replaced` | another value takes its place |
| `row-left-out` | the row is missing from the result |
| `not-counted` | it does not count in the sum or the number |
| `unconfirmed` | no tool could confirm it. This does not mean that it is safe |
| `differs` | it differs between the SQL texts. The evidence names each one |

For the APIs and requests that this value may pass, the map also stores the items of their bodies (`field`). `same_value` ties the item that one program sends to the item that the other reads. It does so only when a stored request (`requests`) ties the two programs and both bodies have the same name at the same place. The same name alone ties nothing. A body whose type is not written down stays an open place (`field-untyped`). Requests are looked for in the functions that have the value and in those they call directly, so a request sent from deeper inside may be missing.

No tool can prove which item of a body holds the column. The map says so with an open place (`field-not-tied`) that lists the items. If you know the item, follow it too: give its id to `map.py --follow` beside the column. Then the map asks the language server which functions use the item and which set it, for this item and for those tied to it by `same_value`. The words are those of the table above. What the server could not tell stays an open place (`field-use-open`), also when no language server is there. An item without relations is therefore not proved to be unused.

Access without a visible SQL text (JPA, for example) leaves an open place (`value-unread`) instead of such a relation. `map.py --kb <dir> --gaps --reason value-unread` lists them. A missing relation does not prove that the value is not used. To stop, take the column out of the `follow` list below `[values]` in `kb.toml` and draw the map again.

## 4. See what was not linked

For a group of waiting sites the map lists the remaining files and lines below the first location. Use `--gap <id>` instead of `--gaps` for one entry. With `--gaps --json`, look in `places` for all locations. Redraw older maps with `--full` to recover missing locations.

C15 in `check` shows gaps and exclusions by source and reason. Use `map --status` to see where forms and library calls were excluded. A reader that only reads HTML forms needs no `[fallback_ok]` reason.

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

When the other item changes or is gone, answers show `changed` or `gone` and `check.py` fails. Look at it, then run `link.py add` again to match what it says now. When the other wiki is not on your computer, the state is `unchecked`. The [reference][reference] tells how to link by hand.

## 6. Bring in GitHub issues and pull requests

The text of issues, pull requests, milestones, discussions and projects is found in the wiki and answered with a link to the original. This is apart from registering a code repository.

First sign in to GitHub with `gh auth login` in a terminal. Without `gh`, set a token in the environment variable `GITHUB_TOKEN`. Do not paste a token into a chat with an AI. Requests go to `github.com` and to the server named in `GH_HOST`, and nowhere else.

First add `packs/github-projects` so the `design` source kind is allowed, then make a folder in the wiki repository for what is fetched and register it once.

```bash
uv run scripts/pack.py add packs/github-projects --kb ../team-wiki/kb
mkdir -p ../team-wiki/github
uv run scripts/add_source.py github ../github --kind design --kb ../team-wiki/kb
```

There is one command that fetches, and it fetches one item at a time.

```bash
uv run scripts/connect.py github sync 'https://github.com/<owner>/<repository>/issues/<number>' --kb ../team-wiki/kb --source github
```

For a pull request the address has `pull` in place of `issues`, for a milestone `milestone`, for a discussion `discussions`. A project is written as `https://github.com/orgs/<organisation>/projects/<number>`.

Commit the fetched file, then bring it into the wiki. Only committed content is read.

```bash
git -C ../team-wiki add github kb
git -C ../team-wiki commit -m "bring in an issue from GitHub"
uv run scripts/update.py --kb ../team-wiki/kb
```

**What is kept where**

- What is fetched stays in `team-wiki/github/`, one file for each item (`gh-<owner>-<repository>-issue-<number>.unit.md`). Once committed, everyone who can read the wiki repository reads that text. Do not put a private issue into a public repository.
- `kb/dumps/` of the wiki says which file and which part of it, and does not copy the text. The text that search uses is in the database on your computer.
- Gungye Wiki does not store the token.
- The text of comments is not fetched. For an issue with comments a `WARN` line says how many there are. Of the reviews of a pull request only the verdict is taken, and of a project only the number and title of its first 50 items. An item with text that looks like a key is not stored, and a `refused` line says so.

When the original changes, run the same `sync` command again, commit, and run `update.py`.

**Take it back**

To take one item out, delete its file, commit, and run `update.py` (this works while another file remains in the folder; if it was the only file, `update.py` refuses the empty folder with exit code 4, so remove the source below instead). To take all of them out, remove the source. The first line only shows what would go.

```bash
uv run scripts/add_source.py github --remove --kb ../team-wiki/kb
uv run scripts/add_source.py github --remove --apply --kb ../team-wiki/kb
```

The files in `team-wiki/github/` stay: delete them yourself and commit. The history of git still holds the earlier text. To end the sign-in to GitHub as well, run `gh auth logout`.

Next: [Fill the gaps](fill-gaps.md)

[reference]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md
