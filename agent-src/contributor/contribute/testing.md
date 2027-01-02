# Choosing and running tests

- In each new unittest file, put `import tests` before other project imports so test settings and caches stay isolated. Run `tests.test_own_settings` to check this. <!-- lesson:b411e4 -->
- Run a test set only on a tree that nobody edits meanwhile, or on a `git archive` copy of the commit. <!-- lesson:af1c82 -->
- Name each result folder after the commit that was tested, and before you repair a failure check that it comes from the current commit. <!-- lesson:73cc16 -->
- When a change writes into the home folder, run the related tests with `HOME` set to an empty folder and look at what appeared there. <!-- lesson:042273 -->
- In a test of something that can happen more than once, collect all that the command made and check all of it, not the last one. <!-- lesson:beaf5f -->
- When a test or a log names a caller by the innermost stack frame, skip the shared query helpers, and run that test after you move code behind a helper. <!-- lesson:9eada6 -->
- Take a language server as ready only when it answers about a file that was never opened, and run a test that fails now and then many times, alone and side by side, until the answer is always the same. <!-- lesson:23ccee -->
- While tests cannot be run, try by hand in a throwaway wiki: a new command from start to end, and `init.py` with one `record.py` on every joined base before anybody branches from it. <!-- lesson:0a492a --><!-- lesson:5151de -->
- During feature or bug-fix work, run only the 1-3 fast functional/unit test files for the changed behavior (prefer in-memory tests over temp-git subprocesses); load tests run in small-data functional mode by default, and heavy datasets (`--load`), and `--all` belong only to all-area performance, dependency, or major releases. <!-- lesson:7a5e46 --><!-- lesson:34266d --><!-- lesson:1a5b02 --><!-- lesson:ac28c8 -->
- Before editing a shared rule, list all symmetric adapters and callers in one table and fix them together; ask the reviewer for a delta check of the changed commit, leaving a full-branch sweep to once before release. <!-- lesson:9c165d -->
- Ordinary feature/improvement/bug-fix releases run `tests/verify.py COMMIT --base PREV --record DIR` (changed-scope functional tests, no single-machine file sharding, version-only `pyproject.toml`/`uv.lock` bumps ignored); all-area performance, dependency, or major releases add `--all --load` and `tests/bench.py --area all --against PREV --json DIR/COMMIT/bench.json`, on Windows only and after the functional tests are green. <!-- lesson:e72fb7 -->
- Keep heavy `GitKBCase` or end-to-end test files split into small classes (or run by `-k`) so a runner slot timeout never cuts off the final test with exit `143` or `124`. <!-- lesson:968e70 -->
- To show that a failure is older than your change, run the test in a clone of the base commit and compare the assertion message, not only the exit code. <!-- lesson:eddafc -->
- Before you push a change to Python modules, run `uv run --with mypy pytest tests/test_mypy_errors.py` (without mypy it is skipped) and `tests/test_fewer_regular_expressions.py` beside the chosen test files. Before you import a new name into a module, search the module for that name. <!-- lesson:63492d --><!-- lesson:9dc80f -->
- When a function that many call starts to call another method of a port, search `tests/` for stand-ins of that port (`SimpleNamespace`, `Mock`) and give them the method. <!-- lesson:d871a0 -->
- `pytest-testmon` does not see code that runs only in a child process, so such a change selects no test. Choose tests that start a process by another rule. <!-- lesson:1310cc -->

## Maintainers

- 단위 테스트와 테스트용 환경 설치는 프로젝트의 Linux·Windows 컴퓨터 또는 GitHub CI에서 실행한다. GitHub의 Windows 러너에서 전체 테스트를 돌리는 것은 프로젝트의 Windows 컴퓨터가 꺼져 있을 때만 허용한다. Mac에서는 릴리스 직전 macOS 확인을 제외하면 정적 검사만 실행한다. 기존에 설치된 환경으로 모듈을 불러오거나, 작업 트리에 가상 환경을 만들지 않는 `uv run --no-project`에 고정한 의존성을 넘긴다. <!-- lesson:10e874 --><!-- lesson:12b556 --><!-- lesson:c0214b --><!-- lesson:d0b211 --><!-- lesson:e4781f -->
- Before reading red tests on a Linux clone as faults, give it a local `main` branch, a non-bundle `origin`, and `~/.local/bin` on `PATH`, and run the same files on the join without your change. <!-- lesson:6118d9 -->

## Performance areas

While coding, run only 1-3 fast test files for the changed behavior. Batch independent fixes for the same release into one PR with separate commits to save review context and CI runs.

Label the milestone issue or pinned release issue with the affected areas (`perf:search`, `perf:store`, `perf:ingest`, `perf:map`, `perf:cli`). For example, at release time use `tests/verify.py COMMIT --base PREV --record DIR --perf search cli` and `tests/bench.py --area search cli --against PREV --json DIR/COMMIT/bench.json`. The `performance` label selects all five. Use the full commit IDs and a clean checkout. Check macos.json for every required area and bench.json for every measurement with correct results on both sides. Use --list-areas to see the mapping.

## 변경 경로 검증

- 지원하는 최소 Python에서 선택 라이브러리가 없을 때의 안내를 확인하고, 라이브러리가 있는 버전에서 성공과 한도 경로를 시험한다. 성능 문제는 지원하는 최신 Python에서도 재현하고 프로파일을 확인한다. 테스트는 반복 횟수나 결과로 판정한다. <!-- lesson:193683 --><!-- lesson:af3b63 --><!-- lesson:f54056 -->
- LSP 대역은 원하는 응답까지 도달하는 데 필요한 초기화 기능도 광고한다. 실행 파일의 권한을 검사할 때는 정상 설치가 반환한 절대 경로와 모든 상위 폴더의 실제 소유자·그룹·모드를 허용 사례에 넣는다. <!-- lesson:4a7c83 --><!-- lesson:07359f -->
- 오프라인 CLI는 객체가 빠진 partial clone과 요청을 세는 로컬 원격에서 검사한다. 기준 커밋의 요청 수와 수정 후 0건을 확인한다. 모델이 제출하는 출처는 미제안 출처만 담긴 경우와 제안 출처에 섞인 경우를 각각 확인한다. <!-- lesson:6a5ed2 --><!-- lesson:874ae9 -->
- 새 Linux 검증 트리는 `uv sync --locked --all-extras --group dev`로 설치하고 `UV_NO_SYNC=1`을 유지한다. 지도와 DDL 하위 프로세스만 확인할 때는 `--extra map --extra ddl`을 함께 쓴다. 지정된 테스트 모듈은 먼저 `git ls-files`로 확인한다. <!-- lesson:342c57 --><!-- lesson:2b12a8 --><!-- lesson:3a91b9 --><!-- lesson:6c87ff -->
- 표준 라이브러리 import를 추가해도 계층 허용 목록을 확인한다. 상대 import는 실제 패키지 깊이에서 실행해 해석되는 모듈과 검사 판정을 함께 확인한다. AST 검사 분기만 볼 때는 주석을 사용하고, 실제 `__import__` 호출 사례에서는 기존 위반도 함께 확인한다. <!-- lesson:dcaea5 --><!-- lesson:1d5bac --><!-- lesson:ea27c7 -->
- 어댑터의 하위 프로세스나 모듈 캐시를 바꾸면 `tests.test_on_path`와 `tests.test_in_program`을 실행한다. 선택적 `os.O_*` 플래그는 `getattr(os, 이름, 0)`으로 조회하고 `tests.test_one_place_for_systems`를 실행한다. <!-- lesson:d32ea6 --><!-- lesson:e26f6f -->
- 선택적 Rust 확장은 Python 경로를 검증한 뒤 임시 Rust 경로에서 wheel을 빌드하고 분리한 환경에 설치해 같은 시험을 반복한다. 선택 기능을 런타임 프로토콜로 합칠 때는 조건 하나만 충족하는 대역과 저장 기능이 없는 실제 어댑터에서 호출 수를 기준 SHA와 비교한다. <!-- lesson:194a86 --><!-- lesson:1360df -->
