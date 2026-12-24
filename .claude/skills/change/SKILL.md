---
name: change
description: Bring a change into AnchorWiki, from the brief to the merge, and measure it when it changes wording or search. For its maintainers only.
---

# change

For the AnchorWiki repository itself. Four parts: who decides, who writes, who reviews, who merges. Look first for what earlier work taught about it (step 7 has the place). The writer is never the reviewer, and the merge is done by somebody else than the writer. "Another agent" with a fresh context counts as somebody else.

1. **Brief.** The work is a task on the board with a milestone, an assignee and a comment that says which files change: the rule in `CONTRIBUTING.md` holds for us too. Write down what is wrong and how it shows, what was decided and why, which files belong to the writer, what must not change, and what proves that it is done. Two writers were once at work in the same four files.
2. **Branch.** One of its own, in its own worktree, from the published `release/X.Y.Z` that the milestone names. A branch that stood on a commit which was taken back had to be moved before anybody could push.
3. **Test first.** Write the test, see it fail for the reason you expect, then change the product. Every test of the guard hook passed while one kind of command could still write to a protected file: no test had tried it. Before you write a reader, a check, a parser or a lock of your own, look whether Python's own library has it, then a kept library with a fitting licence; own code only when neither fits, and the pull request says why. Then run the tests of what you touched (`git grep -l NAME tests`), `uv run scripts/project.py --check` and `uv run scripts/security_audit.py --include-git-history`, and nothing more: whole runs of several writers at once brought one computer to a load of 60 on 12 cores.
4. **Review.** Give a fresh reviewer the brief and the diff, not your opinion of it: a reviewer who is told the answer confirms it. Three places come first. A line added to a list of exceptions in a test: run it and see whether its reason is true. A check that reads text: it walks over the lines or pieces once, no pattern repeats a repeated group, and a long hostile text ends in time. A change to what every output shows: list the places where a person decides by what is shown, and look at each. A second one is needed when the change touches what is trusted or started, private content, deletion, or the stored format. After a writer had reported "done", a fresh reviewer found that a shortened answer said "no match" although facts had been cut, and that it named a private knowledge base.
5. **Findings.** The reviewer shows each finding by running it. The writer repairs it with a test or says why it is none; the reviewer looks again. Tell the reviewer to whom the report goes, and ask again when none comes: no report is not a pass. In the trial of this page the report went to somebody else and the repair was committed without a second look.
6. **Merge.** It goes in by a pull request into that `release/X.Y.Z`. For somebody else's, run every check of the skill `publish` on its commits before the merge (authors, private words, history), for a merged commit cannot be taken back. Whoever merges brings the newest published state of it into the branch and runs the same light checks on the result, also when there was nothing to merge. The whole run is not yours: it comes once, before the release, because two branches that were each green failed together, twice in two days.
7. **Keep what it taught.** When something failed twice, was corrected by the owner, or a claim turned out wrong, write it down in the same turn as one action for the next time. A lesson that a program can check becomes a check that stops; one that it cannot goes as one sentence to the step of the skill where it is needed, never into a list of its own. Forty lessons once stood in a list and came back again and again, because no step asked for them.

People from outside work here too. A folder that an open pull request or a claimed issue touches (`gh pr list`, `gh issue list`) is not changed without a word in that issue first; `docs/contributing/areas.md` promises it. After a merge into `release/X.Y.Z`, look whether open pull requests collide now and say so there. A contributor's sentence for users stands in the text of the pull request: whoever merges moves it into `CHANGELOG.md`.

Done means: the light checks ended with 0 on the merged commit, the reviewer has seen every repair, and `CHANGELOG.md` says what a user notices (nothing for a tool of the maintainers). Publishing is the skill `publish`.

Stop and ask the owner when the brief and the code contradict each other, when the change needs something the brief forbids, or when existing knowledge bases would have to be migrated.

## When wording for a model, or the search, changes

Tests cannot see this: a wording that looked better and passed every test made a small model answer "not recorded" for 7 of 40 facts that were there.

1. Let somebody who sees only the sources write new questions: not the new text, not the knowledge base. A rule found with one set of questions was right for 30 of 34 there and for 11 of 15 new ones. About a third ask for things that are not recorded, among them near misses, since people ask for what nearly exists.
2. Never use `examples/*/eval.blind.json` for this and never print it. Once read, it measures nothing.
3. Answer all questions with the old and with the new state, the same model, a fresh context each, three times. Include a small model: the large ones hid the fault above.
4. Count apart: right answers to recorded things, and invented answers to unrecorded ones. One sum hides which of the two moved. Check that every answer has a verdict: a grader once left out three.
5. Write the numbers into `docs/design.md`, with how many questions and runs, also when the idea is dropped. A list of the words that no shown row holds looked useful, but in 19 of 30 cases it named a word that the right row says in other words. With the numbers there, nobody has to try it again.
6. Keep the new state only when neither count is worse. With few questions, say that it is no proof.
