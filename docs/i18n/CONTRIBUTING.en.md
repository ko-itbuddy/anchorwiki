# Contributing

[한국어](../../CONTRIBUTING.md)

Contributions to `anchorwiki` are welcome.

**New here?** [Your first contribution](../contributing/first-contribution.en.md) leads from a fork to a draft pull request, command by command. [Which files to change](../contributing/areas.md) shows the folders of each kind of work.

## What we are looking for

- **Domain packs (`packs/<name>/`)**: law, medicine, research papers, game design, operations and others
- **Connectors (`kagkit/adapters/connectors/`)**: Notion, Linear, Slack, GitLab/Gitee, Google Docs and others (`ConnectorPort`)
- **Reader models (`kagkit/adapters/reader/`)**: `llama.cpp`, `vLLM`, `LM Studio` and others (`ReaderPort`)
- **Stores and codecs**: PostgreSQL, DuckDB, Lance and others (`KnowledgeStore`, `DumpCodec`)
- **Grouping algorithms (`kagkit/adapters/grouper/`)**: put related functions, tables and APIs together ([how](../grouper.md), Korean)
- **Translations (`docs/i18n/`)**: corrections and READMEs in new languages
- **A native GUI in Rust**: a viewer for the graph of several repositories and for bundles, see `Agenda`

## Work begins with an issue

The [board](https://github.com/users/ko-itbuddy/projects/7) shows who does what. Contributors and maintainers follow the same steps.

- An **issue** is one fault or one wish. Anybody opens one at any time. It is not on the board.
- A **task** is what one person does in one go: an issue with the label `task` whose title begins with `[작업]`. It bundles related issues as sub-issues, or it is an improvement, a rebuild or an experiment that comes from no issue. Only tasks are on the board.

1. **Issue:** [Open one](https://github.com/ko-itbuddy/anchorwiki/issues/new/choose). Say what you want to change and why.
2. **Task:** From the [issues in no task yet](https://github.com/ko-itbuddy/anchorwiki/issues?q=is%3Aissue+is%3Aopen+no%3Aparent-issue+-label%3Atask+-label%3Arelease) take those that change the same place or are tested together, and add them as sub-issues. No more than one person can finish in one version. Write down which places it changes and which other tasks change the same ones. An improvement, a rebuild or an experiment has no sub-issues and says what proves that it is done.
3. **Take it:** Before you start, assign yourself, move the card to 하는 중, and comment "I'll take this" with what you do first, which folders you change and the name of your branch. Does it touch the same files as a task in work, talk to that person first. Finish one task before you take the next.
4. **Branch:** The milestone names the branch: `v0.4.0` is `release/0.4.0`. Make your own branch from its newest commit, and commit with `git commit -s`. Without a milestone, wait until a maintainer has set one.
5. **Pull request:** Open a draft into the same `release/0.4.0` early, even if it is not finished, with the numbers of the task and its issues. GitHub picks `main` first, so change the base. A maintainer has to approve the checks of a first pull request.
6. **Progress:** When you stop for the day, get stuck or change the plan, comment once in the task: what is done, what comes next, what you need. What comes to mind on the way becomes a new issue, not a part of the task.
7. **Finish:** Take the draft mark off and name a reviewer. Somebody else than the writer reviews, and the maintainer who leads the version merges.

Whoever does the task moves its card at once: 할 일 (nobody has it), 하는 중 (assigned and begun), 확인 중 (waits for review), 합침 (merged into `release/X.Y.Z`, not released), 끝 (released; GitHub closes the task when its card comes here). If you cannot go on, say how far it is, take your name off and move the card back to 할 일.

What to do when:

- **Data gets lost or a command hangs:** do not bundle it. Make it a task at once, for the version that comes out first. A security fault is reported [in private](../../SECURITY.md).
- **Two tasks change the same place:** agree who merges first and write it in both. The other one merges `release/X.Y.Z` afterwards and goes on.
- **A related issue appears after a task has begun:** it waits for the next task.
- **The version comes before the task is finished:** merge what is done, and move the open issues to another task.
- **It turns out not to be worth it:** write what you measured and why, and close it as not planned.
- **No review for more than two days:** ask once more. Then the maintainer who leads the version may merge after a review by somebody else or by a fresh AI session. A change about data loss or security waits for a person.
- **No word from a task in work for more than three days:** ask in a comment. The maintainer who leads the version decides, nobody just takes it.

Without the right to change the board, comment "I'll take this" on the issue or task. A maintainer assigns it, moves the card and names your files and the tests to run.

A typo needs no issue. Send it to the open `release/X.Y.Z` with the lowest number.

If your work is not finished when the version comes out, a maintainer moves the issue and the pull request to the next version and says so in the pull request. Your branch stays as it is: merge the new `release/X.Y.Z` into it and go on.

## Branches

| Branch | What it holds |
|---|---|
| `main` | Released versions only. This is what users get |
| `release/X.Y.Z` | The work of the milestone `vX.Y.Z`. All work starts here and comes back here. With the release it goes into `main` and is deleted |
| `feat/`, `fix/`, `perf/`, `docs/` | One piece of work |

- The owner and the maintainers make `release/X.Y.Z`. Several versions can be open side by side, and one maintainer leads each of them. The rule for the maintainers is in [releasing.md](../releasing.md#반드시-보이는-곳에서-만들기) (Korean); a [pinned issue](https://github.com/ko-itbuddy/anchorwiki/issues) shows the work of each version and who leads it.
- Work happens on a branch named `feat/`, `fix/`, `perf/` or `docs/` and two to four English words that say what changes, for example `fix/stale-fetch`. Leave out versions and words of order such as `second` or `next`. The name stays in the merge message and becomes public.
- A pull request is merged when CI passes. One to `main` or `next` gets a note that the base is wrong. The CI of a pull request runs the check `ready` and every test on Linux.
- A push starts no check on GitHub. Windows, Linux and macOS are all checked for a release. See [releasing.md](../releasing.md) (Korean).
- `main` moves only with a release. The exception is `.github/ISSUE_TEMPLATE/`, because GitHub reads the forms for issues only from `main`.
- `main` and `release/X.Y.Z` are never pushed by force.
- Commit messages follow Conventional Commits. A breaking change gets a `!`.

## Turn on the maintenance skills

The Claude Code skills `who-does-what`, `change` and `plan-release` are for people who build AnchorWiki together. They are **off by default**. If you contribute regularly, open Claude Code in this repository, type `/skills`, press Space on a skill until it says `on`, and save with Esc. This is stored only on your computer, in `.claude/settings.local.json`. Without it you can still type `/who-does-what` to use a skill once. `release`, `publish` and `newcomer-trial` run only when you type their names.

## Sign-off (DCO)

Every commit of a pull request needs a `Signed-off-by` line. `git commit -s` adds it. With it you agree to the [Developer Certificate of Origin](https://developercertificate.org/). CI fails when a commit has none.

## Adapters and domain packs

- Adapters and packs live in this repository.
- Open an [issue](https://github.com/ko-itbuddy/anchorwiki/issues/new/choose) before you start an adapter.
- An adapter implements a port of `kagkit/ports/protocols.py`. The [README](README.en.md) shows the steps up to its registration.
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

On Windows run one file at a time with `uv run python -m unittest discover -s tests -p test_version.py`. Do not write a test runner of your own; [scripts.md](../maintainers/scripts.md) says why.

## Rules of the code

1. **Keep the hexagon**: no I/O imports in `kagkit/domain/` and `kagkit/application/`. `C13_layers` checks it.
2. **Do not edit generated files**: change `agent-src/` and run `uv run scripts/project.py`.
3. **Security and privacy**: never commit real company data, internal hosts, API tokens or binary pictures. `security_audit.py` has to pass.
4. **License**: by opening a pull request you agree that it is distributed under the terms of this repository's [`LICENSE`](../../LICENSE).
