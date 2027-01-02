# Tips for contributors

[한국어](../tips-for-contributors.md)

These are the places where a change to this repository easily goes wrong, sorted by situation. Do not read it all: find the heading that fits what you are doing now. The rules that you have to keep are in [Contributing](CONTRIBUTING.en.md).

- Run the commands in the folder of the repository and put your own values for `<...>`. `test_<name>.py` is the test file that you are writing or changing.
- For the whole way with every command, read [Your first contribution](../contributing/first-contribution.en.md). To find the folders of your work, see [Which files to change](../contributing/areas.md).
- Before you write a helper script, read [Scripts we write for ourselves](https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/maintainers/scripts.md).

## When you write a test

### After the last edit of a test, see it fail on the old code again

- Do: Commit the test and the code. Take only the code back to what it was, run the test, and bring the code back. Do this again after every edit of the test.
- Why: A test that failed at first can pass on the old code after one more line. Exchanging the input that caused the fault is enough.
- Check: The second command has to fail for the reason you expect, and the last one has to pass. `HEAD~1` is the commit before the code changed; with several commits, put the id of that commit. **The first command throws away code that is not committed, so commit first.**

```bash
git restore --source=HEAD~1 -- gungye_wiki scripts packs
uv run python -m unittest discover -s tests -p test_<name>.py
git restore --source=HEAD -- gungye_wiki scripts packs
uv run python -m unittest discover -s tests -p test_<name>.py
```

### Count that the input you test really got in

- Do: Put each bad input into a file of its own, with one good input beside it. Look that the good one is in the result. When one test covers several kinds, look that each kind came up at least once.
- Why: "Nothing bad came out" is also true when nothing was read. A test that an invented token is masked, for example, passes without testing anything when the row with the token was refused on the way in.
- Check: Beside `assertNotIn` there has to be an `assertIn` or a count that shows that the input was there. This command shows a test file with both.

```bash
git grep -nE "assertNotIn|assertIn" -- tests/test_keys_stay_hidden.py
```

### For a command that has to fail, look at more than the exit code

- Do: Check three things: the exit code, the sentence that you expect, and that there is no `Traceback`.
- Why: A program that stops with an error nobody expected also ends with exit code 1. A test that waits only for 1 lets that fault pass.
- Check: This command finds tests that look for `Traceback` too. Take one as a model.

```bash
git grep -n "Traceback" -- tests
```

### A test that commits needs an invented name and mail address

- Do: Set `user.name` and `user.email` in every repository that a test makes. Invent the address, such as `person@example.com`.
- Why: On your computer git reads your settings or guesses a name. On a computer of GitHub, which has no such settings, `git commit` fails.
- Check: Run the test with a git that knows no name (macOS and Linux). `.venv` is there after the first `uv run`.

```bash
HOME="$(mktemp -d)" GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=user.useConfigOnly GIT_CONFIG_VALUE_0=true .venv/bin/python -m unittest discover -s tests -p test_<name>.py
```

## When you run tests

### Run only changed-scope functional tests by default; keep heavy load runs for performance releases

- Do: During development and fixes, run only the 1-3 fast test files for the changed behavior, and run `tests/ready_for_pr.py` before opening a PR. Load tests (`tests/test_many_at_once.py`, `tests/test_bottlenecks.py`) run with small datasets for functional and regression checks by default. Heavy datasets (`--load`), every file (`--all`), and speed measurements (`tests/bench.py`) belong only to performance, dependency, or major releases.
- Why: Running every file or heavy load data on every edit wastes time and AI tokens. When changing a shared rule, list symmetric adapters and callers in one table first, fix them together, and review only the changed commit delta on follow-up rounds.
- Batch independent fixes for the same release into one PR with separate commits to save review context and CI runs.

Label the milestone issue or pinned release issue with the affected areas (`perf:search`, `perf:store`, `perf:ingest`, `perf:map`, `perf:cli`). For example, at release time use `tests/verify.py COMMIT --base PREV --record DIR --perf search cli` and `tests/bench.py --area search cli --against PREV --json DIR/COMMIT/bench.json`. The `performance` label selects all five. Load runs (`--load`, `--perf`) and `tests/bench.py` start only on Windows.

```bash
uv run python tests/verify.py --base <previous public commit>
uv run python tests/verify.py --all --load
```

### Look for "asked for = ran = passed", not for "no failure" <!-- lesson:e15fb6 -->

- Do: In `Ran N tests`, look that N is not 0 and is the number you expect. After several files, count that every file you asked for has passed. In the last line of `tests/verify.py`, `tests=n/n` counts what ran, so read `failed=` too.
- Why: A run that could not start any test has no failure either. With Python 3.11 the command below names a file that is not there, and still prints `Ran 0 tests` and `OK` and ends with exit code 0. From 3.12 on it ends with 5.
- Check: Run it once with this wrong name, so that you know what `Ran 0 tests` looks like. With something like `| tail` behind a command, the exit code is no longer that of the tests.

```bash
uv run python -m unittest discover -s tests -p test_no_such_file.py
```

### After a change of output, run the tests that run that command

- Do: Look for the tests that use the command or function you changed, not for those that are named like the file.
- Why: When a column of the table in `answer.py` moves, the tests of the file that draws the table can pass while a test that runs `answer.py` and compares its text fails.
- Check: Put the name of your command for `answer`. When there are many files, narrow it with the option or the word that you changed.

```bash
git grep -lE "scripts/answer.py|import .*answer" -- tests
```

### No test passes or fails by how long something takes

- Do: Test the cause, not "it is fast". An index: `EXPLAIN QUERY PLAN`. Repeated work: compare the calls, statements or lines that run for an input and for one ten times larger. Waiting: read the waiting time that is set. A limit that only ends what hangs is at least 120 s and says that it hung, not that it was slow. `tests/effort.py` has the tools.
- Why: On a busy computer a sound test runs into its limit and fails. Two tests with limits of 3 s and 30 s did so.
- Check: The first command finds the lines where the difference of two clock readings decides a failure. Two versions of SQLite can print a different query plan, so also run a test on plans with the newest Python.

```bash
uv run python -m unittest discover -s tests -p test_no_clock.py
uv run --isolated --python 3.14 python -m unittest discover -s tests -p test_<name>.py
```

## When you add a file or change a function

### After adding a file, run the tests that walk over the whole source

- Do: Commit, then run `tests/ready_for_pr.py`. It also picks the tests that walk over the folder of the new file.
- Why: `test_links`, `test_printed_commands` and `test_layers` read every file of a folder. No test holds the name of your new file, so a search for the name does not find them.
- Check: The line `test files pass that belong to your change` has to name such tests. If the command does not know the version of your branch, add `--base release/<version>`.

```bash
uv run --extra map --extra ddl python tests/ready_for_pr.py
```

### When a function takes other arguments, look for its stand-ins in tests

- Do: A stand-in is a made-up function that a test puts in the place of the real one. Search `mock.patch` for the name of the function and let the function that stands in take the new argument too. Search again after you have merged `release/<version>`.
- Why: One branch turns `load(path)` into `load(path, lang)`, another adds a stand-in for `load(path)`. Git merges both without a conflict, and the test breaks.
- Check: Put the name of your function for `load`. `ready_for_pr.py` finds stand-ins made with `mock.patch` or `module.load = ...` too. It does not find a made-up class in a test with a method of the same name, so search for `def load` as well.

```bash
git grep -nE "patch.*load|\.load = |def load\(" -- tests
```

### Put a new function above the decorator of the next one <!-- lesson:8f50dc -->

- Do: A decorator is a line that begins with `@`, right above a function. Put a new function above that line, not above the `def` line. When you give a function a decorator such as `locks_dumps`, `in_step` or `cache` on purpose, or take one away, change the list in `tests/test_decorators_stay.py` too.
- Why: A function between the `@` line and the `def` line takes over the decorator of the other one. The type check and ruff still pass. The function that opens a wiki once lost its decorator this way.
- Check: The test below names the function that lost its decorator and the one that took it.

```bash
uv run python -m unittest discover -s tests -p test_decorators_stay.py
```

### Be careful with new Python syntax in files that every command loads

- Do: In files that are read before the version is checked, use only syntax that an old Python (3.9) can read. These are `scripts/_python.py` and the files of the commands in `scripts/`.
- Why: An old Python stops while it reads a file with new syntax. The user then sees a strange error instead of the sentence that Python 3.11 is needed.
- Check: This test runs every command as if Python were old.

```bash
uv run python -m unittest discover -s tests -p test_old_python.py
```

### After you change a function, run the type check before the tests

- Do: After you change the arguments of a function or join branches, run the type check first. Repair a file that has more errors than before.
- Why: It finds missing arguments and names that are not there much sooner than the tests do, also on ways that no test takes. It found the fault that stopped the mapping of Express and NestJS services.
- Check: When there are fewer errors now, add `--write` to the same command to write down the new numbers.

```bash
uv run --group dev --extra map --extra ddl tests/test_mypy_errors.py
```

### Keep rules in `gungye_wiki/`, not in `scripts/`, and functions within 100 lines <!-- lesson:f7e040 -->

- Do: Put code that decides something into `gungye_wiki/domain` or `gungye_wiki/application`. `scripts/` only reads the options and shows the result. Divide a long function by what it does.
- Why: Even when every import points the right way, a rule can sit inside a long function of `scripts/`. No other command can use it there, so somebody writes the same rule again.
- Check: The test below looks at the direction of imports and at the length of functions. After dividing a long function, ask the same questions before and after and compare the answers.

```bash
uv run python -m unittest discover -s tests -p test_layers.py
```

## When you add an option or show rows in a new way

### A new option that prints rows goes into the masking test in the same commit

- Do: The masking test looks that no key or token is printed as it is. Add a new option of `answer.py` or `query.py` to the lists in `tests/test_keys_stay_hidden.py`, alone and together with each option that it can be combined with.
- Why: A new option can print rows on another path. The text may be masked there while a key in the name of a row or in the place of a file comes out as it is.
- Check: This test fails when an option is missing. `test_every_output_is_masked.py` looks at the output of the other commands.

```bash
uv run python -m unittest discover -s tests -p test_keys_stay_hidden.py
```

### When stored rows are shown in a new way, test everything that the normal answer filters <!-- lesson:7ae044 -->

- Do: Invent one row each: with a masked value, refuted, deleted, with a changed original. See what the new output makes of it. Look at titles of lists and names of groups too.
- Why: The row can be filtered and the title stay. A group may leave out the changed function `old_price` and still be called `old_price`.
- Check: Compare the normal answer and the new output on the same wiki. With `--include-stale` and `--include-refuted` the rows that are normally left out appear with a mark.

```bash
uv run scripts/query.py --kb examples/shop/kb "환불"
uv run scripts/query.py --kb examples/shop/kb "환불" --include-stale --include-refuted
```

### When a list gets shorter, look for every field that it showed before

- Do: Save the output from before your change. Look in the new output for each date, state and warning that was there. If you leave one out, give the reason in the pull request.
- Why: If a shorter row loses the mark that its original has changed, old text looks like a fact that holds today.
- Check: Run the first command before your change and the others after it. Do not commit the two files.

```bash
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간" > ../before.txt
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간" > ../after.txt
git diff --no-index ../before.txt ../after.txt
```

### When you join two searches, test that only one of them fails <!-- lesson:93dd90 -->

- Do: Test one search that ends with an error, and separately one that finds nothing. Then change places and do both again.
- Why: If a wide search fails and takes the five places with it that the search by words had found, the user reads "nothing found", which is wrong.
- Check: In all four cases the result of the other search has to come out as it is. In `mock.patch.object`, `side_effect=OSError` makes a failure and `return_value=[]` an empty result. This command finds examples.

```bash
git grep -nE "side_effect=|return_value=\[\]" -- tests
```

## When you change how the state of a fact is judged

### When the rule for "current, changed, refuted" changes, choose tests by situation <!-- lesson:7c7bfc -->

- Do: Find and run the tests that bring such a state about: they rewrite a commit, push by force, delete an original or rename it.
- Why: These tests do not hold the name of the function that judges. A test about the answer after `git commit --amend`, for example, is not found by file names.
- Check: Of the files that this command names, run those about the situation you changed, before your first push.

```bash
git grep -lE -e "--amend|--orphan|update-ref|DriftStatus" -- tests
```

### Keep "not here" apart from "deleted"

- Do: Test each of these: the folder of the originals is away, the folder above it is away too, the folder is there but empty, you may not read it. Look at the commands that answer and at those that check.
- Why: A folder of documents may be only on a colleague's computer. If "not on this computer" counts as deleted, facts that hold disappear from the answer. And `check.py` must not call something current that it could not look at.
- Check: This test shows how a missing folder is tested.

```bash
uv run python -m unittest discover -s tests -p test_missing_folder.py
```

## When you work on text patterns, large input or speed

### No repeat inside a repeat in a regular expression <!-- lesson:4e9e0d -->

- Do: Do not repeat a group that repeats itself, such as `(#+)*`. Write the pattern so that it passes over a line or a piece once.
- Why: On a line that does not match, such a pattern tries every way to cut it. A comment line of thirty `#` can take minutes.
- Check: Try 30 repeats of each word of your pattern, and one line of 1 MB. This test also finds and tries the patterns in `gungye_wiki/` and `scripts/`.

```bash
uv run python -m unittest discover -s tests -p test_patterns_end.py
```

### Where somebody else's text decides the amount of work, set a limit from the start

- Do: Limit the size, the depth and the number of steps. Say in the output what was not read because of a limit.
- Why: Work that did no harm in `map.py`, which runs ahead of time, makes a person wait once it moves into `answer.py`. One source file with tens of thousands of nested brackets can stop an answer.
- Check: Invent a very large and a very deep file. Test that it comes to an end and that the output says what was not read. This test is an example.

```bash
uv run python -m unittest discover -s tests -p test_slow_files.py
```

### Compare speed in the same state, and only runs that succeeded

- Do: Give both folders the same branch, remote and cache. Do not count a run that ends with another exit code than 0. Before you say "fast", also measure the same work without this tool, and report slow results too.
- Why: A folder on a tag has no branch to follow, so it skips a question to the network. Beside a folder on a branch it looks faster with the same code.
- Check: Run this in both folders and compare the form of the first line. When one says `## HEAD (no branch)` and the other names a branch, do not compare them.

```bash
git status -sb
```

### Measure what is slow, do not guess

- Do: Look at a profile (a table of the time each function took) before you change anything, and begin with the function that takes the most time.
- Why: It may not be the search that looks slow, but a path that is worked out again for every row.
- Check: Put `cumtime` from before and after into the pull request. It is the time of a function with everything that it calls.

```bash
uv run python -m cProfile -s cumulative scripts/answer.py --kb examples/shop/kb "환불 가능 기간" > ../profile.txt
```

## When you change a reader or the stored format

### Read and change rows through SQLite

- Do: Use `codec.look()` and `codec.change()` to read, create, change or delete rows. Do not open, parse or write `dumps/*.sql` in a command or in `gungye_wiki/application`. Only the storage parts (`gungye_wiki/adapters/store`, `gungye_wiki/adapters/codec`) export to these files and import from them.
- Why: "The SQL files are the original" means that git keeps these files and people share them. Code that took it for "the program works on the files" passes by the foreign keys and type checks, and reads every file for each command.
- Check: The test below fails when more places read or write the files themselves.

```bash
uv run python -m unittest discover -s tests -p test_layers.py
```

### Read text that has a grammar with a language server or a parser

- Do: Ask the language server of the language about code first, and read only what it cannot answer with a parser. Read SQL, YAML, HTML, Markdown and web addresses with the standard library or the parser of that format.
- Why: A regular expression cannot tell code in a comment or a string from real code. Examples written in comments have been stored as real APIs and table uses that way.
- Check: Try the same code in a comment, in a string and spread over several lines. The test below fails when a file uses more regular expressions than before.

```bash
uv run python -m unittest discover -s tests -p test_fewer_regular_expressions.py
```

### When you change to a library, test broken text and the newest Python too

- Do: Give it text with a tag or a quote that never ends, and see that not one letter is missing. Run it with the lowest Python that is supported and with the newest.
- Why: The standard library reads differently from version to version. In Python 3.11.17 `html.parser` drops the text behind `<p x="1>` without a word; 3.11.11 does not.
- Check: For HTML use `WholeHtml` of `gungye_wiki/domain/whole_html.py` in place of `HTMLParser`. It keeps the text behind a tag that never ends.

### Try a new reader on two public projects

- Do: Try a reader of a language, a framework or a kind of document on two public projects that other people wrote. Count what the original holds and what was read, each in its own way, and compare. Only read the code you fetched; do not run it.
- Why: Your own examples hold only the forms that you know. A reader can find every API address in them and miss most of those of a real server.
- Check: For `<sign in the original>`, put the text that the reader has to find, to count it in the original. For FastAPI that is `@(app|router)\.(get|post|put|delete)`. Give the difference to what was read in the pull request.

```bash
git -C <folder of the public project> grep -cE "<sign in the original>"
```

### When the stored format changes, open a new wiki with the old program <!-- lesson:a3a847 -->

- Do: Make a wiki with the new program and run the commands of the old version on a copy of it, one by one. Try commands that read and commands that write.
- Why: `check.py` and `query.py` may stop at a format that they do not know while one command that writes goes on and damages the wiki.
- Check: Write "the old version stops" in the pull request only for commands that you ran. First set two variables so that the trial [does not touch your own settings](https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/maintainers/scripts.md#try-things-without-your-own-settings). At the end, go back to your folder; `git worktree remove ../gungye-wiki-old` removes the folder.

```bash
git worktree add ../gungye-wiki-old v<old version>
cd ../gungye-wiki-old
uv run scripts/check.py --kb <copy>
uv run scripts/build.py --kb <copy>
uv run scripts/query.py --kb <copy> "<word>"
```

### Write shared files on two branches and really merge them

- Do: In a copy of a wiki make two branches, write on each, and join them with `git merge`. Try the same row on both sides, and one row that differs in a single value.
- Why: What always works for one person can fail for two: when the rows of both stay, one number may be there twice, and the wiki does not open.
- Check: After the merge both commands have to work and the facts of both sides have to be there. When there is a conflict, a person merges as the [guide](../guide/en/update.md#when-the-merge-button-reports-a-conflict) says.

```bash
uv run scripts/build.py --kb <copy>
uv run scripts/check.py --kb <copy>
```

## When you change a document or look at somebody's pull request

### Change both languages together, and run the commands you write down

- Do: When you change a Korean document, change the English one in `docs/i18n/` or the `.en.md` beside it in the same pull request. Run each command exactly as it stands in the document.
- Why: One wrong name of an option stops somebody who is here for the first time. When only one language changes, two people follow different steps.
- Check: These tests look at the output in the README and at the links of the pages for contributors.

```bash
uv run python -m unittest discover -s tests -p test_readme_example.py
uv run python -m unittest discover -s tests -p test_ready_for_pr.py
```

### In a pull request, look first at the lists of exceptions in the tests <!-- lesson:d93846 -->

- Do: Find the lines that were added to a list of exceptions in the tests. Run the program to see whether the reason given for each line is true. When you ask for a change, say where and why, how to repair it and how to check it.
- Why: If a new option is excepted "because it prints nothing" and does print rows, every check is green and nobody has looked at that output.
- Check: Look for lines with `+` in lists such as `LEFT_OUT`. Before you fetch the branch, see [which files to read first](https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/releasing.md#합치기-전에-읽고-다른-버전에도-합치기) (Korean).

```bash
git diff upstream/release/<version>...HEAD -- tests
```
