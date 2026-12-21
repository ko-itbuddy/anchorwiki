# kag-harness-universal

내 자료(코드, 문서, 규정, Figma 화면·컴포넌트, Confluence 위키, 논문, 웹 글)에 AI 에이전트가 **근거를 붙여 답하게 만드는** 로컬 KAG 지식 창고입니다.

- **API 키·서버·벡터 DB 없이 동작합니다.** 파이썬(`uv`), SQLite(FTS5), 로컬 파일, `git`만 있으면 바로 실행됩니다.
- **헥사고날 아키텍처로 부품을 교체할 수 있습니다.** 저장소(`sqlite`), 코덱(`sqldump`), 커넥터(**Figma · Confluence**), 읽기 모델(**Haiku ↔ 로컬 Ollama**), 협업 런타임(**`herdr-core` · `herdr` CLI · `orca`**)을 포트 계약을 통해 바꿀 수 있습니다.
- **근거가 없으면 모른다고 답합니다.** 모든 사실은 출처·위치·해시 앵커를 달고, 근거가 없는 내용은 「미확인」(`heuristic`)으로 표시합니다.
- **초기 컨텍스트를 최소화합니다.** `agent-src/` 단일 원본에서 Claude Code · Codex CLI · Antigravity로 투영하고, `skillshare` 프로파일(`.skillignore`)로 필요한 스킬만 켭니다.

상세 아키텍처, KAG 장점 비교, ER 다이어그램은 [docs/architecture.md](docs/architecture.md)에서 확인하세요.

## 1. 왜 KAG인가? (핵심 장점)

- **멀티홉 그래프 추론**: `Expand`/`Path` 연산자로 문서 조각을 넘어 호출·포함·참조·개정 경로를 따라갑니다.
- **키워드·개념 정렬 스키마**: `concept` · `concept_rel`(`isA`/`partOf`/`causes`/`synonym`) · `term` · `node_concept` 테이블로 일상어와 기술 용어를 이어 줍니다.
- **변경 감지(`Drift`)**: SHA-256·버전·시행일 앵커로 원문이 바뀌면 연결된 `confirmed` 행을 자동으로 `heuristic`으로 내립니다.
- **독립 적대적 검증**: `kb-writer`가 쓴 행을 별도 역할 `kb-reviewer`가 원문으로 반박 시도한 뒤에만 승격합니다.
- **로컬 우선 + 최소 컨텍스트**: 벡터 DB 없이 SQLite FTS5로 검색하고, 읽기 작업은 `haiku`/`gpt-5.1-codex-mini`/`flash_lite` 또는 로컬 `ollama`에 맡깁니다.

## 2. 준비물

`git`, `uv`, 그리고 지원 에이전트 중 하나(Claude Code · Codex CLI · Antigravity)만 있으면 됩니다.

- **macOS**: `brew install git uv`
- **Windows (PowerShell)**: `winget install --id Git.Git -e && winget install --id astral-sh.uv -e`
- **선택 도구**: 로컬 읽기용 `ollama`, 별도 스페이스 협업용 `herdr-core`(`hc`) / `herdr` CLI / `orca`, 컨텍스트 분석용 `skillshare`

Codex CLI를 쓰실 때는 처음 한 번 `/hooks` 명령으로 `.codex/hooks.json` 보호 훅을 신뢰(trust)해 주세요.

TLS 검사 프록시 환경에서 `uv`가 파이썬을 내려받을 때 `UnknownIssuer` 오류가 나면 `UV_SYSTEM_CERTS=1`을 붙여 실행하세요(Windows PowerShell: `$env:UV_SYSTEM_CERTS = "1"`).

## 3. 처음 해 보기

```bash
git clone https://github.com/ko-itbuddy/kag-harness-universal.git
cd kag-harness-universal
uv run scripts/fetch.py --kb examples/shop/kb
uv run scripts/build.py --kb examples/shop/kb
uv run scripts/check.py --kb examples/shop/kb
```

규정 문서 예시(`examples/town-library/kb`)도 같은 방식으로 실행할 수 있습니다.

```bash
uv run scripts/fetch.py --kb examples/town-library/kb
uv run scripts/build.py --kb examples/town-library/kb
uv run scripts/check.py --kb examples/town-library/kb
uv run scripts/query.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

## 4. 이미지 + 문서 번들, Figma & Confluence 커넥터

바이너리 이미지는 저장소에 커밋하지 않고 외부 캐시(`~/.cache/kag-harness/design-units/`, `KAG_CACHE_DIR`로 변경 가능, `0700`/`0600`)에만 보관합니다. 가로·세로 `4096px` 초과 전체 캔버스와 `10 MiB` 초과 파일, 비밀 토큰 포함 텍스트·SVG는 자동 거부합니다.

```bash
# Figma 단위 저장 (MCP 캡처 또는 로컬 export) & URL 파싱
uv run scripts/design_unit.py parse-url "https://www.figma.com/design/<fileKey>/App?node-id=12-34"
uv run scripts/design_unit.py save --kb kb --source ui-src --unit-id refund-modal \
  --title "환불 확인 모달" --unit-kind component --keywords "환불,모달,확인버튼" \
  --url "https://www.figma.com/design/<fileKey>/App?node-id=12-34" --version v1 \
  --image /tmp/refund-modal.png --text "환불 사유 선택 후 확인 버튼을 활성화한다."

# 이미지+문서 번들 폴더(<unit_id>/doc.md + meta.json + image.png) 내보내기/가져오기
uv run scripts/design_unit.py export-bundle --kb kb --source ui-src --out ./bundles
uv run scripts/design_unit.py import-dir ./bundles --kb kb --source ui-src

# Figma · Confluence 커넥터 (셸 환경 변수 토큰 사용, 리비전 우선 확인)
uv run scripts/connect.py figma list "https://www.figma.com/design/<fileKey>/App"
uv run scripts/connect.py figma sync "https://www.figma.com/design/<fileKey>/App?node-id=12-34" --kb kb --source ui-src
uv run scripts/connect.py confluence sync "https://docs.example.com/wiki/spaces/ENG/pages/1001" --kb kb --source wiki-src
```

`extract.py`는 `.unit.md`의 `keywords`를 자동으로 키워드 스키마(`concept` · `term` · `node_concept`)에 등록합니다.

## 5. 기본 모델 & Haiku / 로컬 Ollama 전환

`agent-src/models.toml`에서 기본 모델을 통합 관리하고 `uv run scripts/project.py`로 세 에이전트에 투영합니다.

- **Claude Code**: 기본 `sonnet`, 읽기(`kb-reader`) **`haiku`** (`omitClaudeMd: true`), 쓰기 `haiku`, 검토 `sonnet`
- **Codex CLI**: 기본 `gpt-5.4` (`medium`), 읽기 `gpt-5.1-codex-mini` (`low`, `include_instructions = false`), 쓰기 `gpt-5.1-codex-mini`, 검토 `gpt-5.4` (`high`)
- **Antigravity (`agy`)**: 리드 `Orchestrator (Neon)`, 기본/쓰기 `flash`, 읽기 `flash_lite`, 검토 `pro`

```bash
uv run scripts/reader.py status
uv run scripts/reader.py summarize --file ./docs/sample.unit.md --backend haiku
uv run scripts/reader.py summarize --file ./docs/sample.unit.md --backend ollama --model qwen2.5:3b
```

## 6. 별도 스페이스 협업 & `skillshare` 최소 컨텍스트

```bash
# herdr-core (hc + herdr-app) -> herdr CLI -> orca 자동 감지 및 별도 스페이스 협업
uv run scripts/collab.py detect
uv run scripts/collab.py --runtime auto open-space \
  --name kag-review --folder . --cli claude --role kb-reviewer --task "근거만 보고 검토"

# 시작 컨텍스트 바이트 점검 및 스킬 프로파일 전환
uv run scripts/skill_share.py budget
uv run scripts/skill_share.py profile minimal   # ask 만 활성 (core / connectors / all 지원)
```

## 7. 기본 테이블 · 팩 커스터마이징

기본 12개 정규 테이블(`source`, `node`, `edge`, `evidence`, `chunk`, `chunk_node`, `concept`, `concept_rel`, `term`, `node_concept`, `review`, `schema_migration`)은 `sqlite` + `sqldump`로 관리하며, 도메인별 타입·관계·용어 씨앗·검토 기준은 `packs/<이름>/`에서 무코드로 커스터마이징합니다.

```bash
uv run scripts/pack.py lint packs/code-repo
uv run scripts/pack.py lint packs/policy-docs
uv run scripts/pack.py lint packs/ui-design
uv run scripts/pack.py lint packs/confluence-wiki
```

(`jsonfile` 저장소와 `jsonl` 코덱은 제거되었습니다. 다른 DB·코덱이 필요하면 `KnowledgeStore` / `DumpCodec` 포트를 구현해 `scripts/_wiring.py`에 연결하세요.)

## 8. 막혔을 때

- **종료코드 `4` (최신화 필요)**: 마지막 `fetch` 이후 30분이 지났습니다. `uv run scripts/fetch.py --kb <dir>` 후 다시 실행하세요.
- **종료코드 `1` (점검 실패)**: 빈 지식 창고는 `FAIL ... empty input`으로 막아 줍니다.
  - **새 지식 창고에서의 정상 동작**: `init.py` 직후나 문서만 `ingest.py`한 직후에는 `query.py` 검색이 동작하지만 `check.py`의 `C3`, `C7–C10`에서 `FAIL ... empty input`이 나오는 것이 **정상**입니다(`doc` 소스의 `extract.py` 종료코드 `1`도 정상). `add_source.py` → `fetch.py` → `ingest.py` → `extract.py` 또는 `record.py node --evidence` → `record.py concept_rel` (`isA`) → `review.py add` + `promote.py` → `build.py` → `check.py` 순서로 채우면 모두 `ok`가 됩니다.
- **종료코드 `2` (사용법 오류)**: 인자나 JSON 형식이 맞지 않습니다. `--help`를 확인하세요.
- **`UnknownIssuer` 오류**: TLS 검사 프록시 환경이면 `UV_SYSTEM_CERTS=1`을 붙여 실행하세요.

## 9. 라이선스

이 저장소는 **[MIT License with Anthropic Commercial Exception](LICENSE)** 을 따릅니다.

- **일반 사용자·개인·학술·오픈소스·기타 모든 기업**: 표준 MIT 조건으로 자유롭게 무료 사용·수정·배포할 수 있습니다.
- **Anthropic, PBC 및 그 계열사**: 무료 허가 대상에서 제외되며, 내부·상업·호스팅·평가·모델 학습 등 어떤 용도로든 사용하려면 저작권자(`ko-itbuddy`)와 별도의 **유료 상업 라이선스 계약**을 체결해야 합니다.
