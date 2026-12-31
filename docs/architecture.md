# 아키텍처 및 KAG 설계 가이드 (`궁예위키`)

`궁예위키` (`gungye-wiki`)는 **벡터 임베딩·도커·외부 서버 없이** 여러 Git 저장소·Figma·Confluence·Jira·규정 문서를 하나로 묶는 **Cross-Git-Repo 로컬 KAG(Knowledge Augmented Generation) 지식 하네스**입니다. 모든 부품은 엄격한 헥사고날(Ports & Adapters) 구조로 분리되어 저장소·커넥터·읽기 모델·협업 런타임·에이전트 투영을 각각 독립적으로 교체할 수 있습니다.

---

## 1. 왜 일반 벡터 RAG 대신 KAG인가?

| 비교 항목 | 일반 벡터 RAG | 궁예위키 (KAG) |
|---|---|---|
| **인프라 비용** | 벡터 DB, 임베딩 API, GPU/서버 필요 | **SQLite(FTS5) + 로컬 파일 + git**만 사용 (서버·API 키 불필요) |
| **다단계 관계 추론** | 비슷한 조각 몇 개만 가져와 연결 고리가 끊김 | `Expand` / `Path` 연산자로 **멀티홉 그래프 경로**를 추적 |
| **용어·키워드 정렬** | 동의어·약어가 다르면 검색 누락 | `term` → `concept` → `concept_rel`(`isA`, `synonym`, `partOf`, `causes`) → `node_concept` 정렬로 일상어와 기술 용어를 연결 |
| **변경 감지·신뢰도** | 문서가 바뀌어도 오래된 청크가 그대로 섞임 | `sha256`·커밋·버전·시행일 앵커로 `Drift`(`same`/`moved`/`superseded`/`changed`/`gone`)를 판정하고 바뀐 행을 자동 `heuristic` 강등 |
| **원본 링크·응답 규격** | 출처 URL 누락 및 자유 서술 환각 위험 | `answer.py`가 **DB-first `AnswerPacket`**과 필수 `origin_url`(Figma·Confluence·Jira 원본 링크) 표를 강제 |
| **검증 체계** | 모델이 생성한 답을 그대로 믿음 | 작성자(`kb-writer`)와 독립된 검토자(`kb-reviewer`)가 근거 원문을 반박 시도 후 `confirmed` 승격 |
| **초기 컨텍스트** | 모든 도구·스킬 설명을 매번 로드 | `skillshare` 프로파일(`.skillignore`) + 경량 frontmatter + `omitClaudeMd: true`로 **초기 컨텍스트 최소화** |

---

## 2. 헥사고날 아키텍처 (Ports & Adapters)

```mermaid
flowchart TB
  subgraph CLI["Scripts / Driving Adapters (scripts/)"]
    S1["sync.py / answer.py / query.py / check.py / build.py / record.py"]
    S2["design_unit.py / connect.py / install.py / security_audit.py"]
    S3["reader.py / collab.py / skill_share.py / project.py"]
    S4["mark_diagram.py / mark_screen.py"]
  end

  subgraph APP["Application Use Cases (gungye_wiki/application/)"]
    A1["sync_uc / answer_uc / query_uc / extract_uc / ingest_uc"]
    A2["config_uc / unit_uc / connect_uc / skill_budget_uc"]
    A3["review_uc / refresh_uc / check_uc / gateway / project_uc"]
  end

  subgraph DOMAIN["Domain — PURE_STDLIB only (gungye_wiki/domain/)"]
    D1["model / validator / pack_schema / logical_form / yaml_config"]
    D2["answer_schema / design_unit / confluence_md / jira_md"]
    D3["chunking / alignment / cache_policy / layer_rules"]
  end

  subgraph PORTS["Ports — Protocols (gungye_wiki/ports/protocols.py)"]
    P1["KnowledgeStore / DumpCodec / SourceCache / BinaryAssetCachePort"]
    P2["EvidenceAdapter / RevisionedDocPort / ConnectorPort"]
    P3["ReaderPort / Projection / VersionControl / WorkspaceFS"]
  end

  subgraph ADAPTERS["Adapters — Swappable Parts (gungye_wiki/adapters/)"]
    ST["store: sqlite (FTS5) + cache: sqlite-cache / image_cache"]
    CD["codec: sqldump (canonical SQL)"]
    CN["connectors: figma · confluence · jira"]
    EV["evidence: code · doc · law · paper · web · design"]
    RD["reader: haiku · ollama · codex · agy · gemini · rule"]
    CL["collab: herdr-core · herdr-cli · orca"]
    PR["projection: claude · codex · agy · gemini · plugins"]
  end

  CLI --> APP
  APP --> DOMAIN
  APP --> PORTS
  ADAPTERS -. implements .-> PORTS
  CLI --> ADAPTERS
```

> AST 경계 검사(`C13_layers`, `tests/test_layers.py`)가 매 검증마다 강제됩니다. `domain/`과 `application/`은 `os`, `pathlib`, `http`, `subprocess`, `sqlite3` 등 I/O 모듈을 전혀 import할 수 없습니다.

### 0.10.0에서 추가된 경계

- **1차 · 자료와 코드 읽기.** 여러 위치의 코드를 한 번에 읽고 Java Lombok, 반박된 인용 보기, 클론이 없는 코드 관계를 처리합니다. Lua/Luau(`luau-lsp`)와 Roblox 어댑터, `.hwp`·`.apkg` 문서, macOS 네이티브 Git을 지원합니다.
- **2차 · 저장과 지도.** 선택형 Rust 가속기 `gungye_wiki_rs`, Git에서 병합할 수 있는 압축 덤프 `sqldump-6`, `init --ci` 경량 검사, 오프라인·수동 동기화, `cache stats`·`cache prune`, `words --export`, 로컬 전용 커밋 경고(C8)를 추가했습니다. Roblox·Unity 6 어댑터, 대체된 결정과 가이드 우선 검색, 서버 템플릿 경로, 근거로 인정되는 주석 줄을 지원합니다.
- **3차 · 일부 원본을 읽을 수 없을 때.** `LazySourceCache`는 필요한 원본만 열고, 접근할 수 없는 원본을 표시하면서 확인 가능한 근거로 답합니다 (#567). `job`·`topic`, 브로커·미들웨어·SQL 루틴·ORM DDL 관계, `packs/marketing`과 `ops_facts`, 읽기 전용 Jira/Confluence MCP, Amplitude·Braze를 지원합니다 (#568, #135, #182).
- **3차 · 검색·협업·배포.** 그룹 검색어 (#51), 스킬과 교훈 충돌 감지, 워크플로 노드와 새 스킬 5개(공개 스킬 총 20개, #107, #570, #294, #342), context-pack 인계, 표준 JSON 페이지 나누기, `former_name`을 해석하는 `--after` 커서 (#105, #138), 동반 도구 SemVer 2.0.0 진단 (#130), 패키징·삭제 수정 (#96, #220), Rust 네이티브 검토 창 (#275)을 추가했습니다.

원본 접근은 어댑터가 맡고, 원본을 열지 못한 경우의 응답과 출처 상태는 조회 계층이 관리합니다. 압축은 덤프 코덱에서 처리합니다. 워크플로 인계와 사람이 여는 검토 창은 같은 근거 위치를 사용합니다.

### 교체 가능한 부품 표

| 포트 (`gungye_wiki/ports/protocols.py`) | 기본 어댑터 | 교체 방법 |
|---|---|---|
| `KnowledgeStore` | `SqliteStore` (`kb.db`, FTS5/BM25) | 새 어댑터 구현 후 `scripts/_wiring.py`의 `make_store()`에 등록 (`tests/test_same_reads.py` 통과 확인). [Peewee로 만듭니다](why-peewee.md) |
| `GroupWords` (선택) | `SqliteStore` | 넓은 검색이 묻는 것(묶음의 수, 단어가 든 행과 묶음, 묶음의 구성원)을 인덱스로 답합니다. 다른 저장소에 이 네 메서드를 구현하면 됩니다 (`tests/test_group_lookups.py` 통과 확인) |
| `DumpCodec` | `SqlDumpCodec` (`dumps/*.sql`) | 새 코덱 구현 후 `make_codec()`에 등록 (`tests/test_codec_contract.py` 통과 확인) |
| `ViewCache` | `FolderViewCache` (`$GUNGYE_WIKI_CACHE_DIR/views/`, `0700`) | 마지막으로 검사한 검색용 DB를 보관하는 다른 저장소로 교체 (`scripts/_wiring.py`의 `make_view()`) |
| `BinaryAssetCachePort` | `DesignImageCache` (`$GUNGYE_WIKI_CACHE_DIR/design-units/`, `0700`/`0600`) | 경로 탈출(`..`)·크기(`4096px`/`10 MiB`)·비밀 검사 계약을 만족하는 저장소로 교체 (`scripts/_wiring.py` `make_asset_cache()`) |
| `Grouper` (`gungye_wiki/ports/grouper.py`) | `NoGrouper` (묶지 않음) | 새 어댑터를 `make_grouper()`에 등록하고 `kb.toml`에 `grouper = "<이름>"` ([방법](grouper.md)) |
| `ConnectorPort` | `FigmaConnector`, `ConfluenceConnector`, `JiraConnector` | 새 커넥터 구현 후 `scripts/_wiring.py`의 `make_connector()`에 추가 |
| `ReaderPort` | `HaikuCliReaderAdapter` (`haiku`) | `GUNGYE_WIKI_READER_BACKEND=ollama` 환경 변수, `kag.yaml` `models.reader_backend`, 또는 `agent-src/models.toml` `[reader] backend` 변경 (`ollama`·`haiku`·`codex`·`agy`·`gemini`·`rule`) |
| 협업 어댑터 (`gungye_wiki/adapters/collab/`) | 자동 감지 (`herdr-core` → `herdr-cli` → `orca`) | `scripts/collab.py --runtime herdr-core\|herdr-cli\|orca` 지정 |
| `Projection` | `ClaudeProjection`, `CodexProjection`, `AgyProjection`, `GeminiProjection`, `PluginProjection` | `scripts/_wiring.py`의 `make_projections()`에 새 투영 어댑터 추가 |

### 코드 추출과 노드 id

- id는 소스 이름·파일 경로·전체 이름만으로 정합니다: `mod.<source>/<path>`, `fn.<source>/<path>::<qualname>`, `cla.<source>/<path>::<qualname>`. 소스를 더하거나 나눠 추출해도 바뀌지 않고, 파일을 옮기면 바뀝니다.
- 호출 연결은 분석기(`CodeAnalyzer` 포트)가 대상을 확인한 것만 만듭니다. Python은 표준 라이브러리 `ast`로 같은 파일의 정의, `self.m()`, 파일 하나로 정해지는 import를 확인합니다. 팩의 정규식 `call` 규칙은 연결을 만들지 않습니다.
- SQL 파일에는 문단이 있는 자리와 해시만 있고 글은 없습니다(요약은 항목에 있습니다). 글은 각 컴퓨터의 데이터베이스에만 있습니다. 소스를 읽는 명령이 원본에서 다시 읽어, 해시나 id로 같다고 확인될 때만 둡니다. 읽지 못하면 답과 검사가 소스와 이유를 말합니다.
- 테이블이 8 MiB보다 크면 `dumps/<테이블>/` 폴더에 파일 16개로 나누어 씁니다. 나눈 파일 하나가 다시 8 MiB를 넘으면 256개로 나눕니다. 어느 파일에 들어갈지는 행의 키로 정하므로, 한 행을 고치면 테이블마다 파일 하나만 바뀝니다. 전체가 2 MiB보다 작아지면 다시 파일 하나로 합칩니다. 나눈 파일이 하나라도 없거나, 한 파일과 나눈 파일이 함께 있으면 읽기를 멈추고 이름을 알려 줍니다.
- `dumps/.gitattributes`의 병합 줄만 빠졌으면 `uv run scripts/migrate.py --merge-lines --kb <dir>`가 그 줄만 채웁니다. 형식은 그대로입니다.
- 이전 형식의 KB를 옮기는 방법은 [안내서](guide/update.md#이전-형식의-지식-베이스-옮기기)에 있습니다.
- 원본 파일의 이름이 바뀌면 `uv run scripts/migrate.py --ids --resolve-path '<소스>:<옛 경로>=<새 경로>' --kb <dir>`로 미리 보고 `--apply`로 행을 따라 옮깁니다.

---

## 3. 이미지 + 문서 통합 저장 형식 (`.unit.md` & 번들)

바이너리 이미지는 git 저장소나 `dumps/`에 **절대 커밋하지 않습니다**.

1. **작업 형식 (소스 폴더 안)**: 가벼운 텍스트 `.unit.md` + 외부 캐시(`~/.cache/gungye-wiki/design-units/`, `GUNGYE_WIKI_CACHE_DIR`로 변경 가능, 디렉터리 `0700`·파일 `0600`)
   - 가로/세로 **`4096px` 초과 전체 캔버스**와 **`10 MiB` 초과 파일**은 기계적으로 거부합니다.
   - 명세 본문과 SVG는 비밀 정보 패턴 검사를 통과해야 저장됩니다.
   - `.unit.md`에는 `unit_id`, `unit_kind`(`screen`·`component`·`section`·`page`·`ticket`), `version`, `connector`(`figma`·`confluence`·`jira`·`local`), **`origin_url`(필수 원본 링크)**, `file_key`/`node_id`·`page_id`·`ticket_key`/`ticket_status`, `image_sha256`, `cached_image`(상대 경로, `..` 탈출 거부), `extra_images`, `keywords`가 기록됩니다.
2. **이식용 번들 형식 (`export-bundle` / `import-dir`)**:
   ```text
   <bundle_dir>/
     refund-modal/
       doc.md       # 정제된 마크다운 본문
       meta.json    # unit_id, version, connector, file_key/node_id/page_id, keywords, images
       image.png    # 단위 이미지 (다중 첨부 시 image-1.png, ...)
   ```

---

## 4. 기본 제공 테이블 구조와 커스터마이징

`gungye_wiki/domain/model.py`는 모든 도메인에서 공통으로 쓰는 **16개 테이블**을 정합니다. 사실을 담는 13개(`TABLE_SPECS`)와, 시간과 삭제를 적는 3개(`SIDE_SPECS`)입니다.

모든 테이블과 열은 [테이블 구조 그림](reference.md#테이블-구조와-바꿔-쓰기)에 있습니다. 표는 역할만 추린 것입니다.

| 구분 | 테이블 | 역할 |
|---|---|---|
| 출처·조각 | `source`, `chunk`, `chunk_node` | 등록된 소스, 결정론적 청크, 청크-노드 연결 |
| 지식 그래프 | `node`, `edge`, `evidence` | 개념/화면/페이지/함수 노드, 타입 검증 관계, 불변 근거 앵커 |
| **키워드 스키마** | `concept`, `concept_rel`, `term`, `node_concept` | 동의어·상하위(`isA`, `partOf`, `causes`, `synonym`) 개념망과 일상어↔노드 정렬 |
| 신뢰·이력 | `review`, `schema_migration`, `former_name` | 추가 전용(append-only) 독립 검토 판정(1-3라운드), 팩 마이그레이션 이력, 노드의 옛 이름 |
| 시간·삭제 | `row_time`, `note`, `deleted_row` | 행을 적고 고친 때, 원본이 바뀐 것을 알아챈 때, 지우고 되살린 기록. `note`와 `deleted_row`는 SQL 텍스트 파일에만 있음 |
| 파생 인덱스 (SQLite) | `node_fts`, `chunk_fts`, `term_rule`, `chunk_node_rule` | `build.py`가 재생성하는 FTS5 전문 검색(한글은 두 글자씩 끊어 색인, 제목과 본문은 따로)과 규칙 기반 키워드 인덱스 |

### 무코드 커스터마이징 (`packs/<이름>/`)
코드를 건드리지 않고 도메인 팩 폴더만 수정해 새 분야로 확장할 수 있습니다.
- `types.toml`: 노드 종류, 필드 타입(`text`/`int`/`float`/`bool`/`date`, `?` 선택), 관계(`src`/`dst` 타입 제약). 질문의 어떤 말이 그 관계를 묻는지도 관계 옆에 적습니다(`asked`, 한쪽 끝에서만 통하는 말은 그 안의 `at_src`나 `at_dst`에 적습니다. 여러 팩이 쓰는 관계는 `packs/relations.toml`에 이미 있습니다).
- `terms.toml`: 자동 키워드 추출 규칙(`identifier_split`, `title_words`, `field_value`)과 초기 한국어/영어 씨앗 용어
- `evidence.toml` / `extract.toml`: 근거 어댑터(`code`, `doc`, `doc_lines`, `law`, `paper`, `web`, `design`)와 청커 규칙. `globs`에는 `*`, `**`, `?`, `[ab]`, `{ts,tsx}`를 쓴다
- `reviewer.md`: 독립 검토 체크리스트
- `migrations/NNNN_slug.toml`: 스키마 진화(이미 적용된 마이그레이션은 수정 금지)

기본 제공 팩:
- `packs/code-repo` (코드 + 문서)
- `packs/policy-docs` (규정/조항 시행일·개정 이력)
- `packs/ui-design` (Figma·로컬 UI 화면/컴포넌트 단위 + `origin_url` + 키워드)
- `packs/confluence-wiki` (Confluence 페이지·첨부 이미지·`origin_url`·라벨 키워드)
- `packs/jira-tickets` (Jira 티켓·ADF→Markdown·`/browse/<KEY>` `origin_url`·라벨/상태 키워드)
- `packs/github-projects` (GitHub 저장소의 이슈와 풀 리퀘스트)
- `packs/work-log` (한 일·결정·미룬 일·답 대기·교훈을 한 줄씩 적는 작업 일지. 쓰는 법은 [작업 일지](work-log.md))

---

## 5. 기본 모델 설정 및 로컬 Ollama 전환

기본 모델은 `agent-src/models.toml` 한 곳에서 관리하고 `uv run scripts/project.py`로 에이전트마다 투영합니다. 역할별 모델은 [에이전트별 기본 모델](reference.md#에이전트별-기본-모델)에 있습니다.

### Haiku 대신 로컬 Ollama 쓰기
```bash
# 1) 설정 확인 및 Ollama 도달 가능 여부 체크
uv run scripts/reader.py status

# 2) 일회성 실행 (텍스트 / 이미지+문서)
uv run scripts/reader.py summarize --file ./docs/sample.unit.md --backend ollama --model qwen2.5:3b
uv run scripts/reader.py summarize --file ./docs/sample.unit.md --backend ollama --image /tmp/modal.png --model llava:7b

# 3) 기본 백엔드를 환경 변수로 전환
GUNGYE_WIKI_READER_BACKEND=ollama OLLAMA_MODEL=qwen2.5:3b uv run scripts/reader.py summarize --file ./docs/sample.unit.md
```

---

## 6. 별도 스페이스 협업 (`herdr-core` · `herdr` CLI · `orca`)

한 세션에 모든 대화를 쌓지 않고 역할별 별도 스페이스/탭으로 분리 협업합니다. `scripts/collab.py`는 `herdr-core` (`hc` + `herdr-app`) → `herdr` CLI → `orca` 순으로 자동 감지합니다.

```bash
uv run scripts/collab.py detect
uv run scripts/collab.py --runtime auto spaces
uv run scripts/collab.py --runtime herdr-core open-space \
  --name kag-review --folder . --cli claude --role kb-reviewer \
  --task "Review node:component.refund-modal against evidence only"
uv run scripts/collab.py send <target> "상태 요약 보고해줘" --wait
```

- `herdr-core`: 앱 창이 열려 있으면 `--focus false`로 탭/스페이스를 열고, 창이 닫혀 있으면(`rc 2`) `hc run --bg` 헤드리스 코어로 폴백합니다.
- `herdr` CLI: `ORCA_*` 환경 변수를 정리한 뒤 `--no-focus`로 워크스페이스를 생성합니다.
- `orca`: 같은 메서드로 워크스페이스 생성·전송·상태 조회를 수행합니다.

---

## 7. `skillshare`로 최소 초기 컨텍스트 유지

- `agent-src/instructions.md`와 스킬 `description`은 짧게 유지합니다. 크기의 한도는 `skill_share.py budget`이 검사합니다.
- `kb-reader` / `kb-part-reader` / `kb-finder` / `kb-reviewer`는 `omitClaudeMd: true`(Claude), `[skills] include_instructions = false`(Codex)로 시작 비용을 줄입니다.
- `.skillshare/config.yaml` + `.skillignore` 프로파일로 작업 단계별 스킬만 활성화할 수 있습니다.

```bash
uv run scripts/skill_share.py budget
uv run scripts/skill_share.py profile minimal     # ask 만 활성
uv run scripts/skill_share.py profile connectors  # ask, map, record, delete, review, refresh, figma-read, confluence-read, jira-read, collab-space
uv run scripts/skill_share.py profile all         # 전체 스킬 활성
```
