# Choosing and running tests

- Run a test set only on a tree that nobody edits meanwhile, or on a `git archive` copy of the commit. <!-- lesson:af1c82 -->
- Name each result folder after the commit that was tested, and before you repair a failure check that it comes from the current commit. <!-- lesson:73cc16 -->
- When a change writes into the home folder, run the related tests with `HOME` set to an empty folder and look at what appeared there. <!-- lesson:042273 -->
- In a test of something that can happen more than once, collect all that the command made and check all of it, not the last one. <!-- lesson:beaf5f -->
- When a test or a log names a caller by the innermost stack frame, skip the shared query helpers, and run that test after you move code behind a helper. <!-- lesson:9eada6 -->
- Take a language server as ready only when it answers about a file that was never opened, and run a test that fails now and then many times, alone and side by side, until the answer is always the same. <!-- lesson:23ccee -->
- While tests cannot be run, try by hand in a throwaway wiki: a new command from start to end, and `init.py` with one `record.py` on every joined base before anybody branches from it. <!-- lesson:0a492a --><!-- lesson:5151de -->
- During feature or bug-fix work, run only the 1-3 fast functional/unit test files for the changed behavior (prefer in-memory tests over temp-git subprocesses); load tests run in small-data functional mode by default, and heavy datasets (`--load`), and `--all` belong only to all-area performance, dependency, or major releases. <!-- lesson:7a5e46 --><!-- lesson:34266d --><!-- lesson:1a5b02 --><!-- lesson:ac28c8 -->
- Before editing a shared rule, list all symmetric adapters and callers in one table and fix them together; ask the reviewer for a delta check of the changed commit, leaving a full-branch sweep to once before release. <!-- lesson:9c165d -->
- Ordinary feature/improvement/bug-fix releases run `tests/verify.py COMMIT --base PREV --record DIR` (changed-scope functional tests, no single-machine file sharding, version-only `pyproject.toml`/`uv.lock` bumps ignored); all-area performance, dependency, or major releases add `--all --load` and `tests/bench.py --area all --against PREV --json DIR/COMMIT/bench.json`. <!-- lesson:e72fb7 -->
- Keep heavy `GitKBCase` or end-to-end test files split into small classes (or run by `-k`) so a runner slot timeout never cuts off the final test with exit `143` or `124`. <!-- lesson:968e70 -->

## Maintainers

- Run tests on the project's own Linux and Windows computers or on GitHub, not on the Mac that the work is written on, apart from the macOS check before a release; use GitHub's Windows runners for the whole tests only while our own computers are off. <!-- lesson:10e874 --><!-- lesson:12b556 -->
- Before reading red tests on a Linux clone as faults, give it a local `main` branch, a non-bundle `origin`, and `~/.local/bin` on `PATH`, and run the same files on the join without your change. <!-- lesson:6118d9 -->

## Performance areas

While coding, run only 1-3 fast test files for the changed behavior. Batch independent fixes for the same release into one PR with separate commits to save review context and CI runs.

Label the milestone issue or pinned release issue with the affected areas (`perf:search`, `perf:store`, `perf:ingest`, `perf:map`, `perf:cli`). For example, at release time use `tests/verify.py COMMIT --base PREV --record DIR --perf search cli` and `tests/bench.py --area search cli --against PREV --json DIR/COMMIT/bench.json`. The `performance` label selects all five. Use the full commit IDs and a clean checkout. Check macos.json for every required area and bench.json for every measurement with correct results on both sides. Use --list-areas to see the mapping.
