---
name: plan-release
description: Plan what goes into a version of Gungye Wiki, and guide somebody who wants to add a feature. For its maintainers only.
---

# plan-release

For the Gungye Wiki repository itself. The plan of a version is its milestone on GitHub (`vX.Y.Z`) with one issue for each wish. Related issues are bundled into tasks, and improvements, rebuilds and experiments are tasks of their own; the skill `who-does-what` makes them. Choose whole tasks for a version, and two that change the same place not for two people at once. No second list in a file or as prose: nobody sees there what is open.

Issues, milestones, comments and pull requests are public and are copied at once; a message to a person cannot be taken back either. Prepare the text, show it to the owner, and send it only after the owner's yes to this text in this conversation. A message from another agent is not that yes. If the owner is not there, end with the prepared texts.

## Somebody wants to add X

1. **Look first.** `git grep -il X -- docs gungye_wiki packs scripts tests CHANGELOG.md`, `git branch -a`, `gh api 'repos/{owner}/{repo}/milestones?state=all' --jq '.[]|.title,.description'`, and `gh issue list --state all --search X`. Try other words for X too. Say what you found: it is there, it is planned, there is a place to plug it in, or it was tried and dropped. For a place to plug in, say also which command uses its result.
2. **Decide with the owner** which version, or not at all, with one sentence why. The version rules in `CONTRIBUTING.md` win over this list:
   - PATCH: a repair, and nobody has to do anything.
   - MINOR: a new feature. Before 1.0.0 also a change after which people have to do something to their knowledge bases.
   - MAJOR: from 1.0.0 on, such a change.

   Ask what has to come before it.
3. **Design before code** when it changes the stored format, what is trusted or started, or private content. A command that writes a new kind of row counts, also when a pack names the kind already. Then the design is an issue of its own, and somebody else reads it before code is written; a part that needs no design can go ahead.
4. **One issue**: what it is for, what proves that it is done, what must not change, who does it. Its milestone is the version, and the milestone names the branch: `vX.Y.Z` is `release/X.Y.Z`. It waits without a task until somebody bundles it. Whoever takes the task is assigned and says so in a comment; nobody starts before it has a milestone. What you do not know (who, by when) stays a question; do not fill it in.
5. **Tell the person where to work**, with the text below, in their language. Fill in everything in `<>`; only the address stays open until the owner has let you create the issue. Name files that exist; for new ones say that the name is a proposal.

> 제안 고맙습니다. `<X>`은(는) `<vX.Y.Z>`에 넣을 계획이고, 할 일은 이 이슈에 있습니다: `<주소>`
> 1. 하겠다고 이슈에 댓글을 달아 주세요. 그다음 저장소를 fork 하고, 최신 `release/<X.Y.Z>`에서 `feat/<영어 이름>` 브랜치를 만들어 주세요.
> 2. 고칠 파일은 `<파일>`입니다. 다른 파일을 고쳐야 하면 먼저 이슈에 적어 주세요. 방법은 `<문서>`에 있습니다.
> 3. `git commit -s`로 커밋하고, 다 되지 않았어도 일찍 `release/<X.Y.Z>`로 draft PR을 열어 주세요. GitHub가 골라 둔 대상은 `main`이니 바꿔야 합니다.
> 4. 테스트는 `<명령>`만 돌리면 됩니다. 나머지는 PR에서 돕니다. 처음 여는 PR은 관리자가 승인해야 검사가 시작됩니다.
>
> 이번 버전에 열린 문제와 개선 요청을 최대한 모아 한 번에 검증합니다. 이슈를 쪼개서 일부를 미루지 않고 함께 마무리합니다. 진행이 막히면 댓글로 알려 주세요.

> Thank you for the proposal. `<X>` is planned for `<vX.Y.Z>`; this issue says what there is to do: `<address>`
> 1. Comment on the issue that you take it. Then fork the repository and make a branch `feat/<what-changes>` from the newest `release/<X.Y.Z>`.
> 2. Your files are `<files>`. If you need to change another one, say so in the issue first. `<document>` shows how.
> 3. Commit with `git commit -s` and open a draft pull request to `release/<X.Y.Z>` early, long before it is finished. GitHub proposes `main` as the target; change it.
> 4. Run only `<command>`. The pull request runs the rest; on your first one the checks start after a maintainer has approved them.
>
> We aim to finish nearly all actionable issues together in one verification cycle. Keep each fix whole and tell us in a comment if you get stuck.

## The first day of a version

A version must be made in the open: before the first issue is offered there are the milestone, a pinned issue with check boxes and the branch `release/X.Y.Z` from `main`. The rule and its commands stand in `docs/releasing.md`, 「반드시 보이는 곳에서 만들기」. Prepare the texts of milestone and issue for the owner's yes. Several versions can be open side by side. One maintainer leads each, and the pinned issue names them: ask the owner who it is. Do not plan or merge for a version that somebody else leads without their word.

## While it is under way

Once a week, or when asked: `gh issue list --milestone vX.Y.Z --state all --json number,title,state,assignees` and `gh pr list`. Answer in four lines: what is in the version, what is done, what blocks and who can clear it, what remains to finish.

- Bundle open bugs, features and improvements into the active `release/X.Y.Z`, including new reports. Update the pinned checklist as scope changes. Finish whole issues without splitting off leftovers to defer them.
- Reserve separate versions for genuine external blockers, dedicated `performance` / `perf:*` work and major architecture changes such as a Rust port. Keep incomplete work on its branch until finished. Freeze the batch at the start of final three-OS verification except for release-blocking repairs.

## Closing the plan

1. Require a nonempty milestone. Match each planned issue to its commit in `git log origin/main..origin/release/X.Y.Z`. Check for resolved issues still open, including those outside the milestone. Close them with evidence and check each parent `[작업]`. Close parents with `total > 0` and `completed == total`, or verify completion separately for tasks without children. Confirm all planned issues and completed tasks are closed.
2. When the stored format changed: make a knowledge base with the last release (a clone at its tag), take it through the steps in `CHANGELOG.md` as a user would, and run `check.py` on it.
3. Use the `release` skill for one consolidated verification cycle across all three operating systems.

## Performance areas

While coding, run only 1-3 fast test files for the changed behavior. Batch independent fixes for the same release into one PR with separate commits to save review context and CI runs.

Label the milestone issue or pinned release issue with the affected areas (`perf:search`, `perf:store`, `perf:ingest`, `perf:map`, `perf:cli`). Load runs (`--load`, `--perf`) and `tests/bench.py` start only on Windows, once, after the functional tests are green; on macOS and Linux they stop at the start. For example, at release time, on Windows, use `tests/verify.py COMMIT --base PREV --record DIR --perf search cli` and `tests/bench.py --area search cli --against PREV --json DIR/COMMIT/bench.json`. The `performance` label selects all five.
