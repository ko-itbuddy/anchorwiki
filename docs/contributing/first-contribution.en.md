# Your first contribution

[한국어](first-contribution.md)

From a fork to a draft pull request. The commands are the same on macOS, Linux and Windows (PowerShell). Replace `<...>` with your own values.

## 1. What you need

- [git](https://git-scm.com/downloads), [uv](https://docs.astral.sh/uv/getting-started/installation/) and a GitHub account. uv fetches Python.
- With the [GitHub CLI](https://cli.github.com/) (`gh`) you can open the pull request by a command. Without it, use the web page.

## 2. Choose an issue

1. Pick one from the [list of issues](https://github.com/ko-itbuddy/gungye-wiki/issues). If what you want is not there, open an issue that says what you want to change and why. A typo needs no issue.
2. Before you start, comment "I'll take this" on the issue, so that two people do not do the same work. A maintainer assigns it to you and says so in the task that bundles it. The tasks are on the [board](https://github.com/users/ko-itbuddy/projects/7); for a first contribution one issue of a task is enough. Ask first when somebody has the task in work.
3. Look at the milestone of the issue. With `vX.Y.Z` you work on `release/X.Y.Z`, and `<version>` below is that `X.Y.Z`. If the issue has no milestone, look at the one of the task it belongs to. If there is none either, or the branch does not exist yet, ask in the issue. The rule is in [Contributing](../i18n/CONTRIBUTING.en.md#work-begins-with-an-issue).
4. Look up the folders of that work in [Which files to change](areas.md). If you need others too, say so in the issue first.

## 3. Fork and make a branch

Press **Fork** in the [repository](https://github.com/ko-itbuddy/gungye-wiki), then run the commands below. If you have write access to the repository, do not fork and put `ko-itbuddy` in the place of `<your account>`. Everything else is the same.

```bash
git clone https://github.com/<your account>/gungye-wiki.git
cd gungye-wiki
git remote add upstream https://github.com/ko-itbuddy/gungye-wiki.git
git fetch upstream release/<version>
git switch --no-track -c feat/<what-changes> upstream/release/<version>
```

The name of the branch is `feat/`, `fix/`, `perf/` or `docs/` and two to four English words that say what changes, for example `feat/group-by-calls`.

A commit holds a name and a mail address that everybody can see. Decide first which ones. To hide your address, use the `noreply` address from your [GitHub email settings](https://github.com/settings/emails).

```bash
git config user.name "<name>"
git config user.email "<mail address>"
```

If you use an AI assistant, run this command on your new branch to install the contributor skills in this clone.

```bash
uv run scripts/project.py
```

Then open Claude Code, Codex, Gemini CLI or Antigravity in this folder and say, for example, "I want to open a PR for issue 12." The assistant reads `contribute` and follows the remaining steps. It asks before pushing or opening a pull request.

## 4. Test first, then change

While coding, run only 1-3 fast test files for the changed behavior. Batch independent fixes for the same release into one PR with separate commits to save review context and CI runs.

Label the milestone issue or pinned release issue with the affected areas (`perf:search`, `perf:store`, `perf:ingest`, `perf:map`, `perf:cli`). Load runs (`--load`, `--perf`) and `tests/bench.py` start only on Windows. For example, at release time, on Windows, use `tests/verify.py COMMIT --base PREV --record DIR --perf search cli` and `tests/bench.py --area search cli --against PREV --json DIR/COMMIT/bench.json`. The `performance` label selects all five.

1. Write a test in `tests/test_<what it is about>.py`. Put `import tests` at its beginning, so that the test does not touch your own settings. Use invented data only and no network. A new file says in its first line what it tests, and gets one line under the subject that fits in `tests/groups.toml`. `uv run python tests/list_tests.py` shows whether a test like it is there already.
2. See the test fail for the reason you expect.

   ```bash
   uv run python -m unittest discover -s tests -p test_<name>.py
   ```

3. Change the code until the test passes.
4. Make small commits. `-s` adds the [sign-off](../i18n/CONTRIBUTING.en.md#sign-off-dco).

   ```bash
   git add <changed files>
   git commit -s -m "feat(grouper): group functions by their calls"
   ```

[Which files to change](areas.md) names the page for each kind of work. For a grouping algorithm it is [docs/grouper.md](../grouper.md) (Korean).

## 5. Check whether it is ready

```bash
uv run --extra map --extra ddl python tests/ready_for_pr.py
```

It looks at the name of the branch, the newest `release/<version>`, the sign-off, tokens and keys, and the tests that belong to the changed files. It repairs nothing and sends nothing. It cannot see names of companies or customers and internal addresses: look for those yourself with `git diff upstream/release/<version>...HEAD`. Below each `MISSING` line, `->` says how to repair it. Repair until the last line says `READY`. If it cannot tell for which version the branch is, add `--base release/<version>` to the command.

You can open a pull request before everything is done. Say in it what is still missing.

## 6. Open a draft pull request

```bash
git push -u origin HEAD
gh pr create --repo ko-itbuddy/gungye-wiki --base release/<version> --draft
```

Without `gh`, open the address that the push printed.

1. Change **base** from `main` to `release/<version>`.
2. Fill in the form. Write one sentence on what changes for users. A maintainer moves it into `CHANGELOG.md`.
3. Choose **Create draft pull request**.

## 7. Afterwards

- **Checks:** A maintainer has to approve the checks of your first pull request. `ready` looks at the same things as step 5, and `tests` runs the tests that belong to your change, divided between eight Linux computers. If one is red, its summary gives the command that runs only that test: repair it and push again.
- **When `release/<version>` has moved:** Merge it into your branch and repeat step 5. In a conflict, keep the meaning of both sides.

  ```bash
  git fetch upstream release/<version>
  git merge --signoff FETCH_HEAD
  ```

- **When that version came out first:** A maintainer moves the base of your pull request to the next version and says so there. Your branch stays as it is. Merge with the commands above and the new version, and add `--base release/<new version>` to the command of step 5.

- **When it is done:** Press **Ready for review** in the pull request.

A reviewer looks at these points:

- Is the proof there that the issue asks for?
- Is there a test that fails without the change?
- If files outside of the area changed, does the issue say why?
- Are there no company data, internal addresses, passwords or tokens?
- If there is a new package, was it agreed in the issue first?

If you are stuck, write the command and its message in the issue or the pull request. Remove private data first.
