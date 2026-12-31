---
name: who-does-what
description: See who works on what in Gungye Wiki, bundle issues into a task, plan an improvement or a rebuild, take a task, report, hand it on. For its maintainers and steady contributors. "누가 뭐 하고 있어?", "이거 내가 할게", "이슈 묶어 줘", "오늘 뭐부터 하지?", "여기까지 했어", "who is on this?".
---

# who-does-what

Several people, each with their own AI program, change Gungye Wiki at the same time. The rule for all of them is in `CONTRIBUTING.md`, "작업은 이슈에서 시작합니다". This page says what you do for your user. **What is not on the board does not exist for the others**. Open the board linked in `CONTRIBUTING.md`.

- **Issue**: one wish or fault. Anybody opens it at any time. It is not on the board.
- **Task**: what one person does in one go. It is an issue with the label `task` and a title that begins with `[작업]`. It bundles related issues as its sub-issues, or it is an improvement, a rebuild or an experiment that comes from no issue. Only tasks are on the board.

The board needs a login with one more right. When a command says so, the user runs `gh auth refresh -s project` themselves.

## At the start of a session

1. The board: `gh project item-list 7 --owner ko-itbuddy --limit 100 --format json --jq '.items[] | [.status, (.assignees // [] | join(",")), .content.number, .title] | @tsv'`. Before reporting, compare open issues with `git log origin/main..origin/release/X.Y.Z` and check every parent’s `completed == total` as described below. Close verified completions. Tell the user in a few lines what they have taken, what the others are on, and what waits for their look.
2. Does the user have a task in 하는 중? `git fetch` its `release/X.Y.Z` and merge it before going on. A measurement on an old version says nothing about the new one.

## Make a task

1. Issues that are in no task yet: `gh issue list --repo ko-itbuddy/gungye-wiki --search "no:parent-issue -label:task -label:release" --limit 100`. Read them; related are those that change the same place, or that somebody would test together.
2. Show the user the bundle: which issues, in which order, why together. Group issues that touch the same area or share a test pass without a count limit. Never split a fault or wish to defer part of it. Issues of different versions do not go together before the maintainer who leads the version has moved them.
3. After a yes: `gh issue create --repo ko-itbuddy/gungye-wiki --label task --title "[작업] ..." --body-file FILE --project "Gungye Wiki 현황판"`, with `--milestone vX.Y.Z` when the version is known. Then `gh issue edit NUMBER --add-sub-issue 12,34`.
   An improvement, a rebuild or an experiment is made the same way, without sub-issues. It says what is bad today and how that shows, what will be different, what must not change, and what proves that it is done. An experiment may end with "not worth it"; it says beforehand which number decides.
4. Every task says under "고칠 곳" which folders or files it will change, and under "겹치는 작업" which open tasks change the same ones and who goes first. Look: `git grep -l NAME` for what the issues name, then compare with the open tasks. Write the number into the other task too.
5. The kind: `gh project item-edit 7 --owner ko-itbuddy --url ISSUE-URL --field "종류" --value "..."`, one of 이슈 묶음, 새 기능, 개선, 개편, 실험.

During development, coordinate new related issues with the assignee and update the pinned checklist. Freeze the batch when final three-OS verification starts, except for release blockers.

## Take a task

1. Has its version begun: is there a `release/X.Y.Z` on GitHub and a pinned issue that names who leads? If not, only the owner can start it. Is nobody assigned, to the task or to one of its sub-issues? An assignee in 할 일 has it planned: ask there in a comment, do not begin. Does no task in 하는 중 or 확인 중 change the same files? Read its "겹치는 작업" and those tasks as they are today. Otherwise stop and talk there first: the one that began first merges first, unless both write something else.
2. After the user's yes do all three at once, before the first change:
   - `gh issue edit NUMBER --add-assignee @me`
   - `gh project item-edit 7 --owner ko-itbuddy --url ISSUE-URL --field Status --value "하는 중"`
   - a comment of three lines: `제가 할게요`, what is done first, which folders or files change and in which branch.
3. Branch and pull request as in the skill `contribute`.

Finish one task before taking the next. Two at a time only when one waits for somebody.

## While it goes on

- Open the draft pull request with the first commit. Under "이슈 / Issue" write the number of the task and of the sub-issues that it settles.
- One comment in the task when the user stops for the day, is stuck, or finds what others should know: what is done, what comes next, what is needed and from whom. Numbers with the version they were measured on. No diary of every commit.
- The plan changes, other files are needed? Say it in the task before you do it.
- A new wish or fault on the way becomes its own issue; the task stays as it is.
- Nothing private: no company data, no text from chats, no unrepaired security fault (`SECURITY.md`).

## Move the card

Whoever does the task moves its card in the same moment. The columns:

| Column | When |
|---|---|
| 할 일 | nobody has it |
| 하는 중 | somebody is assigned and has begun |
| 확인 중 | the pull request is no draft any more and names a reviewer, `gh pr edit N --add-reviewer LOGIN`; the writer does not review |
| 합침 | every sub-issue is merged into `release/X.Y.Z` and closed, and the result stands on the task; the version is not out |
| 끝 | the version is out, or the task was closed because it will not be done |

After every merge into `release/X.Y.Z`, the merger acts immediately. GitHub auto-closes `Fixes #N` only on `main`.

1. Close each sub-issue that the pull request settled: `gh issue close N --reason completed --comment "release/X.Y.Z에 들어갔습니다(PR #N)."`
2. Comment the result on the task: how it was before, how it is now, the pull request, what is left.
3. Check the parent `[작업]` with `gh api repos/{owner}/{repo}/issues/N --jq .sub_issues_summary`. If `total > 0` and `completed == total`, close it immediately and move the card to 합침. With zero children, verify the stated completion criteria first. Keep unfinished work in 하는 중.

Cannot go on? Comment how far it is and where the branch lies, take the user off as assignee, card back to 할 일. In 하는 중 for more than three days without a word? Ask there, friendly; the maintainer who leads the version decides. What else can happen (urgent fault, no review, not worth it, external blocker) stands in the table in `CONTRIBUTING.md`.

## Does the board tell the truth?

Before reporting and at session end, compare `git log origin/main..origin/release/X.Y.Z` and merged PRs with open issues. Close settled issues with evidence, then repeat the parent check above (`completed == total` for nonempty tasks). Check that each task in 하는 중 or 확인 중 has an assignee and each open PR has a task except typos and single issues from guests. Clear stale cards from published versions. Prioritize urgent faults, then follow the pinned order. Correct your own cards immediately and coordinate changes to others’ cards with them.
