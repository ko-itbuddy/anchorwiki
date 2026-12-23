# Your first contribution

[한국어](first-contribution.md)

From a fork to a draft pull request. The commands are the same on macOS, Linux and Windows (PowerShell). Replace `<...>` with your own values.

## 1. What you need

- [git](https://git-scm.com/downloads), [uv](https://docs.astral.sh/uv/getting-started/installation/) and a GitHub account. uv fetches Python.
- With the [GitHub CLI](https://cli.github.com/) (`gh`) you can open the pull request by a command. Without it, use the web page.

## 2. Choose an issue

1. Pick one from the [list of issues](https://github.com/ko-itbuddy/anchorwiki/issues). If what you want is not there, open an issue that says what you want to change and why. A typo or a small bug needs no issue.
2. Comment on the issue that you are taking it, so that two people do not do the same work.
3. Look up the folders of that work in [Which files to change](areas.md). If you need others too, say so in the issue first.

## 3. Fork and make a branch

Press **Fork** in the [repository](https://github.com/ko-itbuddy/anchorwiki), then run:

```bash
git clone https://github.com/<your account>/anchorwiki.git
cd anchorwiki
git remote add upstream https://github.com/ko-itbuddy/anchorwiki.git
git fetch upstream next
git switch --no-track -c feat/<what-changes> upstream/next
```

The name of the branch is `feat/`, `fix/`, `perf/` or `docs/` and two to four English words that say what changes, for example `feat/group-by-calls`.

A commit holds a name and a mail address that everybody can see. Decide first which ones. To hide your address, use the `noreply` address from your [GitHub email settings](https://github.com/settings/emails).

```bash
git config user.name "<name>"
git config user.email "<mail address>"
```

If you work with an AI, open it in this folder now and say, for example, "I want to try issue 12". Open it after you made the branch, because a fresh clone stands on `main`, which may not have the skill `contribute` yet. Claude Code, Codex, Gemini CLI and Antigravity read that skill and follow the remaining steps. The AI asks you before it pushes or opens a pull request.

## 4. Test first, then change

1. Write a test in `tests/test_<what it is about>.py`. Put `import tests` at its beginning, so that the test does not touch your own settings. Use invented data only and no network.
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

It looks at the name of the branch, the newest `next`, the sign-off, tokens and keys, and the tests that belong to the changed files. It repairs nothing and sends nothing. It cannot see names of companies or customers and internal addresses: look for those yourself with `git diff upstream/next...HEAD`. Below each `MISSING` line, `->` says how to repair it. Repair until the last line says `READY`.

You can open a pull request before everything is done. Say in it what is still missing.

## 6. Open a draft pull request

```bash
git push -u origin HEAD
gh pr create --repo ko-itbuddy/anchorwiki --base next --draft
```

Without `gh`, open the address that the push printed.

1. Change **base** from `main` to `next`.
2. Fill in the form. Write one sentence on what changes for users. A maintainer moves it into `CHANGELOG.md`.
3. Choose **Create draft pull request**.

## 7. Afterwards

- **Checks:** A maintainer has to approve the checks of your first pull request. `ready` looks at the same things as step 5, and `verify` runs every test on Linux. If one is red, read its log, repair and push again.
- **When `next` has moved:** Merge it into your branch and repeat step 5. In a conflict, keep the meaning of both sides.

  ```bash
  git fetch upstream next
  git merge --signoff FETCH_HEAD
  ```

- **When it is done:** Press **Ready for review** in the pull request.

A reviewer looks at these points:

- Is the proof there that the issue asks for?
- Is there a test that fails without the change?
- If files outside of the area changed, does the issue say why?
- Are there no company data, internal addresses, passwords or tokens?
- If there is a new package, was it agreed in the issue first?

If you are stuck, write the command and its message in the issue or the pull request. Remove private data first.
