# 기여할 때 도움이 되는 팁

[English](i18n/tips-for-contributors.en.md)

이 저장소를 고치다가 실수하기 쉬운 곳을 상황별로 모았습니다. 처음부터 다 읽지 말고, 지금 하는 일에 맞는 제목만 찾아 읽으세요. 꼭 지킬 규칙은 [기여 가이드](../CONTRIBUTING.md)에 있습니다.

- 명령은 저장소 폴더에서 실행하고, `<...>`는 자기 값으로 바꿉니다. `test_<이름>.py`는 지금 쓰거나 고친 테스트 파일입니다.
- 순서와 명령을 처음부터 보려면 [처음 기여하기](contributing/first-contribution.md)를, 고칠 폴더를 찾으려면 [어느 파일을 고치나](contributing/areas.md)를 봅니다.
- 도우미 스크립트를 쓰기 전에는 [직접 쓰는 스크립트의 규칙](https://github.com/ko-itbuddy/anchorwiki/blob/main/docs/maintainers/scripts.md)(영어)을 읽습니다.

## 테스트를 쓸 때

### 테스트를 다 고친 뒤, 옛 코드에서 실패하는지 다시 봅니다

- 할 일: 테스트와 코드를 커밋합니다. 코드만 고치기 전으로 돌려 테스트를 실행하고, 다시 되돌립니다. 테스트를 고칠 때마다 되풀이합니다.
- 이유: 처음에는 실패하던 테스트도 나중에 한 줄을 더하면 옛 코드에서까지 통과할 수 있습니다. 예를 들어 고장을 일으키던 입력을 다른 것으로 바꾸면 그렇게 됩니다.
- 확인: 두 번째 명령은 예상한 이유로 실패하고, 마지막 명령은 통과해야 합니다. `HEAD~1`은 코드를 고치기 전 커밋입니다. 커밋이 여러 개면 그 커밋의 번호를 넣습니다. **커밋하지 않은 코드는 첫 명령에서 사라지니 먼저 커밋하세요.**

```bash
git restore --source=HEAD~1 -- gungye_wiki scripts packs
uv run python -m unittest discover -s tests -p test_<이름>.py
git restore --source=HEAD -- gungye_wiki scripts packs
uv run python -m unittest discover -s tests -p test_<이름>.py
```

### 시험하려는 입력이 정말 들어갔는지 셉니다

- 할 일: 나쁜 입력은 하나씩 다른 파일에 넣고, 정상 입력을 하나 함께 넣습니다. 정상 입력이 결과에 나오는지도 확인합니다. 여러 종류를 한 번에 시험하면 종류마다 하나 이상 나왔는지 봅니다.
- 이유: 아무것도 읽지 못해도 "나쁜 것이 나오지 않았다"는 참입니다. 예를 들어 지어낸 토큰을 가리는 테스트는, 토큰이 든 줄이 저장될 때 거절되면 아무것도 시험하지 않고 통과합니다.
- 확인: `assertNotIn` 옆에 그 입력이 들어갔음을 보이는 `assertIn`이나 개수 확인이 있어야 합니다. 이 명령은 두 가지가 함께 있는 본보기를 찾습니다.

```bash
git grep -nE "assertNotIn|assertIn" -- tests/test_keys_stay_hidden.py
```

### 실패해야 하는 명령은 종료 코드만 보지 않습니다

- 할 일: 종료 코드, 기대한 안내 문장, `Traceback`이 없는 것까지 세 가지를 확인합니다.
- 이유: 프로그램이 예상하지 못한 오류로 멈춰도 종료 코드는 1입니다. 종료 코드 1만 기다리는 테스트는 그런 고장도 통과시킵니다.
- 확인: 이 명령으로 `Traceback`까지 보는 테스트를 찾아 본보기로 삼습니다.

```bash
git grep -n "Traceback" -- tests
```

### 커밋하는 테스트에는 지어낸 이름과 메일을 넣습니다

- 할 일: 테스트가 만든 저장소마다 `user.name`과 `user.email`을 정합니다. 메일은 `person@example.com`처럼 지어냅니다.
- 이유: 내 컴퓨터에서는 git이 내 설정을 읽거나 이름을 짐작합니다. 설정이 없는 GitHub의 컴퓨터에서는 `git commit`이 실패합니다.
- 확인: 이름을 모르는 git으로 돌립니다(macOS와 Linux). `.venv`는 `uv run`을 한 번 실행하면 생깁니다.

```bash
HOME="$(mktemp -d)" GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=user.useConfigOnly GIT_CONFIG_VALUE_0=true .venv/bin/python -m unittest discover -s tests -p test_<이름>.py
```

## 테스트를 돌릴 때

### 평소에는 바뀐 범위의 기능 테스트만 돌리고, 대량 부하 시험은 성능 릴리스에서만 돌립니다

- 할 일: 개발과 수정 중에는 고친 동작과 맞는 빠른 테스트 파일 1-3개만 돌리고, PR 전에는 `tests/ready_for_pr.py`를 돌립니다. 부하 시험(`tests/test_many_at_once.py`, `tests/test_bottlenecks.py`)은 평소와 일반 릴리스에서 작은 데이터로 기능·회귀만 확인합니다. 대량 데이터(`--load`), 전체 실행(`--all`), 속도 측정(`tests/bench.py`)은 성능 개선·의존성 변경·메이저 릴리스에서만 돌립니다.
- 이유: 매 수정마다 전체 파일이나 대량 부하 시험을 돌리면 시간과 AI 토큰이 크게 듭니다. 같은 규칙을 고칠 때는 대칭 어댑터와 호출부를 표로 먼저 모아 한 번에 수정하고, 재검토는 바뀐 커밋의 차이만 확인하면 왕복이 줄어듭니다.
- 같은 버전의 서로 독립적인 수정은 커밋을 나눠 PR 하나로 묶으면 검토할 때 같은 설명을 반복하거나 CI를 여러 번 돌릴 필요가 없습니다.

마일스톤에 속한 이슈나 고정한 릴리스 이슈에 해당 영역을 표시합니다(`perf:search`, `perf:store`, `perf:ingest`, `perf:map`, `perf:cli`). 예를 들어 검색과 CLI를 바꿨다면 릴리스 직전에 `tests/verify.py COMMIT --base PREV --record DIR --perf search cli`와 `tests/bench.py --area search cli --against PREV --json DIR/COMMIT/bench.json`을 실행합니다. `performance` 라벨은 다섯 영역을 모두 선택합니다.

```bash
uv run python tests/verify.py --base <직전 공개 커밋>
uv run python tests/verify.py --all --load
```

### "실패 0개"가 아니라 "부탁한 수 = 돌린 수 = 통과한 수"를 봅니다 <!-- lesson:e15fb6 -->

- 할 일: 결과의 `Ran N tests`에서 N이 0이 아닌지, 예상한 수인지 봅니다. 여러 파일을 돌렸으면 부탁한 파일이 모두 통과했는지 셉니다. `tests/verify.py`의 `tests=n/n`은 돌린 수이니 `failed=`도 함께 읽습니다.
- 이유: 하나도 시작하지 못한 실행도 실패는 0개입니다. Python 3.11에서 아래 명령은 파일이 없는데도 `Ran 0 tests`와 `OK`를 적고 종료 코드 0으로 끝납니다. 3.12부터는 5로 끝납니다.
- 확인: 없는 파일 이름을 넣어 보고 `Ran 0 tests`가 어떻게 보이는지 익혀 둡니다. 명령 뒤에 `| tail` 같은 것을 붙이면 종료 코드가 테스트의 것이 아니게 됩니다.

```bash
uv run python -m unittest discover -s tests -p test_no_such_file.py
```

### 출력을 바꿨으면 그 명령을 실행하는 테스트를 돌립니다

- 할 일: 고친 파일의 이름이 아니라, 고친 명령이나 함수를 쓰는 테스트를 찾습니다.
- 이유: `answer.py`의 표에서 열 하나를 옮기면, 표를 만드는 파일의 테스트는 통과해도 `answer.py`를 실행해 글자를 비교하는 테스트는 실패할 수 있습니다.
- 확인: `answer`를 고친 명령의 이름으로 바꿉니다. 나온 파일이 많으면 바꾼 옵션이나 낱말로 한 번 더 좁힙니다.

```bash
git grep -lE "scripts/answer.py|import .*answer" -- tests
```

### 테스트는 걸린 시간으로 통과와 실패를 정하지 않습니다

- 할 일: "빠르다"를 시험하지 말고 빠른 까닭을 시험합니다. 색인은 `EXPLAIN QUERY PLAN`으로, 되풀이는 입력이 작을 때와 열 배일 때의 호출·문장·실행 줄 수를 견주어, 기다림은 정해 둔 대기 시간 값을 읽어 확인합니다. 끝나지 않는 일을 끊는 제한은 120초 이상으로 두고, 느리다가 아니라 멈췄다고 말합니다. 쓸 수 있는 도구는 `tests/effort.py`입니다.
- 이유: 컴퓨터가 바쁘면 멀쩡한 테스트가 시간 제한에 걸려 실패합니다. 3초와 30초 제한이 있던 두 테스트가 그랬습니다.
- 확인: 이 명령이 시계의 차이로 실패를 정하는 줄을 찾습니다. SQLite 버전이 다르면 조회 계획의 글이 달라질 수 있으니, 계획을 보는 테스트는 가장 새 Python으로도 돌립니다.

```bash
uv run python -m unittest discover -s tests -p test_no_clock.py
uv run --isolated --python 3.14 python -m unittest discover -s tests -p test_<이름>.py
```

## 파일을 더하거나 함수를 바꿀 때

### 파일을 더했으면 소스 전체를 훑는 테스트를 돌립니다

- 할 일: 커밋한 뒤 `tests/ready_for_pr.py`를 돌립니다. 더한 파일의 폴더를 훑는 테스트까지 골라 줍니다.
- 이유: `test_links`, `test_printed_commands`, `test_layers`는 폴더의 모든 파일을 읽습니다. 새 파일의 이름이 테스트에 없어서, 이름으로 찾으면 빠집니다.
- 확인: 결과의 `test files pass that belong to your change` 줄에 이런 테스트의 이름이 있어야 합니다. 어느 버전의 브랜치인지 모른다고 하면 `--base release/<버전>`을 붙입니다.

```bash
uv run --extra map --extra ddl python tests/ready_for_pr.py
```

### 함수의 인자를 바꾸면 테스트의 대역도 찾습니다

- 할 일: 대역은 테스트가 진짜 함수 자리에 넣는 가짜 함수입니다. 함수 이름으로 `mock.patch`를 찾아, 대역도 새 인자를 받게 고칩니다. `release/<버전>`을 합친 뒤에도 다시 찾습니다.
- 이유: 한 브랜치가 `load(path)`를 `load(path, lang)`로 바꾸고 다른 브랜치가 `load(path)`의 대역을 더하면, git은 충돌 없이 합치지만 테스트는 깨집니다.
- 확인: `load`를 바꾼 함수의 이름으로 바꿉니다. `ready_for_pr.py`도 `mock.patch`와 `모듈.load = ...`에 쓴 대역은 찾아 줍니다. 테스트 안에 같은 메서드를 직접 적은 가짜 클래스는 찾지 못하니 `def load`도 찾습니다.

```bash
git grep -nE "patch.*load|\.load = |def load\(" -- tests
```

### 새 함수는 다음 함수의 데코레이터 위에 넣습니다 <!-- lesson:8f50dc -->

- 할 일: 데코레이터는 함수 바로 위에 `@`로 시작하는 줄입니다. 새 함수는 `def` 줄이 아니라 그 `@` 줄 위에 넣습니다. `locks_dumps`, `in_step`, `cache` 같은 데코레이터를 일부러 붙이거나 떼면 `tests/test_decorators_stay.py`의 목록도 고칩니다.
- 이유: `@` 줄과 `def` 줄 사이에 넣은 함수가 원래 함수의 데코레이터를 가져갑니다. 그래도 타입 검사와 ruff는 통과합니다. 위키를 여는 함수가 이렇게 데코레이터를 잃은 적이 있습니다.
- 확인: 아래 테스트가 데코레이터를 잃은 함수와 대신 가져간 함수의 이름을 알려 줍니다.

```bash
uv run python -m unittest discover -s tests -p test_decorators_stay.py
```

### 모든 명령이 읽는 파일에는 새 Python 문법을 조심합니다

- 할 일: 버전 확인보다 먼저 읽히는 파일에는 옛 Python(3.9)도 읽을 수 있는 문법만 씁니다. `scripts/_python.py`와 `scripts/`의 명령 파일이 그렇습니다.
- 이유: 옛 Python은 새 문법이 있는 파일을 읽다가 멈춥니다. 그러면 사용자는 "Python 3.11이 필요합니다"라는 안내 대신 알 수 없는 오류를 봅니다.
- 확인: 모든 명령을 옛 Python인 것처럼 실행하는 테스트가 있습니다.

```bash
uv run python -m unittest discover -s tests -p test_old_python.py
```

### 함수를 바꾸면 테스트보다 타입 검사를 먼저 돌립니다

- 할 일: 함수의 인자를 바꾸거나 브랜치를 합친 뒤에는 타입 검사부터 돌립니다. 파일마다 오류 수가 전보다 늘면 고칩니다.
- 이유: 빠진 인자와 없는 이름을 테스트보다 훨씬 빨리 찾습니다. 테스트가 지나가지 않는 길도 봅니다. Express와 NestJS 지도를 만들다 멈추던 결함도 타입 검사로 찾았습니다.
- 확인: 오류를 줄였으면 같은 명령에 `--write`를 붙여 새 숫자를 적습니다.

```bash
uv run --group dev --extra map --extra ddl tests/test_mypy_errors.py
```

### 규칙은 `scripts/`가 아니라 `gungye_wiki/`에 두고, 함수는 100줄을 넘기지 않습니다 <!-- lesson:f7e040 -->

- 할 일: 판단하는 코드는 `gungye_wiki/domain`이나 `gungye_wiki/application`에 둡니다. `scripts/`는 옵션을 읽고 결과를 보여 주기만 합니다. 긴 함수는 하는 일마다 나눕니다.
- 이유: 부르는 방향이 모두 맞아도 규칙이 `scripts/`의 긴 함수 안에 들어 있을 수 있습니다. 그러면 다른 명령이 그 규칙을 쓰지 못하고, 같은 규칙을 한 번 더 만들게 됩니다.
- 확인: 아래 테스트가 부르는 방향과 함수 길이를 함께 봅니다. 긴 함수를 나눈 뒤에는 같은 질문들을 나누기 전과 후에 물어 답이 같은지 비교합니다.

```bash
uv run python -m unittest discover -s tests -p test_layers.py
```

## 옵션을 더하거나 줄을 새로 보여 줄 때

### 줄을 보여 주는 새 옵션은 같은 커밋에서 가림 테스트에 넣습니다

- 할 일: 가림 테스트는 키나 토큰이 출력에 그대로 나오지 않는지 봅니다. `answer.py`나 `query.py`의 새 옵션을 `tests/test_keys_stay_hidden.py`의 목록에 넣습니다. 옵션 하나만 쓴 경우와, 함께 쓸 수 있는 옵션을 붙인 경우를 모두 넣습니다.
- 이유: 새 옵션은 줄을 다른 길로 출력할 수 있습니다. 본문은 가려도 줄의 이름이나 파일 위치에 든 키는 그대로 나올 수 있습니다.
- 확인: 옵션을 빠뜨리면 이 테스트가 실패합니다. 다른 명령의 출력은 `test_every_output_is_masked.py`가 봅니다.

```bash
uv run python -m unittest discover -s tests -p test_keys_stay_hidden.py
```

### 저장된 줄을 새 길로 보여 주면 평소 답이 거르는 것을 모두 시험합니다 <!-- lesson:7ae044 -->

- 할 일: 가린 값, 반박된 사실, 지운 사실, 원본이 바뀐 사실을 하나씩 지어내 넣고 새 출력에서 어떻게 보이는지 봅니다. 목록의 제목과 묶음의 이름도 봅니다.
- 이유: 줄은 잘 걸러도 제목이 남을 수 있습니다. 예를 들어 묶음에서 바뀐 함수 `old_price`를 뺐는데, 묶음의 제목은 여전히 `old_price`일 수 있습니다.
- 확인: 평소 답과 새 출력을 같은 위키에서 나란히 봅니다. `--include-stale`과 `--include-refuted`를 붙이면 평소에 빠지는 줄이 표시와 함께 나옵니다.

```bash
uv run scripts/query.py --kb examples/shop/kb "환불"
uv run scripts/query.py --kb examples/shop/kb "환불" --include-stale --include-refuted
```

### 목록을 짧게 바꾸면 전에 보이던 칸을 하나씩 확인합니다

- 할 일: 고치기 전 출력을 파일로 남기고, 거기 있던 날짜, 상태, 경고를 새 출력에서 하나씩 찾습니다. 뺀 것은 PR에 이유를 적습니다.
- 이유: 줄을 짧게 만들다가 "원본이 바뀜" 표시를 빠뜨리면, 옛 내용이 지금도 맞는 사실처럼 보입니다.
- 확인: 고치기 전에 첫 명령을, 고친 뒤에 나머지를 실행합니다. 두 파일은 커밋하지 않습니다.

```bash
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간" > ../before.txt
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간" > ../after.txt
git diff --no-index ../before.txt ../after.txt
```

### 두 검색을 합치면 한쪽만 실패하는 경우를 시험합니다 <!-- lesson:93dd90 -->

- 할 일: 한쪽이 오류를 내는 경우와 한쪽이 아무것도 찾지 못한 경우를 따로 시험합니다. 두 검색의 자리를 바꿔 한 번 더 합니다.
- 이유: 넓은 검색이 실패했을 때 낱말 검색이 이미 찾은 다섯 곳까지 버리면, 사용자는 "없음"이라는 틀린 답을 봅니다.
- 확인: 네 경우 모두 다른 쪽이 찾은 것이 그대로 나와야 합니다. `mock.patch.object`에 `side_effect=OSError`를 넣으면 실패를, `return_value=[]`를 넣으면 빈 결과를 만들 수 있습니다. 이 명령은 본보기를 찾습니다.

```bash
git grep -nE "side_effect=|return_value=\[\]" -- tests
```

## 사실의 상태를 판단하는 코드를 바꿀 때

### "지금도 맞음, 바뀜, 반박됨"의 기준을 바꾸면 상황으로 테스트를 고릅니다 <!-- lesson:7c7bfc -->

- 할 일: 그런 상태를 만드는 테스트를 찾아 돌립니다. 커밋을 고쳐 쓰거나, 강제로 푸시하거나, 원본을 지우거나, 이름을 바꾸는 테스트입니다.
- 이유: 판단하는 함수의 이름이 이런 테스트에는 없습니다. 예를 들어 `git commit --amend` 뒤의 답을 보는 테스트는 파일 이름만으로는 찾지 못합니다.
- 확인: 이 명령에 나온 파일 가운데 바꾼 상황을 다루는 것을 첫 푸시 전에 돌립니다.

```bash
git grep -lE -e "--amend|--orphan|update-ref|DriftStatus" -- tests
```

### "여기 없음"과 "지워짐"을 구분합니다

- 할 일: 원본 폴더가 없을 때, 그 위 폴더까지 없을 때, 폴더는 있지만 비었을 때, 읽을 권한이 없을 때를 각각 시험합니다. 답하는 명령과 검사하는 명령을 모두 봅니다.
- 이유: 문서 폴더가 동료의 컴퓨터에만 있을 수 있습니다. 내 컴퓨터에 없다고 지워진 것으로 보면 맞는 사실이 답에서 사라집니다. 반대로 확인하지 못한 것을 `check.py`가 "최신"이라고 하면 안 됩니다.
- 확인: 이미 있는 테스트가 두 경우를 보여 줍니다.

```bash
uv run python -m unittest discover -s tests -p test_missing_folder.py
```

## 글의 패턴, 큰 입력, 속도를 다룰 때

### 정규식에는 반복 안의 반복을 넣지 않습니다 <!-- lesson:4e9e0d -->

- 할 일: `(#+)*`처럼 반복하는 묶음을 다시 반복하지 않습니다. 줄이나 조각을 한 번만 지나가게 씁니다.
- 이유: 이런 패턴은 맞지 않는 줄에서 모든 나누기를 해 봅니다. `#` 서른 개가 이어진 주석 한 줄에도 몇 분이 걸릴 수 있습니다.
- 확인: 새 패턴에 나오는 낱말을 30번 되풀이한 줄과 1 MB짜리 한 줄을 넣어 봅니다. `gungye_wiki/`와 `scripts/`의 패턴은 이 테스트도 찾아 시험합니다.

```bash
uv run python -m unittest discover -s tests -p test_patterns_end.py
```

### 남이 쓴 글이 일의 양을 정하면 처음부터 한도를 둡니다

- 할 일: 읽을 크기, 깊이, 단계 수에 한도를 둡니다. 한도 때문에 읽지 않은 것은 출력에 적습니다.
- 이유: 미리 돌리는 `map.py`에서는 괜찮던 일이 `answer.py`로 옮겨 가면 사람이 기다리는 시간이 됩니다. 괄호가 수만 번 겹친 소스 파일 하나로 답이 멈출 수 있습니다.
- 확인: 아주 큰 파일과 아주 깊은 파일을 지어내 넣고, 끝까지 끝나는지와 "읽지 않음"이라는 안내를 함께 시험합니다. 이미 있는 본보기는 이 명령으로 돌립니다.

```bash
uv run python -m unittest discover -s tests -p test_slow_files.py
```

### 속도는 같은 상태에서, 성공한 실행끼리 비교합니다

- 할 일: 두 폴더의 브랜치, 원격, 캐시를 똑같이 맞춥니다. 종료 코드가 0이 아닌 실행은 세지 않습니다. "빠르다"고 말하려면 이 도구 없이 같은 일을 한 시간도 함께 재고, 느린 결과도 적습니다.
- 이유: 태그를 받은 폴더에는 따라갈 브랜치가 없어 네트워크 확인을 건너뜁니다. 브랜치 위에 있는 폴더와 비교하면 코드가 같아도 더 빨라 보입니다.
- 확인: 두 폴더에서 이 명령을 실행해 첫 줄의 모양이 같은지 봅니다. 하나는 `## HEAD (no branch)`이고 다른 하나는 브랜치 이름이면 비교하지 않습니다.

```bash
git status -sb
```

### 느린 곳은 짐작하지 말고 잽니다

- 할 일: 고치기 전에 프로파일(함수마다 걸린 시간의 표)을 보고, 시간이 가장 많이 든 함수부터 봅니다.
- 이유: 느려 보이는 검색이 아니라, 줄마다 되풀이한 경로 계산이 시간을 다 쓰고 있을 수 있습니다.
- 확인: 고치기 전과 후의 `cumtime`(그 함수가 부른 것까지 더한 시간)을 PR에 적습니다.

```bash
uv run python -m cProfile -s cumulative scripts/answer.py --kb examples/shop/kb "환불 가능 기간" > ../profile.txt
```

## 읽는 부품이나 저장 형식을 바꿀 때

### 줄은 SQLite를 거쳐 읽고 고칩니다

- 할 일: 줄을 읽거나, 만들거나, 고치거나, 지울 때는 `codec.look()`과 `codec.change()`를 씁니다. 명령이나 `gungye_wiki/application`에서 `dumps/*.sql`을 열거나 해석하거나 직접 쓰지 않습니다. 파일로 내보내고 가져오는 일은 저장 부품(`gungye_wiki/adapters/store`, `gungye_wiki/adapters/codec`)만 합니다.
- 이유: SQL 파일이 원본이라는 말은 git에 남기고 함께 쓰는 것이 그 파일이라는 뜻입니다. 이 말을 "프로그램이 파일을 직접 다룬다"로 읽은 코드는 외래 키와 타입 검사를 거치지 않고, 명령마다 모든 파일을 읽습니다.
- 확인: 아래 테스트는 파일을 직접 읽거나 쓰는 곳이 늘면 실패합니다.

```bash
uv run python -m unittest discover -s tests -p test_layers.py
```

### 문법이 있는 글은 언어 서버나 파서로 읽습니다

- 할 일: 코드는 그 언어의 언어 서버에 먼저 묻고, 서버가 답하지 못하는 것만 파서로 읽습니다. SQL, YAML, HTML, Markdown, 웹주소는 표준 라이브러리나 그 형식의 파서로 읽습니다.
- 이유: 정규식은 주석이나 문자열 안의 코드와 진짜 코드를 구분하지 못합니다. 그래서 주석에 적힌 예시가 실제 API나 테이블 사용으로 저장된 적이 있습니다.
- 확인: 같은 코드를 주석, 문자열, 여러 줄에 걸친 모양으로 넣어 봅니다. 아래 테스트는 파일마다 정규식을 쓴 횟수가 늘면 실패합니다.

```bash
uv run python -m unittest discover -s tests -p test_fewer_regular_expressions.py
```

### 라이브러리로 바꿀 때는 깨진 글과 최신 파이썬으로도 시험합니다

- 할 일: 끝나지 않은 태그나 따옴표가 있는 글을 넣고, 읽은 글자가 하나도 빠지지 않았는지 봅니다. 지원하는 가장 낮은 파이썬과 가장 최신 파이썬에서 모두 돌립니다.
- 이유: 표준 라이브러리도 버전마다 다르게 읽습니다. `html.parser`는 파이썬 3.11.17에서 `<p x="1>` 뒤의 글을 알리지 않고 버리지만, 3.11.11은 버리지 않습니다.
- 확인: HTML은 `HTMLParser` 대신 `gungye_wiki/domain/whole_html.py`의 `WholeHtml`을 씁니다. 이 클래스는 끝나지 않은 태그 뒤의 글도 남깁니다.

### 새로 읽는 부품은 공개 프로젝트 두 개로 시험합니다

- 할 일: 언어, 프레임워크, 문서를 읽는 부품은 남이 만든 공개 프로젝트 두 개에 써 봅니다. 원본에 있는 수와 읽은 수를 따로 세어 비교합니다. 받은 코드는 읽기만 하고 실행하지 않습니다.
- 이유: 내가 지어낸 예시에는 내가 아는 모양만 있습니다. 내 예시의 API 주소는 모두 찾으면서, 실제 서버의 주소는 대부분 놓칠 수 있습니다.
- 확인: `<원본의 표시>`에 그 부품이 찾아야 할 글자를 넣어 원본의 수를 셉니다. 예를 들어 FastAPI라면 `@(app|router)\.(get|post|put|delete)`입니다. 이 수와 읽은 수의 차이를 PR에 적습니다.

```bash
git -C <공개 프로젝트 폴더> grep -cE "<원본의 표시>"
```

### 저장 형식을 바꾸면 옛 프로그램으로 새 위키를 직접 열어 봅니다 <!-- lesson:a3a847 -->

- 할 일: 새 프로그램으로 만든 위키의 복사본에 옛 버전의 명령을 하나씩 실행합니다. 읽는 명령과 쓰는 명령을 모두 해 봅니다.
- 이유: `check.py`와 `query.py`는 모르는 형식을 보고 멈추는데, 쓰는 명령 하나는 그대로 진행해 위키를 망가뜨릴 수 있습니다.
- 확인: "옛 버전은 멈춥니다"라는 말은 실제로 해 본 명령에 대해서만 PR에 적습니다. 먼저 [내 설정을 건드리지 않게](https://github.com/ko-itbuddy/anchorwiki/blob/main/docs/maintainers/scripts.md#try-things-without-your-own-settings) 변수 두 개를 정합니다. 끝나면 원래 폴더로 돌아와 `git worktree remove ../gungye-wiki-old`로 폴더를 지웁니다.

```bash
git worktree add ../gungye-wiki-old v<옛 버전>
cd ../gungye-wiki-old
uv run scripts/check.py --kb <복사본>
uv run scripts/build.py --kb <복사본>
uv run scripts/query.py --kb <복사본> "<낱말>"
```

### 함께 쓰는 저장 파일은 두 브랜치에서 적고 실제로 합쳐 봅니다

- 할 일: 위키의 복사본에서 브랜치 두 개를 만들어 각각 적고 `git merge`로 합칩니다. 같은 줄을 둘 다 적은 경우와, 한 줄의 값 하나만 다르게 적은 경우를 모두 해 봅니다.
- 이유: 한 사람이 쓸 때는 늘 되던 것이, 두 사람의 줄이 함께 남으면 같은 번호가 두 번 나와 위키를 열지 못할 수 있습니다.
- 확인: 합친 뒤 두 명령이 모두 되고 양쪽 사실이 다 나와야 합니다. 충돌이 나면 사람이 [안내서](guide/update.md#병합-버튼이-충돌이라고-할-때)대로 합칩니다.

```bash
uv run scripts/build.py --kb <복사본>
uv run scripts/check.py --kb <복사본>
```

## 문서를 고치거나 다른 사람의 PR을 볼 때

### 두 언어를 함께 고치고, 적은 명령은 직접 실행합니다

- 할 일: 한국어 문서를 고치면 `docs/i18n/`의 영어판이나 옆의 `.en.md`도 같은 PR에서 고칩니다. 문서에 넣는 명령은 적은 그대로 실행해 봅니다.
- 이유: 옵션 이름 하나가 틀리면 처음 온 사람은 거기서 멈춥니다. 한쪽 언어만 고치면 두 사람이 서로 다른 순서를 따르게 됩니다.
- 확인: README의 출력과 기여 문서의 링크는 이 테스트들이 봅니다.

```bash
uv run python -m unittest discover -s tests -p test_readme_example.py
uv run python -m unittest discover -s tests -p test_ready_for_pr.py
```

### PR을 볼 때는 테스트의 예외 목록부터 봅니다 <!-- lesson:d93846 -->

- 할 일: 테스트의 예외 목록에 더해진 줄을 먼저 찾습니다. 줄마다 적힌 이유가 사실인지 실행해서 확인합니다. 고칠 점을 적을 때는 어디가 왜 문제인지, 어떻게 고치고 어떻게 확인하는지까지 씁니다.
- 이유: 새 옵션이 "출력이 없어서" 예외에 들어갔는데 실제로는 줄을 출력한다면, 모든 검사가 초록이어도 아무도 그 출력을 보지 않은 것입니다.
- 확인: `LEFT_OUT` 같은 목록에 `+`로 더해진 줄을 봅니다. PR의 브랜치를 받기 전에 [먼저 읽을 파일](https://github.com/ko-itbuddy/anchorwiki/blob/main/docs/releasing.md#합치기-전에-읽고-다른-버전에도-합치기)도 확인합니다.

```bash
git diff upstream/release/<버전>...HEAD -- tests
```
