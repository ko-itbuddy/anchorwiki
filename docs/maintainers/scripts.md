# Scripts we write for ourselves

For the people and agents who maintain Gungye Wiki. The rules hold for every helper script, also outside the repository. They come from one afternoon: a script `T2.sh` started `t2.sh`, macOS took both names for one file, and the script started itself until the computer had 5,000 processes and nobody could work.

## Run tests with what is there

Do not write a runner of your own.

```bash
uv run python tests/verify.py --files test_guard test_peers   # these files, with what is not committed yet
uv run python tests/verify.py COMMIT --files test_guard       # these files of one commit
uv run python tests/verify.py COMMIT                          # everything, once before a release
```

With `--files` the tests run in a copy, so you can go on editing. At most three run at a time unless you give `--jobs`. The last line says `only-chosen`: it is no whole run. On Windows use `uv run python -m unittest discover -s tests -p test_guard.py`.

## Draw the tables again

The pictures of the tables in `docs/reference.md`, `README.md` and `docs/i18n/README.en.md` are written by a command, never by hand. After a change of a table or a column, give the new column its words in `tests/draw_tables.py` and run:

```bash
uv run python tests/draw_tables.py           # writes the pages
uv run python tests/draw_tables.py --check   # writes nothing, exit code 1 when a page is old
```

`test_draw_tables` fails as long as a picture is old.

## Try things without your own settings

Set both variables before the first command of a trial, also for one that you type by hand:

```bash
export GUNGYE_WIKI_CONFIG_DIR="$TRIAL/settings" GUNGYE_WIKI_CACHE_DIR="$TRIAL/cache"   # TRIAL: the whole path of a new, empty folder
```

- `GUNGYE_WIKI_CONFIG_DIR` holds your lists: known knowledge bases, accepted folders, push checks. Without it a trial writes into `~/.config/gungye-wiki`: two made-up knowledge bases once stood in a person's real list.
- `GUNGYE_WIKI_CACHE_DIR` holds what can be calculated again. Without it that goes into `~/.cache/gungye-wiki`.
- `GUNGYE_WIKI_HOME` sets the install root for the program and language servers. The default is `~/.local/share/gungye-wiki` (under `%USERPROFILE%` on Windows). Set the config and cache variables separately.
- Tests need nothing of this: each test file begins with `import tests`, which gives its process both folders. `tests/verify.py` fails when a test writes past them.

## Names

- Verb and object in plain English, small letters, joined by `-`: `compare-answers.py`, `publish-commit.sh`. A module that Python imports takes `_` instead.
- No abbreviations and no numbers: not `t2`, `p3`, `suite2`. Change the script instead of keeping an old one under a second name.
- Never two names that differ only in capital letters: macOS and Windows take them for one file.
- Folders and logs of a trial are named after the task: `first-search-timing`.

## No script starts itself

- Work in parallel belongs in one file, with a function or a pool. Do not start a second script of ours through `xargs` or `bash`.
- A script that starts others begins with these lines. In Python do the same with `os.environ`; `tests/verify.py` does.

  ```bash
  [ -n "${GUNGYE_WIKI_SCRIPT_RUNS:-}" ] && { echo "already running inside itself, stopped" >&2; exit 1; }
  export GUNGYE_WIKI_SCRIPT_RUNS=1
  ```

- A script that has to start another one of ours names it by its whole path and unsets the variable for that one call.
- Try it with one small test first and look at the number of processes, then with all.
- If it runs away, look at what is in its process group, end that group by its number, and tell the others who work on the computer. Never end processes by a name pattern: that once ended five sessions of other people.
