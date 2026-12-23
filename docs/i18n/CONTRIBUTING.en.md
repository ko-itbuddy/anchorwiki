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

## If you want to add a feature

1. Say in an [issue](https://github.com/ko-itbuddy/anchorwiki/issues/new/choose) what you want to add and why. No code is needed yet.
2. A maintainer answers whether and for which version it is wanted, which files are yours and which tests to run.
3. Fork the repository and make a branch from the newest `next`. Commit with `git commit -s`.
4. Open a draft pull request to `next` early, even if it is not finished. GitHub picks `main` first, so change the base to `next`. A maintainer has to approve the checks of a first pull request.

What is not finished when a version comes out moves to the next one. A typo or a small bug needs no issue.

## Branches

| Branch | What it holds |
|---|---|
| `main` | Released versions only. This is what users get |
| `next` | Daily work. The base of every pull request |
| `release/X.Y.Z` | What is being repaired or finished for the next version. It contains `next` and is pushed after every merged step. With the release it goes into `next` and `main` and is deleted |
| `feat/`, `fix/`, `perf/`, `docs/` | One piece of work |

- On the first day of a version the maintainers make its milestone, one pinned issue with check boxes ([example](https://github.com/ko-itbuddy/anchorwiki/issues/39)) and the branch `release/X.Y.Z`, so that everybody can see what is under way.
- Contributors still branch from `next` and open their pull requests to `next`.
- Work happens on a branch from the newest `next`, named `feat/`, `fix/`, `perf/` or `docs/` and two to four English words that say what changes, for example `fix/stale-fetch`. Leave out versions and words of order such as `second` or `next`. The name stays in the merge message and becomes public.
- A pull request goes to `next` and is merged when CI passes. One to `main` only gets a note that the base is wrong. The CI of a pull request runs the check `ready` and every test on Linux.
- Whoever pushes to `next` runs the whole check once on macOS or Linux. Windows, Linux and macOS are all checked for a release. See [releasing.md](../releasing.md) (Korean).
- `main`, `next` and `release/X.Y.Z` are never pushed by force.
- Commit messages follow Conventional Commits. A breaking change gets a `!`.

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
