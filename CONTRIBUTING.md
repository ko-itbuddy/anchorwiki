# 기여 가이드 (Contributing)

[English](docs/i18n/CONTRIBUTING.en.md)

`gungye-wiki`에 대한 기여를 적극 환영합니다!

**처음이라면** [처음 기여하기](docs/contributing/first-contribution.md)에 fork부터 draft PR까지의 명령이 있습니다. 일마다 고칠 폴더는 [어느 파일을 고치나](docs/contributing/areas.md)에 있습니다.

**고치다가 막히면** [기여할 때 도움이 되는 팁](docs/tips-for-contributors.md)에서 지금 하는 일에 맞는 제목만 읽어 보세요. 테스트, 인자 바꾸기, 새 옵션, 속도 같은 상황별로 있습니다.

새 클론에서 `uv run scripts/project.py`를 실행하면 공용 스킬 21개와 `contribute`를 로컬에 설치합니다. 관리자 스킬 6개도 쓰려면 `uv run scripts/project.py --maintainer`를 실행하세요. 기본 명령을 다시 실행하면 수정하지 않은 관리자 스킬 사본을 지웁니다. Git은 로컬 스킬을 추적하지 않습니다.

## 환영하는 기여 분야
- **새 도메인 팩 (`packs/<이름>/`)**: 법률, 의료, 연구 논문, 게임 기획, 인프라 운영 등
- **새 커넥터 (`gungye_wiki/adapters/connectors/`)**: Notion, Linear, Slack, GitLab/Gitee, Google Docs 등 (`ConnectorPort` 구현)
- **새 읽기 모델 어댑터 (`gungye_wiki/adapters/reader/`)**: `llama.cpp`, `vLLM`, `LM Studio` 등 (`ReaderPort` 구현)
- **새 저장소/코덱 어댑터**: PostgreSQL, DuckDB, Lance 등 (`KnowledgeStore` / `DumpCodec` 구현)
- **묶음 알고리즘 (`gungye_wiki/adapters/grouper/`)**: 관련 있는 함수·테이블·API 묶기 ([방법](docs/grouper.md))
- **다국어 번역 (`docs/i18n/`)**: 오타 수정, 신규 언어 README 추가
- **Rust 네이티브 GUI 툴**: `Agenda`의 멀티 레포 그래프 탐색기·번들 뷰어 개발 참여

## 작업은 이슈에서 시작합니다

누가 무엇을 하고 있는지는 [현황판](https://github.com/users/ko-itbuddy/projects/7)에서 봅니다. 기여하는 분과 관리자 모두 아래 순서를 지킵니다.

| 말 | 뜻 |
|---|---|
| 이슈 | 버그 하나, 바라는 것 하나. 누구나 언제든 엽니다. 현황판에는 올라가지 않습니다 |
| 작업 | 한 사람이 한 번에 하는 일. 제목이 `[작업]`으로 시작하고 `task` 라벨이 붙은 이슈입니다. 현황판에는 작업만 올라갑니다 |

작업은 두 가지로 만듭니다. 관련 있는 이슈를 묶거나, 이슈에서 나오지 않은 개선, 개편, 실험을 바로 올립니다.

1. **이슈:** 고치고 싶은 것이 있으면 [이슈를 엽니다](https://github.com/ko-itbuddy/gungye-wiki/issues/new/choose). 무엇을 왜 바꾸고 싶은지 적습니다.
2. **작업 만들기:** [아직 묶이지 않은 이슈](https://github.com/ko-itbuddy/gungye-wiki/issues?q=is%3Aissue+is%3Aopen+no%3Aparent-issue+-label%3Atask+-label%3Arelease)에서 같은 곳을 고치거나 함께 시험할 것을 골라 하위 이슈로 답니다. 개수에 제한을 두지 않습니다. 일부를 다음 버전에 미루려고 한 문제나 요청을 쪼개지 않습니다. 고칠 곳과, 같은 곳을 고치는 다른 작업의 번호도 적습니다. 개선, 개편, 실험은 하위 이슈 없이 만들고, 끝났다는 증거를 적습니다.
3. **맡기:** 시작하기 전에 담당자에 자기 이름을 넣고 카드를 「하는 중」으로 옮깁니다. 그리고 「제가 할게요」, 먼저 할 일, 고칠 폴더와 브랜치 이름을 댓글로 적습니다. 「하는 중」이나 「확인 중」인 다른 작업과 고칠 곳이 겹치면 먼저 그 사람과 이야기합니다. 한 작업을 끝내고 다음 작업을 맡습니다. 다른 사람의 답을 기다리는 동안에만 하나를 더 맡을 수 있습니다.
4. **브랜치:** 마일스톤이 브랜치를 정합니다. `vX.Y.Z`이면 `release/X.Y.Z`입니다. 이 브랜치의 최신 커밋에서 자기 브랜치를 만들고 `git commit -s`로 커밋합니다. 하위 이슈는 작업의 마일스톤을 따릅니다. 마일스톤이 없거나 그 `release/X.Y.Z` 브랜치가 아직 없으면 시작하지 않은 버전입니다. 버전을 이끄는 관리자나 저장소 주인에게 먼저 물어보세요. 이미 자기 컴퓨터에서 해 보던 것이 있으면 최신 `release/X.Y.Z`에서 새 브랜치를 만들어 커밋을 옮기고(`git cherry-pick -s`), 잰 숫자는 다시 잽니다.
5. **PR:** 다 되지 않았어도 일찍 같은 `release/X.Y.Z`로 draft PR을 열고, 작업과 이슈의 번호를 적습니다. GitHub는 처음에 `main`을 골라 두니 대상 브랜치(base)를 바꿔야 합니다. 처음 여는 PR은 관리자가 승인해야 검사가 시작됩니다.
6. **진행 상황:** 하루 일을 멈추거나, 막히거나, 계획이 바뀌면 작업에 댓글을 한 번 답니다. 어디까지 했고, 다음에 무엇을 하고, 무엇이 필요한지 적습니다. 새로 발견한 문제는 이슈로 열고 관련 작업에 연결합니다.
7. **끝내기:** 다 되면 PR의 draft를 풀고, 볼 사람을 정합니다. 만든 사람이 아닌 다른 사람이 보고, 그 버전을 이끄는 관리자가 합칩니다. 이끄는 사람이 만든 PR은 다른 관리자가 합칩니다. 버전마다 이끄는 사람은 [고정한 이슈](https://github.com/ko-itbuddy/gungye-wiki/issues)에 적혀 있습니다.

**카드는 그 작업을 하는 사람이 그때그때 옮깁니다.**

| 칸 | 언제 |
|---|---|
| 할 일 | 아직 시작하지 않았습니다. 담당자가 없으면 맡을 수 있습니다. 담당자가 있으면 그 사람이 할 예정이니 먼저 댓글로 물어봅니다 |
| 하는 중 | 담당자가 정해졌고 시작했습니다 |
| 확인 중 | PR의 draft를 풀고 다른 사람이 보기를 기다립니다 |
| 합침 | 하위 이슈를 모두 `release/X.Y.Z`에 합쳤고, 아직 공개 전입니다. 아래 [합친 뒤](#합친-뒤)를 먼저 합니다 |
| 끝 | 버전이 공개됐거나, 하지 않기로 하고 닫았습니다 |

### 합친 뒤

합친 사람이 바로 합니다.

1. **`release/X.Y.Z`에 합친 PR이 해결한 하위 이슈를 바로 닫습니다.** 버전과 PR 번호를 댓글로 남깁니다. GitHub는 `main`에 합칠 때만 `Fixes #N`으로 이슈를 자동으로 닫습니다.
2. **작업에 결과를 댓글로 적습니다.** 전에는 어땠고 지금은 어떤지, PR 번호, 남은 일을 적습니다.
3. **상위 `[작업]`의 하위 이슈 수를 확인합니다.** `total > 0`이고 `completed == total`이면 작업도 즉시 닫고 카드를 「합침」으로 옮깁니다. 남은 것이 있으면 「하는 중」에 둡니다.

하위 이슈가 없는 작업은 미리 적어 둔 완료 조건을 확인하고 닫습니다. 카드는 버전이 공개되면 「끝」으로 옮깁니다.

**이럴 때는 이렇게 합니다.**

| 상황 | 할 일 |
|---|---|
| 데이터가 사라지거나 멈추는 급한 고장 | 묶지 않고 바로 작업으로 올려, 가장 먼저 나갈 버전에서 고칩니다. 보안 문제는 [비공개로](SECURITY.md) 알립니다 |
| 두 작업이 같은 곳을 고칠 때 | 먼저 시작한 작업을 먼저 합칩니다. 작업에 적힌 순서는 둘 다 시작하지 않았을 때 권하는 것입니다. 다르게 하려면 두 사람이 정해 두 작업에 적습니다. 정하지 못하면 버전을 이끄는 관리자가, 버전이 서로 다르면 저장소 주인이 정합니다 |
| 진행 중인 작업에 관련 이슈가 생겼을 때 | 최종 검증 전이면 담당자와 함께 작업 범위와 고정 이슈의 체크리스트를 갱신합니다 |
| 별도 버전으로 진행할 때 | 외부 사정으로 실제로 진행할 수 없는 일, 성능 전용 작업(`perf:*`), Rust 이식 같은 대규모 구조 변경만 따로 묶습니다 |
| 실험이 해 볼 만할 때 | 잰 값과 어떤 버전에서 쟀는지 적고 다른 사람의 확인을 받습니다. 코드로 내놓을 것은 새 작업으로 만들어 실험의 번호를 적습니다. 실험은 「Close as completed」로 닫습니다 |
| 해 보니 하지 않는 것이 나을 때 | 잰 결과와 이유를 적고 「Close as not planned」로 닫습니다. 다음 사람이 같은 것을 다시 해 보지 않게 하려는 것입니다 |
| 검토가 이틀 넘게 없을 때 | 한 번 더 부탁합니다. 그래도 없으면 버전을 이끄는 관리자가 다른 사람이나 새로 연 AI 세션의 검토를 받아 합칠 수 있습니다. 데이터 손실이나 보안에 관한 변경은 사람의 검토를 기다립니다 |
| 하는 중인 작업에 사흘 넘게 소식이 없을 때 | 댓글로 묻습니다. 답이 없다고 바로 가져가지 않고, 버전을 이끄는 관리자가 정합니다 |

더 못 하게 되면 어디까지 했는지 적고, 담당자에서 이름을 빼고, 카드를 「할 일」로 돌려놓습니다. 그래야 다른 사람이 이어서 합니다.

현황판에 쓸 권한이 없는 분은 하고 싶은 이슈나 작업에 「제가 할게요」라고 댓글만 달면 됩니다. 관리자가 담당자를 정하고, 맡을 파일과 돌릴 테스트를 알려 드립니다. 묶인 이슈 하나만 맡으셨다면 그 작업에도 누가 무엇을 하는지 댓글로 남깁니다. 현황판에 쓸 권한은 저장소 주인이 관리자에게 줍니다. 명령으로 카드를 옮기려면 `gh auth refresh -s project`를 한 번 실행합니다.

버전을 이끄는 관리자는 열린 버그와 기능 요청, 개선 사항을 가능한 한 모두 `release/X.Y.Z`에 모읍니다. 개발 중 들어온 이슈도 고정 이슈의 체크리스트에 추가합니다. 처리 가능한 이슈를 거의 모두 해결한 뒤 세 운영체제에서 한 번에 검증합니다. 최종 검증을 시작하면 출시를 막는 문제만 고칩니다.

오타는 이슈 없이 고쳐도 됩니다. 열려 있는 `release/X.Y.Z` 중 번호가 가장 낮은 곳으로 PR을 엽니다.

별도 버전이 필요한 경우 관리자가 이유를 PR에 적고 이슈 전체와 PR을 함께 옮깁니다. 작업한 브랜치는 그대로 두고 새 `release/X.Y.Z`를 합쳐 이어서 작업하면 됩니다.

## 브랜치

| 브랜치 | 들어 있는 것 |
|---|---|
| `main` | 정식으로 낸 버전만. 사용자는 이것을 받습니다 |
| `release/X.Y.Z` | 마일스톤 `vX.Y.Z`에서 하는 일. 모든 작업은 여기서 시작해 여기로 돌아옵니다. 버전을 내면 `main`에 들어가고 지워집니다 |
| `feat/`, `fix/`, `perf/`, `docs/` | 작업 하나 |

- `release/X.Y.Z`는 저장소 주인과 관리자가 만듭니다. 여러 버전이 함께 열려 있을 수 있고, 버전마다 관리자 한 사람이 이끕니다. 관리자가 지킬 규칙은 [새 버전 내기](https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/releasing.md#반드시-보이는-곳에서-만들기)에 있고, 버전마다 하는 일과 이끄는 사람은 [고정한 이슈](https://github.com/ko-itbuddy/gungye-wiki/issues)에서 볼 수 있습니다.
- 작업은 `feat/`·`fix/`·`perf/`·`docs/` 중 하나에 영어 이름을 붙인 브랜치에서 합니다. 예: `fix/stale-fetch`
- 브랜치 이름에는 무엇이 바뀌는지를 영어 낱말 두 개에서 네 개로 적습니다. 버전이나 `second`, `next`, `tip` 같은 순서 표시는 넣지 않습니다. 합칠 때 이름이 커밋 메시지에 남아 공개되므로, 자기 컴퓨터에만 있는 브랜치도 같습니다.
- PR은 CI가 통과해야 합칩니다. `main`이나 `next`로 연 PR에는 대상 브랜치를 바꾸라는 안내가 나옵니다. PR의 CI는 `ready` 검사와, 바꾼 것과 관련된 시험을 Linux 여덟 대에 나눠 돌립니다. 새로 푸시하면 앞 커밋의 검사는 멈춥니다.
- 푸시해도 GitHub에서는 아무 검사도 시작하지 않습니다. 전체 검사는 버전을 낼 때 합니다. 순서는 [새 버전 내기](https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/releasing.md)에 있습니다.
- Windows 테스트는 `tests/verify.py --part`가 여덟으로 나눠 함께 돌립니다. 파일마다 걸린 시간(`tests/test-seconds.json`)으로 양을 맞추고, 오래 걸리는 파일은 더 잘게 나눕니다. 새 `tests/test_*.py`는 자동으로 들어가고, 마지막 작업이 모든 테스트가 한 번씩 돌았는지 셉니다. 나눈 양이 고르지 않게 되면 `gh run view <번호> --log > <파일>`로 로그를 받아 `uv run python tests/verify.py --read-times <파일>`로 시간을 새로 적습니다.
- `main`은 버전을 낼 때만, 태그를 붙인 커밋까지 앞으로 옮깁니다. GitHub가 `main`에서만 읽는 이슈 양식(`.github/ISSUE_TEMPLATE/`)은 예외입니다.
- `main`과 `release/X.Y.Z`에는 강제 푸시(force push)를 하지 않습니다.
- 커밋 메시지는 Conventional Commits 형식을 따르고, 호환이 깨지는 변경에는 `!`를 붙입니다.

## 유지보수 스킬 켜기

이 저장소에는 궁예위키를 함께 만드는 사람을 위한 Claude Code 스킬이 있습니다. 궁예위키를 쓰기만 하는 사람에게는 필요 없어서 **기본으로 꺼져 있습니다.** 계속 기여할 분은 켜 두세요.

| 스킬 | 하는 일 |
|---|---|
| `who-does-what` | 누가 무엇을 하는지 보고, 이슈를 작업으로 묶고, 맡고, 진행 상황을 알립니다 |
| `change` | 변경 하나를 계획부터 합치기까지 이끕니다 |
| `plan-release` | 버전에 무엇을 넣을지 정합니다 |

1. 이 저장소 폴더에서 Claude Code를 열고 `/skills`를 입력합니다.
2. 켤 스킬로 가서 `on`이 될 때까지 스페이스를 누르고, Esc로 저장합니다.

설정은 자기 컴퓨터의 `.claude/settings.local.json`에만 저장되고 저장소에는 올라가지 않습니다. 끌 때도 같은 화면에서 합니다. 켜지 않아도 `/who-does-what`처럼 이름을 직접 입력하면 한 번 쓸 수 있습니다.

버전을 공개하는 스킬(`release`, `publish`)과 `newcomer-trial`은 켤 수 없고, 이름을 직접 입력할 때만 실행됩니다.

## 버전과 릴리스

- 버전은 `MAJOR.MINOR.PATCH` 형식입니다.
- 이미 만든 지식 베이스를 쓰는 사람이 무언가 해야 하는 변경이 "호환이 깨지는 변경"입니다.
- 1.0.0 전에는 호환이 깨지는 변경이 있으면 `MINOR`를 올립니다.
- 릴리스는 세 가지를 갖춥니다: 버전 필드 갱신, [`CHANGELOG.md`](https://github.com/ko-itbuddy/gungye-wiki/blob/main/CHANGELOG.md) 항목, 전체 검사를 통과한 커밋에 붙인 git 태그 `vX.Y.Z`. 0.8.0과 1.0.0부터의 모든 버전은 Windows, Linux, macOS에서 모두 통과해야 하고, 그 밖의 버전은 macOS에서 통과하면 됩니다.
- 버전의 기준은 `gungye_wiki/__init__.py`의 `__version__`입니다. 바꾼 뒤 `pyproject.toml`을 맞추고 `uv lock`과 `uv run scripts/project.py`를 실행합니다.
- 태그와 릴리스까지의 순서, 되돌리는 방법은 [새 버전 내기](https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/releasing.md)에 있습니다.

## 서명(DCO)

PR의 모든 커밋에는 `Signed-off-by` 줄이 있어야 합니다. `git commit -s`로 커밋하면 붙습니다. 이 줄은 [Developer Certificate of Origin](https://developercertificate.org/)에 동의한다는 뜻입니다. 줄이 없는 커밋이 있으면 PR의 CI가 실패합니다.

## 어댑터와 도메인 팩

- 어댑터와 팩은 이 저장소 안에 둡니다.
- 어댑터는 [이슈](https://github.com/ko-itbuddy/gungye-wiki/issues/new/choose)를 먼저 열고 시작합니다.
- 어댑터는 `gungye_wiki/ports/protocols.py`의 포트를 구현합니다. 등록까지의 순서는 [다른 도구 연결하기](docs/reference.md#다른-도구-연결하기)를 참고하세요.
- 테스트는 지어낸 예시 자료(fixture)를 쓰고 네트워크에 접속하지 않습니다.
- 포트를 바꾸려면 PR보다 이슈를 먼저 엽니다.
- 받아들일지는 관리자가 정합니다.

## 행동 강령과 보안

- 참여할 때는 [행동 강령](CODE_OF_CONDUCT.md)을 따릅니다.
- 보안 문제는 [보안 정책](SECURITY.md)대로 비공개로 알려 주세요.

## PR 전 필수 검증 체크리스트

커밋한 뒤 명령 하나를 돌립니다. 전체 테스트를 돌릴 필요는 없습니다.

```bash
uv run --extra map --extra ddl python tests/ready_for_pr.py
```

바꾼 파일과 관련된 테스트를 골라 돌리고, 서명과 투영 파일, 토큰과 키를 확인합니다. 회사나 고객의 이름, 내부 주소는 찾지 못하니 직접 살펴보세요. `MISSING` 줄 아래에 고치는 방법이 나옵니다. PR을 열면 CI가 관련된 시험을 빠짐없이 Linux에서 나눠 돌립니다. 모든 시험은 버전을 공개하기 전에 세 운영체제에서 한 번 돕니다.

테스트 파일 하나만 돌리려면 `uv run python -m unittest discover -s tests -p test_version.py`처럼 이름을 넣습니다.

macOS와 Linux에서는 여러 파일을 한 번에 돌릴 수 있습니다. 커밋하지 않은 변경도 함께 시험합니다. 시험을 돌리는 스크립트를 따로 만들지 마세요. 이유와 규칙은 [직접 쓰는 스크립트의 규칙](https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/maintainers/scripts.md)(영어)에 있습니다.

```bash
uv run python tests/verify.py --files test_version test_guard
```

어떤 시험이 있는지는 주제별로 볼 수 있습니다. 주제 하나를 통째로 돌릴 수도 있습니다. `systems`는 Windows, macOS, Linux에서 다르게 움직이는 것을 보는 시험입니다.

```bash
uv run python tests/list_tests.py                    # 주제와 시험 수
uv run python tests/list_tests.py systems.names      # 그 주제의 파일과 시험하는 내용
uv run python tests/list_tests.py --not-on windows   # Windows에서 돌지 않는 시험과 까닭
uv run python tests/verify.py --group systems.names  # 그 주제만 돌리기
```

바뀐 범위의 검증을 직접 돌려 보고 싶으면 커밋한 뒤 `uv run python tests/verify.py --base <직전 공개 커밋>`을 실행하세요. macOS와 Linux에서 됩니다. 단일 머신에서는 파일을 잘게 나누지 않고, `pyproject.toml`/`uv.lock`의 자체 버전 번호만 바뀐 경우 전체 실행으로 넘어가지 않으며, 부하 시험도 작은 데이터로 기능·회귀만 확인합니다. 전체 파일과 대량 부하 데이터는 `--all --load`를 붙일 때(성능·의존성·메이저 릴리스)만 돌며, `--load`는 Windows에서만 시작합니다. 커밋을 임시 폴더에 새로 받아 돌리고, 끝나면 그 폴더를 지웁니다. 마지막 줄에 결과가 나오고, 실패한 기록은 위치를 알려 줍니다. 그 기록은 다음 실행 때 지워집니다.

## 속도 재기

개발 중에는 고친 동작을 확인하는 빠른 테스트 파일 1-3개만 실행합니다. 같은 버전의 서로 독립적인 수정은 커밋을 나눠 PR 하나로 묶으면 검토할 때 같은 설명을 반복하거나 CI를 여러 번 돌릴 필요가 없습니다.

마일스톤에 속한 이슈나 고정한 릴리스 이슈에 해당 영역을 표시합니다(`perf:search`, `perf:store`, `perf:ingest`, `perf:map`, `perf:cli`). 예를 들어 검색과 CLI를 바꿨다면 릴리스 직전에 `tests/verify.py COMMIT --base PREV --record DIR --perf search cli`와 `tests/bench.py --area search cli --against PREV --json DIR/COMMIT/bench.json`을 실행합니다. `performance` 라벨은 다섯 영역을 모두 선택합니다. 부하 시험(`--load`, `--perf`)과 `tests/bench.py`는 Windows에서만 시작합니다.

저장이나 검색을 바꾸기 전과 후에 사람이 직접 돌립니다. 테스트, CI, 릴리스 목록은 이 명령을 부르지 않고, 결과의 시간으로 통과와 실패를 정하지 않습니다. 지어낸 위키를 임시 폴더에 만들어 매일 하는 일(빌드, 질문, 기록, 검토, 삭제와 복구, 갱신)을 재고, 부하는 `load`나 이름을 붙였을 때만 잽니다. `--against`는 다른 커밋을 번갈아 함께 잽니다. 종료 코드 1은 결과가 틀렸다는 뜻이고, 2는 재지 못했다는 뜻입니다.

```bash
uv run python tests/bench.py --against <바꾸기 전 커밋>
uv run python tests/bench.py --list
```

## 핵심 규칙
1. **헥사고날 경계 유지**: `gungye_wiki/domain/`·`gungye_wiki/application/`에는 I/O import를 넣지 않습니다(`C13_layers`가 자동 검증).
2. **투영 파일 직접 수정 금지**: 에이전트 규칙·스킬·플러그인은 `agent-src/`만 편집하고 `uv run scripts/project.py`로 재생성합니다.
3. **보안·프라이버시**: 실제 회사 데이터·내부 호스트·API 토큰·바이너리 이미지는 절대 커밋하지 않습니다(`security_audit.py` 통과 필수).
4. **기여 라이선스**: PR 제출 시 본 저장소 [`LICENSE`](LICENSE) 조건에 따라 배포되는 데 동의하는 것으로 간주합니다.

### 주석에는 지금 하는 일만

주석과 docstring에는 코드가 지금 무엇을 하고 왜 그런지만 적습니다. 예전에 어땠는지, 언제 바꿨는지, 어느 이슈에서 나왔는지는 PR 설명에 적으면 메인테이너가 `CHANGELOG.md`로 옮깁니다. 앞으로 없앨 기능의 `deprecated` 표시만 예외입니다. 대신 쓸 것과 없앨 버전을 함께 적습니다. 새 주석에 이슈나 버전 번호가 있으면 `ready_for_pr.py`가 그 줄을 `note`로 알려 줍니다.
