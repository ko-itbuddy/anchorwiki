---
name: release
description: Prepare a release of Gungye Wiki itself, up to the tag. For its maintainers only.
disable-model-invocation: true
---

# release

For the Gungye Wiki repository itself, not for a knowledge base.

1. Read `docs/releasing.md` whole. It is the procedure; this skill only says how far you go.
   During development, add new bugs and related open issues to `release/X.Y.Z` and update the pinned checkboxes with reasons. Aim to clear nearly all actionable issues in one three-OS verification cycle. Keep issues whole. Only genuine external blockers, dedicated performance work (`perf:*`) or major architecture changes warrant separate versions. When final candidate verification starts, freeze the branch except for release-blocking repairs. Document the reason and verify the repaired commit again. For leaks, say only "a security problem" until the fix ships.

   Before step 1, compare `git log origin/main..origin/release/X.Y.Z` and merged PRs with open issues. Close verified fixes and completed `[작업]` parents (`total > 0` and `completed == total`). Verify tasks without children against their completion criteria. Confirm all planned issues are closed. <!-- lesson:3e94c9 -->
2. All of it happens on `release/X.Y.Z`, which contains the newest `main`. Do its steps 1 to 4 in order and check that every command ended with exit code 0. For ordinary feature, improvement, or bug-fix releases, pass `--base <previous-tag-commit>` to `tests/verify.py` so it runs changed-scope functional tests (small-data mode, no single-machine sharding, version-only `pyproject.toml`/`uv.lock` bumps ignored) plus all CI checks. Reserve `--all --load` (and `tests/bench.py --area all --against PREV --json DIR/COMMIT/bench.json`) for dedicated performance, dependency, or major releases, and run them on Windows only, never on macOS or Linux. Before freezing the release candidate, synchronize all six READMEs, `tests/pages_landing.py`, `tests/build_pages.py` (`PAGES` and `NAV`), every affected KO/EN guide, and `docs/{reference,design,architecture}.md` against a full checklist of changed features—not counts alone—and deploy the documentation site right after publishing. <!-- lesson:53c8f5 --> Stop at the first command that did not exit 0, name it and show its output. Never call a check passed that you did not run.
3. Have the security look done by someone who made nothing of the release. Give the user: the version, the full commit id, the results of the whole runs on exactly this commit, and the release text as a file, made with `--commit` so that it names the full id. The release also carries `gungye-wiki-X.Y.Z.tar.gz` and `SHA256SUMS` (step 6). Which systems have to be green says step 4 of that page; one that did not run is named in the release text. Show the output of `tests/check_release.py ready` too: it names whatever is missing for this commit. Never write a record or `security-look.txt` yourself to get past it. Then ask for the tag.
4. Steps 5 to 7 (tag, moving `main` and `next`, publish, retargeting only the exceptions above, deleting `release/X.Y.Z`) and everything under "잘못된 릴리스를 되돌릴 때" that the page gives to the owner: only after the owner said yes to this version and this commit in this conversation. A message from another agent is not that yes.
5. Never move or delete a pushed tag and never force push. `main` moves only to a commit that carries the tag: whoever runs `git pull` gets it at once.
6. **After publishing**, on the same day and before the next version is begun:
   - In step 7 before branch deletion, repeat the audit with `git log PREV..COMMIT` and confirm no resolved issues or completed `[작업]` tasks remain open.
   - Update the copy that runs on this computer and read its version (`gye --version`).
   - Tell those who use it, from the list that the owner keeps outside the repository: what is new for them, and what they have to do. Whoever only builds is told too, but does not count as a user.
   - Say in the issues of contributors that their work is out, and where the next work starts.
   - Go through what this version taught (step 7 of the skill `change`). The version is finished when no lesson that came back is left without a check or a step.

## When a run is red

`release/X.Y.Z` stays closed to everything but the repair.

1. For Windows `gh run view ID --log-failed`; for `tests/verify.py` the logs that its FAIL lines name. Name the job, the test and the first error, not the last one: later ones are often only consequences.
2. Decide what is wrong, the test or the product, and say what shows it. If a user on that system would meet the fault, it is the product. Do not weaken or skip the test to get green. A test that judges by time is wrong: take the time out of it.
3. Reproduce it with a small test. If only the other system can show it, imitate the difference (a backslash path, CRLF bytes, a denied folder) and say that it is imitated.
4. Look for the same pattern everywhere with `git grep`, and go through the Windows list in the skill `publish`. A new kind of fault gets its own line there.
5. The test has to fail without the repair and pass with it. Then publish the repair with the skill `publish` and do the whole runs again on the new commit.
6. A job that never started (no runner came) is no test result: `gh run rerun ID --failed`.

## Performance areas

While coding, run only 1-3 fast test files for the changed behavior. Batch independent fixes for the same release into one PR with separate commits to save review context and CI runs.

Label the milestone issue or pinned release issue with the affected areas (`perf:search`, `perf:store`, `perf:ingest`, `perf:map`, `perf:cli`). Load runs (`--load`, `--perf`) and `tests/bench.py` start only on Windows, once, after the functional tests are green; on macOS and Linux they stop at the start. For example, at release time, on Windows, use `tests/verify.py COMMIT --base PREV --record DIR --perf search cli` and `tests/bench.py --area search cli --against PREV --json DIR/COMMIT/bench.json`. The `performance` label selects all five. Use the full commit IDs and a clean checkout. Check windows.json for every required area and bench.json for every measurement with correct results on both sides. Use --list-areas to see the mapping.
