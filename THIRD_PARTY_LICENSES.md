# 오픈소스 및 외부 도구 라이선스 정책

`anchorwiki` 자체의 라이선스는 루트 [`LICENSE`](LICENSE)(**Elastic License 2.0**, Anthropic 관련 조항 포함)를 따릅니다.

## 1. 런타임 코어 의존성 (번들: 0개)

제3자 파이썬 패키지를 저장소에 넣어 배포하지 않습니다. 아래 패키지는 `uv`가 PyPI에서 받습니다(`uv.lock`에 버전과 sha256 고정).
훅과 `anc --version`은 이 패키지들 없이 돌아갑니다.

| 구성 요소 | 라이선스 | 비고 |
|---|---|---|
| Python Standard Library (>= 3.11) | **PSF-2.0** | 순수 도메인·CLI·HTTP·YAML 파서·이미지 헤더 검사 |
| `markdown-it-py` 4.4.0, `mdurl` 0.1.2 | **MIT** | Markdown의 제목·목록·코드 블록·표를 읽음. 없으면 문서를 읽는 명령만 설치 방법을 알리고 종료코드 1 |
| `peewee` 4.5.4 | **MIT** | SQLite 표를 객체로 다루는 ORM. `kagkit/adapters/store` 에서만 불러옴 |
| `pydantic` 2.14.4, `pydantic-core` 2.50.5, `annotated-types` 0.8.0, `typing-inspection` 0.4.5 | **MIT** | 들어오는 행의 형식을 검사. `kagkit/adapters/store` 에서만 불러옴 |
| `typing_extensions` 4.16.0 | **PSF-2.0** | `pydantic` 이 씀 |
| `psutil` 7.2.2 | **BSD-3-Clause** | 언어 서버 프로세스가 쓴 CPU 시간을 읽음 |
| `imagesize` 2.0.1 | **MIT** | 저장하는 설계 이미지의 가로·세로 크기를 읽음 |
| `PyYAML` 6.0.5 | **MIT** | `kag.yaml`, 문서 머리말, OpenAPI·Spring 설정의 YAML을 읽음 |
| SQLite / FTS5 | **Public Domain** | 파이썬 표준 `sqlite3` 내장 전문 검색·그래프 저장소 |

## 2. 선택적 확장 의존성 (사용자 직접 설치)

| 패키지 / 도구 | 라이선스 | 사용 경계 |
|---|---|---|
| `tree-sitter`, `tree-sitter-html`, `tree-sitter-java`, `tree-sitter-php`, `tree-sitter-typescript` (optional extra `map`, 버전 고정) | **MIT** | `scripts/map.py` 의 어댑터에서만 사용 (미설치 시 `map.py` 만 종료코드 1) |
| `sqlglot` (optional extra `ddl`, 버전 고정) | **MIT** | `scripts/ddl.py` 의 어댑터에서만 사용 (미설치 시 `ddl.py` 만 종료코드 1) |
| `typescript-language-server` 5.1.3, `typescript` 5.9.3 | **Apache-2.0** | `anc install typescript`. 별도 프로세스로만 실행 |
| Eclipse JDT Language Server 1.61.0 | **EPL-2.0** | `anc install java`. 별도 프로세스로만 실행 |
| Spring Boot Language Server 2.6.2026122200 | **EPL-1.0** | `anc install spring`. 별도 프로세스로만 실행 |
| Intelephense 1.18.5 | **비공개 라이선스** (패키지의 `LICENSE.txt`) | `anc install php`. 무료 기능만 쓰며 재배포하지 않음 |
| Phpactor 2026.11.22.0 | **MIT** | `anc install phpactor`. 별도 프로세스로만 실행 |
| Vue Language Server 3.4.4, Angular Language Server 22.3.4, Pyright 1.1.408 | **MIT** | `anc install vue` · `angular` · `python`. 별도 프로세스로만 실행 |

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
