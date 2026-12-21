# 기여 가이드 (Contributing)

`kag-wiki-harness`에 대한 기여를 적극 환영합니다!

## 환영하는 기여 분야
- **새 도메인 팩 (`packs/<이름>/`)**: 법률, 의료, 연구 논문, 게임 기획, 인프라 운영 등
- **새 커넥터 (`kagkit/adapters/connectors/`)**: Notion, Linear, Slack, GitLab/Gitee, Google Docs 등 (`ConnectorPort` 구현)
- **새 읽기 모델 어댑터 (`kagkit/adapters/reader/`)**: `llama.cpp`, `vLLM`, `LM Studio` 등 (`ReaderPort` 구현)
- **새 저장소/코덱 어댑터**: PostgreSQL, DuckDB, Lance 등 (`KnowledgeStore` / `DumpCodec` 구현)
- **다국어 번역 (`docs/i18n/`)**: 오타 수정, 신규 언어 README 추가
- **Rust 네이티브 GUI 툴**: `Agenda`의 멀티 레포 그래프 탐색기·번들 뷰어 개발 참여

## PR 전 필수 검증 체크리스트

```bash
uv run python -m unittest discover -s tests
uv run scripts/pack.py lint packs/code-repo
uv run scripts/pack.py lint packs/policy-docs
uv run scripts/pack.py lint packs/ui-design
uv run scripts/pack.py lint packs/confluence-wiki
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
