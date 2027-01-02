# Contributing

[한국어](../../CONTRIBUTING.md)

Contributions to `gungye-wiki` are welcome.

**New here?** [Your first contribution](../contributing/first-contribution.en.md) leads from a fork to a draft pull request, command by command. [Which files to change](../contributing/areas.md) shows the folders of each kind of work.

**In the middle of a change?** [Tips for contributors](tips-for-contributors.en.md) are sorted by situation, such as tests, new arguments, a new option or speed. Read only the heading that fits.

Run `uv run scripts/project.py` in a fresh clone to install the 21 shared skills and `contribute` locally. Run `uv run scripts/project.py --maintainer` to include six maintainer skills. The default command removes unchanged maintainer copies. Git ignores all local skills.

## What we are looking for

- **Domain packs (`packs/<name>/`)**: law, medicine, research papers, game design, operations and others
- **Connectors (`gungye_wiki/adapters/connectors/`)**: Notion, Linear, Slack, GitLab/Gitee, Google Docs and others (`ConnectorPort`)
- **Reader models (`gungye_wiki/adapters/reader/`)**: `llama.cpp`, `vLLM`, `LM Studio` and others (`ReaderPort`)
- **Stores and codecs**: PostgreSQL, DuckDB, Lance and others (`KnowledgeStore`, `DumpCodec`)
- **Grouping algorithms (`gungye_wiki/adapters/grouper/`)**: put related functions, tables and APIs together ([how](../grouper.md), Korean)
- **Translations (`docs/i18n/`)**: corrections and READMEs in new languages
- **A native GUI in Rust**: a viewer for the graph of several repositories and for bundles, see `Agenda`

## Work begins with an issue

The [board](https://github.com/users/ko-itbuddy/projects/7) shows who does what. Contributors and maintainers follow the same steps.

- An **issue** is one fault or one wish. Anybody opens one at any time. It is not on the board.
- A **task** is what one person does in one go: an issue with the label `task` whose title begins with `[작업]`. It bundles related issues as sub-issues, or it is an improvement, a rebuild or an experiment that comes from no issue. Only tasks are on the board.

1. **Issue:** [Open one](https://github.com/ko-itbuddy/gungye-wiki/issues/new/choose). Say what you want to change and why.
2. **Task:** From the [issues in no task yet](https://github.com/ko-itbuddy/gungye-wiki/issues?q=is%3Aissue+is%3Aopen+no%3Aparent-issue+-label%3Atask+-label%3Arelease) take those that change the same place or are tested together, and add them as sub-issues. There is no issue count limit. Never split a fix or request to postpone part of it. Write down which places it changes and which other tasks change the same ones. An improvement, a rebuild or an experiment has no sub-issues and says what proves that it is done.
3. **Take it:** Before you start, assign yourself, move the card to 하는 중, and comment "I'll take this" with what you do first, which folders you change and the name of your branch. Does it touch the same files as a task in 하는 중 or 확인 중, talk to that person first. Finish one task before you take the next; take a second one only while you wait for somebody.
4. **Branch:** The milestone names the branch: `vX.Y.Z` is `release/X.Y.Z`. Make your own branch from its newest commit, and commit with `git commit -s`. Sub-issues follow the milestone of their task. No milestone, or no branch `release/X.Y.Z` for it yet, means that the version has not begun: ask the maintainer who leads it, or the owner. Work that you already have on your computer goes onto a new branch from the newest `release/X.Y.Z` (`git cherry-pick -s`), and its numbers are measured again.
5. **Pull request:** Open a draft into the same `release/X.Y.Z` early, even if it is not finished, with the numbers of the task and its issues. GitHub picks `main` first, so change the base. A maintainer has to approve the checks of a first pull request.
6. **Progress:** When you stop for the day, get stuck or change the plan, comment once in the task: what is done, what comes next, what you need. File new findings and link them to related work.
7. **Finish:** Take the draft mark off and name a reviewer. Somebody else than the writer reviews, and the maintainer who leads the version merges. A pull request of that maintainer is merged by another one. The [pinned issue](https://github.com/ko-itbuddy/gungye-wiki/issues) of a version names who leads it.

Whoever does the task moves its card at once: 할 일 (nobody has it), 하는 중 (assigned and begun), 확인 중 (waits for review), 합침 (merged into `release/X.Y.Z`, not released), 끝 (released, or closed because it will not be done). If you cannot go on, say how far it is, take your name off and move the card back to 할 일.

Immediately after each merge into `release/X.Y.Z`, the merger closes resolved sub-issues with the version and PR number. GitHub only closes `Fixes #N` automatically on `main`. Comment on the parent `[작업]` and check its counts. If `total > 0` and `completed == total`, close it immediately and move its card to 합침. Otherwise keep unfinished work in 하는 중. For a task without sub-issues, verify its completion criteria before closing it. Move the card to 끝 on publication.

What to do when:

- **Data gets lost or a command hangs:** do not bundle it. Make it a task at once, for the version that comes out first. A security fault is reported [in private](../../SECURITY.md).
- **A task has an assignee but has not begun:** that person plans to do it. Ask in a comment before you begin. A task without an assignee is free to take.
- **Two tasks change the same place:** the one that began first merges first. The order written in a task is advice for the time when neither has begun. To do it differently, agree and write it in both. If you cannot agree, the maintainer who leads the version decides, and the owner when the versions differ.
- **A related issue appears during development.** Coordinate with the assignee and update the task and the pinned checklist.
- **Separate versions** are reserved for genuine external blockers, dedicated performance work (`perf:*`) and major architecture changes such as a Rust port.
- **An experiment is worth it:** write the numbers and the version they were measured on, and let somebody confirm them. Code for users becomes a new task that names the experiment. Close the experiment as completed.
- **It turns out not to be worth it:** write what you measured and why, and close it as not planned.
- **No review for more than two days:** ask once more. Then the maintainer who leads the version may merge after a review by somebody else or by a fresh AI session. A change about data loss or security waits for a person.
- **No word from a task in work for more than three days:** ask in a comment. The maintainer who leads the version decides, nobody just takes it.

Without the right to change the board, comment "I'll take this" on the issue or task. A maintainer assigns it and names your files and the tests to run. If it is one issue of a task, the maintainer also says so in a comment there. The owner gives maintainers the right to change the board; to move cards by command, run `gh auth refresh -s project` once.

The release lead bundles as many open bugs, features and improvements as possible into `release/X.Y.Z`. Add new issues to the pinned checklist during development. Aim to resolve nearly all actionable issues in one release with a single verification cycle across three operating systems. Once final verification starts, accept only release-blocking repairs.

A typo needs no issue. Send it to the open `release/X.Y.Z` with the lowest number.

For a separate version, a maintainer explains why in the pull request and transfers the whole issue and pull request together. Keep your branch and merge the new `release/X.Y.Z` into it.

## Branches

| Branch | What it holds |
|---|---|
| `main` | Released versions only. This is what users get |
| `release/X.Y.Z` | The work of the milestone `vX.Y.Z`. All work starts here and comes back here. With the release it goes into `main` and is deleted |
| `feat/`, `fix/`, `perf/`, `docs/` | One piece of work |

- The owner and the maintainers make `release/X.Y.Z`. Several versions can be open side by side, and one maintainer leads each of them. The rule for the maintainers is in [releasing.md](https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/releasing.md#반드시-보이는-곳에서-만들기) (Korean); a [pinned issue](https://github.com/ko-itbuddy/gungye-wiki/issues) shows the work of each version and who leads it.
- Work happens on a branch named `feat/`, `fix/`, `perf/` or `docs/` and two to four English words that say what changes, for example `fix/stale-fetch`. Leave out versions and words of order such as `second` or `next`. The name stays in the merge message and becomes public.
- A pull request is merged when CI passes. One to `main` or `next` gets a note that the base is wrong. The CI of a pull request runs the check `ready` and, divided between eight Linux computers, the tests that belong to your change. A new push ends the run of the commit before it.
- A push starts no check on GitHub. Version 0.8.0 and all from 1.0.0 on have to pass on Windows, Linux and macOS; the others on macOS. See [releasing.md](https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/releasing.md) (Korean).
- `main` moves only with a release. The exception is `.github/ISSUE_TEMPLATE/`, because GitHub reads the forms for issues only from `main`.
- `main` and `release/X.Y.Z` are never pushed by force.
- Commit messages follow Conventional Commits. A breaking change gets a `!`.

## Turn on the maintenance skills

The Claude Code skills `who-does-what`, `change` and `plan-release` are for people who build Gungye Wiki together. They are **off by default**. If you contribute regularly, open Claude Code in this repository, type `/skills`, press Space on a skill until it says `on`, and save with Esc. This is stored only on your computer, in `.claude/settings.local.json`. Without it you can still type `/who-does-what` to use a skill once. `release`, `publish` and `newcomer-trial` run only when you type their names.

## Sign-off (DCO)

Every commit of a pull request needs a `Signed-off-by` line. `git commit -s` adds it. With it you agree to the [Developer Certificate of Origin](https://developercertificate.org/). CI fails when a commit has none.

## Adapters and domain packs

- Adapters and packs live in this repository.
- Open an [issue](https://github.com/ko-itbuddy/gungye-wiki/issues/new/choose) before you start an adapter.
- An adapter implements a port of `gungye_wiki/ports/protocols.py`. [How to connect another tool](../reference.md#다른-도구-연결하기) (Korean) shows the steps up to its registration.
- Tests use invented data and no network.
- To change a port, open an issue before the pull request.
- A maintainer decides what is accepted.

## Conduct and security

- The [code of conduct](../../CODE_OF_CONDUCT.md) holds for everybody who takes part.
- Report security faults in private, as the [security policy](../../SECURITY.md) says.

## Before a pull request

Commit, then run:

```bash
uv run --extra map --extra ddl python tests/ready_for_pr.py
```

It runs the tests that belong to your change and looks at the sign-off, generated files, tokens and keys. It cannot see names of companies or customers and internal addresses: look for those yourself. Below each `MISSING` line stands how to repair it. You do not have to run all tests; CI does it on Linux.

To run chosen test files yourself, also with changes that are not committed (macOS and Linux):

```bash
uv run python tests/verify.py --files test_version test_guard
```

The tests are sorted by subject, and a subject can be run as a whole. `systems` holds the tests of what differs between Windows, macOS and Linux.

```bash
uv run python tests/list_tests.py                    # subjects and how many tests
uv run python tests/list_tests.py systems.names      # its files and what they test
uv run python tests/list_tests.py --not-on windows   # tests that do not run on Windows, and why
uv run python tests/verify.py --group systems.names  # run this subject alone
```

On Windows run one file at a time with `uv run python -m unittest discover -s tests -p test_version.py`. Do not write a test runner of your own; [scripts.md](https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/maintainers/scripts.md) says why. `tests/verify.py --base <previous public commit>` runs only changed-scope functional tests without single-machine sharding (ignoring version-only `pyproject.toml`/`uv.lock` bumps) and keeps load tests in small-data mode; pass `--all --load` only for full, dependency, or performance releases; `--load` starts only on Windows.

## Measuring speed

While coding, run only 1-3 fast test files for the changed behavior. Batch independent fixes for the same release into one PR with separate commits to save review context and CI runs.

Label the milestone issue or pinned release issue with the affected areas (`perf:search`, `perf:store`, `perf:ingest`, `perf:map`, `perf:cli`). For example, at release time use `tests/verify.py COMMIT --base PREV --record DIR --perf search cli` and `tests/bench.py --area search cli --against PREV --json DIR/COMMIT/bench.json`. The `performance` label selects all five. Load runs (`--load`, `--perf`) and `tests/bench.py` start only on Windows.

A person runs this before and after a change of storage or search. No test, CI job or release list starts it, and no time in its result makes anything pass or fail. It invents a wiki in a temporary folder and measures the daily work (build, question, record, review, delete and restore, update); load is measured only with `load` or by name. `--against` measures another commit in turn with yours. Exit code 1 means that a result was wrong, 2 that it could not measure.

```bash
uv run python tests/bench.py --against <commit before your change>
uv run python tests/bench.py --list
```

## Rules of the code

1. **Keep the hexagon**: no I/O imports in `gungye_wiki/domain/` and `gungye_wiki/application/`. `C13_layers` checks it.
2. **Do not edit generated files**: change `agent-src/` and run `uv run scripts/project.py`.
3. **Security and privacy**: never commit real company data, internal hosts, API tokens or binary pictures. `security_audit.py` has to pass.
4. **License**: by opening a pull request you agree that it is distributed under the terms of this repository's [`LICENSE`](../../LICENSE).

### Comments say what holds now

Comments and docstrings say what the code does now and why. What it did before, when it changed and which issue it came from go into the text of the pull request; a maintainer brings them into `CHANGELOG.md`. The only exception is a `deprecated` mark on something that will go: it names what to use instead and the version that removes it. When a new comment holds the number of an issue or a version, `ready_for_pr.py` names the line as a `note`.
