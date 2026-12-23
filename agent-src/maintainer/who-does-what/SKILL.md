---
name: who-does-what
description: See who works on what in AnchorWiki, take work, report on it, hand it on. For its maintainers and steady contributors. "누가 뭐 하고 있어?", "이거 내가 할게", "오늘 뭐부터 하지?", "여기까지 했어", "who is on this?".
---

# who-does-what

Several people, each with their own AI program, change AnchorWiki at the same time. Everybody sees who does what on one page: https://github.com/users/ko-itbuddy/projects/7. Nobody writes that page. A program calculates it from the issues and pull requests, so **what is not in an issue does not exist for the others**. Once sixty issues were open and not one had a name on it.

| Column | It stands there because |
|---|---|
| 할 일 | nobody is assigned |
| 하는 중 | somebody is assigned, or a draft pull request names the issue |
| 확인 중 | a pull request that is no draft names it |
| 합침 | a merged pull request said `Closes #N`; the version is not out |
| 끝 | the issue is closed |

## At the start of a session

1. `gh issue list --repo ko-itbuddy/anchorwiki --state open --limit 100 --json number,title,assignees,milestone,updatedAt` and `gh pr list --repo ko-itbuddy/anchorwiki`. Tell the user in a few lines: what they have taken, what the others are on, what waits for their look.
2. `git fetch` the `release/X.Y.Z` of the work and merge it before going on. A measurement on an old version says nothing about the new one.

## Before the first change, an experiment too

1. Find the issue or open one: what for, what proves that it is done. An experiment gets an issue as well; its result may be "not worth it".
2. Is somebody else assigned? Stop and talk there. Does the work touch files of an issue that is in work? Say so in both issues first.
3. After the user's yes comment exactly `제가 할게요` as the first words. The program assigns the user within a minute or two; look that it did. (Somebody outside the team is assigned by a maintainer.)
4. Milestone missing? The maintainer who leads that version sets it. Then branch and pull request as in the skill `contribute`.

## While it goes on

- Open the draft pull request with the first commit, and put `- #N` under "이슈 / Issue". Write `Closes #N` only in the one that finishes the issue.
- Stop for the day, find something, get stuck: one comment in the issue. What is done, what comes next, what you need and from whom. Numbers with the version they were measured on. Not every commit, no diary.
- A new wish or fault that you meet on the way becomes its own issue; the work in hand stays as it is.
- Nothing private: no company data, no text from chats, no unrepaired security fault (`SECURITY.md`).

## At the end

- Finished: take the draft mark off and name the one who shall look, `gh pr edit N --add-reviewer LOGIN`. The writer does not review. The maintainer who leads the version merges.
- Cannot go on: comment `그만할게요` as the first words, with how far it is and where the branch lies. The issue is free again.
- In work for more than three days without a word? Ask in the issue, friendly. Do not take it over without an answer.

## When the page is wrong

Repair the issue, not the card: a card moved by hand goes back. Is the issue right and the page still wrong, the last runs say why: `gh run list --repo ko-itbuddy/anchorwiki --workflow board.yml --limit 5`. A maintainer can start it with `gh workflow run board.yml --repo ko-itbuddy/anchorwiki`. When it says that `BOARD_TOKEN` is missing or has expired, only the owner can make a new one.
