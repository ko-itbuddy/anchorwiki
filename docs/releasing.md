# 새 버전 내기

궁예위키 관리자가 새 버전을 낼 때 따라 하는 순서입니다. 궁예위키를 쓰기만 한다면 읽지 않아도 됩니다.

사용자는 `main`에서 `git pull`을 받고, 플러그인도 `main`에서 설치됩니다. 작업은 버전마다 하나씩 있는 `release/X.Y.Z`에 모으고 **`main`은 버전을 낼 때만 옮깁니다.** 그래서 사용자는 전체 검사를 통과한 버전만 받습니다. 어느 운영체제에서 통과해야 하는지는 [3단계](#3-같은-커밋을-linux와-windows에서도-검사하기)에 있습니다.

새 클론에서 `uv run scripts/project.py`를 실행하면 공용 스킬 21개와 `contribute`를 로컬에 설치합니다. 관리자 스킬 6개도 쓰려면 `uv run scripts/project.py --maintainer`를 실행하세요. 기본 명령을 다시 실행하면 수정하지 않은 관리자 스킬 사본을 지웁니다. Git은 로컬 스킬을 추적하지 않습니다.

## 누가 하나

| 할 일 | 누가 |
|---|---|
| 버전 번호 바꾸기, 변경 기록 쓰기, 검사, 릴리스 글 만들기 (1-4단계) | 관리자나 관리자의 에이전트 |
| 태그 붙이기, `main`과 `next` 옮기기, 릴리스 공개, 브랜치 지우기 (5-7단계) | 저장소 주인. 주인이 그 버전과 커밋을 보고 허락하면 대신 할 수 있습니다 |
| 공개한 릴리스의 표시 바꾸기, 저장소 설정과 `main`·`next` 보호 규칙 바꾸기 | 저장소 주인 |

푸시한 태그를 옮기거나 지우지 않고, `main`, `next`, `release/X.Y.Z`에 강제 푸시하지 않습니다. 이미 받은 사람의 것과 달라지기 때문입니다.

`next`에서는 더 작업하지 않습니다. 전에 받아 둔 사람을 위해 남겨 두고, 버전을 낼 때 `main`과 함께 옮기기만 합니다.

어떤 기능을 어느 버전에 넣을지는 GitHub 마일스톤에 있습니다. 계획하는 방법은 [계획 순서](../agent-src/maintainer/plan-release/skill.src.md)(영어)를 보세요.

## 반드시 보이는 곳에서 만들기

**새 버전은 반드시 공개된 곳에서 만듭니다.** 버전을 시작하는 날, 이슈를 맡기기 전에 저장소 주인이나 관리자가 아래 세 가지를 만듭니다. 셋 중 하나라도 없으면 버전을 내지 않습니다. 5단계의 `ready`가 셋을 GitHub에서 확인합니다.

1. 마일스톤 `vX.Y.Z`
2. 넣을 작업을 체크 상자로 적어 고정한 이슈. 제목에 `X.Y.Z`를 넣고, 이 버전을 이끄는 관리자 한 사람을 GitHub 아이디로 적습니다.
3. `main`에서 만든 `release/X.Y.Z` 브랜치

버전마다 관리자 한 사람이 이끕니다. 그 버전에 무엇을 넣을지 정하고, 이슈를 맡기고, PR을 합치는 사람입니다. 다른 관리자는 그 사람과 먼저 정하지 않고는 그 `release/X.Y.Z`에 합치지 않습니다.

관리자의 작업도 [기여 가이드](../CONTRIBUTING.md#작업은-이슈에서-시작합니다)의 순서대로 이슈, 댓글, 브랜치, PR로 합니다. 작업 하나를 합칠 때마다 고정한 이슈의 체크 상자를 표시합니다. PR을 GitHub에서 합치지 않고 컴퓨터에서 합쳤다면 그때마다 반드시 푸시합니다. 푸시한 것은 되돌릴 수 없으니, 먼저 확인하고 푸시하는 명령을 씁니다.

```bash
uv run python tests/check_release.py push X.Y.Z <커밋> --private-words <비공개 낱말 파일>
```

GitHub에 아직 없는 커밋마다 쓴 사람의 주소와 비공개 낱말을 보고, 모든 브랜치의 기록에 보안 점검을 돌립니다. 하나라도 걸리면 모두 알려 주고 푸시하지 않습니다. 통과하면 `release/X.Y.Z`를 앞으로만 옮기고, 태그는 함께 올리지 않습니다. 쓴 사람의 주소는 GitHub가 주는 `...@users.noreply.github.com`이어야 합니다. 기여한 사람이 자기 주소를 공개해도 된다고 했으면 `--author <주소>`를 붙입니다. `<비공개 낱말 파일>`은 공개하면 안 되는 이름을 정규식으로 한 줄에 하나씩 적은 파일이고, 저장소 밖에 둡니다.

### 릴리스는 최대한 모아서 한 번에 검증하고 내기

개발 중에는 열린 버그와 기능 요청, 개선 사항을 최대한 `release/X.Y.Z`에 모읍니다. 처리 가능한 이슈를 거의 모두 해결한 뒤 세 운영체제에서 릴리스 후보를 한 번에 검증합니다.

1. 최종 검증을 시작하기 전까지 새 버그와 관련 이슈도 이번 버전에 포함하고 고정 이슈의 체크리스트에 변경 이유와 함께 적습니다.
2. 일부를 미루려고 이슈를 쪼개지 않습니다. 외부 요인으로 진행이 막힌 일, 성능 전용 작업(`performance`, `perf:*`), Rust 이식 같은 대규모 구조 변경만 별도 버전으로 다룹니다.
3. 세 운영체제에서 최종 검증을 시작하면 `release/X.Y.Z`를 동결합니다. 데이터 손실이나 비밀 노출, 이번 버전의 회귀처럼 출시를 막는 문제만 고치고 새 커밋을 다시 검증합니다. 넣을 때는 고정한 이슈의 그 항목 옆에 이유를 적습니다. 비밀이 새는 문제는 고친 버전이 나올 때까지 「보안 문제」라고만 적고, 어떻게 새는지는 쓰지 않습니다.

### 합치기 전에 읽고, 다른 버전에도 합치기

다른 사람의 PR은 브랜치를 받기 전에 GitHub에서 먼저 읽습니다. `.github/`, AI 프로그램의 설정과 훅, `pyproject.toml`, `uv.lock` 같은 파일은 받은 폴더에서 AI를 열거나 테스트를 돌릴 때 실행될 수 있습니다. PR 검사 `ready`의 결과에 `this branch changes files that run on other computers`라는 줄이 있으면 거기 적힌 파일부터 읽습니다. PR은 이 검사 자체도 바꿀 수 있으니, 처음 보는 사람의 PR은 `ready`가 초록이라는 것만으로 믿지 않습니다.

여러 버전이 함께 열려 있을 수 있습니다. 한 버전을 내면 `main`을 열려 있는 다른 `release/` 브랜치에 바로 합칩니다. 빠뜨리면 다음 버전에서 고친 것이 사라지고, `main`을 옮기는 명령도 거절됩니다.

### 1단계 전 이슈와 작업 점검

최신 브랜치를 받아 `git log origin/main..origin/release/X.Y.Z`를 마일스톤과 고정 이슈 목록에 대조합니다. 이미 해결했는데 열린 이슈는 PR과 커밋을 확인하고 닫습니다. 상위 `[작업]`마다 `gh api repos/{owner}/{repo}/issues/N --jq .sub_issues_summary`로 확인해 `total > 0`이고 `completed == total`이면 바로 닫고 카드를 「합침」으로 옮깁니다. 하위 이슈가 없으면 완료 조건을 확인합니다. 이번 버전에 계획한 작업과 이슈가 모두 닫혀야 1단계를 시작합니다.

## 1. 번호를 정하고 바꾸기

번호를 정하는 기준은 [기여 가이드](../CONTRIBUTING.md#버전과-릴리스)에 있습니다. 이 페이지의 `X.Y.Z`는 새 번호로 바꿔 넣으세요.

1. `gungye_wiki/__init__.py`의 `__version__`과 `pyproject.toml`과 `npm/gungye-wiki/package.json`의 `version`을 `X.Y.Z`로 고칩니다. 끝에 `.dev0`이 있으면 지웁니다. `.dev0`은 아직 내지 않은 버전이라는 표시입니다.
2. 나머지는 명령이 고칩니다.

   ```bash
   uv lock
   uv run scripts/project.py
   ```

   `uv.lock`, `gemini-extension.json`, `.claude-plugin/plugin.json`, `.codex-plugin/plugin.json`, `.antigravity-plugin/plugin.json`이 바뀝니다.
3. `CHANGELOG.md` 맨 위에 `## X.Y.Z` 항목을 씁니다. 이 항목이 그대로 릴리스 글이 됩니다. 사용자가 해야 할 일이 있으면 앞쪽에 적습니다. 속도·조회 수·메모리 변화가 있는 버전은 **공개된 직전 태그(`vX.Y.Z-1`)와 같은 데이터셋·같은 명령으로 다시 잰 전/후 표**(`### 성능` / `#### Performance`)를 함께 적습니다. 개발 중 두 상태를 견준 수치는 쓰지 않습니다.
4. 빠진 곳이 없는지 확인합니다.

   ```bash
   uv run python -m unittest tests.test_version tests.test_release_notes
   ```

버전을 내기 전에 `release/X.Y.Z`의 번호를 먼저 올려 두려면 `X.Y.Z.dev0`으로 적습니다. Claude Code는 번호가 달라질 때만 플러그인을 바꾸므로, 표시 없이 `X.Y.Z`로 두면 그사이에 그 브랜치에서 설치한 사람은 완성된 `X.Y.Z`를 업데이트로 받지 못합니다.

`packs/*/pack.toml`의 `version`은 팩의 번호라서 함께 올리지 않습니다.

### 0.10.0 문서와 배포 파일 대조

- 6개 언어 README와 Pages의 전환 안내·설치 명령을 대조하고 파비콘, 로고, 배너, OG 카드가 복사됐는지 확인합니다.
- [기술 규격](reference.md#0100의-조회와-운영), [설계](design.md), [구조](architecture.md), 한·영 안내서에서 코드·문서 지도와 저장·동기화, 일부 원본 접근 실패, 팩·연동, 검색·인계·검토, 동반 도구 진단을 대조합니다.
- uv·pipx, npm·npx, Homebrew, Scoop과 두 릴리스 스크립트를 배포 파일과 대조합니다. WinGet용 Windows x64 ZIP은 아래 배포 절차에 따라 실제 Windows에서 확인합니다. 커뮤니티 카탈로그 등록 상태는 [#575](https://github.com/ko-itbuddy/gungye-wiki/issues/575)에서 확인합니다. 기존 shim 제거 조건, 설정 복사 안내, KB 호환성, 제거 범위를 확인합니다.
- Linux에서 `uv sync --frozen --group dev --extra map --extra ddl` 뒤 Pages 생성과 링크 시험, PR 준비 검사, Git 이력 보안 검사를 실행합니다.

## 2. 검사하고 `release/X.Y.Z`에 푸시하기

바꾼 것을 커밋한 뒤, macOS 컴퓨터에서 차례로 돌립니다. 둘 다 종료코드 0이어야 합니다. `<커밋>`은 `git rev-parse HEAD`가 알려 주는 전체 번호이고, `<직전 공개 커밋>`은 이전 태그가 가리키는 커밋 번호입니다. `<기록 폴더>`는 저장소 밖에 둔 폴더이고, 통과했다는 기록이 여기에 커밋별로 쌓입니다. 5단계의 명령이 이 기록을 봅니다.

개발 중에는 고친 동작을 확인하는 빠른 테스트 파일 1-3개만 실행합니다. 같은 버전의 서로 독립적인 수정은 커밋을 나눠 PR 하나로 묶으면 검토할 때 같은 설명을 반복하거나 CI를 여러 번 돌릴 필요가 없습니다.

마일스톤에 속한 이슈나 고정한 릴리스 이슈에 해당 영역을 표시합니다(`perf:search`, `perf:store`, `perf:ingest`, `perf:map`, `perf:cli`). **부하 시험(`--load`, `--perf`)과 `tests/bench.py`는 Windows 한 곳에서만, 기능 시험이 모두 통과한 뒤에 한 번 돌립니다.** macOS와 Linux에서는 시작하지 않고 멈춥니다. 예를 들어 검색과 CLI를 바꿨다면 릴리스 직전에 Windows에서 `tests/verify.py COMMIT --base PREV --record DIR --perf search cli`와 `tests/bench.py --area search cli --against PREV --json DIR/COMMIT/bench.json`을 실행합니다. `performance` 라벨은 다섯 영역을 모두 선택합니다.

`COMMIT`은 공개할 커밋 전체 ID, `PREV`는 직전 공개 커밋 ID입니다. 두 명령 앞에 `uv run python`을 붙이고 해당 커밋의 깨끗한 체크아웃에서 실행합니다. `--perf`는 바뀐 범위에 선택한 부하 파일을 더하고 그 파일에만 큰 데이터를 씁니다. `--area`는 겹치는 측정을 한 번만 합니다. `uv run python tests/bench.py --list-areas`로 목록을 봅니다. `ready`와 `tag`는 해당 버전의 라벨을 합쳐 `DIR/COMMIT/windows.json`의 영역과 `bench.json`의 측정 이름을 대조합니다. macOS와 Linux 기록은 기능 시험만 요구합니다. `windows.json`이 없거나 읽을 수 없거나, `bench.json`을 Windows에서 재지 않았으면 공개를 막습니다. 양쪽 결과에 오류가 있거나 비교 대상이 같은 커밋이면 공개를 막습니다.

일반 기능·개선·버그 수정 릴리스는 `--base <직전 공개 커밋>`으로 바뀐 범위의 기능 테스트와 CI 검사만 돌립니다(단일 머신에서 파일을 잘게 나누지 않고, `pyproject.toml`/`uv.lock`의 자체 버전 번호 변경은 전체 실행 사유로 보지 않으며, 부하 시험은 작은 데이터로 기능·회귀만 확인합니다). 성능 개선 전용 릴리스·외부 의존성 변경·메이저 릴리스에서만 `--all --load`와 `uv run python tests/bench.py --area all --against PREV --json DIR/COMMIT/bench.json`을 Windows에서 함께 돌립니다.

```bash
uv run python tests/verify.py <커밋> --base <직전 공개 커밋> --record <기록 폴더>
uv run python tests/check_release.py push X.Y.Z <커밋> --private-words <비공개 낱말 파일>
```

이어서 같은 Mac에서 Apple이 넣어 둔 git으로 한 번 더 봅니다. Homebrew git으로만 시험하면, 기본 git만 있는 Mac에서 첫 질문부터 멈추는 문제를 놓칩니다. 버전을 낼 때마다, 그리고 `gungye_wiki/adapters/vcs/git_env.py`를 고칠 때마다 합니다.

```bash
uv run python tests/check_release.py apple-git <커밋> --records <기록 폴더>
```

새로 받은 폴더에서 git 관련 테스트와 설치 확인, 첫 질문까지 해 봅니다. 컴퓨터의 git 설정을 그대로 쓰는 것이 다른 테스트와 다른 점입니다.

Codex 플러그인이나 훅을 바꾼 릴리스는 같은 커밋을 격리한 Codex에 마켓플레이스로 설치합니다. 궁예위키와 무관한 Git 작업 폴더에서 `hooks/list`를 호출해 `.codex-plugin/plugin.json`이 지정한 `hooks/codex.json`만 읽고, `SessionStart`, `PreToolUse`, `PostToolUse`, `UserPromptSubmit` 네 이벤트를 모두 `--plugin --agent codex`로 실행하도록 등록했는지 확인합니다. Claude Code와 Gemini의 공유 훅이 함께 읽히면 검사가 실패합니다. 실제 사용자 환경에서의 `/hooks` 승인은 사용자가 따로 합니다.

```bash
uv run python tests/codex_marketplace_smoke.py <커밋>
```

`push`가 돌리는 보안 점검은 다른 브랜치의 커밋도 봅니다. 푸시하기 전에 볼 것은 [게시 순서](../agent-src/maintainer/publish/skill.src.md)(영어)에 자세히 있습니다.

## 3. 같은 커밋을 Linux와 Windows에서도 검사하기

**0.8.0과, 1.0.0부터의 모든 버전은 이 단계가 꼭 필요합니다.** 부하 영역 라벨이 있는 버전은 Windows 컴퓨터의 검사를 건너뛸 수 없고, GitHub 실행으로 대신할 수도 없습니다. 그 밖의 버전은 건너뛰어도 됩니다. 건너뛰면 릴리스 글에 macOS에서만 시험했다고 적습니다. 5단계의 `ready`도 돌리지 않은 운영체제를 `NOTE` 줄로 알려 줍니다. 이 단계가 필요한 버전은 세 운영체제에서 모두 통과한 커밋으로만 버전을 냅니다. 평소에는 한 곳에서만 돌리므로, 다른 운영체제의 문제는 여기서 처음 보일 수 있습니다. 아래의 `<커밋>`은 2단계에서 검사하고 푸시한 커밋의 전체 번호입니다.

1. Linux 컴퓨터의 궁예위키 폴더에서 돌립니다.

   ```bash
   git fetch origin
   uv run python tests/verify.py <커밋> --base <직전 공개 커밋> --record <기록 폴더>
   ```

   생긴 `<커밋>/linux.json`을 Mac의 기록 폴더에 같은 이름으로 복사합니다.

2. Windows 컴퓨터가 있으면 거기서 돌립니다. 그 커밋만 꺼낸 새 폴더에서 실행하고, 생긴 `<커밋>/windows.json`을 Mac의 기록 폴더에 복사합니다.

   ```bash
   git clone https://github.com/ko-itbuddy/gungye-wiki.git gungye-wiki-check
   cd gungye-wiki-check
   git checkout <커밋>
   uv sync --extra map --extra ddl --group dev
   uv run python tests/verify.py <커밋> --base <직전 공개 커밋> --record <기록 폴더>
   ```

   부하 영역 라벨이 있는 버전은 위의 `verify.py` 명령에 `--perf <영역>`(전체면 `--all --load`)을 붙이고, 통과한 뒤 같은 폴더에서 비교를 잽니다.

   ```bash
   uv run python tests/bench.py --area <영역> --against <직전 공개 커밋> --json <기록 폴더>/<커밋>/bench.json
   ```

   `--perf` 없이 다시 돌리면 `windows.json`의 부하 영역이 지워지므로, 부하 영역이 있는 버전은 처음부터 붙여 한 번에 돌립니다. `bench.json`도 `windows.json`과 함께 Mac의 기록 폴더에 복사합니다.

   Windows 컴퓨터가 없으면 GitHub에서 돌립니다.

   ```bash
   gh workflow run ci.yml --ref release/X.Y.Z
   gh run list --workflow ci.yml --commit <커밋> --json databaseId,event,status,conclusion
   gh run watch <번호> --exit-status
   ```

   둘째 명령에 나온 `databaseId`를 셋째 명령의 `<번호>`에 넣습니다. 조금 기다려도 목록이 비어 있으면 그사이 `release/X.Y.Z`가 나아가 다른 커밋을 검사하고 있는 것입니다. 그 커밋으로 버전을 내려면 2단계부터 다시 합니다.

하나라도 실패하면 이미 푸시한 커밋을 지우지 말고, 고친 새 커밋을 올려 2단계부터 다시 돌립니다. 원인을 찾는 순서는 [검사가 실패했을 때](../agent-src/maintainer/release/skill.src.md#when-a-run-is-red)(영어)에 있습니다.

쓸 수 있는 Mac이 없으면 푸시한 뒤 `gh workflow run macos.yml --ref release/X.Y.Z`로 미리 볼 수 있습니다. GitHub가 컴퓨터를 배정하지 않아 시작하지 못할 때가 많습니다. 태그를 붙이려면 Mac에서 만든 기록 두 개가 필요하므로 이것으로 대신하지는 못합니다.

## 4. 릴리스 글 만들기

```bash
uv run scripts/release_notes.py X.Y.Z --commit <커밋> --out ../release-X.Y.Z.md
```

`CHANGELOG.md`에서 그 버전의 항목을 꺼내고, 저장소 안을 가리키는 링크를 태그의 전체 주소로 바꿉니다. 그 주소는 태그를 푸시한 뒤에 열립니다. 글 아래에는 커밋의 전체 번호와, 받은 사람이 그 번호와 압축 파일을 비교하는 방법이 붙습니다. 1단계의 번호가 `X.Y.Z`와 다르거나 `.dev0`이 남아 있으면 멈춥니다. 글을 고치고 싶으면 이 파일이 아니라 `CHANGELOG.md`를 고치고 2단계부터 다시 합니다.

## 5. 태그를 붙이고 `main`과 `next` 옮기기 (저장소 주인)

태그는 두 가지가 끝난 뒤에 붙입니다. **새로 넣은 것 전부를 만들지 않은 사람이나 에이전트가 따로 살펴봤고, 릴리스를 바로 공개할 수 있어야 합니다.** 푸시한 태그는 옮기지 못하므로, 그 뒤에 문제가 나오면 다음 번호로 다시 내야 합니다.

살펴본 사람은 결과를 `<기록 폴더>/<커밋>/security-look.txt`에 씁니다. 첫 줄은 `PASS`와 살펴본 사람입니다. 그 아래에는 아직 열려 있는 문제를 한 줄에 하나씩 `OPEN`과 함께 적습니다. 릴리스 글에 똑같은 말이 있어야 합니다. 열린 문제가 없으면 `OPEN none`이라고 적습니다.

```text
PASS security reviewer
OPEN 답에는 KB 글에 든 링크와 그림이 그대로 나옵니다
```

**먼저 공개 예제를 맞춥니다.** 설치 파일에는 예제가 없습니다. 별도 공개 예제 저장소를 받은 폴더에 `<커밋>`의 예제를 프로그램이 옮겨 커밋하고, 푸시는 직접 합니다. `<커밋>`을 체크아웃한 궁예위키에서 터미널로 실행합니다. 공개라고 아직 선언하지 않은 위키가 있으면 사람에게 묻습니다.

```bash
uv run python tests/publish_examples.py ../examples
git -C ../examples push origin main
```

커밋에 남는 주소는 누구나 볼 수 있습니다. 그래서 이 명령은 GitHub의 noreply 주소가 아니면 멈춥니다. 다른 주소를 공개해도 될 때만 `--address`에 그 주소를 적습니다.

여기서 고치지 않고 `examples/`를 고쳐 다시 옮깁니다. 지금 그 폴더가 이 커밋의 예제를 담고 있는지는 `uv run python tests/publish_examples.py --check ../examples`로 봅니다.

빠진 것이 있는지 먼저 보고, 없으면 태그를 붙입니다. `<커밋>`은 3단계에서 본 전체 번호입니다. GitHub의 `release/X.Y.Z`가 바로 이 커밋에 있어야 합니다. 그사이 나아갔으면 새 커밋으로 2단계부터 다시 합니다.

```bash
uv run python tests/check_release.py ready X.Y.Z <커밋> --notes ../release-X.Y.Z.md --records <기록 폴더> --private-words <비공개 낱말 파일>
uv run python tests/check_release.py tag X.Y.Z <커밋> --notes ../release-X.Y.Z.md --records <기록 폴더> --private-words <비공개 낱말 파일>
git push origin refs/tags/vX.Y.Z
```

`ready`는 이 커밋에 빠진 것을 모두 알려 줍니다. Mac의 전체 검사(0.8.0과 1.0.0부터의 모든 버전은 Linux와 Windows도), 부하 영역 라벨이 있으면 Windows의 부하 기록과 `bench.json`, Apple의 git, 따로 한 보안 점검, 릴리스 글이 있고 비공개 낱말이 없는지, 그 글에 커밋의 전체 번호가 있는지, 커밋에 적힌 버전 번호, 아직 쓰지 않은 태그인지, `main`을 옮길 수 있는 커밋인지, GitHub의 `release/X.Y.Z`가 이 커밋에 있는지, 마일스톤과 고정한 이슈가 있는지, 공개 예제 저장소를 새로 받았을 때 이 커밋의 예제가 그대로 있는지를 봅니다. GitHub에 물어볼 수 없으면 빠진 것으로 셉니다. `tag`는 같은 것을 다시 보고, 빠진 것이 없을 때만 이 컴퓨터에 태그를 만듭니다. 푸시는 셋째 명령이 합니다. `git tag`로 직접 붙이면 이 검사를 건너뛰게 되니 쓰지 않습니다.

기록은 빠뜨리는 실수를 막을 뿐입니다. 손으로 꾸민 기록이나, 만든 사람이 직접 한 보안 점검은 알아내지 못합니다.

이제 `main`과 `next`를 같은 커밋으로 옮깁니다. **이때부터 사용자가 새 버전을 받습니다.** 둘 중 하나라도 거절되면 둘 다 그대로 남습니다.

```bash
git push --atomic origin <커밋>:refs/heads/main <커밋>:refs/heads/next
```

거절되면 `main`이나 `next`에 이 커밋에 없는 것이 있습니다. 강제로 밀지 말고, 그것을 `release/X.Y.Z`에 합친 뒤 2단계부터 다시 합니다. 이미 푸시한 태그는 그대로 두고 다음 번호를 씁니다.

태그를 푸시해도 저절로 시작하는 검사는 없습니다. 릴리스는 만들어지지 않고, 어디에 올라가는 것도 없습니다.

## 6. 릴리스 공개하기 (저장소 주인)

릴리스에는 압축 파일과 그 SHA-256을 함께 올립니다. GitHub가 저절로 만드는 압축 파일은 내용이 같아도 나중에 바이트가 달라질 수 있어서, 값을 적어 두고 비교하기에 알맞지 않습니다. 파일은 저장소 밖의 빈 폴더에 만듭니다.

```bash
mkdir ../release-X.Y.Z-files
git archive --format=tar --prefix=gungye-wiki-X.Y.Z/ <커밋> | gzip -n -9 > ../release-X.Y.Z-files/gungye-wiki-X.Y.Z.tar.gz
python3 tools/windows-launcher/build.py <커밋> ../release-X.Y.Z-files/gungye-wiki-X.Y.Z-windows-x64.zip
(cd ../release-X.Y.Z-files && shasum -a 256 gungye-wiki-X.Y.Z.tar.gz gungye-wiki-X.Y.Z-windows-x64.zip > SHA256SUMS && shasum -a 256 -c SHA256SUMS)
gh release create vX.Y.Z --verify-tag --draft --title "궁예위키 X.Y.Z" --notes-file ../release-X.Y.Z.md ../release-X.Y.Z-files/gungye-wiki-X.Y.Z.tar.gz ../release-X.Y.Z-files/gungye-wiki-X.Y.Z-windows-x64.zip ../release-X.Y.Z-files/SHA256SUMS
gh release edit vX.Y.Z --draft=false --latest
```

`gh release create`는 초안만 만듭니다. GitHub의 Releases 화면에서 글과 링크, 첨부한 파일 세 개를 확인한 뒤 마지막 명령으로 공개하세요. `install.sh`와 `gye self update`는 tar.gz와 `SHA256SUMS`를 받습니다. 파일 이름과 압축 안의 폴더 이름(`gungye-wiki-X.Y.Z/`)을 유지하세요. 파일이 없거나 값이 다르면 설치가 멈춥니다. `--latest`로 공개하는 순간 자동 업데이트를 켠 사람에게도 나갑니다. 압축 파일에는 예제, 시험 코드, 관리자만 쓰는 파일이 없습니다. 빼는 것은 `.gitattributes`에 적습니다.

### WinGet용 Windows ZIP

위 ZIP 생성 명령은 Go가 설치된 빌드 환경에서 실행합니다. ZIP 최상위의 `gye.exe`가 같은 패키지의 `scripts/gye.py`를 실행하며, WinGet 매니페스트가 의존성으로 지정한 `astral-sh.uv`를 사용합니다.

배포 ZIP의 URL과 SHA-256을 매니페스트 생성 명령의 `--windows-url`, `--windows-sha256`으로 전달합니다. Windows에서 `winget validate --manifest <매니페스트 폴더>`, 로컬 매니페스트 설치, 설치 후 `gye --version`을 차례로 확인합니다. 공개 자산과 같은 SHA-256을 확인한 뒤 커뮤니티 저장소에 매니페스트 PR을 보냅니다. 사용자용 WinGet 설치 명령은 커뮤니티 저장소에 패키지가 등록된 뒤 공개합니다.

## 7. 다른 버전에 합치고 브랜치 지우기

1. 열려 있는 다른 `release/` 브랜치마다 `main`을 합치고, 보안 점검을 한 뒤 푸시합니다.
2. **브랜치를 지우기 전에** `git log <직전 태그>..vX.Y.Z`로 1단계 전 점검을 반복합니다. 해결한 이슈와 완료한 `[작업]`이 모두 닫혔는지 확인합니다. 열린 PR을 확인하고 위에서 정한 예외에만 다음 명령으로 PR과 이슈 전체를 함께 옮깁니다. 이 버전을 이끄는 관리자가 해도 됩니다. 대상 브랜치를 먼저 지우면 GitHub가 열린 PR을 닫습니다.

   ```bash
   gh pr list --base release/X.Y.Z --state open
   gh pr edit <번호> --base release/<다음 버전>
   gh pr comment <번호> --body-file <알리는 글>
   gh issue edit <이슈 번호> --milestone v<다음 버전>
   ```

   알리는 글에는 세 가지를 적습니다. `X.Y.Z`가 나왔고 PR의 대상이 `release/<다음 버전>`으로 바뀌었다는 것, 작업한 브랜치는 그대로라는 것, 새 브랜치를 합쳐 푸시하면 검사가 다시 시작된다는 것입니다. 합치는 명령은 [처음 기여하기](contributing/first-contribution.md#7-그다음)에 있습니다.
3. 지울 브랜치에 `main`에 없는 커밋이나 열린 PR이 없는지 봅니다. 처음 세 명령이 아무것도 출력하지 않아야 지웁니다.

   ```bash
   git fetch origin
   git log --oneline origin/main..origin/release/X.Y.Z
   gh pr list --base release/X.Y.Z --state open
   git push origin --delete release/X.Y.Z
   ```

4. 이 버전에 들어간 작업의 카드를 [현황판](https://github.com/users/ko-itbuddy/projects/7)에서 「끝」으로 옮깁니다. 하위 이슈는 합칠 때 이미 닫혀 있어야 합니다. 열린 것이 있으면 정말 들어갔는지 확인합니다. 「합침」에 이 버전의 카드가 남지 않아야 합니다.
5. 마일스톤을 닫고, 이슈의 고정을 풀고 닫습니다.

## 급하게 고칠 때

순서는 같습니다. `main`에서 다음 `PATCH`의 `release/X.Y.Z`를 만들어 고치고 냅니다. 이미 열려 있는 다른 버전은 기다리지 않습니다. 낸 뒤 7단계에서 그 버전들에도 합칩니다.

## 잘못된 릴리스를 되돌릴 때

같은 번호를 다시 쓰지 않고 다음 번호로 고칩니다.

1. 문제의 커밋을 `git revert <커밋>`으로 되돌리거나 고친 커밋을 만듭니다. 합친 커밋을 되돌릴 때는 `git revert -m 1 <커밋>`입니다.
2. `PATCH`를 하나 올리고 1단계부터 다시 합니다. `CHANGELOG.md`에는 어느 버전에 무슨 문제가 있었고 사용자가 무엇을 해야 하는지 적습니다.
3. 고친 버전이 나오기 전까지 주인이 잘못된 릴리스에 표시를 답니다. 글 맨 위에 문제와 피하는 방법을 적은 파일을 만들어 넣습니다.

   ```bash
   gh release edit vX.Y.Z --prerelease --notes-file <고친 글>
   ```

- **이미 받은 사람:** 고친 버전으로 `main`을 옮기면 다음 `git pull`에서 고친 것을 받습니다. 이전 버전의 코드로 돌아가라고 권하기 전에, 그 버전에 알려진 보안 문제가 없는지 변경 기록에서 확인하세요.
- **새 버전이 KB의 형식을 바꿨다면:** 궁예위키만 되돌리면 옮긴 KB를 이전 버전이 읽지 못할 수 있습니다. 옮긴 KB도 읽는 고친 버전을 내는 쪽이 안전합니다.
- **비밀 값이 나갔다면:** 되돌려도 기록에 남습니다. 그 값을 먼저 못 쓰게 만들고 주인에게 알리세요.
