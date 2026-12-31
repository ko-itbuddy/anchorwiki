---
name: publish
description: Push one checked step of Gungye Wiki to its release branch. For its maintainers only.
disable-model-invocation: true
---

# publish

For the Gungye Wiki repository itself. Work goes to the `release/X.Y.Z` of its milestone. Users pull `main`, which only the skill `release` moves, so that nobody gets unfinished work. Every merged step goes out at once, not at the end; `docs/releasing.md`, 「반드시 보이는 곳에서 만들기」, has the rule. Take the merged commit and use its full id (`C` below) in every step, because a branch name can move between the test and the push.

## Before the push

Each command must end with exit code 0. Otherwise stop there and show its output.

1. `git fetch origin`, then `git merge-base --is-ancestor origin/release/X.Y.Z C`. If not, the branch has moved: merge it in and begin again with the new commit: two good branches can fail together.
2. `uv run scripts/skill_share.py budget` in a folder that stands on C, then `uv run scripts/security_audit.py --include-git-history`. They come first because they take seconds and a pushed commit cannot be taken back. The audit looks at every local branch: what it finds in the history, although the file is corrected, needs the commit made anew, by its author, on every branch that holds it.
3. `uv run python tests/verify.py C --private-words FILE --no-tests`. Keep `FILE` in a permanent user-only config path (`~/.config/gungye-wiki/private-words.txt`, mode `0600`), never in `/tmp`, and check local session records before asking again if a temporary path disappears. <!-- lesson:ee49f7 --> The tests come once, before the release. FILE is the maintainer's own list outside the repository; without one, ask for it, or say in your report that private words were not compared. A word that a later commit took away counts too, since the history is published: that commit is made anew. Wait for the last line, and read `failed=` and the FAIL lines in it: `tests=n/n` counts the files that ran, not those that passed. To stop a run, end the process id in its first line and no other, never by a name pattern: that ends other sessions too.
4. Before each release, and whenever the step changes `gungye_wiki/adapters/vcs/git_env.py`: the git tests and the first steps of the README once more with Apple's own git, on a Mac. `docs/releasing.md`, step 2, has the commands. Never the tests alone: they switch the computer's git settings off, and so pass where a Mac without Homebrew's git stops at the first question.
5. Go through the Windows list below for everything in `git diff origin/release/X.Y.Z...C`, not only the last commit. Nothing on this computer finds these, and Windows itself is tested once, before the release. If you find one, stop: the writer repairs it, and you begin again with the new commit.
6. `uv run python tests/check_release.py push X.Y.Z C --private-words FILE`. It looks once more whether the branch only moves forward, at the addresses of the authors, at private words and at the security look, names all that is missing and pushes only when nothing is. An address of a contributor who agreed that all may see it: `--author ADDRESS`. Never push by hand and never with force: other branches already stand on what is there.

## After the push

Nothing starts on GitHub. Done means: `git ls-remote origin refs/heads/release/X.Y.Z` shows C, and the box in the pinned issue is ticked. Report C and the last line of verify. The whole run belongs to the skill `release`.

## Windows list

Each of these passes on macOS and Linux and fails on Windows:

- a path joined with `os.devnull`: `nul` is a name in no folder. Use an empty file.
- a `skipIf` that ended up on another class or test when something was put between: look at what stands under each decorator. `tests/test_runs_on_windows.py` finds it for the next two points.
- `os.mkfifo`, `os.getuid` and others that `os` does not have there: the test needs a `skipUnless(hasattr(os, ...))`.
- `chmod(0)` closes no folder and no file there: a test that needs a closed one asks for the system first.
- a message that names the program `git`: there it may say `git.exe`. Compare the name without its ending.
- line ends changed twice: replacing `\n` with `\r\n` in bytes that already hold `\r\n`. Bring them to `\n` first.
- a path looked for in JSON text: there each backslash is doubled. Parse the JSON, then compare.
