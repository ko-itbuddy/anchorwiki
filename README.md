<img src="docs/assets/banner.svg" alt="AnchorWiki: 모든 답에 근거를 걸어 둡니다" width="100%">

# AnchorWiki

> **한국어** | [English](docs/i18n/README.en.md) | [日本語](docs/i18n/README.ja.md) | [简体中文](docs/i18n/README.zh-CN.md) | [Español](docs/i18n/README.es.md) | [Deutsch](docs/i18n/README.de.md)

이전 이름은 KAG Wiki Harness입니다.

**Cross-Git-Repo**(여러 Git 저장소) + **Figma 단위 화면** + **Confluence 위키** + 규정을 지식 베이스 하나에 모아, **정적 파이썬 도구가 Git 저장소와 문서 폴더의 변경을 먼저 확인·조회한 뒤 AI가 최소 토큰으로 해설하게 만드는** 로컬 KAG 하네스 AnchorWiki입니다.

- **Cross-Git-Repo 중심**: `auth-repo` · `order-repo` · Figma · Confluence를 한 KB에 모아 함께 검색합니다. 코드의 호출 연결은 분석기가 대상을 확인한 것만 만들며 한 소스 저장소 안에서만 생깁니다. 저장소 간 호출과 HTTP·큐·DB 테이블 연결은 아직 없습니다.
- **정적 도구로 AI 호출 최소화**: `sync.py`(Git 해시·문서 폴더 내용 확인)와 `answer.py`(SQLite FTS5/그래프 원천 결과표 생성)는 **AI 호출 0회**로 동작합니다.
- **서버·벡터 DB·API 키 0개**: Python 3.11+ stdlib, SQLite(FTS5), Git만 있으면 macOS · Linux · Windows에서 실행됩니다.
- **헥사고날 아키텍처**: 저장소·코덱·커넥터·읽기 모델(`haiku` ↔ `ollama`)·협업 오케스트레이터(`herdr-core` · `herdr` · `orca`)를 자유롭게 교체합니다.

> 인터랙티브 다이어그램 (Archify): [아키텍처](docs/diagrams/kag-architecture.html) · [12개 테이블 ERD](docs/diagrams/kag-schema-erd.html)  
> 심화 문서: [RAG vs CAG vs KAG](docs/rag-vs-cag-vs-kag.md) · [아키텍처 상세](docs/architecture.md) · [Figma/Confluence 규격](docs/conventions.md) · [오픈소스 라이선스](THIRD_PARTY_LICENSES.md) · [기여 가이드](CONTRIBUTING.md)

## 크로스 에이전트 (Cross-AI)

지식 베이스 하나를 Claude Code · Codex CLI · Antigravity · Gemini CLI에서 함께 씁니다.
어느 도구에서 물어도 같은 파이썬 스크립트가 지식 베이스를 조회해 근거(출처)를 붙여 줍니다. 설명하는 문장은 도구마다 다를 수 있습니다.
에이전트별 설정은 `agent-src/` 한 곳에서 생성합니다.

| 에이전트 | 설치: 저장소를 clone 해 열면 읽는 파일 · 플러그인 파일 |
|---|---|
| Claude Code | clone: `CLAUDE.md` · `.claude/` · 플러그인 `.claude-plugin/marketplace.json` |
| Codex CLI | clone: `AGENTS.md` · `.codex/` · `.agents/skills/` · 플러그인 `.claude-plugin/marketplace.json` |
| Antigravity (`agy`) | clone: `.agents/` · 플러그인 `plugins/anchorwiki/` |
| Gemini CLI | clone: `GEMINI.md` · `.gemini/` · 플러그인 `gemini-extension.json` |

---

## AnchorWiki를 만든 이유

RAG는 비슷해 보이는 조각을 가져다 그럴듯하게 지어내곤 했습니다. 자료를 통째로 넣는 CAG는 자료가 늘수록 비용도 늘었습니다. 애써 모은 지식이 정해진 형식 없이 저장되는 것도 싫었습니다.

방법을 찾다 보니 KAG(지식 증강 생성)가 되었습니다. 지식은 정해진 형식에 맞아야 저장되고, 답에는 어디서 온 말인지 붙습니다. 확인되지 않은 것은 "미확인"이라고 적습니다.

일은 정적 분석 도구가 먼저 합니다. Git 해시 등으로 바뀐 것을 가려내고 필요한 것을 찾아 두면, AI는 그 결과를 읽고 설명합니다. AI가 쓰는 토큰을 최대한 줄여 나가려고 합니다. 지금 코드 분석은 Python만 지원합니다(다른 언어의 추출기는 아직 없습니다).

### [KAG에서 가져온 것](https://arxiv.org/abs/2409.13731)

- **세 겹의 지식:** 검토를 통과한 사실, 아직 미확인인 사실, 원문 조각을 나눠 둡니다.
- **지식과 원문 잇기:** 사실에서 원문으로, 원문에서 사실로 바로 갑니다.
- **말 맞추기:** 뜻이 같은 다른 말을 등록해 두면 함께 찾습니다.
- **단계로 나눠 찾기:** 검색 순서를 정하면 프로그램이 그대로 실행하고, 부족하면 AI가 최대 3번 다시 계획합니다.

벡터 검색, 계획 전용 모델, 페이지랭크 방식의 순위 매기기는 가져오지 않았습니다.

---

## 기본으로 읽는 것과 다른 도구 연결하기

처음부터 읽을 수 있는 것은 Git 코드(Python), 문서, 법령·규정, 논문, 웹 페이지 저장본입니다. Figma, Confluence, Jira 커넥터(연결 부품)도 들어 있습니다.

이 프로젝트는 헥사고날 구조라서, 본체와 바깥 도구가 정해진 연결 규격(포트)으로 만납니다. 다른 도구는 그 규격에 맞는 어댑터를 만들어 씁니다. 규격은 `kagkit/ports/protocols.py`에 있습니다. 지금은 어댑터 파일 하나로 끝나지 않고, 등록하는 파일도 함께 고쳐야 합니다.

1. **만들기**: `kagkit/adapters/connectors/<name>.py`에 `ConnectorPort`(`kind`, `parse_target`, `current_revision`, `list_units`, `sync_unit`)를 구현합니다.
2. **등록하기**: `scripts/_wiring.py`의 `make_connector`와 `scripts/connect.py`의 이름 목록에 추가합니다.
3. **확인하기**: 아래 명령을 차례로 실행해, 마지막 답에 원본 링크가 나오는지 봅니다.

```bash
uv run scripts/connect.py <name> parse-url <주소>
uv run scripts/init.py --pack packs/ui-design --kb kb-test
mkdir kb-test/units
uv run scripts/add_source.py ext units --kind design --kb kb-test
uv run scripts/connect.py <name> sync <주소> --kb kb-test --source ext
uv run scripts/fetch.py --kb kb-test
uv run scripts/ingest.py --source ext --kb kb-test
uv run scripts/extract.py --source ext --kb kb-test
uv run scripts/build.py --kb kb-test
uv run scripts/answer.py --kb kb-test "질문"
```

새 도구를 연결할 때 손대는 파일 (가짜 커넥터를 붙여 확인):

- `kagkit/adapters/connectors/<name>.py` (새 파일)
- `scripts/_wiring.py`
- `scripts/connect.py`

문서를 새로운 근거 종류로 다루려면 `EvidenceAdapter`도 구현합니다. 이때 손대는 파일:

- `kagkit/adapters/evidence/<name>_adapter.py` (새 파일)
- `kagkit/domain/pack_schema.py`
- `scripts/_wiring.py`
- `packs/<pack>/evidence.toml`
- `packs/<pack>/extract.toml`

위 파일만 고치면 수집·빌드·답변까지 동작합니다. 다만 항목 자동 추출은 새 근거 종류에는 되지 않습니다. 그 도구 전용의 원본 링크 강제, 문서 양식, 위치 표기, 같은 원본인지 대조까지 원하면 `kagkit/domain/design_unit.py`, `kagkit/domain/yaml_config.py`, `kagkit/domain/answer_schema.py`, `kagkit/application/connect_uc.py`도 고칩니다.

---

## 1. 프롬프트 한 줄로 설치하기 (1-Prompt Install)

사용 중인 AI 에이전트에 아래 문장을 그대로 붙여 넣으세요.

```text
https://github.com/ko-itbuddy/anchorwiki 를 현재 폴더에 clone 하고, `uv run scripts/install.py --verify --print-modes` 를 실행해 설치·검증 결과를 한국어로 알려줘.
```

직접 실행하려면:

```bash
git clone https://github.com/ko-itbuddy/anchorwiki.git
cd anchorwiki
uv run scripts/install.py --verify --print-modes
```

TLS 검사 프록시 환경에서 `uv`가 파이썬을 내려받을 때 `UnknownIssuer` 오류가 나면 `UV_SYSTEM_CERTS=1`을 붙여 실행하세요(Windows PowerShell: `$env:UV_SYSTEM_CERTS = "1"`).

---

## 2. 5가지 사용 방식 (환경에 맞게 조합)

| 방식 | 설명 | 명령 / 진입점 |
|---|---|---|
| **① 플러그인 설치형** | 플러그인 번들로 설치 | `.claude-plugin/marketplace.json` · `plugins/anchorwiki/plugin.json` · `gemini-extension.json` |
| **② 오케스트레이터 멀티 스페이스 협업** | `herdr-core`(`hc`+`herdr-app`) · `herdr` CLI · `orca`로 역할별 별도 스페이스 협업 | `uv run scripts/collab.py detect` / `open-space` |
| **③ `skillshare` 최소 초기 컨텍스트** | `.skillignore` 프로파일로 필요한 스킬만 로드해 시작 토큰 최소화 | `uv run scripts/skill_share.py budget` / `profile minimal\|core\|connectors\|all` |
| **④ `context-mode` MCP 결합** | 대용량 로그·파일·JSON 출력을 대화창 밖에서 필터링·검색(외부 MCP, ELv2) | `uv run scripts/install.py --print-modes` 의 `context_mode_mcp_snippet` 참고 |
| **⑤ 무료 로컬 Ollama 모드** | Haiku 대신 로컬 Ollama(`qwen2.5:3b` / `llava:7b`)로 문서·이미지 읽기 | `KAG_READER_BACKEND=ollama uv run scripts/reader.py status` |

---

## 3. 왜 KAG인가? (RAG vs CAG vs KAG)

자세한 분석은 [docs/rag-vs-cag-vs-kag.md](docs/rag-vs-cag-vs-kag.md)에 정리되어 있습니다.

| 항목 | 벡터 RAG | 장기 컨텍스트 CAG | **AnchorWiki** |
|---|---|---|---|
| **Cross-Git-Repo 관계 추적** | 청크 경계에서 단절 | 레포 증가 시 비용·품질 저하 | 여러 저장소를 한 KB에서 검색 · `Expand`/`Path`는 기록·추출된 연결만 따라감 |
| **변경 감지** | 구버전 청크 혼입 위험 | 매번 전체 재주입 필요 | **Git 해시 · 문서 내용 해시** 정적 감지 (AI 0회) |
| **근거 정밀도** | 대략적 문서 참조 | 환각 검증 어려움 | **`파일:라인` + `git:<sha>` / `rev:<n>`** 필수 표기 |
| **인프라** | 벡터 DB + 임베딩 API | 고가 대용량 캐시 API | **SQLite FTS5 + 로컬 파일** (API 키 0개) |

---

## 4. DB 원천 쿼리 → 파이썬 표준 응답 → AI 해설

AI가 추측해서 답하지 않도록, **정적 파이썬이 DB 조회 결과를 표준 마크다운/JSON으로 먼저 출력**합니다. `answer.py`는 답하기 전에 Git 저장소와 문서 폴더를 다시 확인합니다. `answer.py`·`query.py` 같은 읽기 명령은 **덤프를 고치지 않고** 지금 원문으로 만든 임시 화면에서 답합니다. 바뀌었거나 사라진 항목은 결과 표에서 빼고 「바뀐 원본」 칸에만 보여 주며, `--include-stale` 을 주면 표시를 달아 표에 넣습니다. KB 와 **다른** Git 저장소(`origin` 원격 있음)의 소스는 코드든 문서든 **읽고 쓸 때마다** fetch 해서 임시 worktree 에 만든 원격 최신 상태를 읽습니다(건너뛸 수 없고, 원격에 닿지 않으면 종료코드 4). 커밋·푸시하지 않은 내용은 읽지 않고 경고만 냅니다. KB 와 같은 저장소의 소스는 네트워크 없이 로컬 checkout 을 읽고, KB 브랜치가 upstream 보다 뒤처지면 경고합니다. 바뀐 원문은 검증된 발췌에 넣지 않고 기록 당시와 현재 원문을 함께 보여 줍니다. 같은 저장소이거나 `origin` 이 없는 소스는 기본 30분 주기를 따릅니다([`kag.yaml`](kag.yaml)). Figma·Confluence·Jira 원본은 이때 확인하지 않으며, `connect.py <name> sync`로 새로 가져옵니다.

```bash
# 읽기 전 원문 확인(--sync auto) + 표준 근거 명세표(Markdown 또는 JSON) 출력
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
uv run scripts/answer.py --kb examples/shop/kb --format json "환불 가능 기간은 어디서 검사해?"

# AI가 작성한 답변이 근거 배지와 커밋/버전 핀 규격을 지켰는지 검증
uv run scripts/answer.py --validate-file ./reply.md
```

### 동기화 옵션 (`scripts/sync.py` & `kag.yaml`)
아래 옵션은 `origin` 이 없는 소스에만 적용됩니다. KB 와 다른 저장소의 `origin` 있는 Git 소스는 항상 `always` 로 동작하고 `manual` 지정은 거절됩니다.

- `auto_before_io` (기본): 읽기/쓰기 전 TTL 초과 시 자동 동기화
- `always`: 매 실행마다 강제 동기화
- `ttl`: 지정 초(`ttl_seconds`) 경과 시만 갱신
- `periodic`: `uv run scripts/sync.py watch --kb kb --interval 300`
- 스케줄 생성: `uv run scripts/sync.py schedule --kb kb --every-minutes 5` (`herdr-core`, `cron`, `systemd --user`, `launchd` 명령 출력)

---

## 5. 기본 12개 테이블 ERD & 커스터마이징

```mermaid
erDiagram
  SOURCE ||--o{ CHUNK : ingests
  SOURCE ||--o{ EVIDENCE : anchors
  NODE ||--o{ EDGE : src_dst
  NODE ||--o{ CHUNK_NODE : links
  CHUNK ||--o{ CHUNK_NODE : links
  NODE ||--o{ NODE_CONCEPT : tags
  CONCEPT ||--o{ NODE_CONCEPT : tags
  CONCEPT ||--o{ TERM : aliases
  CONCEPT ||--o{ CONCEPT_REL : relates
  NODE ||--o{ EVIDENCE : verified_by
  NODE ||--o{ REVIEW : audited_by
```

- 상세 컬럼/PK/FK 인터랙티브 ERD: [docs/diagrams/kag-schema-erd.html](docs/diagrams/kag-schema-erd.html)
- 모든 기본값·규격은 [`kag.yaml`](kag.yaml)(또는 `<kb_dir>/kag.yaml`)에서 수정할 수 있습니다.
- 도메인별 타입·관계·키워드 씨앗·검토 체크리스트는 `packs/{code-repo,policy-docs,ui-design,confluence-wiki}`에서 무코드로 커스터마이징합니다.

---

## 6. Confluence · Figma · Jira 규격 (원본 링크 필수) & 이미지+문서 번들

모든 외부 출처 단위(`.unit.md`)는 **원본 링크(`origin_url`)가 필수**이며 `scripts/answer.py` 근거 명세표에 클릭 가능한 링크로 출력됩니다.

- **Figma 그룹 단위 규격**: `SECTION` / `FRAME` / `COMPONENT` / `COMPONENT_SET`만 허용, **`node-id=` 포함 `origin_url` 필수**, `<= 4096px`.
- **Confluence 페이지 규격**: 표준 섹션(`개요` · `결정 및 규칙` · `연관 코드·화면`), **`origin_url` 및 라벨 필수**, 리비전은 `connect.py confluence status`로 확인.
- **Jira 티켓 규격**: 표준 섹션(`배경 및 목적` · `요구사항 및 완료 조건` · `연관 코드·문서·화면`), **`/browse/<KEY>` `origin_url` 필수**, 상태/라벨 키워드 자동 추출.
- **외부 캐시 전용 보관**: 바이너리 이미지는 `~/.cache/kag-harness/design-units/`(`0700`/`0600`)에만 저장하고, `.unit.md` 및 `export-bundle`/`import-dir`로 이식합니다.
- 상세 규격: [docs/conventions.md](docs/conventions.md)

```bash
uv run scripts/design_unit.py save --kb kb --source ui-src --unit-id refund-modal \
  --title "환불 확인 모달" --unit-kind component --keywords "환불,모달" \
  --url "https://www.figma.com/design/<fileKey>/App?node-id=12-34" --image /tmp/modal.png --text "사유 선택 후 확인 활성화"
uv run scripts/connect.py confluence sync "https://docs.example.com/wiki/spaces/ENG/pages/1001" --kb kb --source wiki-src
uv run scripts/connect.py jira sync "https://jira.example.com/browse/PROJ-101" --kb kb --source jira-src
```

---

## 7. 에이전트별 기본 모델 (`agent-src/models.toml`)

| 역할 | Claude Code | Codex CLI | Antigravity (`agy`) | Gemini CLI | 로컬 무료 |
|---|---|---|---|---|---|
| 기본(리드) | `sonnet` | `gpt-5.4` | `Orchestrator (Neon)` / `flash` | `gemini-2.5-pro` | - |
| 읽기 (`kb-reader`) | **`haiku`** | `gpt-5.1-codex-mini` | `flash_lite` | `gemini-2.5-flash-lite` | **`ollama`** (`qwen2.5:3b`) |
| 쓰기 (`kb-writer`) | `haiku` | `gpt-5.1-codex-mini` | `flash` | `gemini-2.5-flash` | `ollama` |
| 독립 검토 (`kb-reviewer`) | `sonnet` | `gpt-5.4` | `pro` | `gemini-2.5-pro` | - |

---

## 8. 보안 점검 & 막혔을 때

KB를 열면 그 KB의 소스와 KB 저장소에 적힌 원격 주소로 접속합니다. 받은 KB라면 그 주소도 남이 정한 것입니다. 폴더마다 처음 접속하기 전에 서버 이름을 `NOTE first contact with ...`로 알려 줍니다. 접속을 막지는 않습니다.

```bash
# tracked 파일 + git 전체 히스토리 비밀 값·토큰·내부 마커 점검
uv run scripts/security_audit.py --include-git-history
```

- **`build.py` 가 DB 를 바꾸지 않고 멈춤**: 빌드 뒤에 누가 `kb.db` 를 직접 고친 경우입니다. 메시지에 나온 복사본 파일과 행을 확인해 `record.py` 로 다시 남기거나, 버려도 되면 `build.py --discard-db-changes` 를 실행합니다. SQL 덤프가 원본이고 `kb.db` 는 거기서 만들어집니다.
- **종료코드 `4` (원격 확인 실패)**: `origin` 이 있는 소스를 fetch 하지 못했거나 브랜치·경로가 원격에 없습니다. 메시지의 소스와 원격 접속을 확인하고 다시 실행하세요. 로컬 내용으로 대신 답하지 않습니다.
- **종료코드 `4` (`git was not started`)**: 그 폴더의 git 설정에 `git clone`이 만들지 않는 항목이 있어 git을 켜지 않았습니다. 남에게 받은 폴더라면 원격에서 직접 clone 해서 쓰세요. 배포 키나 로그인 도구처럼 직접 넣은 설정이라면, 메시지에 나온 줄을 그대로 `~/.config/anchorwiki/trusted-folders.txt`에 붙여 넣습니다. 폴더마다 한 번이면 되고, 설정이나 폴더가 바뀌면 다시 묻습니다. 이 목록은 사람이 직접 고칩니다.
- **종료코드 `4` (`names places outside its own repository`)**: KB가 자기 저장소 밖의 폴더를 소스나 팩으로 가리킵니다. 남에게 받은 KB라면 어떤 폴더인지 먼저 확인하세요. 읽은 내용은 KB에 복사됩니다. 괜찮으면 메시지에 나온 줄을 같은 목록에 붙여 넣습니다. `add_source.py`로 직접 등록한 폴더는 그 컴퓨터에서 다시 묻지 않습니다.
- **종료코드 `4` (최신화 필요)**: `uv run scripts/fetch.py --kb <dir>` 또는 `uv run scripts/answer.py --sync auto ...`
- **종료코드 `1` (`empty input`)**: 새 KB 직후 또는 문서 전용 소스(`doc`)에서 `C3`/`C7–C10` 또는 `extract.py`가 `empty input`으로 실패하는 것은 **정상**입니다. `add_source.py` → `fetch.py` → `ingest.py` → `extract.py`/`record.py node --evidence` → `record.py concept_rel` (`isA`) → `review.py add` + `promote.py` → `build.py` → `check.py` 순서로 해소됩니다.
- **`UnknownIssuer` 오류**: TLS 검사 프록시 환경에서 `UV_SYSTEM_CERTS=1`을 붙여 실행하세요.

---

## 9. Agenda & Roadmap

- [x] Cross-Git-Repo 정적 동기화 + `AnswerPacket` DB 원천 출력 (`sync.py` / `answer.py`)
- [x] Figma · Confluence · Jira 커넥터 + 원본 링크(`origin_url`) 강제 + 이미지+문서 번들 + 키워드 스키마 자동 추출
- [x] Claude · Codex · Antigravity · Gemini 플러그인 & `herdr-core` · `herdr` · `orca` 협업
- [x] `skillshare` 최소 초기 컨텍스트 + `kag.yaml` 통합 설정 + Linux/Windows CI (macOS는 PR·버전 태그·수동 실행)
- [ ] **Rust 기반 네이티브 GUI 툴 (`anchorwiki-gui`)**: 멀티 레포 지식 그래프 탐색기, Figma/Confluence 이미지+문서 번들 뷰어, 드리프트·독립 검토 인박스, 원클릭 정적 동기화 대시보드
- [ ] 추가 커넥터(Notion · Linear · GitLab) 및 다국어 문서 확충

---

## 10. 기여 및 라이선스

- 기여를 적극 환영합니다! [CONTRIBUTING.md](CONTRIBUTING.md)를 참고해 새 팩, 커넥터, 번역, Rust GUI 툴 PR을 보내 주세요.
- 오픈소스/동반 도구 라이선스 현황: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) (예: `context-mode`는 ELv2, `git`은 GPL-2.0, 코어 런타임 의존성 0개).
- 본 저장소 라이선스: **[MIT License with Anthropic Commercial Exception](LICENSE)** (일반 사용자·개인·학술·타 기업은 MIT 무료, **Anthropic, PBC 및 계열사는 별도 유료 상업 라이선스 계약 필수**).

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/anchorwiki&type=Date)](https://star-history.com/#ko-itbuddy/anchorwiki&Date)
