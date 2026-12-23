---
name: publish
description: Bring one tested batch of AnchorWiki to next. For its maintainers only.
disable-model-invocation: true
---

# publish

For the AnchorWiki repository itself. Daily work goes to `next`. Users pull `main`, which only the skill `release` moves: unfinished work once reached everybody who updated, under the number of a release that was not out. Gather what is accepted into one batch: one whole run for all of it, on one system. Pick its last commit and use its full id (`C` below) in every step, because a branch name can move between the test and the push.

## Before the push

Each command must end with exit code 0. Otherwise stop there and show its output.

1. `git fetch origin`, then `git merge-base --is-ancestor origin/next C`. If not, `next` has moved: merge it in and begin again with the new commit. Two good branches failed together after a merge twice in two days.
2. `uv run scripts/security_audit.py --include-git-history`. It comes first because it takes seconds and a pushed commit cannot be taken back. It looks at every local branch: a login-like address once stayed in the history after the file was corrected. Then the commit is made anew, by its author, on every branch that holds it.
3. `uv run python tests/verify.py C --private-words FILE`. When the batch changes nothing but text (documents, comments), add `--no-tests`. FILE is the maintainer's own list outside the repository; without one, ask for it, or say in your report that private words were not compared. A word that a later commit took away counts too, since the history is published: that commit is made anew. Wait for the last line. A result was once reported from a run that had not ended, and two tests in it had failed. To stop a run, end the process id in its first line and no other: somebody once ended "all test processes" by a name pattern and took five other sessions down with them.
4. Before each release, and whenever the batch changes `kagkit/adapters/vcs/git_env.py`: the git tests and the first steps of the README once more with Apple's own git, on a Mac. `docs/releasing.md`, step 2, has the commands. Never the tests alone: they switch the computer's git settings off, and so passed while a Mac without Homebrew's git stopped at the very first question of a published `main`.
5. Go through the Windows list below for everything in `git diff origin/next...C`, not only the last commit. Nothing on this computer finds these, and Windows itself is tested only before a release, when many batches have come together. If you find one, stop: the writer repairs it, and you begin again with the new commit.
6. Repeat step 1. Then `git push origin C:refs/heads/next`. Never with force: other branches already stand on what is there.

## A step of the coming version

What is merged for a version goes to `release/X.Y.Z` and must be pushed after every merge, not at the end. `docs/releasing.md`, 「반드시 보이는 곳에서 만들기」, has the rule and the commands. The whole run comes once, before the release.

## After the push

Nothing starts on GitHub. Done means: `git ls-remote origin refs/heads/next` shows C. Report C and the last line of verify. Windows, Linux and macOS together belong to the skill `release`: the owner found that three systems for each small change waste a great deal of time.

## Windows list

Each of these passed on macOS and Linux and turned the Windows jobs red:

- a path joined with `os.devnull`: `nul` is a name in no folder. Use an empty file.
- a `skipIf` that ended up on another class when a class was put between: look at what stands under each decorator.
- line ends changed twice: replacing `\n` with `\r\n` in bytes that already hold `\r\n`. Bring them to `\n` first.
- a path looked for in JSON text: there each backslash is doubled. Parse the JSON, then compare.
