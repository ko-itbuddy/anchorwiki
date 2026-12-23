---
name: publish
description: Bring one tested commit of AnchorWiki to main and follow its CI to the end. For its maintainers only.
disable-model-invocation: true
---

# publish

For the AnchorWiki repository itself. Users pull `main`, so this push is the delivery. Pick one commit and use its full id (`C` below) in every step, because a branch name can move between the test and the push.

## Before the push

Each command must end with exit code 0. Otherwise stop there and show its output.

1. `git fetch origin`, then `git merge-base --is-ancestor origin/main C`. If not, `main` has moved: merge it in and begin again with the new commit. Two good branches failed together after a merge twice in two days.
2. `uv run scripts/security_audit.py --include-git-history`. It comes first because it takes seconds and a pushed commit cannot be taken back. It looks at every local branch: a login-like address once stayed in the history after the file was corrected. Then the commit is made anew, by its author, on every branch that holds it.
3. `uv run python tests/verify.py C --private-words FILE`. FILE is the maintainer's own list outside the repository; without one, ask for it, or say in your report that private words were not compared. A word that a later commit took away counts too, since the history is published: that commit is made anew. Wait for the last line. A result was once reported from a run that had not ended, and two tests in it had failed. To stop a run, end the process id in its first line and no other: somebody once ended "all test processes" by a name pattern and took five other sessions down with them.
4. Go through the Windows list below for everything in `git diff origin/main...C`, not only the last commit. Nothing on this computer finds these. If you find one, stop: the writer repairs it, and you begin again with the new commit.
<!-- Open: whether a check branch has to pass CI before main. When decided, the step goes here. -->
5. Repeat step 1. Then `git push origin C:refs/heads/main`. Never with force: people have already pulled what is there.

## After the push

1. `gh run list --commit C --json databaseId,workflowName,status,conclusion`, then `gh run watch ID --exit-status` until it ends. On one day seven pushes in a row went out while CI was red.
2. Done means: `origin/main` is C and its CI run says `success`. Report C, the last line of verify and the run.

## When CI is red

`main` stays closed to everything but the repair, because the next push hides which commit broke it.

1. `gh run view ID --log-failed`. Name the job, the test and the first error, not the last one: later ones are often only consequences.
2. Decide what is wrong, the test or the product, and say what shows it. If a user on that system would meet the fault, it is the product. Do not weaken or skip the test to get green.
3. Reproduce it here with a small test. If only the other system can show it, imitate the difference (a backslash path, CRLF bytes, a denied folder) and say that it is imitated.
4. Look for the same pattern everywhere with `git grep`, and go through the Windows list again. One red run was repaired and the next was red at another line of that list.
5. The test has to fail without the repair and pass with it. Then go through "Before the push" again, whole.
6. A job that never started (no runner came) is no test result: start it again with `gh run rerun ID --failed`.

## Windows list

Each of these passed on macOS and Linux and turned the Windows jobs red:

- a path joined with `os.devnull`: `nul` is a name in no folder. Use an empty file.
- a `skipIf` that ended up on another class when a class was put between: look at what stands under each decorator.
- line ends changed twice: replacing `\n` with `\r\n` in bytes that already hold `\r\n`. Bring them to `\n` first.
- a path looked for in JSON text: there each backslash is doubled. Parse the JSON, then compare.
