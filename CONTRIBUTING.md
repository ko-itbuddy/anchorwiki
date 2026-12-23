# 기여 가이드 (Contributing)

[English](docs/i18n/CONTRIBUTING.en.md)

`anchorwiki`에 대한 기여를 적극 환영합니다!

**처음이라면** [처음 기여하기](docs/contributing/first-contribution.md)에 fork부터 draft PR까지의 명령이 있습니다. 일마다 고칠 폴더는 [어느 파일을 고치나](docs/contributing/areas.md)에 있습니다.

## 환영하는 기여 분야
- **새 도메인 팩 (`packs/<이름>/`)**: 법률, 의료, 연구 논문, 게임 기획, 인프라 운영 등
- **새 커넥터 (`kagkit/adapters/connectors/`)**: Notion, Linear, Slack, GitLab/Gitee, Google Docs 등 (`ConnectorPort` 구현)
- **새 읽기 모델 어댑터 (`kagkit/adapters/reader/`)**: `llama.cpp`, `vLLM`, `LM Studio` 등 (`ReaderPort` 구현)
- **새 저장소/코덱 어댑터**: PostgreSQL, DuckDB, Lance 등 (`KnowledgeStore` / `DumpCodec` 구현)
- **묶음 알고리즘 (`kagkit/adapters/grouper/`)**: 관련 있는 함수·테이블·API 묶기 ([방법](docs/grouper.md))
- **다국어 번역 (`docs/i18n/`)**: 오타 수정, 신규 언어 README 추가
- **Rust 네이티브 GUI 툴**: `Agenda`의 멀티 레포 그래프 탐색기·번들 뷰어 개발 참여

## 기능을 더하고 싶다면

1. [이슈](https://github.com/ko-itbuddy/anchorwiki/issues/new/choose)에 무엇을 왜 넣고 싶은지 적어 주세요. 코드는 아직 쓰지 않아도 됩니다.
2. 관리자가 넣을지, 어느 버전에 넣을지 이슈에 답합니다. 맡을 파일과 돌릴 테스트도 함께 알려 드립니다.
3. 저장소를 fork 하고 최신 `next`에서 `feat/<영어 이름>` 브랜치를 만들어 작업합니다. 커밋은 `git commit -s`로 합니다.
4. 다 되지 않았어도 일찍 `next`로 draft PR을 열어 주세요. GitHub는 처음에 `main`을 골라 두니 대상 브랜치(base)를 `next`로 바꿔야 합니다. 방향이 다르면 빨리 알 수 있습니다. 처음 여는 PR은 관리자가 승인해야 검사가 시작됩니다.

그 버전을 낼 때까지 끝나지 않으면 다음 버전으로 옮깁니다. 오타나 작은 버그는 이슈 없이 바로 PR을 열어도 됩니다.

## 브랜치

| 브랜치 | 들어 있는 것 |
|---|---|
| `main` | 정식으로 낸 버전만. 사용자는 이것을 받습니다 |
| `next` | 평소 작업. 모든 PR의 대상입니다 |
| `release/X.Y.Z` | 다음 버전에 넣으려고 고치거나 마무리하는 것. `next`의 내용을 모두 담고, 하나를 합칠 때마다 푸시합니다. 버전을 내면 `next`와 `main`에 들어가고 지워집니다 |
| `feat/`, `fix/`, `perf/`, `docs/` | 작업 하나 |

- 새 버전은 반드시 공개된 곳에서 만듭니다. 관리자가 지킬 규칙은 [새 버전 내기](docs/releasing.md#반드시-보이는-곳에서-만들기)에 있고, 지금 하는 일은 [고정한 이슈](https://github.com/ko-itbuddy/anchorwiki/issues)에서 볼 수 있습니다.
- 기여하는 분은 그동안에도 `next`에서 브랜치를 만들고 `next`로 PR을 엽니다.
- 작업은 `feat/`·`fix/`·`perf/`·`docs/` 중 하나에 영어 이름을 붙인 브랜치에서 합니다. 최신 `next`에서 만듭니다. 예: `fix/stale-fetch`
- 브랜치 이름에는 무엇이 바뀌는지를 영어 낱말 두 개에서 네 개로 적습니다. 버전이나 `second`, `next`, `tip` 같은 순서 표시는 넣지 않습니다. 합칠 때 이름이 커밋 메시지에 남아 공개되므로, 자기 컴퓨터에만 있는 브랜치도 같습니다.
- `next`로 PR을 열고, CI가 통과해야 합칩니다. `main`으로 연 PR에는 대상 브랜치를 바꾸라는 안내만 나옵니다. PR의 CI는 `ready` 검사와 Linux 검사만 돕니다.
- 전체 검사는 `next`에 올릴 것을 모은 뒤, 푸시하는 사람이 macOS나 Linux 한 곳에서 한 번 돌립니다(`uv run python tests/verify.py`). 푸시해도 GitHub에서는 아무 검사도 시작하지 않습니다.
- Windows, Linux, macOS 세 곳의 검사는 버전을 낼 때 합니다. 순서는 [새 버전 내기](docs/releasing.md)에 있습니다.
- Windows 테스트는 `tests/verify.py --part`가 여덟으로 나눠 함께 돌립니다. 파일마다 걸린 시간(`tests/test-seconds.json`)으로 양을 맞추고, 오래 걸리는 파일은 더 잘게 나눕니다. 새 `tests/test_*.py`는 자동으로 들어가고, 마지막 작업이 모든 테스트가 한 번씩 돌았는지 셉니다. 나눈 양이 고르지 않게 되면 `gh run view <번호> --log > <파일>`로 로그를 받아 `uv run python tests/verify.py --read-times <파일>`로 시간을 새로 적습니다.
- 관리자는 전체 검사와 `uv run scripts/security_audit.py --include-git-history`를 통과한 커밋을 PR 없이 `next`에 푸시할 수 있습니다. `main`은 버전을 낼 때만, 태그를 붙인 커밋까지 앞으로 옮깁니다.
- `main`, `next`, `release/X.Y.Z`에는 강제 푸시(force push)를 하지 않습니다.
- 커밋 메시지는 Conventional Commits 형식을 따르고, 호환이 깨지는 변경에는 `!`를 붙입니다.

## 버전과 릴리스

- 버전은 `MAJOR.MINOR.PATCH` 형식입니다.
- 이미 만든 지식 베이스를 쓰는 사람이 무언가 해야 하는 변경이 "호환이 깨지는 변경"입니다.
- 1.0.0 전에는 호환이 깨지는 변경이 있으면 `MINOR`를 올립니다.
- 릴리스는 세 가지를 갖춥니다: 버전 필드 갱신, [`CHANGELOG.md`](CHANGELOG.md) 항목, Windows, Linux, macOS의 검사를 모두 통과한 커밋에 붙인 git 태그 `vX.Y.Z`.
- 버전의 기준은 `kagkit/__init__.py`의 `__version__`입니다. 바꾼 뒤 `pyproject.toml`을 맞추고 `uv lock`과 `uv run scripts/project.py`를 실행합니다.
- 태그와 릴리스까지의 순서, 되돌리는 방법은 [새 버전 내기](docs/releasing.md)에 있습니다.

## 서명(DCO)

PR의 모든 커밋에는 `Signed-off-by` 줄이 있어야 합니다. `git commit -s`로 커밋하면 붙습니다. 이 줄은 [Developer Certificate of Origin](https://developercertificate.org/)에 동의한다는 뜻입니다. 줄이 없는 커밋이 있으면 PR의 CI가 실패합니다.

## 어댑터와 도메인 팩

- 어댑터와 팩은 이 저장소 안에 둡니다.
- 어댑터는 [이슈](https://github.com/ko-itbuddy/anchorwiki/issues/new/choose)를 먼저 열고 시작합니다.
- 어댑터는 `kagkit/ports/protocols.py`의 포트를 구현합니다. 등록까지의 순서는 [README](README.md#기본으로-읽는-것과-다른-도구-연결하기)를 참고하세요.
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

바꾼 파일과 관련된 테스트를 골라 돌리고, 서명과 투영 파일, 토큰과 키를 확인합니다. 회사나 고객의 이름, 내부 주소는 찾지 못하니 직접 살펴보세요. `MISSING` 줄 아래에 고치는 방법이 나옵니다. PR을 열면 CI가 Linux에서 전체를 돌립니다.

테스트 파일 하나만 돌리려면 `uv run python -m unittest discover -s tests -p test_version.py`처럼 이름을 넣습니다.

macOS와 Linux에서는 여러 파일을 한 번에 돌릴 수 있습니다. 커밋하지 않은 변경도 함께 시험합니다. 시험을 돌리는 스크립트를 따로 만들지 마세요. 이유와 규칙은 [직접 쓰는 스크립트의 규칙](docs/maintainers/scripts.md)(영어)에 있습니다.

```bash
uv run python tests/verify.py --files test_version test_guard
```

전체를 직접 돌려 보고 싶으면 커밋한 뒤 `uv run python tests/verify.py`를 실행하세요. macOS와 Linux에서 됩니다. 커밋을 임시 폴더에 새로 받아 돌리고, 끝나면 그 폴더를 지웁니다. 마지막 줄에 결과가 나오고, 실패한 기록은 위치를 알려 줍니다. 그 기록은 다음 실행 때 지워집니다.

## 핵심 규칙
1. **헥사고날 경계 유지**: `kagkit/domain/`·`kagkit/application/`에는 I/O import를 넣지 않습니다(`C13_layers`가 자동 검증).
2. **투영 파일 직접 수정 금지**: 에이전트 규칙·스킬·플러그인은 `agent-src/`만 편집하고 `uv run scripts/project.py`로 재생성합니다.
3. **보안·프라이버시**: 실제 회사 데이터·내부 호스트·API 토큰·바이너리 이미지는 절대 커밋하지 않습니다(`security_audit.py` 통과 필수).
4. **기여 라이선스**: PR 제출 시 본 저장소 [`LICENSE`](LICENSE) 조건에 따라 배포되는 데 동의하는 것으로 간주합니다.
