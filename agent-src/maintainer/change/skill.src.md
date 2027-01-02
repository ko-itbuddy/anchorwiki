---
name: change
description: Bring a change into Gungye Wiki, from the brief to the merge, and measure it when it changes wording or search. For its maintainers only.
---

# change

For the Gungye Wiki repository itself. Four parts: who decides, who writes, who reviews, who merges. Look first for what earlier work taught about it (step 7 has the place). The writer is never the reviewer, and the merge is done by somebody else than the writer. "Another agent" with a fresh context counts as somebody else.

1. **Brief.** The work is a task on the board with a milestone, an assignee and a comment that says which files change: the rule in `CONTRIBUTING.md` holds for us too. Write down what is wrong and how it shows, what was decided and why, which files belong to the writer, what must not change, and what proves that it is done. Keep the fix whole and batch non-conflicting commits into one PR. Never create sub-issues to defer part of a fix. Name who will close settled sub-issues and check the parent `[작업]` immediately after merging into `release/X.Y.Z`.
2. **Branch.** One of its own, in its own worktree, from the published `release/X.Y.Z` that the milestone names.
3. **Test first.** Write the test (prefer fast in-memory checks over temp-git subprocesses), see it fail for the reason you expect, then change the product. Before editing a shared rule, list every symmetric adapter and caller in one table and fix them together in one pass. Before you write a reader, a check, a parser or a lock of your own, look whether Python's own library has it, then a kept library with a fitting licence; own code only when neither fits, and the pull request says why. Then run only the fast functional tests for the behavior you changed (load tests run in small-data functional mode by default; never pass `--all`, `--load`, or run `tests/bench.py` during feature/fix rounds), `uv run scripts/project.py --check` and `uv run scripts/security_audit.py --include-git-history`, and nothing more.
4. **Review.** Give a fresh reviewer the brief and the diff, not your opinion of it: a reviewer who is told the answer confirms it. On follow-up rounds, ask for a delta check of the changed commit only (save the full-branch audit for once before release). Three places come first. A line added to a list of exceptions in a test: run it and see whether its reason is true. A check that reads text: it walks over the lines or pieces once, no pattern repeats a repeated group, and a long hostile text ends in time. A change to what every output shows: list the places where a person decides by what is shown, and look at each. A second one is needed when the change touches what is trusted or started, private content, deletion, or the stored format.
5. **Findings.** The reviewer shows each finding by running it. The writer repairs it with a test or says why it is none; the reviewer looks again. Tell the reviewer to whom the report goes, and ask again when none comes: no report is not a pass.
6. **Merge.** It goes in by a pull request into that `release/X.Y.Z`. For somebody else's, run every check of the skill `publish` on its commits before the merge (authors, private words, history), for a merged commit cannot be taken back. Whoever merges brings the newest published state of it into the branch and runs the same light checks on the result, also when there was nothing to merge. The whole run is not yours: it comes once, before the release, because two branches that are each green can fail together. Group non-conflicting commits in one PR and reject splits that defer part of a fix. Immediately after merging, close settled sub-issues with the version and PR number. Check the parent `[작업]` and close it when `total > 0` and `completed == total`. Verify tasks without children against their stated criteria. Move completed cards to 합침.
7. **Keep what it taught.** When something failed twice, was corrected by the owner, or a claim turned out wrong, write it down in the same turn as one action for the next time. A lesson that a program can check becomes a check that stops; one that it cannot goes as one sentence to the step of the skill where it is needed, never into a list of its own.

People from outside work here too. A folder that an open pull request or a claimed issue touches (`gh pr list`, `gh issue list`) is not changed without a word in that issue first; `docs/contributing/areas.md` promises it. After a merge into `release/X.Y.Z`, look whether open pull requests collide now and say so there. A contributor's sentence for users stands in the text of the pull request: whoever merges moves it into `CHANGELOG.md`.

Done means: the light checks ended with 0 on the merged commit, the reviewer has seen every repair, and `CHANGELOG.md` says what a user notices (nothing for a tool of the maintainers). Publishing is the skill `publish`.

Stop and ask the owner when the brief and the code contradict each other, when the change needs something the brief forbids, or when existing knowledge bases would have to be migrated.

## When wording for a model, or the search, changes

Tests cannot see this: a wording that passes every test can make a small model answer "not recorded" for facts that are there.

1. Let somebody who sees only the sources write new questions: not the new text, not the knowledge base. A rule found with one set of questions does worse on new ones. About a third ask for things that are not recorded, among them near misses, since people ask for what nearly exists.
2. Never use `examples/*/eval.blind.json` for this and never print it. Once read, it measures nothing.
3. Answer all questions with the old and with the new state, the same model, a fresh context each, three times. Include a small model: the large ones hide such faults.
4. Count apart: right answers to recorded things, and invented answers to unrecorded ones. One sum hides which of the two moved. Check that every answer has a verdict.
5. Write the numbers into the issue, with how many questions and runs, also when the idea is dropped. Then nobody has to try it again.
6. Keep the new state only when neither count is worse. With few questions, say that it is no proof.

## Performance areas

While coding, run only 1-3 fast test files for the changed behavior. Batch independent fixes for the same release into one PR with separate commits to save review context and CI runs.

Label the milestone issue or pinned release issue with the affected areas (`perf:search`, `perf:store`, `perf:ingest`, `perf:map`, `perf:cli`). Load runs (`--load`, `--perf`) and `tests/bench.py` start only on Windows, once, after the functional tests are green; on macOS and Linux they stop at the start. For example, at release time, on Windows, use `tests/verify.py COMMIT --base PREV --record DIR --perf search cli` and `tests/bench.py --area search cli --against PREV --json DIR/COMMIT/bench.json`. The `performance` label selects all five.
