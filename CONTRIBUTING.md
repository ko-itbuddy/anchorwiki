# 기여 가이드 (Contributing)

`anchorwiki`에 대한 기여를 적극 환영합니다!

## 환영하는 기여 분야
- **새 도메인 팩 (`packs/<이름>/`)**: 법률, 의료, 연구 논문, 게임 기획, 인프라 운영 등
- **새 커넥터 (`kagkit/adapters/connectors/`)**: Notion, Linear, Slack, GitLab/Gitee, Google Docs 등 (`ConnectorPort` 구현)
- **새 읽기 모델 어댑터 (`kagkit/adapters/reader/`)**: `llama.cpp`, `vLLM`, `LM Studio` 등 (`ReaderPort` 구현)
- **새 저장소/코덱 어댑터**: PostgreSQL, DuckDB, Lance 등 (`KnowledgeStore` / `DumpCodec` 구현)
- **다국어 번역 (`docs/i18n/`)**: 오타 수정, 신규 언어 README 추가
- **Rust 네이티브 GUI 툴**: `Agenda`의 멀티 레포 그래프 탐색기·번들 뷰어 개발 참여

## 브랜치

- 오래 두는 브랜치는 `main` 하나이고, `main`은 항상 검사를 통과한 상태로 둡니다.
- 작업은 `feat/`·`fix/`·`perf/`·`docs/` 중 하나에 짧은 영어 이름을 붙인 브랜치에서 합니다. 예: `fix/stale-fetch`
- `main`으로 PR을 열고, CI가 통과해야 합칩니다.
- `main` 푸시의 CI는 Ubuntu와 Windows만 돌립니다. macOS는 GitHub 러너를 배정받지 못해 실패하는 일이 잦아, `main`에 푸시하기 전에 macOS 컴퓨터에서 전체 검사를 돌립니다. GitHub의 macOS 검사(`macos.yml`)는 PR, `v*` 태그, 수동 실행 때 돕니다.
- Windows 테스트는 `tests/shard.py`가 테스트 파일을 잰 시간(`tests/shard_seconds.json`)이 비슷하게 넷으로 나눠 함께 돌립니다. 새 `tests/test_*.py`는 자동으로 들어갑니다.
- 관리자는 `uv run scripts/security_audit.py --include-git-history`가 통과하면 `main`에 바로 푸시할 수 있습니다.
- `main`에는 강제 푸시(force push)를 하지 않습니다.
- 커밋 메시지는 Conventional Commits 형식을 따르고, 호환이 깨지는 변경에는 `!`를 붙입니다.

## 버전과 릴리스

- 버전은 `MAJOR.MINOR.PATCH` 형식입니다.
- 이미 만든 지식 베이스를 쓰는 사람이 무언가 해야 하는 변경이 "호환이 깨지는 변경"입니다.
- 1.0.0 전에는 호환이 깨지는 변경이 있으면 `MINOR`를 올립니다.
- 릴리스는 세 가지를 갖춥니다: 버전 필드 갱신, [`CHANGELOG.md`](CHANGELOG.md) 항목, CI가 통과한 커밋에 붙인 git 태그 `vX.Y.Z`.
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

```bash
uv run python -m unittest discover -s tests
uv run scripts/pack.py lint packs/code-repo
uv run scripts/pack.py lint packs/policy-docs
uv run scripts/pack.py lint packs/ui-design
uv run scripts/pack.py lint packs/confluence-wiki
uv run scripts/pack.py lint packs/jira-tickets
uv run scripts/build.py --kb examples/shop/kb
uv run scripts/build.py --kb examples/town-library/kb
uv run scripts/check.py --kb examples/shop/kb
uv run scripts/check.py --kb examples/town-library/kb
uv run scripts/project.py --check
uv run scripts/skill_share.py budget
uv run scripts/security_audit.py
```

## 핵심 규칙
1. **헥사고날 경계 유지**: `kagkit/domain/`·`kagkit/application/`에는 I/O import를 넣지 않습니다(`C13_layers`가 자동 검증).
2. **투영 파일 직접 수정 금지**: 에이전트 규칙·스킬·플러그인은 `agent-src/`만 편집하고 `uv run scripts/project.py`로 재생성합니다.
3. **보안·프라이버시**: 실제 회사 데이터·내부 호스트·API 토큰·바이너리 이미지는 절대 커밋하지 않습니다(`security_audit.py` 통과 필수).
4. **기여 라이선스**: PR 제출 시 본 저장소 [`LICENSE`](LICENSE) 조건에 따라 배포되는 데 동의하는 것으로 간주합니다.
