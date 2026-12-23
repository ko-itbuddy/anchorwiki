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

Contributors and maintainers keep to the same order.

The [board](https://github.com/users/ko-itbuddy/projects/7) shows who does what. Look there before you start.

1. **Issue:** Pick an [issue](https://github.com/ko-itbuddy/anchorwiki/issues) or [open one](https://github.com/ko-itbuddy/anchorwiki/issues/new/choose). Say what you want to change and why. An experiment gets an issue too.
2. **Comment:** Before you start, comment on the issue, beginning with "I'll take this". A maintainer assigns it to you and names your files and the tests to run. An issue without a milestone gets one from a maintainer before anybody starts.
3. **Branch:** The milestone names the branch: `v0.4.0` is `release/0.4.0`. Make your own branch from its newest commit, and commit with `git commit -s`.
4. **Pull request:** Open a draft into the same `release/0.4.0` early, even if it is not finished. GitHub picks `main` first, so change the base. A maintainer has to approve the checks of a first pull request.
5. **Progress:** When you stop for the day or get stuck, say it once in the issue: what is done, what comes next, what you need. If you cannot go on, comment "I'm dropping this".

A program sets the board from the issues and pull requests. Do not move cards by hand; they go back. The columns are: 할 일 (nobody has it), 하는 중 (assigned, or a draft is open), 확인 중 (ready for review), 합침 (merged, not released yet), 끝 (closed).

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
- `main` moves only with a release. The exception is `.github/` with its tests, because GitHub reads some automatic jobs only from `main`.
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
