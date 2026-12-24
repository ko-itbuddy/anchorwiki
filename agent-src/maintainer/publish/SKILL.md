---
name: publish
description: Bring one tested batch of AnchorWiki to next. For its maintainers only.
disable-model-invocation: true
---

# publish

For the AnchorWiki repository itself. Work goes to the `release/X.Y.Z` of its milestone. Users pull `main`, which only the skill `release` moves: unfinished work once reached everybody who updated, under the number of a release that was not out. Every merged step goes out at once, not at the end; `docs/releasing.md`, 「반드시 보이는 곳에서 만들기」, has the rule. Take the merged commit and use its full id (`C` below) in every step, because a branch name can move between the test and the push.

## Before the push

Each command must end with exit code 0. Otherwise stop there and show its output.

1. `git fetch origin`, then `git merge-base --is-ancestor origin/release/X.Y.Z C`. If not, the branch has moved: merge it in and begin again with the new commit. Two good branches failed together after a merge twice in two days.
2. `uv run scripts/skill_share.py budget` in a folder that stands on C: a line too many in the rules was once found only by the whole run before a release, and all of it began anew. Then `uv run scripts/security_audit.py --include-git-history`. They come first because they take seconds and a pushed commit cannot be taken back. It looks at every local branch: a login-like address once stayed in the history after the file was corrected. Then the commit is made anew, by its author, on every branch that holds it.
3. `uv run python tests/verify.py C --private-words FILE --no-tests`. Leave out `--no-tests` when no pull request has run every test on Linux for this merge, unless it changes nothing but text. FILE is the maintainer's own list outside the repository; without one, ask for it, or say in your report that private words were not compared. A word that a later commit took away counts too, since the history is published: that commit is made anew. Wait for the last line, and read `failed=` and the FAIL lines in it: `tests=n/n` counts the files that ran, not those that passed. A result was once reported from a run that had not ended, and two tests in it had failed. To stop a run, end the process id in its first line and no other: somebody once ended "all test processes" by a name pattern and took five other sessions down with them.
4. Before each release, and whenever the step changes `kagkit/adapters/vcs/git_env.py`: the git tests and the first steps of the README once more with Apple's own git, on a Mac. `docs/releasing.md`, step 2, has the commands. Never the tests alone: they switch the computer's git settings off, and so passed while a Mac without Homebrew's git stopped at the very first question of a published `main`.
5. Go through the Windows list below for everything in `git diff origin/release/X.Y.Z...C`, not only the last commit. Nothing on this computer finds these, and Windows itself is tested before a release at most, and before 1.0.0 often not at all. If you find one, stop: the writer repairs it, and you begin again with the new commit.
6. `uv run python tests/check_release.py push X.Y.Z C --private-words FILE`. It looks once more whether the branch only moves forward, at the addresses of the authors, at private words and at the security look, names all that is missing and pushes only when nothing is. An address of a contributor who agreed that all may see it: `--author ADDRESS`. Never push by hand and never with force: other branches already stand on what is there.

## After the push

Nothing starts on GitHub. Done means: `git ls-remote origin refs/heads/release/X.Y.Z` shows C, and the box in the pinned issue is ticked. Report C and the last line of verify. The whole run belongs to the skill `release`: the owner found that it wastes a great deal of time for each small change.

## Windows list

Each of these passed on macOS and Linux and turned the Windows jobs red:

- a path joined with `os.devnull`: `nul` is a name in no folder. Use an empty file.
- a `skipIf` that ended up on another class or test when something was put between: look at what stands under each decorator. `tests/test_runs_on_windows.py` finds it for the next two points.
- `os.mkfifo`, `os.getuid` and others that `os` does not have there: the test needs a `skipUnless(hasattr(os, ...))`.
- `chmod(0)` closes no folder and no file there: a test that needs a closed one asks for the system first.
- a message that names the program `git`: there it may say `git.exe`. Compare the name without its ending.
- line ends changed twice: replacing `\n` with `\r\n` in bytes that already hold `\r\n`. Bring them to `\n` first.
- a path looked for in JSON text: there each backslash is doubled. Parse the JSON, then compare.
