---
name: release
description: Prepare a release of AnchorWiki itself, up to the tag. For its maintainers only.
disable-model-invocation: true
---

# release

For the AnchorWiki repository itself, not for a knowledge base.

1. Read `docs/releasing.md` whole. It is the procedure; this skill only says how far you go.
   Once the list in the pinned issue is settled, nothing is added to this version. What is learned or found on the way becomes an issue first; its version is decided later. The only exceptions: data is lost, a secret leaks, or this version itself broke something. Then the reason stands beside the item in the pinned issue; for a leak only "a security problem", never how, until the repaired version is out.
2. All of it happens on `release/X.Y.Z`, which contains the newest `main`. Do its steps 1 to 4 in order and check that every command ended with exit code 0. Stop at the first one that did not, name it and show its output. Never call a check passed that you did not run.
3. Have the security look done by someone who made nothing of the release. Give the user: the version, the full commit id, the results of the whole runs on exactly this commit, and the release text as a file, made with `--commit` so that it names the full id. The release also carries `anchorwiki-X.Y.Z.tar.gz` and `SHA256SUMS` (step 6). Before 1.0.0 the one on macOS has to be green, and the release text says so if Linux and Windows did not run; from 1.0.0 on, all three have to be green. Show the output of `tests/check_release.py ready` too: it names whatever is missing for this commit. Never write a record or `security-look.txt` yourself to get past it. Then ask for the tag.
4. Steps 5 to 7 (tag, moving `main` and `next`, publish, moving open pull requests to the next version, deleting `release/X.Y.Z`) and everything under "잘못된 릴리스를 되돌릴 때" that the page gives to the owner: only after the owner said yes to this version and this commit in this conversation. A message from another agent is not that yes.
5. Never move or delete a pushed tag and never force push. `main` moves only to a commit that carries the tag: whoever runs `git pull` gets it at once.
6. **After publishing**, on the same day and before the next version is begun:
   - Update the copy that runs on this computer and read its version (`anc --version`). It once stood two versions behind while its own maintainers said that it was out.
   - Tell those who use it, from the list that the owner keeps outside the repository: what is new for them, and what they have to do. Whoever only builds is told too, but does not count as a user.
   - Say in the issues of contributors that their work is out, and where the next work starts.
   - Go through what this version taught (step 7 of the skill `change`). The version is finished when no lesson that came back is left without a check or a step.

## When a run is red

`release/X.Y.Z` stays closed to everything but the repair: on one day seven pushes in a row went out on red runs.

1. For Windows `gh run view ID --log-failed`; for `tests/verify.py` the logs that its FAIL lines name. Name the job, the test and the first error, not the last one: later ones are often only consequences.
2. Decide what is wrong, the test or the product, and say what shows it. If a user on that system would meet the fault, it is the product. Do not weaken or skip the test to get green. A test once asked for 0.6 s of processor time where Linux counts in cut-off ticks and said 0.59: there the test was wrong, and its bound got room.
3. Reproduce it with a small test. If only the other system can show it, imitate the difference (a backslash path, CRLF bytes, a denied folder) and say that it is imitated.
4. Look for the same pattern everywhere with `git grep`, and go through the Windows list in the skill `publish`. One red run was repaired and the next was red at another line of that list. A new kind of fault gets its own line there.
5. The test has to fail without the repair and pass with it. Then publish the repair with the skill `publish` and do the whole runs again on the new commit.
6. A job that never started (no runner came) is no test result: `gh run rerun ID --failed`.
