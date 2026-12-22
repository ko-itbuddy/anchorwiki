# 오픈소스 및 외부 도구 라이선스 정책

`anchorwiki` 자체의 라이선스는 루트 [`LICENSE`](LICENSE)(**MIT License with Anthropic Commercial Exception**)를 따릅니다.

## 1. 런타임 코어 의존성 (내장/번들: 0개)

`pyproject.toml`의 `dependencies = []`로, **제3자 파이썬 패키지를 단 하나도 번들하거나 요구하지 않습니다.**

| 구성 요소 | 라이선스 | 비고 |
|---|---|---|
| Python Standard Library (>= 3.11) | **PSF-2.0** | 순수 도메인·CLI·HTTP·YAML 파서·이미지 헤더 검사 |
| SQLite / FTS5 | **Public Domain** | 파이썬 표준 `sqlite3` 내장 전문 검색·그래프 저장소 |

## 2. 선택적 확장 의존성 (사용자 직접 설치)

| 패키지 / 도구 | 라이선스 | 사용 경계 |
|---|---|---|
| `tree-sitter`, `tree-sitter-java`, `tree-sitter-php`, `tree-sitter-typescript` (optional extra `map`, 버전 고정) | **MIT** | `scripts/map.py` 의 어댑터에서만 사용 (미설치 시 `map.py` 만 종료코드 1) |
| `sqlglot` (optional extra `ddl`, 버전 고정) | **MIT** | `scripts/ddl.py` 의 어댑터에서만 사용 (미설치 시 `ddl.py` 만 종료코드 1) |

## 3. 동반 CLI / 외부 MCP 도구 (프로세스 경계 호출만 수행, 본 저장소 미포함)

| 도구 | 공식 라이선스 | 주의사항 |
|---|---|---|
| `git` | **GPL-2.0** | 별도 서브프로세스 CLI 호출만 수행 (링크/포함 없음) |
| `uv` | **Apache-2.0 OR MIT** | 파이썬 실행·환경 관리 |
| `skillshare` | **MIT** | 스킬 분석·`.skillignore` 컨텍스트 관리 (선택) |
| `ollama` | **MIT** | 로컬 무료 읽기 모델 서버 (선택) |
| `google-gemini/gemini-cli` | **Apache-2.0** | Gemini CLI 읽기·확장 연동 (선택) |
| `openai/codex` | **Apache-2.0** | Codex CLI 연동 (선택) |
| `archify` | **MIT** | HTML 아키텍처/ERD 다이어그램 생성 도구 (생성 결과 HTML만 저장) |
| `mksglu/context-mode` (선택 MCP) | **Elastic License 2.0 (ELv2)** | **주의**: 소스 공개(source-available)이며 관리형 서비스 재제공 제한이 있는 ELv2입니다. 본 저장소에 포함·번들하지 않으며 사용자가 MCP로 개별 설치·사용합니다. |

> 위 외부 도구의 라이선스 조건은 각 프로젝트의 공식 저장소 `LICENSE` 파일이 최종 기준입니다.
