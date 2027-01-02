# 자세한 설정과 규격

처음 쓰는 분은 [README](../README.md)와 [안내](guide/start-a-team-kb.md)부터 보세요. 이 문서에는 설정을 바꾸거나 다른 도구를 연결할 때 필요한 내용을 모았습니다.

## 0.10.0의 조회와 운영

- **1차 · 자료와 코드 읽기.** 여러 위치의 코드를 한 번에 읽고 Java Lombok, 반박된 인용 보기, 클론이 없는 코드 관계를 처리합니다. Lua/Luau(`luau-lsp`)와 Roblox 어댑터, `.hwp`·`.apkg` 문서, macOS 네이티브 Git을 지원합니다.
- **2차 · 저장과 지도.** 선택형 Rust 가속기 `gungye_wiki_rs`, Git에서 병합할 수 있는 압축 덤프 `sqldump-6`, `init --ci` 경량 검사, 오프라인·수동 동기화, `cache stats`·`cache prune`, `words --export`, 로컬 전용 커밋 경고(C8)를 추가했습니다. Roblox·Unity 6 어댑터, 대체된 결정과 가이드 우선 검색, 서버 템플릿 경로, 근거로 인정되는 주석 줄을 지원합니다.
- **3차 · 일부 원본을 읽을 수 없을 때.** `LazySourceCache`는 필요한 원본만 열고, 접근할 수 없는 원본을 표시하면서 확인 가능한 근거로 답합니다 (#567). `job`·`topic`, 브로커·미들웨어·SQL 루틴·ORM DDL 관계, `packs/marketing`과 `ops_facts`, 읽기 전용 Jira/Confluence MCP, Amplitude·Braze를 지원합니다 (#568, #135, #182).
- **3차 · 검색·협업·배포.** 그룹 검색어 (#51), 스킬과 교훈 충돌 감지, 워크플로 노드와 새 스킬 5개(공개 스킬 총 20개, #107, #570, #294, #342), context-pack 인계, 표준 JSON 페이지 나누기, `former_name`을 해석하는 `--after` 커서 (#105, #138), 동반 도구 SemVer 2.0.0 진단 (#130), 패키징·삭제 수정 (#96, #220), Rust 네이티브 검토 창 (#275)을 추가했습니다.

여러 원문 위치는 `gye answer --place SOURCE:PATH:10-20 --place SOURCE:PATH:35-42`로 읽습니다. 네트워크 없이 이미 받은 원격 브랜치만 읽으려면 `--sync manual --offline`을 붙입니다. JSON 응답이 다음 페이지 커서를 내놓으면 `--after`에 넘깁니다. 기존 이름의 커서는 `former_name`으로 해석합니다. CI에서 KB를 재빌드하려면 `gye init --ci github --full`을 쓰세요.

## 에이전트별로 읽는 파일

| 에이전트 | 설치: 저장소를 clone 해 열면 읽는 파일 · 플러그인 파일 |
|---|---|
| Claude Code | clone: `CLAUDE.md` · `.claude/` · 플러그인 `.claude-plugin/marketplace.json` |
| Codex CLI | clone: `AGENTS.md` · `.codex/` · `.agents/skills/` · 플러그인 `.claude-plugin/marketplace.json` |
| Antigravity (`agy`) | clone: `.agents/` · 플러그인 `.antigravity-plugin/plugin.json` |
| Gemini CLI | clone: `GEMINI.md` · `.gemini/` · 플러그인 `gemini-extension.json` |

clone 한 폴더에서는 `uv run scripts/project.py`를 한 번 실행하면 공용 스킬 21개와 `contribute`가 로컬에 설치되어 플러그인 없이도 보입니다(관리자 스킬 6개까지 설치하려면 `--maintainer`, 로컬 스킬 사본은 Git이 추적하지 않습니다).

### 스킬 출처와 설치 상태 확인

`uv run scripts/skill_share.py provenance`는 현재 저장소의 origin, 브랜치, 커밋, 버전, 작업 트리 변경 여부와 모델 설정의 SHA-256을 보여 줍니다. `--json`을 붙이면 스킬별 원본 경로와 해시, CLI별 설정과 설치 경로별 예상 해시·실제 해시도 볼 수 있습니다.

- `--check`는 사용 중인 궁예위키 스킬이 빠졌거나(`missing`) 내용이 다르면(`drifted`) 종료 코드 1을 돌려줍니다. 외부 스킬(`external`)과 아직 설치하지 않은 로컬 폴더는 검사에서 제외합니다. 저장소의 `skills/`와 감지한 플러그인의 공용 스킬은 항상 확인합니다.
- `--strict-stamp`는 현재 출처와 모델 설정이 마지막 기록과 일치해야 합니다. 기록이 없어도 일반 `--check`는 실행할 수 있습니다.
- 복사본을 고치려면 `uv run scripts/project.py`를 실행합니다. 관리자 스킬도 쓰면 `--maintainer`를 붙입니다. 이 명령은 로컬 기록을 갱신합니다. 별도로 설치한 플러그인은 해당 CLI에서 업데이트하세요.
- `--stamp`는 설치 상태가 일치할 때만 기록을 갱신합니다. `--history --json`으로 최초 기록과 브랜치·커밋·버전·모델 해시가 바뀐 내역을 봅니다. 기록은 캐시 폴더의 `skill-provenance/<repo_key>.json`과 `<repo_key>.history.jsonl`에 저장합니다.

### 플러그인으로 설치하기

플러그인에는 프로그램, 스킬, 보호 장치가 모두 들어 있어서 저장소를 따로 clone 하지 않아도 됩니다. 설치하면 어느 폴더에서나 평소 말로 물어볼 수 있습니다. Git과 uv는 있어야 합니다. uv가 없으면 Python 3.11 이상으로 실행합니다. 필요한 패키지가 없으면 멈추고 설치하는 명령(`gye install parsers --yes`)을 알려 줍니다.

가장 빠른 방법은 OS별 한 줄 자동 설치입니다. `gye` CLI 설치와 동시에 감지된 **Claude Code(`claude`), Codex CLI(`codex`), Antigravity(`agy`), 기존 로컬 Gemini CLI 확장**의 플러그인·스킬 21개·훅 5개·서브에이전트·지시문을 한 번에 설정합니다.

```bash
# macOS · Linux 자동 설치
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh

# Windows (PowerShell) 자동 설치
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex

# 파서 패키지 1회 준비 및 생명주기 관리
gye install parsers --yes
gye self plugins --yes        # 설치된 AI 도구 플러그인·스킬·훅 자동 설치·동기화
gye self update               # CLI + 모든 AI 도구 플러그인·훅·위키 pre-push 훅 통합 업데이트 (비대화형에서도 동기화)
gye self uninstall --dry-run  # 제거할 항목과 보존될 위키·일지·GitHub 자료 미리 보기 (--all --yes로 깔끔 제거)
```

회사 프록시의 인증서 때문에 파서 설치가 실패하면 `gye install parsers --yes --system-certificates`를 실행하세요. 0.9.5의 푸시 검사·작업 일지·언어 서버와 공유 문서 위키는 [업데이트 안내](guide/update.md#095에서-0100으로-올리기)를 따라 옮기세요.

설치 스크립트에서 플러그인 설치·동기화를 건너뛰려면 `GUNGYE_WIKI_SKIP_PLUGINS=1`을 환경에 설정합니다. CLI만 설치한 뒤 나중에 `gye self plugins --yes`로 동기화할 수 있습니다.

### clone에서 CLI 업데이트

clone으로 실행 중인 `gye self update`는 설치 프로그램을 바꾸지 않습니다. 해당 저장소에서 `git pull`로 코드를 받은 뒤 `uv sync --all-groups`로 환경을 맞추고 `uv run scripts/project.py`를 실행해 스킬 사본을 갱신합니다. 플러그인은 `gye self plugins --yes`로 동기화합니다. `gye check`가 `C4_store_fresh`로 멈추고 KB가 `sqldump-5`라면 `gye build --kb <KB 경로>`를 한 번 실행해 로컬 SQLite 저장소를 새로 만듭니다.

새로 만든 `sqldump-6` KB는 0.8.3에서 열리지 않습니다. `unknown codec adapter: 'sqldump-6'`로 멈춥니다. 공유하는 모든 사용자가 업데이트한 뒤 새 형식을 함께 사용하세요.

운영 KB를 건드리지 않고 연습하려면 신뢰하지 않는 별도 폴더에 저장소와 KB를 복사하고, 복사한 KB 경로를 모든 명령에 `--kb`로 지정합니다. 복사본에만 쓰고, 원본 경로를 가리키는 링크가 없는지 확인합니다. `gye trust`가 필요하다는 안내가 나오면 복사본의 저장소 소유자가 직접 처리합니다.

플러그인만 수동으로 개별 설치할 때는 아래 명령을 씁니다.

```bash
# Claude Code
claude plugin marketplace add ko-itbuddy/gungye-wiki
claude plugin install gungye-wiki@gungye-wiki-marketplace

# Codex CLI
codex plugin marketplace add ko-itbuddy/gungye-wiki
codex plugin add gungye-wiki@gungye-wiki-marketplace

# Antigravity: 내려받아 압축을 푼 폴더로
agy plugin install <폴더>

# Gemini CLI: 내려받아 압축을 푼 폴더로. 이 폴더를 믿는지 한 번 묻습니다
gemini extensions install <폴더>
```

- 설치한 뒤 에이전트를 새로 시작하세요. Codex에서는 `/hooks`에서 보호 장치를 허락해야 켜집니다.
- 질문할 KB는 폴더나 이름으로 말합니다. 이름은 내 컴퓨터의 KB 목록에 있는 것입니다. [KB의 이름과 공개 여부](#kb의-이름과-공개-여부)를 보세요.
- 에이전트가 `trust`를 직접 실행하라고 하면, 에이전트가 보여 준 명령을 터미널 창에 붙여 넣으세요. 허락은 사람만 합니다.
- 처음 쓸 때 필요한 패키지(약 5 MB)를 한 번 내려받습니다. 에이전트가 먼저 물어봅니다.
- 플러그인을 지우거나 `gye self uninstall`로 깔끔하게 제거해도 위키(KB)·작업 일지(`@work`)·GitHub 저장소 자료는 절대 지워지지 않습니다.
- Claude Code, Codex CLI, Antigravity, Gemini CLI 네 도구 모두 플러그인 설치·동기화(`gye self plugins`)와 21개 스킬·5개 훅(`SessionStart` 연결 배너, `activity.py` 작업·소요 시간 표시, 스킬·교훈 힌트, 가드, `pre-push` 검사), 그리고 `gye self uninstall` 정리를 검증했습니다. Codex·Gemini CLI는 번들 스테이징 실패 시 fail-closed로 중단하고, 로컬 Gemini 확장은 디렉터리 원자적 교체로 갱신합니다.

## 다른 도구 연결하기

`policy-docs` 팩은 Markdown·텍스트 외에도 `.hwpx`, `.docx`, `.pptx`, `.xlsx`, `.pdf`, `.hwp`(HWP 5.0 OLE/CFBF `BodyText`), `.apkg`(Anki 덱 ZIP/SQLite 노트), `.csv`, `.tsv`, `.srt`, `.vtt`를 표준 라이브러리 기반 추출기로 읽어 근거 조각을 만듭니다.

이 프로젝트는 헥사고날 구조라서, 본체와 바깥 도구가 정해진 연결 규격(포트)으로 만납니다. 다른 도구는 그 규격에 맞는 어댑터를 만들어 씁니다. 규격은 `gungye_wiki/ports/protocols.py`에 있습니다. 지금은 어댑터 파일 하나로 끝나지 않고, 등록하는 파일도 함께 고쳐야 합니다.

1. **만들기**: `gungye_wiki/adapters/connectors/<name>.py`에 `ConnectorPort`(`kind`, `parse_target`, `current_revision`, `list_units`, `sync_unit`)를 구현합니다.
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

- `gungye_wiki/adapters/connectors/<name>.py` (새 파일)
- `scripts/_wiring.py`
- `scripts/connect.py`

문서를 새로운 근거 종류로 다루려면 `EvidenceAdapter`도 구현합니다. 이때 손대는 파일:

- `gungye_wiki/adapters/evidence/<name>_adapter.py` (새 파일)
- `gungye_wiki/domain/pack_schema.py`
- `scripts/_wiring.py`
- `packs/<pack>/evidence.toml`
- `packs/<pack>/extract.toml`

위 파일만 고치면 수집·빌드·답변까지 동작합니다. 다만 항목 자동 추출은 새 근거 종류에는 되지 않습니다. 그 도구 전용의 원본 링크 강제, 문서 양식, 위치 표기, 같은 원본인지 대조까지 원하면 `gungye_wiki/domain/design_unit.py`, `gungye_wiki/domain/yaml_config.py`, `gungye_wiki/domain/answer_schema.py`, `gungye_wiki/application/connect_uc.py`도 고칩니다.

## 다섯 가지 사용 방식

| 방식 | 설명 | 명령 / 진입점 |
|---|---|---|
| **① 플러그인 설치형** | 플러그인으로 설치해 어느 폴더에서나 사용. [설치하는 방법](#플러그인으로-설치하기) | `.claude-plugin/marketplace.json` · `.antigravity-plugin/plugin.json` · `gemini-extension.json` |
| **② 오케스트레이터 멀티 스페이스 협업** | `herdr-core`(`hc`+`herdr-app`) · `herdr` CLI · `orca`로 역할별 별도 스페이스 협업 | `uv run scripts/collab.py detect` / `open-space` |
| **③ `skillshare` 최소 초기 컨텍스트** | `.skillignore` 프로파일로 필요한 스킬만 로드해 시작 토큰 최소화 | `uv run scripts/skill_share.py budget` / `profile minimal\|core\|connectors\|all` |
| **④ `context-mode` MCP 결합** | 대용량 로그·파일·JSON 출력을 대화창 밖에서 필터링·검색(외부 MCP, ELv2) | `uv run scripts/install.py --print-modes` 의 `context_mode_mcp_snippet` 참고 |
| **⑤ 무료 로컬 Ollama 모드** | Haiku 대신 로컬 Ollama(`qwen2.5:3b` / `llava:7b`)로 문서·이미지 읽기 | `GUNGYE_WIKI_READER_BACKEND=ollama uv run scripts/reader.py status` |

## 답을 만드는 순서와 동기화

AI가 추측해서 답하지 않도록, **정적 파이썬이 DB 조회 결과를 표준 마크다운/JSON으로 먼저 출력**합니다. `answer.py`는 답하기 전에 Git 저장소와 문서 폴더를 다시 확인합니다. `answer.py`·`query.py` 같은 읽기 명령은 **덤프를 고치지 않고** 지금 원문으로 만든 임시 화면에서 답합니다. 바뀌었거나 사라진 항목은 결과 표에서 빼고 「바뀐 원본」 칸에만 보여 주며, `--include-stale` 을 주면 표시를 달아 표에 넣습니다. KB 와 **다른** Git 저장소(`origin` 원격 있음)의 소스는 코드든 문서든 **읽고 쓸 때마다** fetch 해서 임시 worktree 에 만든 원격 최신 상태를 읽습니다(건너뛸 수 없고, 원격에 닿지 않으면 종료코드 4). 커밋·푸시하지 않은 내용은 읽지 않고 경고만 냅니다. KB 와 같은 저장소의 소스는 네트워크 없이 체크아웃한 커밋을 읽고(커밋하지 않은 내용은 읽지 않습니다), KB 브랜치가 upstream 보다 뒤처지면 경고합니다. 바뀐 원문은 검증된 발췌에 넣지 않고 기록 당시와 현재 원문을 함께 보여 줍니다. 다만 바뀐 문서 원본에 허용되지 않은 새 개인정보가 들어 있으면 현재 원문은 비우고 파일·줄 번호·종류만 바깥 안내 줄로 알려 줍니다. 같은 저장소이거나 `origin` 이 없는 소스는 기본 30분 주기를 따릅니다([`kag.yaml`](../kag.yaml)). Figma·Confluence·Jira 원본은 이때 확인하지 않으며, `connect.py <name> sync`로 새로 가져옵니다.

```bash
# 읽기 전 원문 확인(--sync auto) + 표준 근거 명세표(Markdown 또는 JSON) 출력
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
uv run scripts/answer.py --kb examples/shop/kb --format json "환불 가능 기간은 어디서 검사해?"

# AI가 작성한 답변이 근거 배지와 커밋/버전 핀 규격을 지켰는지 검증
uv run scripts/answer.py --validate-file ./reply.md
```

질문에 열의 이름(`테이블.열`)과 `비면`, `빈 값`, `null`, `empty` 같은 말이 있으면 답에 `1c` 절(JSON은 `values`)이 붙고, `query.py`에는 `[values]`로 나옵니다. `수 있어`, `왜`, `can`, `why`가 함께 있으면 그 상태가 생길 수 있는지도 판정합니다. 테이블 정의와 코드를 읽어야 하므로 `uv run --extra map --extra ddl scripts/answer.py`로 실행하세요. 읽는 법은 [물어보기](guide/ask.md#값이-비면-어떻게-되는지-묻기)에 있습니다.


### 동기화 옵션 (`scripts/sync.py` & `kag.yaml`)
아래 옵션은 `origin` 이 없는 소스에만 적용됩니다. KB 와 다른 저장소의 `origin` 있는 Git 소스는 항상 `always` 로 동작하고 `manual` 지정은 거절됩니다.

- `auto_before_io` (기본): 읽기/쓰기 전 TTL 초과 시 자동 동기화
- `always`: 매 실행마다 강제 동기화
- `ttl`: 지정 초(`ttl_seconds`) 경과 시만 갱신
- `periodic`: `uv run scripts/sync.py watch --kb kb --interval 300`
- `uv run scripts/sync.py schedule --kb kb --every-minutes 5`는 `herdr-core`와 운영체제별 예약 설정을 출력합니다. Linux에서는 `cron`과 `systemd --user`를 쓸 수 있습니다. cron이 선택한 간격을 표현하지 못하면 가까운 간격을 `cron_note`에 알립니다. macOS에서는 `macos_launchd_text`를 `macos_launchd_file`에 저장한 뒤 `macos_launchd_start`를 실행합니다. 표준 출력과 오류는 `~/Library/Logs/<작업 이름>.log`에 남습니다. Windows에서는 PowerShell용 `schtasks` 생성·삭제 명령을 출력합니다. `/TR`에 들어갈 명령이 261자를 넘으면 경로를 줄이라고 알립니다. 폴더 이름에 따옴표, `%`, 백슬래시(Windows 제외)가 있으면 이름을 바꾸라고 알립니다.
- `update.py --auto-commit`을 쓰면 자동 커밋을 허용한 로컬 소스 폴더의 문서 변경을 갱신 전에 커밋합니다. 옵션을 붙여야 실행됩니다.
- 자동 갱신을 어디서 돌리는지는 `kb.toml` 맨 위에 `refresh = "컴퓨터 이름, cron"`처럼 한 줄로 적습니다. 원본이 있는데 이 줄이 없으면 `doctor.py`가 알려 줍니다. 일정이 실제로 있는지는 찾지 않습니다.
- 여럿이 쓰는 지식 베이스는 `kb.toml` 맨 위에 `team = true`를 적습니다. 적지 않으면 혼자 쓰는 것으로 봅니다. 공개 저장소로 올리는 것을 막는 검사가 꺼져 있으면 `doctor.py`가 실패로 알립니다. 혼자 쓰고 그 git 저장소에 원격 저장소가 하나도 없을 때만 안내합니다. 두 줄은 `init.py --refresh "<어디>" --team`으로 만들 때 함께 적을 수도 있습니다.
- 팩이 읽지 못하는 언어의 코드를 직접 만든 프로그램으로 읽는다면 `kb.toml`에 `[own_reader]`를 만들고 `<소스 이름> = "<읽는 프로그램과 까닭>"`을 적습니다. `gye own_reader add <소스> "<읽는 프로그램과 까닭>" --kb <폴더>`, `gye own_reader list --kb <폴더>`, `gye own_reader remove <소스> --kb <폴더>`로도 다룰 수 있습니다. 그러면 `check.py`가 그 소스에 `extract.py`를 실행하라고 하지 않습니다. 대신 소스가 바뀌어도 알려 주지 않으니, 바뀌면 그 프로그램을 직접 다시 실행하세요. 그 소스를 근거로 한 행이 하나도 없으면 실패로 알려 줍니다. 궁예위키가 읽을 수 있는 파일이 그 소스에 있거나 등록하지 않은 이름을 적었으면 경고합니다.
- 확정을 일부러 올리지 않는 지식 베이스는 `kb.toml`에 `[check]`를 만들고 `defer_promotion = "까닭"`을 적습니다. 그러면 확정된 사실이 없어도 `check.py`의 C9가 실패가 아니라 경고가 되고, 까닭과 검토를 통과한 개수가 계속 나옵니다. 까닭이 비어 있으면 없는 것과 같습니다. 이미 확정한 사실에 문제가 있으면 그대로 실패합니다. 이 줄은 사람만 씁니다. AI 도구가 고치려 하면 가드가 막습니다.
- `kb.toml`에서 읽지 않는 줄은 오류가 아닙니다. 새 버전이 적은 줄일 수 있기 때문입니다. `check.py`와 `doctor.py`가 그 줄을 알려 주고, 다른 곳에 있어야 읽히는 설정이면 그 자리도 말합니다.

### git 서버에 묻는 횟수

질문할 때마다 연결된 저장소에 새 커밋이 있는지 서버에 묻습니다. 이 컴퓨터에서 도는 모든 세션이 아래 규칙을 함께 지킵니다. 궁예위키를 여러 폴더에 설치했어도 같습니다.

- **동시에 6곳까지** 묻습니다. 환경 변수 `GUNGYE_WIKI_GIT_AT_ONCE`로 1부터 99까지 바꿀 수 있습니다.
- **같은 저장소를 여러 세션이 함께 물으면** 기다리던 세션들이 결과 하나를 같이 씁니다. 내가 묻기 전에 시작한 결과는 쓰지 않으므로, 푸시하고 바로 물어도 그 커밋이 보입니다.
- **서버가 거절하거나 답하지 않으면** 그 서버에는 한동안 묻지 않습니다. 서버가 알려 준 시간(`Retry-After`)을 지키고, 알려 주지 않으면 429는 10분, 나머지는 30초부터 10분까지 늘려 가며 기다립니다. 그동안 질문하면 종료 코드 `4`로 끝나고 서버 이름과 다시 물을 수 있는 시각이 나옵니다.

이 컴퓨터의 폴더를 원격으로 쓰는 저장소에는 적용하지 않습니다.

### `record.py`의 종료 코드

| 코드 | 뜻 | 적은 것 |
|---|---|---|
| `0` | 적었습니다. | 저장됨 |
| `1` | 받지 않았습니다. 옛 항목과 같은 말을 쓰는데 어느 쪽인지 고르지 않은 것도 그렇습니다. | 아무것도 저장하지 않음 |
| `2` | 부르는 말이 틀렸습니다. 이름만 되풀이하는 질문도, 새 항목에 이웃이나 일상어나 질문이 빠진 것도 그렇습니다. 무엇을 더할지 함께 나옵니다. | 아무것도 저장하지 않음 |
| `6` | `--ask`로 준 질문에 다른 항목이 먼저 나옵니다. | 새 항목이면 아무것도 저장하지 않음. 이미 있던 항목이면 저장되고 이어지지 않은 상태로 표시 |
| `7` | 저장했고, `--say`의 말이 검토를 통과하면 먼저 나옵니다. 검토할 명령이 함께 나옵니다. | 저장됨. 검토를 기다리는 상태로 표시 |

### 빈 위키에서 `check.py`

방금 만든 위키에는 아직 아무것도 없습니다. `check.py`는 그 사실과 다음에 할 명령을 `FAIL` 한 줄로 알리고 종료 코드 `1`로 끝납니다. 소스가 없는 위키는 통과하지 않습니다. 허락이 필요하면 어느 명령이든 종료 코드 `4`로 끝나고, 사람이 실행할 `gye trust --kb <폴더>` 한 줄을 보여 줍니다.

### 허락을 기다리는 폴더

명령이 허락 때문에 거절되면 그 폴더를 이 컴퓨터에 적어 둡니다. 사람이 터미널에서 `gye trust`만 실행하면 적힌 폴더를 하나씩 읽고 하나씩 묻습니다. 한꺼번에 허락하는 답은 없습니다. 허락했거나 없어진 폴더는 목록에서 빠집니다. AI 세션에서는 무엇이 기다리는지 볼 수만 있습니다(`gye doctor`).

### `ingest.py`와 `update.py`의 종료 코드

스크립트에서 두 명령을 부를 때 씁니다. 0이 아니면 무엇이 문제였는지 출력에 나옵니다.

| 코드 | 뜻 | 저장된 문단 |
|---|---|---|
| `0` | 끝까지 했습니다. | 새로 읽은 대로 |
| `1` | 받지 않은 글, 개인정보 때문에 저장하지 않은 문서, 읽지 못한 파일이 있거나, 명령이 실패했습니다. | 저장하지 않은 문서와 읽지 못한 파일의 문단은 전 그대로 둡니다. |
| `4` | 소스를 가져오지 못했습니다. 폴더가 없거나, 비었거나, 열 권한이 없을 때도 그렇습니다. | 그 소스의 문단은 전 그대로 |
| `5` | 전에 글이 있던 소스에 이제 글이 하나도 없습니다. | `ingest.py`는 그대로 두고, `update.py`는 뺍니다. |

- 5는 폴더에 파일이 있고 그 파일을 모두 읽었을 때만 나옵니다. 읽지 못한 파일이나, 내용이 아직 이 컴퓨터에 없는 파일(Git LFS 포인터, iCloud에만 있는 파일)이 있고 다른 파일에도 글이 없으면, 비운 것으로 보지 않고 그 소스의 문단을 모두 둡니다. 다른 파일에 글이 있으면 읽지 못한 파일의 문단만 두고, 비운 파일의 문단은 뺍니다.
- 여러 경우가 겹치면 5, 4, 1 순서로 앞의 것이 나옵니다. `update.py`의 5는 문단을 빼는 그때 한 번만 나오기 때문입니다. 4는 다시 실행해도 나옵니다.
- 4로 끝나면 까닭을 stderr에 정해진 한 줄로 적습니다. 스크립트는 이 줄로 다음 할 일을 고릅니다.
  - `exit 4: source_not_read`: 소스의 폴더나 서버를 읽지 못했습니다. 디스크, 권한, 네트워크를 확인하고 다시 실행합니다.
  - `exit 4: not_trusted`: 아직 믿는다고 하지 않은 폴더입니다. 사람이 터미널에서 `scripts/trust.py`를 실행해야 합니다.
- KB에서 뺀 문단도 KB 저장소의 지난 커밋에는 남습니다. 거기에 비밀번호가 있었다면 비밀번호를 바꾸세요. 형식을 옮겨도 전에 커밋한 글은 이력에 남습니다. 궁예위키는 이력을 고치지 않습니다.

### 낡은 근거를 AI가 고치게 하기 (`update --repair`)

```bash
uv run scripts/update.py --repair claude --kb <위키 폴더>                    # 이번 한 번
uv run scripts/update.py --repair-auto on --repair claude --kb <위키 폴더>   # 켜기. 사람이 터미널에서
uv run scripts/update.py --repair-auto off --kb <위키 폴더>                  # 끄기. 사람이 터미널에서
uv run scripts/update.py --repair-auto list                                  # 켜 둔 위키 보기
```

- 기본은 꺼져 있습니다. 켠 설정은 이 컴퓨터의 설정 폴더(`auto-repair.toml`)에만 있고 Git에 올라가지 않습니다.
- `on`과 `off`는 사람이 터미널에서만 됩니다. AI 세션에서는 종료 코드 `4`로 거절합니다.
- `update`가 끝난 뒤 원본이 바뀌어 낡은 근거, 채울 수 있는 지도의 빈 곳, 일상어를 기다리는 낱말이 남아 있으면 `claude -p`를 한 번 실행합니다. 남은 것이 없거나, 소스를 가져오지 못했거나, 소스의 글이 다 없어졌으면 실행하지 않습니다.
- 띄운 Claude에게 허락하는 것은 위키와 이 컴퓨터의 원본 폴더 읽기, `review`, `record`, `map`, `words`, `promote`, `build`, `cache prune`, `check` 명령입니다. `delete`는 목록에 없습니다. 300초가 지나면 멈춥니다.
- 모델은 중간급을 쓰며 `--repair-model <모델>`로 바꿉니다.
- 끝나면 `[repair]` 줄이 낡은 근거, 빈 곳, 낱말의 전후 수를 알려 줍니다. 나머지가 끝까지 됐는데 고치기가 실패하거나 아무것도 줄지 않으면 `update`는 `0`이 아닌 코드로 끝납니다.
- `update --repair`는 지금은 Claude Code만 되며 낡은 근거·빈 곳 수정에 쓰입니다. 이와 별도로 `keyword-chooser.toml`에 `use = "jev"` 또는 `auto_cli = "codex" | "agy"`를 설정해 두면 `--repair` 없이도 `gye update`가 끝나며 읽기 전용 키워드 분류·독립 검토를 자동으로 이어 갑니다. 이때 자식 AI CLI에는 최소 환경변수 허용목록만 전달해 관련 없는 비밀 환경변수를 넘기지 않습니다([선택형 키워드 분류기 (Jev)](#선택형-키워드-분류기-jev)).

## 같은 것은 한 번만 등록하기

`add_source.py`는 이 위키의 다른 소스가 이미 읽는 파일을 읽는 등록을 거절하고, 그 소스의 이름을 알려 줍니다. 안쪽·바깥쪽 폴더, 링크, worktree, 대소문자만 다른 경로도 같은 것으로 봅니다. 코드와 문서처럼 읽는 파일이 겹치지 않으면 같은 폴더를 따로 등록할 수 있습니다.

이미 겹쳐 있는 위키는 `check.py`가 `C24_read_once` 경고로 알려 줍니다. 저절로 지우지 않습니다. 하나를 빼려면 `uv run scripts/add_source.py <이름> --remove --kb <위키>`로 빠지는 것을 먼저 보고 `--apply`를 붙입니다. 사람이나 AI가 적었거나 검토한 행이 그 소스에만 기대면 빼지 않고 행을 알려 줍니다.

## 이름이 키처럼 보이는 파일

`.env*`, `*.pem`, `*.key`, `id_rsa*`, `id_ed25519*`, `.netrc`, `.npmrc` 같은 파일은 어떤 경우에도 열지 않습니다. 이름에 `secret`이나 `credential`이 든 설정·데이터·문서 파일(`.yaml`, `.json`, `.txt`, `.csv`, `.md`, `.docx`, `.xlsx`, `.pdf` 등)도 이름만 보고 열지 않습니다.

그중 **마크다운**(`.md`, `.markdown`)만은 사람이 소스 하나씩 열어 줄 수 있습니다. `update.py`가 이런 파일을 건너뛸 때 걸린 규칙과 파일 목록을 알려 줍니다. 열기 전에 그 파일들을 먼저 읽어 보고, `kb.toml`에 소스 이름과 까닭을 적습니다.

```toml
[[open_by_name]]
source = "handbook"
reason = "어디에 보관하는지만 적은 문서. 읽어 보았음"
```

까닭이 비어 있으면 허락으로 치지 않습니다. AI 도구가 이 줄을 고치려 하면 가드가 막습니다. 이 줄을 지우면 다음 `update.py`가 그 파일에서 저장했던 것을 뺍니다.

열어 준 소스에서도 내용은 한 번 더 검사합니다. 값일 수 있는 것이 하나라도 있으면 그 문서는 저장하지 않고 줄 번호와 걸린 규칙만 알립니다. 다음이 있으면 막습니다.

- 모든 파일에서 찾는 값의 모양(토큰, 개인 키, 주소에 든 비밀번호 등)
- 비밀번호·키·토큰·계정 같은 말 뒤에 콜론, 등호, 화살표, 줄표, 표의 칸, 조사와 함께 무언가 오는 줄
- 글자에 숫자나 기호가 섞인 낱말, 여섯 자리 이상의 수, 긴 16진수(커밋 번호는 앞에 `commit`이나 `커밋`을 적으면 지나갑니다)
- 코드 블록, HTML 표, 낱말 하나만 있는 줄
- 비밀번호 같은 말 뒤에 `is`, `was`, `set to`, `will be`, `은/는/이/가`가 오고 낱말 하나로 절이 끝나는 줄 (`The password was rotated.`처럼 값이 없는 문장도 걸립니다)

**이 검사는 글로 풀어 쓴 비밀번호를 다 찾지 못합니다.** 기호나 `is` 같은 말이 없는 문장(`Use sunshine to log in`)이나 절이 이어지는 문장(`The password is sunshine for now`)에 쓴 평범한 낱말은 알아보지 못합니다. 그래서 사람이 파일을 읽어 본 소스만 열어 줍니다.

교훈 파일과 저장한 웹 페이지는 전처럼 이름만으로 막고 열어 줄 수 없습니다. AI 도구가 그 파일을 직접 여는 것도 전처럼 가드가 막습니다.

## 개인정보가 든 문서

`ingest.py`, `update.py`, `sync.py`는 글을 저장하기 전에 이메일 주소, 휴대전화 번호, 주민등록번호를 찾습니다. 하나라도 있는 문서는 저장하지 않고 파일 이름과 줄 번호를 알려 준 뒤 종료코드 `1`로 끝납니다. 값은 출력하지 않습니다. 그 문서에서 전에 저장한 문단은 그대로 두고, 다른 문서는 저장합니다.

- 이름과 집 주소는 찾지 못합니다. 코드 파일은 보지 않습니다.
- `example.com`처럼 예시에 쓰라고 정해 둔 주소와 저장소 주소의 `git@호스트`는 개인정보로 보지 않습니다.
- 값이 모두 그 문서의 저장된 문단에 이미 있으면 그대로 다시 저장합니다. 새 값이 생기면 저장하지 않습니다.
- `update.py`는 저장하지 않은 문서를 읽지 못한 파일과 같이 셉니다. 나머지는 끝까지 하고, 다음에 실행하면 그 문서를 다시 읽습니다.
- `sync.py`는 출력의 `not_stored`에도 소스, 문서, 종류를 적습니다.
- `check.py`는 저장된 문단에 든 개인정보를 `NOTE` 줄로 알려 줍니다. 실패로 치지 않습니다.
- 기록한 뒤 바뀐 문서 원본이나 새 판에 허용되지 않은 새 개인정보가 들어 있으면 `answer.py`(`4b. 바뀐 원본`, `--place`), `query.py`(`--include-stale`, `Source`, `Drift`), `review.py changed`, `refresh.py`, `update.py`, 로컬 캐시가 현재 원문과 새 판 인용을 비우고 파일 이름·줄 번호·종류만 알려 주며, 자동 재고정(`moved`)도 멈춥니다.

더 찾을 것과 저장해도 되는 문서는 `kb.toml`에 적습니다. `reason`은 비워 둘 수 없습니다.

```toml
[personal_data]
patterns = { member_no = "M-[0-9]{8}" }

[[personal_data.allowed]]
source = "handbook"
document = "contacts.md"
reason = "공개한 연락처 페이지"
```

## 처음 여는 폴더와 받은 KB

KB를 열면 그 KB의 소스와 KB 저장소에 적힌 원격 주소로 접속합니다. 받은 KB라면 그 주소도 남이 정한 것입니다. 폴더마다 처음 접속하기 전에 서버 이름을 `NOTE first contact with ...`로 알려 줍니다. 접속을 막지는 않습니다.

KB에 이 컴퓨터에서 아직 허락하지 않은 것이 있으면, 원격에 접속하기 전에 종료코드 `4`로 멈추고 무엇이 필요한지 한 번에 모두 알려 줍니다. 터미널 창에서 아래 명령을 직접 실행하면 하나씩 보여 주고 허락할지 묻습니다. git 설정은 이름과 값을 모두 보여 주고, 프로그램을 실행할 수 있는 것을 먼저 보여 줍니다. 프로그램을 실행할 수 있는 설정은 비밀번호가 들어 있어도 가리지 않으니, 이 화면을 남에게 보여 주지 마세요. 다른 설정은 비밀번호가 들었을 수 있으면 값을 통째로 가리고 직접 보는 방법을 알려 줍니다. 다른 명령의 메시지에는 설정 값이 나오지 않습니다. 설정이 100개를 넘거나, 하나가 1000자를 넘거나, 모두 합쳐 2만 자를 넘으면 허락할지 묻지 않고 직접 볼 파일을 알려 줍니다.

```bash
uv run scripts/trust.py --kb <KB 폴더>          # 짧게: gye trust --kb <KB 폴더>
uv run scripts/trust.py --list                  # 이 컴퓨터에서 허락한 폴더 보기
uv run scripts/trust.py --remove <폴더>         # 그 폴더에 허락한 것을 모두 거두기
uv run scripts/trust.py --kb A/kb --also B/kb C/kb   # 폴더를 옮긴 뒤 여러 KB를 한 번에. 필요한 것을 번호와 함께 모두 보여 주고, 입력한 번호만 허락 (all 은 화면에 보인 것 전부)
uv run scripts/trust.py --remove-missing        # 허락한 폴더 중 지금 없는 것을 보여 주고, 한 번 물은 뒤 빼기
```

허락한 것만 `~/.config/gungye-wiki/trusted-folders.txt`에 그때그때 한 줄씩 적힙니다. 하나씩 묻는 화면에서는 `y`가 허락이고, 번호 화면(`--also`)에서는 번호나 `all`이 허락입니다. 번호 화면의 `y`는 아무것도 허락하지 않습니다. 읽을 수 없는 입력(한글 입력기 상태에서 친 글자 등)은 답으로 치지 않고 다시 묻습니다. 너무 많거나 길어서 묻지 않는 화면에는 직접 넣을 줄이 나옵니다. 다른 사용자가 고칠 수 있는 목록은 믿지 않습니다. 단, Windows에서는 이것을 검사하지 않으며, 설정 폴더의 권한이 목록을 지킵니다. 묻지 않고 허락하는 명령줄 옵션은 없습니다. 터미널이 아닌 곳에서는 아무것도 바꾸지 않고 종료코드 `4`로 끝나며, 에이전트가 이 명령을 실행하면 가드 훅이 막습니다. 다만 이것은 실수를 막는 문턱이지 벽이 아닙니다. 셸을 쓸 수 있는 에이전트는 터미널을 흉내 낼 수 있습니다.

묻는 것은 다섯 가지입니다.

- **`git was not started`, 설정 이름이 나올 때**: 그 폴더의 git 설정에 `git clone`이 만들지 않는 항목이 있어 git을 켜지 않았습니다. 남에게 받은 폴더라면 원격에서 직접 clone 해서 쓰세요. 배포 키나 로그인 도구처럼 본인이나 쓰는 도구가 넣은 설정일 때만 허락하세요.
- **`git was not started`, `is a folder on this computer`가 나올 때**: 원격 주소가 서버가 아니라 내 컴퓨터의 폴더입니다. 서버에도 있는 프로젝트라면 그 폴더에서 `git remote set-url <원격 이름> <서버 주소>`를 실행합니다. 일부러 폴더에서 clone 했다면 허락하면 됩니다.
- **`names places outside its own repository`**: KB가 자기 저장소 밖의 폴더를 소스나 팩으로 가리킵니다. 받은 KB라면 어떤 폴더인지 먼저 확인하세요. 읽은 내용은 KB에 복사됩니다. 링크를 거친 폴더라면 실제 폴더를 보여 줍니다. `add_source.py`로 직접 등록한 폴더는 그 컴퓨터에서 다시 묻지 않습니다.
- **`is a link that leads out of the knowledge base`**: KB 안의 `dumps`, `snapshots`, `.state`, `kb.db`가 KB 밖을 가리키는 링크입니다. 허락하면 프로그램이 그곳을 읽고 씁니다. 직접 만든 링크일 때만 허락하세요.
- **`an unfinished write waits in`**: KB의 `.state/dumps-journal`에 끝나지 않은 쓰기가 남아 있습니다. 허락하면 이 내용이 `dumps`의 파일을 바꿉니다. 이 컴퓨터에서 명령이 중간에 끊겼다면 허락하세요. 받은 KB라서 어디서 온 것인지 모르겠다면 허락하지 말고 그 폴더를 지우세요. `dumps`는 그대로 남습니다. 다만 메시지에 `A part of it is in the dumps already`가 있으면 일부 파일이 이미 바뀐 것입니다. 이때 폴더를 지우면 나머지가 사라져 행을 되살리지 못할 수 있습니다. 내 명령이 끊긴 것이면 먼저 허락해 쓰기를 끝내고, 모르는 것이면 믿을 수 있는 사본과 `dumps`를 비교한 뒤에 지우세요. KB의 `dumps`가 git에 있고 git 이력에 `.state`가 한 번도 없었다면 묻지 않고 마저 씁니다. 그래서 `.git` 폴더까지 든 압축 파일로 받은 KB는 구별하지 못합니다. 그런 KB는 열기 전에 `.state` 폴더를 지우거나, 원격에서 직접 clone 해서 쓰세요.

`git tracks files in ... .state`라고 나오면 허락할 것이 아니라 고칠 것입니다. `.state`는 컴퓨터마다 따로 만드는 폴더인데 git에 올라가 있으면, 저장소를 준 사람이 `dumps`에 없는 내용이나 가져온 시각을 끼워 넣을 수 있습니다. 메시지에 나온 `git rm -r --cached` 명령을 실행하면 파일은 남고 git에서만 빠집니다. 그다음 `.gitignore`에 `.state/`를 적고 커밋한 뒤 `fetch.py`를 실행하세요. `.state` 안에 KB 밖을 가리키는 링크가 있어도 멈춥니다. 그 링크를 지우면 됩니다.

**GitHub Actions에서 쓸 때**: `actions/checkout`은 로그인을 그 폴더의 git 설정에 남기므로 궁예위키가 종료코드 `4`로 멈춥니다. checkout 단계의 `with:`에 `persist-credentials: false`를 넣으세요. 공개 저장소는 이것으로 됩니다. `check.py`가 KB의 git 이력까지 보게 하려면 `fetch-depth: 0`도 넣으세요. 비공개 저장소라면 그다음 단계에서 로그인을 러너의 전역 설정에 넣습니다.

```yaml
- run: git config --global http.https://github.com/.extraheader "AUTHORIZATION: basic $(printf 'x-access-token:%s' "$TOKEN" | base64 | tr -d '\n')"
  env:
    TOKEN: ${{ github.token }}   # 다른 비공개 저장소도 읽으려면 그 저장소를 읽을 수 있는 토큰
```

이 방법은 로그인을 요구하는 시험용 서버로 확인했습니다. GitHub의 비공개 저장소로는 시험하지 않았습니다. 전역 설정은 작업이 끝난 뒤에도 남으니, 직접 운영하는 러너에서는 마지막에 지우세요.

폴더마다 한 번이면 됩니다. KB나 소스 폴더를 옮기거나 허락한 설정을 바꾸면 다시 묻습니다. 저장소의 `.lfsconfig`에 적힌 주소는 원격에서 받아 봐야 알 수 있어 이 명령이 묻지 않습니다. 그때는 경고에 나온 줄을 직접 붙여 넣습니다.

막아 둔 것은 알려진 방법들입니다. 폴더의 git 설정이 프로그램을 실행하는 것, KB나 저장소에 적힌 값이 git 옵션이 되는 것, 링크를 따라 폴더 밖을 읽거나 쓰는 것, KB의 임시 파일이 다른 파일을 덮어쓰는 것입니다. 모르는 사람이 준 KB를 아무렇게나 열어도 된다는 뜻은 아닙니다. 같은 폴더에 똑같은 설정을 다시 넣으면 다시 묻지 않으니, 허락한 폴더의 내용을 남이 바꿀 수 있는지도 살펴보세요.

### 시험용 KB를 따로 두기

시험 삼아 KB를 만들 때는 첫 명령 전에 설정과 캐시를 둘 폴더를 따로 정합니다. 그러면 허락한 폴더와 KB 목록이 내 설정에 섞이지 않습니다. `<시험 폴더>`에는 새 폴더의 전체 경로를 씁니다.

```bash
export GUNGYE_WIKI_CONFIG_DIR="<시험 폴더>/settings" GUNGYE_WIKI_CACHE_DIR="<시험 폴더>/cache"
```

그 터미널 창에서만 적용됩니다. 다 쓴 뒤에는 시험 폴더를 지우면 됩니다.

## 어느 KB인지 정하기

`--kb`에는 폴더나, 내 컴퓨터의 KB 목록(`peers.py list`)에 있는 이름을 씁니다. 이름으로 쓰면 어느 폴더에서든 같은 KB를 가리킵니다.

```bash
uv run scripts/ask.py --kb shop "환불 가능 기간은 어디서 검사해?"   # 짧게: gye ask --kb shop "..."
uv run scripts/gye.py default shop          # 질문할 때 KB를 적지 않으면 shop에 묻기
uv run scripts/gye.py default shop --here   # 지금 있는 폴더와 그 아래에서만
uv run scripts/gye.py default               # 목록과 지금의 기본 KB 보기
uv run scripts/gye.py default --none        # 기본 KB 없애기
uv run scripts/gye.py --version             # 지금 실행되는 궁예위키의 버전과 종류
```

- `/`나 `\`가 들어 있거나 `.`, `~`로 시작하면 폴더로, `@shop`은 언제나 이름으로 읽습니다. 같은 이름의 폴더와 KB가 둘 다 있으면 멈추고 `./shop`과 `@shop` 중에 고르라고 알려 줍니다.
- KB를 적지 않은 질문은 지금 폴더(git 저장소라면 그 저장소의 맨 위까지)의 KB, 그 폴더에 정해 둔 KB, 기본 KB 순서로 찾습니다. `ask.py`는 첫 줄에 어느 KB가 왜 답했는지, 마지막 줄에 궁예위키의 버전을 적습니다. `--json`을 붙이면 두 줄은 표준 오류로 나옵니다.
- **KB에 쓰는 명령은 기본 KB를 쓰지 않습니다.** `--kb`를 적거나 `kb` 폴더가 있는 곳에서 실행해야 하고, 아니면 종료코드 2로 끝납니다.
- KB 폴더를 옮겼다면 `peers.py add <새 폴더>`를 다시 실행하세요. 목록에 없는 이름으로는 KB를 열지 않습니다. 이름은 누구나 똑같이 지을 수 있기 때문입니다. 대신 이 컴퓨터에서 본 적이 있으면 어느 폴더에서 봤는지 알려 줍니다.

### 이 컴퓨터에서 본 KB

명령을 실행하면 그 KB의 폴더, id, 이름과 공개 여부를 적어 두고, 하루에 한 번 그 저장소 바로 옆 폴더들에도 KB가 있는지 봅니다. 홈 폴더 바로 아래는 보지 않습니다.

```bash
uv run scripts/peers.py list --copies        # 본 KB를 모두 보기: 폴더, 커밋, 마지막으로 적은 때
uv run scripts/peers.py find ~/work          # 이 폴더에서 KB 찾기 (다섯 단계 아래까지)
uv run scripts/peers.py find                 # 허락한 폴더에서 다시 찾기
uv run scripts/peers.py find --stop ~/work   # 이 폴더는 이제 찾지 않기
```

- `find`는 폴더마다 한 번 묻습니다. 터미널에서 `y`로 답하면, 다음부터는 이름으로 KB를 찾지 못했을 때 그 폴더를 저절로 다시 봅니다(한 시간에 한 번까지, 3초 안에서). 허락한 적이 없는 폴더는 찾지 않습니다.
- 본 것은 알려 주기만 합니다. 이름으로 쓰려면 `peers.py add <폴더>`로 직접 목록에 넣으세요. 다른 KB의 내용이 섞이지 않게 막는 검사도 목록만 봅니다.
- 기록은 `~/.cache/gungye-wiki/seen/`에 있고 지워도 됩니다. `kb.toml`에 `cache = "null"`이라고 적은 KB와 임시 폴더의 KB는 적지 않습니다.

## KB의 이름과 공개 여부

KB마다 `kb.toml`의 `[kb]`에 자기 정보를 적습니다. 새로 만드는 KB에는 `id`가 저절로 들어갑니다. 이름과 공개 여부는 추측하지 않으니 직접 적습니다.

```bash
uv run scripts/peers.py name --name shop --visibility private --kb <dir>   # 이 KB가 누구인지 적기
uv run scripts/peers.py add <dir>      # 내 컴퓨터의 KB 목록에 넣기
uv run scripts/peers.py list           # 목록 보기 (읽을 수 있는지와 항목 수도 나옴)
uv run scripts/peers.py remove shop    # 목록에서 빼기 (KB는 그대로 두고, 기본 위키였으면 그 설정도 지움)
```

- `id`: 프로그램이 만드는 값입니다. 고치지 않습니다. `init.py --force`로 비워도 그대로이지만, 그때 이름이나 공개 여부를 바꾸면 다른 KB로 보고 새로 만듭니다. `id`를 두고 바꾸려면 `peers.py name`을 씁니다.
- `name`: 영어 소문자, 숫자, `-`만 씁니다.
- `visibility`: `private` 또는 `public`입니다. 적지 않으면 다른 KB는 이 KB를 `private`으로 봅니다.

목록은 `~/.config/gungye-wiki/knowledge-bases.toml`에 있고 KB에는 들어가지 않습니다. `--trust`는 나나 우리 팀이 쓰는 KB에만 붙입니다. 같은 이름의 KB라도 다른 폴더로 바뀌면 다시 붙여야 합니다.

공개 여부를 `public`으로 적으려면 터미널에서 직접 실행해 `y`로 답해야 합니다. 터미널이 아니면 바꾸지 않고 종료코드 `4`로 끝납니다. AI 에이전트는 이 답을 대신하지 못합니다.

### 공개 저장소에 올라가지 않게 막기

KB가 든 커밋을 공개 저장소로 `git push` 하면, 그 KB에 `visibility = "public"`이라고 적혀 있지 않은 한 push가 멈춥니다. 확인은 KB 저장소의 `pre-push` 훅이 합니다. `init.py`가 넣고, 훅이 없는 컴퓨터에는 `update.py`가 넣습니다.

**기본은 켜짐이고, 원하면 끌 수 있습니다.** `--off`를 터미널에서 직접 실행해 `y`로 답하면 그 KB의 저장소에서 꺼지고, `--all`을 붙이면 이 컴퓨터의 모든 KB에서 꺼집니다. 끈 사람의 이 컴퓨터에서만 꺼지고, 다른 팀원에게는 그대로 켜져 있습니다. 답은 KB가 아니라 내 설정 폴더(`~/.config/gungye-wiki/push-check.txt`)에 남으므로, 남에게 받은 KB가 내 확인을 끌 수도 없습니다. 끈 것은 다시 켤 때까지 그대로이고 `init.py`와 `update.py`가 되돌리지 않습니다. 저장소 하나에서 끈 것은 그 자리에 있던 KB에만 해당합니다. 같은 폴더에 다른 KB를 새로 받으면 다시 확인합니다. 꺼 둔 저장소에 나중에 들어온 KB에도 꺼진 채로 적용되고, 그 사실을 한 번 알려 줍니다.

```bash
uv run scripts/push_check.py --status --kb <dir>       # 켜져 있는지, 왜 그런지 보기
uv run scripts/push_check.py --off --kb <dir>          # 이 KB의 저장소에서 끄기
uv run scripts/push_check.py --off --all               # 이 컴퓨터의 모든 KB에서 끄기
uv run scripts/push_check.py --on --kb <dir>           # 다시 켜기, 없는 훅 넣기 (모두 다시 켜려면 --all)
uv run scripts/push_check.py --not-public <주소>       # 공개 저장소가 아니라고 답하기
```

끄기, 꺼 둔 것을 다시 켜기, `--not-public`은 사람이 터미널에서만 할 수 있습니다.

- **어떻게 아나:** 저장소 주소로 로그인 없이 한 번 물어봅니다. 저장소가 보이면 공개이고, 로그인하라고 하거나 없다고 하면 공개가 아닙니다. ssh 주소는 웹 주소를 짐작해 묻기 때문에, 로그인하라고 할 때만 공개가 아니라고 봅니다. 나머지는 알아내지 못한 것입니다. 비밀번호나 토큰은 보내지 않습니다. push 하는 커밋에 공개라고 적지 않은 KB가 있을 때만 묻고, 내 컴퓨터의 폴더로 push 할 때는 묻지 않습니다.
- **옮겨 적은 글을 알려 줍니다:** KB가 든 push가 서버로 진행될 때, 이 컴퓨터에 있는 그 KB를 보고 두 가지를 말합니다. SQL 파일에 글째 남은 문단이 소스별로 몇 개인지(빼는 명령은 `migrate.py --format`), 원문을 그대로 옮겨 적은 행과 위키 페이지가 몇 개인지(어느 것인지는 `check.py`)입니다. 알려 주기만 하고 push는 막지 않습니다. `--status --kb`로도 볼 수 있습니다.
- **알아내지 못하면 멈춥니다.** 5초 안에 답이 없거나 git 서버의 답이 아닐 때입니다. 공개 저장소가 아닌 것을 알면 `--not-public`으로 한 번 답하세요. 답은 그 주소에 대해서만 내 설정 폴더에 남습니다. 답한 뒤에도 공개로 확인되면 멈춥니다.
- **무엇이 올라가는지 보지 못하면 멈춥니다.** 저장소의 git 설정을 아직 허락하지 않았을 때가 그렇습니다. 메시지에 나온 `trust.py` 명령을 터미널에서 직접 실행해 답한 뒤 다시 push 하세요.
- **확인 프로그램이 없으면 push는 그대로 갑니다.** uv가 없거나, 궁예위키 폴더를 옮겼거나, 프로그램이 시작되지 못했을 때입니다. `궁예위키 WARN`으로 알려 주니 그때는 직접 확인하세요.
- **직접 수정한 훅은 유지합니다.** 0.10.1부터 `gye update`는 0.9.5가 설치한 그대로의 푸시 검사 훅을 교체하고, 외부 훅에서 기존 검사 파일을 호출하는 연결을 유지합니다. 다른 `pre-push` 훅이나 `core.hooksPath`를 쓰면 연결 줄과 이 컴퓨터의 검사 보조 파일이 모두 있어야 공개 푸시를 막습니다. `gye check`와 `gye doctor`가 빠진 것을 알려 줍니다. [수동 연결과 확인 방법](guide/update.md#0102에서-직접-편집한-푸시-훅-연결)을 참고하세요.
- **git-lfs를 나중에 쓰기 시작하면** 우리 훅이 먼저 있어서 git-lfs가 자기 훅을 넣지 못할 수 있습니다. `--off`로 끄고 `git lfs install`을 실행한 뒤 `--on`으로 켜면, git-lfs의 훅에 넣을 한 줄을 보여 줍니다. git-lfs로 직접 시험해 보지는 못했습니다.
- **알고도 이번 한 번만 올리려면** `git push --no-verify`를 직접 실행합니다. AI 에이전트가 실행하면 가드 훅이 막습니다.

이 확인이 막지 못하는 경우:

- 훅이 없는 clone에서 하는 push. 새로 받은 clone에는 `update.py`를 한 번 실행하기 전까지 훅이 없습니다.
- 서비스의 웹 화면이나 다른 프로그램으로 올린 파일, GitHub Actions 같은 자동 작업의 push
- 올린 뒤에 공개로 바꾼 저장소. `update.py`를 실행하면 경고하지만, 이미 올라간 것은 되돌리지 못합니다.
- 이력에만 남은 KB. push 하는 가지의 마지막 상태만 보므로, 전에 지운 KB가 이력에 있어도 모릅니다. `public`이라고 적은 KB의 이력에 비공개였던 때의 내용이 있어도 알려 주지 않습니다.
- 웹과 ssh의 주소가 다른 서버. 짐작한 웹 주소가 로그인하라고 답하면, 실제로는 공개 저장소여도 지나갑니다.
- 회사 안에서만 열리는 서버. 로그인 없이 보이면 공개 저장소로 보고 멈춥니다.

### 비공개 KB의 내용이 다른 KB에 적히지 않게 막기

KB는 저장소에 올라가므로 한 번 적은 이름은 되돌릴 수 없습니다. 그래서 `visibility`를 `private`으로 적지 않은 KB에는 아래 두 가지를 적을 수 없습니다. 막힌 행은 쓰지 않고, 무엇이 어느 KB의 내용인지 보여 준 뒤 종료코드 `1`로 끝납니다.

- **다른 KB를 가리키는 행**: 상대 KB가 `public`이라고 적혀 있고, 내 목록에 있는 그 KB도 그렇게 말할 때만 적습니다.
- **비공개 KB의 내용이 든 글**: 사람이나 AI가 쓴 행을 내 목록의 KB와 비교합니다. 행에 붙인 근거의 모든 칸과 `design_unit.py`로 저장하는 글도 비교합니다. 상대 KB의 `id`, 노드 id, 폴더가 든 파일 경로, 커밋, 소스 저장소의 주소, 12자 이상인 이름이 그대로 들어 있으면 막습니다. 이 KB가 자기 소스에서 이미 아는 말은 막지 않습니다.

비공개 KB를 복사해 공개용으로 만들 때는 원래 KB를 목록에 남겨 두세요. `id`가 같아도 두 KB의 공개 여부가 서로 다르게 적혀 있으면 비교합니다. 둘 다 적지 않았거나 똑같이 적었다면 한 KB를 두 번 받은 것과 구별할 수 없어 비교하지 않습니다. 복사한 뒤에는 `peers.py name`으로 공개 여부부터 적으세요.

`check.py`의 `C18_other_kbs`는 이미 적힌 행과 git 이력까지 봅니다. 거기에 걸리는 행은 어떻게 들어왔든 `answer.py`와 `query.py`에도 나오지 않고, 답은 몇 개를 뺐는지만 말합니다. 목록의 KB를 읽지 못하면 비교하지 못한 행은 그대로 나오고, 답이 읽지 못한 KB의 수를 말합니다. 비교에 쓸 이름과 말은 저장해 둔 답(`~/.cache/gungye-wiki/views/`) 옆의 `~/.cache/gungye-wiki/others/`에 본인만 읽을 수 있게 두며, 지워도 됩니다. 어느 한쪽 `kb.toml`에 `cache = "null"`이 있으면 두지 않습니다.

막힌 까닭이 `cannot be compared`이면 목록의 KB를 읽지 못한 것입니다. 메시지에 나온 폴더를 되살리거나 `peers.py remove <이름>`으로 목록에서 빼세요. 도구가 소스에서 읽어 쓰는 행은 그동안에도 그대로 써집니다.

**비밀이 아닌데 막혔다면**: `PaymentService`나 `src/index.ts`처럼 흔한 이름도 비공개 KB에 똑같이 있으면 막힙니다. 이름을 그대로 쓰지 말고 하는 일을 풀어 쓰세요. 예를 들어 "`PaymentService`가 카드를 확인한다" 대신 "결제를 맡은 코드가 카드를 확인한다"라고 씁니다. 이 KB의 소스에도 있는 이름이면 `extract.py`나 `ingest.py`로 그 소스를 먼저 읽게 하세요. 그 뒤로는 막지 않습니다.

비교하는 시간은 목록에 있는 비공개 KB의 크기에 따라 늘어납니다. 노드 10만 개인 KB 하나를 읽는 데 바쁜 컴퓨터에서 10초쯤 걸렸습니다.

이 검사가 찾지 못하는 것도 있습니다.

- 비공개 KB가 목록에 없는 컴퓨터에서는 글을 비교하지 못합니다. CI와 다른 팀원의 컴퓨터가 보통 그렇습니다. C18은 이때 `text NOT compared`라고 말합니다.
- `parseJsonRequest`나 `src/utils/http.py`처럼 프로그래밍에서만 쓰는 낱말로 된 이름과 경로는 비교하지 않습니다.
- 비공개 KB의 이름(`name`)은 비교하지 않습니다. 흔한 낱말일 때가 많아서입니다.
- Confluence, Jira, Figma에서 도구가 받아 온 글은 비교하지 않습니다. 소스에서 온 글이기 때문입니다. `design_unit.py`로 저장하는 글은 저장할 때만 비교합니다. 저장된 뒤에는 도구가 받아 온 글과 구별되지 않아서, 목록이 없는 컴퓨터에서 저장한 글은 나중에도 찾지 못합니다.
- 다른 말로 바꿔 쓴 내용, 12자보다 짧은 이름, 폴더 없이 적은 파일 이름은 찾지 못합니다.
- 같은 이름을 다르게 표기하면 찾지 못합니다. `approve_refund_now`를 `approveRefundNow`, `approve-refund-now`, `approve refund now`로 쓰거나, 끝에 복수형 `s`를 붙이거나, 경로의 `/`를 `%2F`로 쓴 경우입니다.
- 비공개 KB의 이름이 이 KB의 소스에도 나오면 아는 말로 봅니다.
- git 이력에서는 다른 KB의 이름과 `id`만 찾고, 지금 KB가 있는 폴더의 이력만 봅니다. 일부만 받은 저장소(shallow clone)에서는 `WARN`과 함께 이력을 보지 못했다고 말합니다.
- `private`이나 `public`을 잘못 적어도 알아채지 못합니다.

### 다른 KB의 항목과 잇기

내 KB의 항목에서 다른 KB의 항목으로 연결을 답니다. 연결은 내 KB에만 저장하고 상대 KB는 읽기만 합니다. 상대 KB가 `peers.py list`에 있어야 합니다.

```bash
uv run scripts/link.py find shop 환불                                # 상대 KB에서 항목 찾기
uv run scripts/link.py add rule.refund_policy shop rule.refund_api --kb kb   # 연결 달기
uv run scripts/link.py list --kb kb                                  # 연결마다 지금 상태 보기
uv run scripts/link.py scan shop --kb kb                             # 같은 키로 이어질 항목 찾기(미리 보기)
uv run scripts/link.py remove rule.refund_policy shop rule.refund_api --reason "합쳐짐" --kb kb
```

- 두 항목이 같은 것을 말하면 `add`에 `--rel same_as`를 붙입니다. 붙이지 않으면 `refers_to`(가리킴)입니다.
- 답에는 연결된 항목의 이름과 상태가 함께 나옵니다. 상태는 `same`(그대로), `changed`(바뀜), `gone`(없어짐), `unchecked`(확인하지 못함)입니다. 상대 KB가 내 컴퓨터에 없으면 `unchecked`입니다. 목록에 없는 복사본만 있을 때도 `unchecked`이고, 그 복사본의 내용이 같은지만 알려 줍니다.
- 상대 KB의 이름이 나중에 바뀌어도 연결은 그대로입니다. 답과 목록에 `shop (now store)`처럼 두 이름이 함께 나옵니다.
- 이름이 같은 다른 KB를 이으려 하면 `add`가 거절합니다. `--as shop-two`처럼 내 KB에서 부를 이름을 따로 정해 주세요.
- 상대 KB의 저장소 주소도 함께 저장합니다. 팀원이 어디서 받을지 알 수 있게 하려는 것입니다. 사용자 이름, 비밀번호, 토큰은 빼고 저장하며 내 컴퓨터의 폴더는 저장하지 않습니다. 주소를 찾지 못했다고 나오면 `--address https://git.example.org/team/wiki`로 알려 주세요. 기본 브랜치가 아니면 `--branch`도 붙입니다.
- 상대 항목이 바뀌거나 없어지면 `check.py`의 `C20_links`가 실패합니다. 내용을 확인한 뒤 `add`를 다시 실행하면 지금 내용으로 맞춰집니다.
- 상대 KB가 항목 ID를 새로 바꾸면 상태가 `unchecked`로 나오고 새 ID를 알려 줍니다. 내용을 확인한 뒤 새 ID로 `add`를 실행하고 옛 연결은 `remove`로 지우세요.
- 상대 항목의 근거 원본까지 비교하는 것은 내 컴퓨터에 그 원본이 있고, 상대 KB를 믿는다고 정했을 때(`peers.py add <폴더> --trust`)뿐입니다. 그 밖에는 항목의 글이 그대로인지만 확인하며, 답에 그렇게 적힙니다.
- `scan`은 Jira 티켓, 위키 페이지, Figma 화면을 번호로 비교합니다. 같은 사이트의 같은 번호를 양쪽에서 한 항목씩만 갖고 있을 때만 잇습니다. 이름이 같다는 이유로는 잇지 않습니다. 먼저 보여 주기만 하고, `--apply`를 붙이면 저장합니다.
- `scan`이 저장한 연결은 검토를 통과해야 쓸 수 있습니다. 그전에는 답에 "아직 검토 전"이라고 나옵니다.
- 같은 번호를 가진 항목이 여럿이거나 어느 사이트의 번호인지 알 수 없으면 잇지 않고 `gap`으로 보여 줍니다. 맞는 짝을 알면 `add`에 `--rel same_as`를 붙여 직접 이어 주세요.
- 맞는 짝이 없으면 `uv run scripts/link.py none shop PAY-12 --reason "다른 항목" --kb kb`로 답합니다. 같은 질문은 다시 나오지 않고, 그 번호를 가진 새 항목이 생기면 새로 묻습니다.
- 두 사이트에 같은 번호가 있어서 나온 질문에 `none`으로 답하면 두 사이트를 서로 다른 시스템으로 봅니다. 답을 거두려면 `--reason` 대신 `--ask-again`을 붙입니다.
- `scan`을 다시 실행하면 아직 검토하지 않은 자기 연결만 고치거나 지웁니다. 사람이 달거나 지운 연결과 검토한 연결은 건드리지 않습니다.
- 지운 연결은 다른 행처럼 `restore.py`로 되살립니다. 그래서 상대 항목의 이름과 상대 KB의 이름은 내 KB에 남아 있습니다. 완전히 빼려면 `remove`가 알려 주는 `delete.py --purge` 명령을 실행하세요. 그 뒤에는 같은 연결을 다시 달 수 없고, 이미 커밋한 git 이력에는 남습니다.

## 많은 문단을 나눠 읽기

답에는 가장 잘 맞는 문단과 적어 둔 사실 몇 개만 나옵니다. 질문의 낱말이 든 것이 스무 개를 넘으면 답의 끝에 모두 몇 개이고 몇 개가 빠졌는지 적혀 있습니다. 어떤 것을 빠짐없이 알고 싶을 때 같은 명령에 `--in-parts`를 붙이면 질문의 낱말이 든 문단과 사실을 모두 뽑아 조각으로 나눕니다. 사실은 이름, 내용, 상태가 들어가고 관계는 들어가지 않습니다. AI 도구에서는 `ask` 스킬이 이 순서를 알아서 합니다.

```bash
# 문단과 사실이 몇 개이고 조각이 몇 개인지
uv run scripts/answer.py --in-parts "질문"
# 조각 하나를 보기. ID는 위의 명령이 알려 줍니다
uv run scripts/answer.py --in-parts --of ID --part 1 "질문"
# 조각마다 파일 하나로 받기. 명령을 실행하지 못하는 AI에게 읽힐 때 씁니다
uv run scripts/answer.py --in-parts --as-files "질문"
# 읽은 표시를 모아 확인하고, 고른 것을 근거와 함께 보기
uv run scripts/answer.py --in-parts --of ID --read "1: k2f p9a+" --read "2: m4c" "질문"
```

- 문단과 사실마다 `[k2f]` 같은 표시가 붙습니다. 읽는 쪽은 조각에 있는 표시를 모두 돌려주고, 질문에 맞는 것의 표시 뒤에 `+`를 붙입니다. 돌아오지 않은 표시가 있으면 그 조각은 읽지 못한 것으로 나오고 종료코드는 1입니다.
- 표시는 글이 읽는 쪽에 전해졌다는 것만 보여 줍니다. 잘 판단했는지는 보여 주지 않으므로, 고른 것은 다시 읽고 인용하세요.
- 질문의 낱말이 하나도 없는 문단과 사실은 읽지 않습니다. 한 소스나 기간의 것을 모두 읽으려면 `--every-passage`에 `--source`나 `--updated-since`를 함께 붙입니다.
- 원본이 바뀐 것은 넣지 않고 몇 개인지 알려 줍니다. 반박된 사실과 지운 사실도 넣지 않습니다. 읽는 동안 지식 베이스가 바뀌면 처음부터 다시 합니다.
- 조각은 저장하지 않고 부를 때마다 다시 만듭니다. `--as-files`를 붙였을 때만 지식 베이스의 `.state/reading/`에 파일로 씁니다. 이 컴퓨터의 사용자만 읽을 수 있고 git에 올라가지 않습니다. `--read`로 표시를 돌려주면 지웁니다. 끝내지 않은 것은 여섯 시간이 지난 뒤 다음 질문을 할 때 지웁니다.
- `ask` 스킬은 조각 파일을 `kb-part-reader`에 맡깁니다. 남이 쓴 글을 읽는 도우미라서 파일을 읽는 도구만 있고 명령을 실행하지 못합니다. Codex에는 파일만 읽는 도구가 따로 없어서, 거기서는 명령을 실행하는 도구가 남아 있습니다.

**답의 길이와 원본 찾아보기**

- 답에는 가장 잘 맞는 20행만 나옵니다. 뺀 행은 개수로 알리고, 같은 명령에 `--all-rows`를 붙이면 모두 나옵니다. 물은 이름의 관계(1a)는 줄이지 않습니다.
- 가장 잘 맞는 5행과 그 발췌가 먼저 나오고, 다음 행들은 5a에 따로 나옵니다. 긴 출력을 자르는 도구에서도 확실한 것이 남습니다. 다른 행들의 관계는 5건까지만 적습니다.
- `--kb`를 여러 번 쓰거나 `--every-kb`를 쓰면 여러 위키에 차례로 묻습니다. 위키 하나라도 답하면 종료 코드는 0이고, 답하지 못한 위키는 답과 경고에 이름이 나옵니다. JSON은 `kbs`(위키마다 `status`, `result`, `reason`), `complete`, `answers`를 담습니다. `result`가 `incomplete`이면 찾은 것이 없지만 답하지 못한 위키가 있다는 뜻입니다. `--max-bytes`가 작으면 발췌 대신 행마다 한 줄씩 나옵니다. 위키의 이름과 답하지 못한 이유는 줄이지 않으므로 위키가 많으면 한도를 넘을 수 있습니다.
- `--max-bytes 3800`을 붙이면 답이 그 바이트 수를 넘지 않습니다. 긴 출력을 자르거나 바꿔 버리는 도구에서 씁니다. 한글은 한 글자가 3바이트입니다. 가장 잘 맞는 행은 발췌와 함께, 다음 행들은 한 줄씩 나옵니다. 끝의 `[34, 8]`은 파일의 34째 줄부터 8줄에 그 행의 발췌가 있다는 뜻입니다. `[place]`는 발췌가 없으니 적힌 위치를 `--place`로 읽으라는 뜻입니다.
- 이때 전체 답은 지식 베이스의 `.state/reading/`에 파일로 쓰고, 어느 절이 몇 째 줄에 있는지 알려 줍니다. 이 컴퓨터의 사용자만 읽을 수 있고, 여섯 시간이 지난 뒤 다음 질문을 할 때 지웁니다.
- 질문에 꼭 맞는 행이 없거나, 가장 나은 행도 질문 낱말의 3분의 1까지만 가졌으면 답이 `발췌에 답이 없으면 원본을 찾아봐야 함 (look in the originals)`이라고 알립니다. 어느 행에도 없는 낱말과 원본 폴더도 함께 나옵니다. 이때는 다른 행들의 관계를 적지 않고 발췌도 짧게 합니다.
- 발췌에 답이 있으면 그대로 답합니다. 없으면 `ask` 스킬이 `kb-finder`를 한 번 부릅니다. 이 도우미는 원본 폴더에서 파일을 찾고 읽기만 하며, 문장 대신 위치만 돌려줍니다. Codex에서는 명령을 실행하는 도구가 남아 있습니다.
- 위치를 `--place`로 넘기면 `answer.py`가 그 줄을 인쇄합니다. 한 번에 30곳, 한 곳에 60줄까지입니다.

```bash
uv run scripts/answer.py --kb kb --place 'code:src/lamp.py:12-30' --place 'docs:shed.md:4'
```

- 글은 답이 늘 읽는 상태, 곧 git 원본이면 올라간 커밋에서 가져옵니다. 이 컴퓨터의 폴더에만 있는 줄은 빼고 까닭을 적습니다. 열쇠나 암호로 보이는 값이 있는 곳도 뺍니다.
- 이렇게 찾은 곳은 AI가 찾았고 아무도 검토하지 않은 것이라 `미확인`으로 나옵니다. 지식 베이스에는 아무것도 쓰지 않습니다.
- 궁예위키는 AI 서비스를 부르지 않습니다.

### 후보 파일의 코드를 줄여 읽어 고르기 (pick.py)

"○○하는 일은 어디어디서 해?"처럼 여러 곳을 묻는 질문에서 사용자가 확인된 파일 목록을 원할 때 씁니다. `ask` 스킬이 읽기 전용 `SELECT` 파일 둘을 써서 실행합니다.

```bash
uv run scripts/pick.py --kb kb --sql one.sql --sql two.sql "질문"
uv run scripts/pick.py --kb kb --of ID --marks "1:3 2:0"
```

- `SELECT` 둘이 돌려준 후보 파일(양쪽에 모두 나온 파일 먼저, 최대 35개)을 모읍니다.
- `--place`와 같은 안전 막힘(비밀값처럼 보이는 값, 닫힌 파일 이름, 경로의 개인정보)을 적용하고, 통과한 코드만 import·빈 줄·지목되지 않은 긴 함수의 가운데를 줄여 `.state/reading/` 비공개 조각 파일로 써서 `kb-part-reader`에 넘깁니다.
- 읽은 AI가 `2` 또는 `3`으로 표시한 파일만 `[heuristic]`(검토하지 않은 AI의 읽기, 위키에 저장하지 않음)으로 출력하고, `--marks`를 받으면 조각 파일을 바로 지웁니다.

## 느릴 때 까닭 찾기

명령이 느리거나 이상할 때만 켜는 기록입니다. 평소에는 꺼져 있고 아무 파일도 만들지 않습니다.

```bash
# 이 명령 한 번만 기록하기
uv run scripts/answer.py --debug "질문"
# 다른 프로그램이나 AI가 부른 명령까지 모두 기록하기 (끌 때는 unset GUNGYE_WIKI_DEBUG)
export GUNGYE_WIKI_DEBUG=1
# 느린 순서로 보기
uv run scripts/show_times.py
```

- 명령마다 시작한 시각, 버전, 종료코드, 걸린 시간, CPU를 쓴 시간, 단계마다 걸린 시간을 한 줄로 적습니다. 걸린 시간이 긴데 CPU를 쓴 시간이 짧으면 계산한 것이 아니라 기다린 것입니다.
- 단계의 이름은 `choose`(지식 베이스 고르기), `load`(지식 베이스 열기), `originals`(원본을 최신으로 가져오기), `check`(원본이 바뀌었는지 보기), `read`(저장된 내용 읽기), `evidence`(근거 확인), `index`(색인 만들기), `search`(찾기), `answer`(답 만들기), `print`(출력), `clean`(임시 파일 지우기), `git`(git이 답하기를 기다리고 그 답을 읽기), `lock`(같은 지식 베이스를 쓰는 다른 명령을 기다리기), `turn`(같은 서버에 묻는 다른 명령을 기다리기)입니다. 어느 단계에도 들지 않는 시간은 `other`로 나옵니다.
- 질문, 원문, 항목의 내용, 경로, 저장소 주소, 오류의 글은 적지 않습니다. 질문은 길이만 적고, 지식 베이스는 `kb1`처럼 번호로 적습니다. 그래서 `show_times.py`가 보여 주는 줄은 이슈에 그대로 붙여도 됩니다.
- 기록은 이 컴퓨터의 `~/.cache/gungye-wiki/debug/`에만 있습니다. `GUNGYE_WIKI_CACHE_DIR`를 정했으면 그 폴더의 `debug/`입니다. 어디로 보내지 않고, 모두 4MB쯤을 넘으면 오래된 것부터 지웁니다. 폴더를 지워도 됩니다.
- 켜 둔 것을 잊으면 `doctor.py`가 알려 줍니다.

## 날짜로 찾기

`answer.py`와 `query.py`가 같은 옵션을 받습니다. 질문 없이 쓰면 조건에 맞는 행을 최근에 바뀐 것부터 보여 줍니다.

```bash
# 지난주에 위키에 적은 것
uv run scripts/answer.py --created-since last-week --created-until last-week
# 최근 7일 안에 바뀐 것
uv run scripts/answer.py --updated-since 7d
# 오늘까지 적은 것을 오래된 것부터
uv run scripts/answer.py --created-until today --sort created --asc
# 이번 달에 지운 것. 살아 있는 행은 나오지 않습니다.
uv run scripts/answer.py --deleted-since this-month
```

- 날짜는 `2026-12-01`, `2026-12`, `today`, `yesterday`, `7d`, `2w`, `3m`, `last-week`, `this-month`처럼 씁니다. 한 주는 월요일에 시작합니다.
- 문서의 문단은 `--created-since`로 위키에 넣은 날을, `--updated-since`로 원본이 마지막으로 바뀐 날을 비교합니다. 답에도 두 날짜가 따로 나옵니다. 넣은 날은 `sqldump-5`나 `sqldump-6` 형식의 위키에만 저장됩니다. 날짜를 모르는 문단은 `--include-unknown`을 붙이면 함께 보입니다.
- `--sort`만으로는 목록이 나오지 않습니다. 날짜나 종류 같은 조건을 하나 함께 주세요.
- 하루의 시작과 끝은 이 컴퓨터의 시간대를 따릅니다. 바꾸려면 `--tz Asia/Seoul`이나 `--tz +09:00`을 주거나 `kb.toml`의 `[kb]` 아래에 `timezone`을 적습니다. Windows에서는 `+09:00`처럼 시차로 쓰세요. UTC보다 늦은 곳은 `--tz=-10:00`처럼 `=`를 붙입니다.
- 지운 것 전체는 `--deleted`로 봅니다. 지운 것을 볼 때 함께 쓸 수 있는 옵션은 `--tz`, `--limit`, `--after`뿐입니다.

## 다른 프로그램과 주고받기

다른 프로그램이 목록을 받아 쓰려면 `--json`을 붙입니다. 모양은 `answer.py --format json`과 같고, 원본을 다시 확인하는 방식과 값을 가리는 방식도 같습니다.

```bash
uv run scripts/query.py --kb examples/town-library/kb --type article --limit 1 --json
```

| 읽을 값 | 뜻 |
|---|---|
| `facts[]` | 항목입니다. 질문 없이 조건만 준 목록에서는 `fields`에 그 항목의 필드 값이 담깁니다. 문서 문단에는 `fields`가 없습니다. |
| `facts[].evidence[].drift_status` | 근거 원본이 그대로인지 알려 줍니다. |
| `filter[0].matched` | 조건에 맞는 행의 전체 수입니다. |
| `filter[0].next` | 다음 쪽을 받을 때 `--after`에 주는 값입니다. 빈 문자열이면 마지막 쪽입니다. |

관계까지 받으려면 `--json`에 `--relations`를 함께 붙입니다. `relations[]`에 답의 항목마다 한 칸이 생기고, 그 안의 `groups[]`가 관계의 종류(`rel`)와 방향(`direction`: `in`, `out`, `both`)을 나눕니다. `groups[].items[]`는 상대 항목의 `id`와 근거의 자리(`place`)입니다. 빠진 관계는 `total`과 `shown`의 차이이고, 이유별 수가 `changed`, `gone`, `unchecked`, `refuted`에 담깁니다. 관계가 하나도 없으면 `relations`는 빈 목록입니다.

`--group-of`와 `--deleted` 목록은 `answer.py`가 내는 모양 그대로이며 `fields`가 없습니다. `--global`과 `--quick`에는 `--json`을 붙일 수 없습니다.

`doctor.py`는 함께 쓰는 프로그램 가운데 이 컴퓨터에 있는 것(skillshare, JAO, Ollama)과 무엇이 이어져 있는지 한 줄씩 알려 줍니다. 없는 프로그램은 줄이 없고 잘못으로 치지 않습니다.

## 함께 묶인 것 보기

`kb.toml`에서 묶음 알고리즘을 고르고 `group.py`나 `update.py`를 실행한 KB에서 됩니다. 고르는 방법은 [묶음 알고리즘 끼우기](grouper.md)에 있습니다. `answer.py`와 `query.py`가 같은 옵션을 받습니다.

```bash
# 이 항목과 함께 묶인 것 전체
uv run scripts/answer.py --group-of "fn.app/src/orders.py::read"
# 한 묶음에 든 행만, 근거와 함께. 질문이나 다른 조건과 같이 쓸 수 있습니다.
uv run scripts/answer.py --group orders "환불"
```

- 답에 나온 항목이 묶음에 들어 있으면 답 아래에 묶음을 셋까지 보여 줍니다. 묶음마다 아직 답에 나오지 않은 구성원을 다섯까지 적습니다.
- 묶음은 계산 결과이고 근거가 아닙니다. 묶음으로만 알게 된 항목을 인용하려면 그 항목을 다시 물어서 근거를 받으세요. `answer.py --validate-file --against`는 묶음이나 묶음으로만 나온 항목을 인용한 답을 거절합니다.
- 계산한 뒤에 내용이 바뀌었으면 묶음을 빼고 그 사실을 한 줄로 알려 줍니다. `uv run scripts/group.py`로 다시 계산하거나, `--include-stale`을 붙여 오래됐다는 표시와 함께 봅니다.
- `--group`에는 묶음의 `key`나 id를 적습니다. 이름이 하나뿐이면 이름도 됩니다.
- `--group-of`와 함께 쓸 수 있는 옵션은 `--limit`, `--after`, `--include-stale`뿐입니다.

## 단어 사전으로 빠르게 찾기

코드가 어디에 있는지 물을 때 먼저 씁니다. AI도 SQL도 계산된 묶음도 필요 없습니다.

```bash
uv run scripts/query.py --quick "환불은 어디서 처리해?"
```

- 위키의 단어 사전이 질문의 일상어를 코드의 낱말로 넓힙니다. 그 낱말이 든 항목과 사전이 가리키는 항목을 파일 단위로 보여 줍니다. 모두 인덱스로 찾습니다.
- 첫 줄 `[words]`는 사전이 더한 낱말입니다. 더한 것이 없으면 그렇다고 적습니다. 사전은 `build-terms` 스킬로 채웁니다.
- 둘째 줄 `[match]`는 질문의 낱말과 더한 낱말을 모은 전문 검색 식입니다. 아래 `--global-sql`의 SELECT에서 `node_fts MATCH` 뒤에 작은따옴표로 감싸 넣습니다. 낱말마다 큰따옴표로 묶여 있어 질문 속 글자가 연산자가 되지 않습니다.
- 목록은 근거가 아닙니다. 인용하려면 그 항목의 id로 다시 묻습니다.
- `[passages]`는 낱말이 든 문서 대목입니다. 문서, 제목, 낱말이 든 줄을 적습니다. 위 목록에 나온 문서는 빼고 세 개까지, 찾은 항목이 없으면 다섯 개까지 보여 줍니다. 인용하려면 `--quick` 없이 다시 묻습니다.
- 여러 곳을 묻는 질문이면 `--global --quick`으로 아래의 넓은 검색과 함께 씁니다. 두 검색이 찾은 곳을 번갈아 한 목록에 놓고, 어느 쪽이 찾았는지(`sql`, `group`, `words`) 적습니다. 넓은 검색이 답하지 못하면(묶음이 없거나 오래됨, SELECT 실패) 단어로 찾은 곳만 보여 주고, 까닭을 `[note]`로 알립니다.
- 함께 쓸 수 있는 옵션은 `--global`, `--global-words`, `--global-sql`(`--global`과 함께), `--limit`, `--include-stale`, 그리고 아래의 분야·제외 필터입니다.

### 분야·제외 필터 (`--category`, `--exclude-category`, `--exclude-source`)

`query.py`와 `answer.py`는 상위 분야와 소스 단위로 검색 범위를 좁히는 필터를 제공합니다. `--quick`, `--global`, 여러 위키 동시 검색(`--kb` 복수 지정 / `--every-kb`)에서도 그대로 동작합니다.

- `--category` (별칭 `--only`): 남길 분야를 쉼표로 나열합니다. 지원 값: `code`, `doc`, `db`, `design`, `ticket`, `decision`, `log`.
- `--exclude-category`: 뺄 분야를 쉼표로 나열합니다.
- `--exclude-source`: 뺄 소스 이름을 쉼표로 나열합니다.
- 여러 위키에 물을 때 지정한 분류가 없는 위키는 오류로 멈추지 않고 0건으로 건너뜁니다.

## 넓은 주제로 찾기

한 함수가 아니라 여러 파일에 걸친 주제를 물을 때 씁니다. 묶음이 저장된 KB에서 `query.py`로만 됩니다.

```bash
uv run scripts/query.py --global "환불은 어디어디서 다뤄?" \
  --global-words "refund,cancel,payment,window" --global-sql refund.sql
```

`refund.sql`:

```sql
SELECT n.id FROM node_fts JOIN node_fts_key k ON k.docid = node_fts.rowid JOIN node n ON n.id = k.id
WHERE node_fts MATCH '(refund* OR cancel*) AND (order OR payment)' ORDER BY bm25(node_fts) LIMIT 100
```

- `--global-sql`은 질문을 읽은 AI나 사람이 쓴 SELECT 하나를 담은 파일입니다. 셸이 SQL의 글자를 바꾸지 않도록 파일로 받습니다. 첫 열이 항목 id이고 좋은 것부터 나와야 합니다. 앞의 100행을 씁니다.
- 읽을 수 있는 것: `node(id, type, label, summary)`, `edge(src, rel, dst)`(`calls`, `contains`, `imports`), 전문 검색 `node_fts`(`node_fts_key(docid, id)`로 잇습니다).
- SELECT의 결과와 묶음에서 찾은 결과를 파일 단위로 합쳐 보여 줍니다. 줄마다 어느 쪽에서 나왔는지(`sql`, `group`) 적습니다. `--global-sql`이 없으면 묶음만 씁니다. 보통 검색은 쓰지 않습니다.
- SELECT는 조회용 임시 사본에서 읽기만 합니다. 쓰기, `ATTACH`, `PRAGMA`는 거절하고, 10초를 넘기면 멈춥니다. 결과 중 이 KB의 항목 id만 보여 줍니다.
- `--global-words`는 묶음에 보내는 영어 주제 낱말입니다. 없으면 질문의 낱말을 씁니다.
- 묶음은 찾는 길일 뿐이고 근거가 아닙니다. 인용하려면 그 항목의 id로 다시 물어서 근거를 받으세요.
- 함께 쓸 수 있는 옵션은 `--global-words`, `--global-sql`, `--limit`, `--include-stale`뿐입니다.
- SELECT가 실패하면 묶음만, 묶음이 없거나 오래됐으면 SELECT만 씁니다. 이때 첫 줄에 `[note]`로 어느 쪽만 썼는지와 이유를 알려 줍니다.
- 둘 다 쓸 수 없거나, 한쪽만 남았는데 찾은 것이 없으면 종료코드 2로 끝납니다. KB에 없다는 뜻이 아닙니다.
- 한국어 질문만 넣고 `--global-words`를 빼면 묶음은 영어 코드를 거의 찾지 못합니다. 어떤 묶음에도 들지 않은 함수도 묶음으로는 찾지 못합니다.

## 행을 지우고 되살리기

노드나 관계를 지우면 거기에 딸린 관계, 근거, 검토, 일상어도 함께 빠집니다. 지운 내용은 `dumps/deleted_row.sql`에 남아 있어서 되살릴 수 있습니다.

```bash
# 무엇이 함께 지워지는지 먼저 보여 줍니다. 아무것도 쓰지 않습니다.
uv run scripts/delete.py 'node:<id>' --reason "더는 쓰지 않는 기능"
# 실제로 지웁니다.
uv run scripts/delete.py 'node:<id>' --reason "더는 쓰지 않는 기능" --apply
# 지운 행을 최근 것부터 봅니다. 언제, 누가, 왜 지웠고 되살릴 수 있는지 나옵니다.
uv run scripts/delete.py --list
# 되살립니다. --apply를 빼면 미리 보기입니다.
uv run scripts/restore.py 'node:<id>' --apply
```

- 관계의 이름은 `edge:<출발>|<관계>|<도착>`입니다. 여러 개를 한 번에 적을 수 있습니다.
- 지운 행은 답과 검색에 나오지 않습니다. 지도를 다시 그려도 생기지 않습니다.
- 지운 함수가 있던 파일을 옮기면 새 자리에 다시 그려질 수 있습니다. 도구는 파일이 옮겨졌는지 알 수 없으므로 `looks like ..., which was deleted`라고 알려 주기만 합니다. 옮긴 것이 맞으면 `uv run scripts/migrate.py --ids --resolve-path '<소스>:<옛 경로>=<새 경로>' --apply`를 실행하세요. 삭제가 새 자리로 따라갑니다.
- 예전 글을 `--purge`로 없앤 뒤에, 그 사실을 모르던 다른 브랜치의 삭제나 되살리기가 합쳐지면 `check.py`의 C19가 실패합니다. 없앤 글이 돌아왔을 수 있다는 뜻입니다. 함께 나오는 명령을 차례로 실행하면 됩니다.
- 미리 보기가 `--apply would be refused`로 끝나면 그 뒤에 나온 옵션이나 명령을 먼저 따르세요.
- 두 사람이 같은 행을 따로 지우거나 되살렸다면 지우고 되살린 횟수가 많은 쪽이 남습니다. 미리 보기의 `note` 줄이 그 사실을 알려 줍니다.
- 되살린 행은 미확인(`heuristic`) 상태입니다. 예전에 통과한 검토는 세지 않고, 반박한 검토는 그대로 붙어 있습니다.
- 그사이 상대 행이나 소스가 없어져서 맞지 않는 관계는 되살아나지 않고, 이름과 이유가 나옵니다. 함께 되살려야 하는 행이 있으면 `add to the command:` 뒤에 알려 줍니다.
- 새 결정을 지워서 옛 결정이 다시 유효해지면 `--reinstates <옛 결정>`으로 확인해야 지워집니다.
- 두 사람이 따로 고친 KB를 합쳐도 지운 행이 슬그머니 돌아오지 않습니다. 지운 행을 다른 사람이 고쳤다면 `migrate.py --merge`가 두 내용을 보여 주고 사람이 고릅니다.
- 브랜치를 합치다가 git이 `dumps/`의 파일에서 멈추면 `uv run scripts/migrate.py --merge --kb <dir>`를 실행하세요. 세 상태(공통 조상, 지금 브랜치, 들어오는 브랜치)를 git에서 읽어 행마다 합치고, 두 검토와 두 근거를 모두 남깁니다. 사람만 정할 수 있는 행은 두 내용과 함께 나오니 `--take '<행>=ours'`나 `--take '<행>=theirs'`로 고릅니다. 고른 쪽의 행을 근거까지 통째로 가져오고, 검토는 두 쪽 것을 모두 남깁니다. 고른 답 때문에 빠지는 행은 쓰기 전에 이름을 보여 줍니다. `--apply`를 붙여야 파일을 쓰고, 그 전의 파일은 `.state/backup/`에 남깁니다. git이 멈춘 뒤에 사람이나 명령이 파일에 적은 행이 있으면 그 행의 이름을 보여 주고 아무것도 쓰지 않습니다. 이것은 git이 멈출 때 남긴 기록(`.git/AUTO_MERGE`)과 견주어 알아내므로 git 2.34 이상이 필요합니다. `git add`와 커밋은 직접 합니다. `git rebase`와 `cherry-pick` 중에는 쓸 수 없고, 두 브랜치의 형식이 같아야 합니다.
- GitHub 같은 서버의 합치기 단추가 `row_time.sql`, `deleted_row.sql`, `note.sql`, `review.sql`에서 멈추면 내 컴퓨터에서 `git merge`로 합친 뒤 `uv run scripts/update.py --kb <위키 폴더>`를 실행하세요. 어긋난 줄 순서를 바로잡습니다. 서버는 `dumps/.gitattributes`의 `merge=union`을 쓰지 않습니다. 웹 편집기에서 한쪽만 고르면 안 됩니다.
- 한 브랜치에서는 테이블이 여러 파일로 나뉘었고 다른 브랜치에서는 한 파일 그대로 고쳤다면, git이 `CONFLICT (modify/delete)`로 멈추고 두 가지가 함께 남습니다. 어느 쪽도 지우지 마세요. 한쪽에만 있는 행이 사라질 수 있습니다. 이때도 `migrate.py --merge`가 합칩니다.
- 지운 것을 되돌릴 때는 `git revert`가 아니라 `restore.py`를 씁니다.

내용까지 없애려면 지운 뒤에 `uv run scripts/delete.py --purge 'node:<id>' --apply`를 실행합니다. 그 행은 다시 되살릴 수 없습니다. 이미 되살린 행에 쓰면 행은 그대로 두고 예전에 지웠을 때의 글만 없앱니다. 이 컴퓨터의 검색 DB와 저장해 둔 답에서도 글을 지웁니다. 백업과 데이터베이스 복구본은 지우지 않고, 글이 남아 있을 수 있는 것의 위치와 날짜, 크기를 알려 줍니다. **git 이력과 이미 받아 간 복사본에는 글이 그대로 남습니다.** 이력에서까지 지우려면 모든 복사본의 이력을 다시 써야 하고, 궁예위키는 그 일을 하지 않습니다.

### 원본에서 지운 글이 이 컴퓨터에 남지 않게 하기

원본에서 비공개 글을 지웠다면 아래 명령으로 이 컴퓨터에 남은 옛 글을 지우고 확인합니다. 첫 명령은 무엇이 지워지는지만 보여 줍니다. **옛 글이 남지 않았다는 확인이 필요하면 `update.py`보다 먼저 실행하세요.** `update.py`가 옛 구절을 먼저 빼면 파일에서 찾을 낱말을 알 수 없습니다.

```bash
uv run scripts/clear_old_text.py --source <소스 이름> --kb <위키 폴더>
uv run scripts/clear_old_text.py --source <소스 이름> --kb <위키 폴더> --apply
```

- 원본에 없는 글을 위키의 행에서 빼고, 검색 DB를 새로 만들고, 저장해 둔 답과 캐시를 지웁니다. 그런 다음 모든 자리를 다시 읽습니다.
- 찾은 것이 없으면 종료 코드 0이고, 마지막 줄이 파일까지 찾아봤는지 알려 줍니다. 남았으면 1이고, `LEFT`로 시작하는 줄이 그 위치를 알려 줍니다. 글 자체는 출력하지 않습니다.
- 옛 글을 인용한 사실이나 파일이 위키에 있으면 그 자리를 알려 주고 아무것도 바꾸지 않습니다(종료 코드 1). 옛 구절을 먼저 빼면 무엇을 찾아야 할지 알 수 없기 때문입니다. 고치거나, `delete.py`로 지우고 `delete.py --purge`로 지운 기록의 글까지 없앤 뒤 다시 실행하세요. 그 전에는 `update.py`를 실행하지 마세요. 문서 행의 요약은 이 명령이 남은 글로 다시 만들지만, 파일을 통째로 지운 문서의 행은 직접 지워야 합니다. 그대로 두어도 되면 `--quotes-may-stay`를 붙입니다.
- 이미 `update.py`나 `ingest.py`가 옛 구절을 뺐다면 찾을 낱말이 없습니다. 이때는 행과 검색 DB만 비교하고 저장해 둔 사본을 비웁니다. 미리 보기의 첫 줄과 마지막 줄이 파일은 찾아보지 않았다고 알려 줍니다.
- 검토한 연결이 있는 글은 지우지 않고 남았다고 알려 줍니다. 먼저 지울 연결의 명령도 함께 나옵니다.
- 옮기기 전의 백업과 데이터베이스 복구본에는 예전 글이 들어 있습니다. 개수와 위치를 알려 주고, `--backups-too`를 붙일 때만 지웁니다. 지우면 되돌릴 수 없으므로 날짜와 크기를 보여 주고 터미널에 있는 사람에게 묻습니다. AI가 실행하면 아무것도 바꾸지 않고, 사람이 실행할 명령을 알려 줍니다(종료 코드 4).
- 0.8.3이 쓰던 캐시 파일도 비웁니다. 0.8.3을 함께 써도 되고, 그 버전이 필요한 것을 다시 채웁니다.
- 소스 폴더가 없거나 비었으면 아무것도 지우지 않고 종료 코드 4나 5로 알려 줍니다. 파일을 정말 모두 지웠다면 `--source-is-empty`를 붙입니다. 열 권한이 없는 폴더는 이 옵션을 붙여도 비었다고 보지 않습니다.
- git 이력과 실행 중인 명령이 거기서 잠시 꺼내 둔 파일, 다른 컴퓨터와 복제본, 다른 위키의 폴더, 손으로 만든 복사본, 디자인 이미지는 확인하지 않습니다.

## 테이블 구조와 바꿔 쓰기

저장하는 테이블은 모두 16개입니다. 처음 보는 분은 [README의 작은 그림](../README.md#어떻게-저장되나)부터 보세요.

- **원본은 SQL 텍스트 파일입니다.** 테이블마다 `dumps/<테이블>.sql` 파일이 하나씩 있습니다. 문단은 자리와 해시만 들어가고, 글은 각 컴퓨터가 원본에서 읽습니다. 8 MiB보다 큰 테이블은 `dumps/<테이블>/` 폴더에 여러 파일로 나뉩니다. 검색에 쓰는 SQLite 파일(`kb.db`)은 여기서 만들어 내며, 지워도 `build.py`로 다시 만듭니다. 새 버전의 첫 `build.py`와 `migrate.py --format`은 이 컴퓨터의 옛 `kb.db`에서 글을 이어받고(행의 해시와 같은 글만), 남은 것은 원본에서 읽습니다. `note`와 `deleted_row`는 텍스트 파일에만 있습니다. 새 KB의 형식은 `sqldump-6`입니다. 이 형식은 종류마다 다른 값, 근거와 문단의 위치와 원문 표시, 소스의 설정을 JSON 한 칸에 담지 않고 딸린 표의 파일에 나눠 적습니다. `row_time`과 딸린 표의 파일을 뺀 모든 줄의 마지막 값은 그 행만의 번호(`uid`)입니다. `sqldump-5`인 KB는 옮기지 않아도 읽고 씁니다. 이전 형식은 [한 번 옮깁니다](guide/update.md#이전-형식의-지식-베이스-옮기기).
- **실선**은 데이터베이스가 지키는 외래 키입니다. 선에 적힌 말은 그 열의 이름입니다.
- **점선**은 외래 키가 아닙니다. `row_key` 열에 `node:<id>`처럼 테이블 이름과 기본 키를 함께 적어 여러 테이블의 행을 가리킵니다. 있는 행을 가리키는지는 궁예위키가 검사합니다. `deleted_row`는 지워서 이제 없는 행을 가리킵니다.
- `PK`는 기본 키, `FK`는 외래 키입니다.
- 종류마다 다른 값, 근거와 문단의 위치와 원문 표시, 소스의 설정은 그림에 없는 딸린 표에 둡니다. 전에 있던 `attrs_json`, `locator_json`, `anchor_json`, `settings_json` 칸은 데이터베이스에 없습니다.

<!-- tables: written by tests/draw_tables.py -->

**사실과 근거**

```mermaid
erDiagram
  direction LR
  node ||--o{ edge : dst
  node ||--o{ edge : src
  source ||--o{ evidence : source
  any_row ||..o{ evidence : "근거를 댄다"
  node {
    text id PK "항목마다 하나뿐인 이름"
    text type "종류: 함수, 규칙 등"
    text label "사람이 읽는 이름"
    text summary "한 줄 설명"
    text origin "누가 적었나: 도구, AI, 사람"
    text confidence "얼마나 확인됐나"
  }
  edge {
    text src PK, FK "어느 항목에서"
    text rel PK "무슨 관계로"
    text dst PK, FK "어느 항목으로"
    text origin "누가 적었나: 도구, AI, 사람"
    text confidence "얼마나 확인됐나"
  }
  evidence {
    text row_key PK "어느 행인지"
    integer seq PK "그 행의 몇 번째 근거"
    text kind "근거의 종류"
    text source FK "어느 소스에서"
  }
  source {
    text name PK "소스 이름"
  }
  any_row["아무 행 하나"] {
    text row_key "테이블 이름과 기본 키"
  }
```

**원본과 글 조각**

```mermaid
erDiagram
  direction TB
  chunk |o--o{ chunk : parent_id
  source ||--o{ chunk : source
  node ||--o{ chunk_node : node_id
  chunk ||--o{ chunk_node : chunk_id
  source {
    text name PK "소스 이름"
    text kind "종류: 코드, 문서 등"
    text location "폴더나 주소"
    text main_branch "읽을 브랜치"
  }
  chunk {
    text chunk_id PK "조각마다 하나뿐인 번호"
    text source FK "어느 소스에서"
    text parent_id FK "더 큰 조각"
    text text "원문 그대로"
  }
  chunk_node {
    text chunk_id PK, FK "글 조각"
    text node_id PK, FK "그 조각이 말하는 항목"
    text origin "누가 적었나: 도구, AI, 사람"
    text confidence "얼마나 확인됐나"
  }
  node {
    text id PK "항목마다 하나뿐인 이름"
  }
```

**찾는 말**

```mermaid
erDiagram
  direction LR
  concept ||--o{ concept_rel : dst
  concept ||--o{ concept_rel : src
  concept ||--o{ term : concept
  concept ||--o{ node_concept : concept
  node ||--o{ node_concept : node_id
  concept {
    text key PK "낱말 묶음의 이름"
    text phrase "대표하는 말"
    text confidence "얼마나 확인됐나"
  }
  concept_rel {
    text src PK, FK "어느 묶음이"
    text rel PK "같은 말, 한 종류, 일부, 원인"
    text dst PK, FK "어느 묶음과"
    text evidence "출처를 짧게 적은 글, 비어 있기도 함"
    text confidence "얼마나 확인됐나"
  }
  term {
    text term PK "사람들이 쓰는 말"
    text concept PK, FK "어느 묶음의 말인가"
    text origin "누가 적었나: 도구, AI, 사람"
    text evidence "출처를 짧게 적은 글, 비어 있기도 함"
    text confidence "얼마나 확인됐나"
  }
  node_concept {
    text node_id PK, FK "항목"
    text concept PK, FK "그 항목을 찾는 낱말 묶음"
    text evidence "출처를 짧게 적은 글, 비어 있기도 함"
    text confidence "얼마나 확인됐나"
  }
  node {
    text id PK "항목마다 하나뿐인 이름"
  }
```

**검토와 시간**

```mermaid
erDiagram
  direction LR
  node ||--o{ former_name : node
  any_row ||..o{ review : "확인한다"
  any_row ||..o{ row_time : "때를 적는다"
  any_row ||..o{ deleted_row : "지운 것을 적는다"
  review {
    text row_key PK "어느 행인지"
    integer round PK "몇 번째 검토"
    text verdict "통과, 반박, 보류"
    text row_sha256 "검토할 때의 내용 해시"
    text reason "그렇게 본 까닭"
    text reviewer_checklist_version "쓴 점검표, 사람이면 person"
    text reviewed_at "검토한 때"
  }
  row_time {
    text row_key PK "어느 행인지"
    text created_at "처음 적은 때"
    text updated_at "마지막으로 바뀐 때"
    text said "그때 내용의 해시"
  }
  deleted_row {
    text row_key PK "어느 행인지"
    integer n PK "몇 번째인가: 홀수는 지움, 짝수는 되살림"
    text deleted_at "지운 때"
    text restored_at "되살린 때"
    text moved_at "합치기나 도구로 다시 빠진 때"
    text reason "지운 까닭"
    text purged_at "내용까지 없앤 때"
    text created_at "지우기 전의 만든 때"
    text updated_at "지우기 전의 바뀐 때"
    text moves "이미 반영한 이름 변경과 완전 삭제"
    text content "되살릴 내용"
  }
  former_name {
    text name PK "이름이 바뀌기 전의 이름"
    text node PK, FK "지금은 어느 항목인가"
  }
  node {
    text id PK "항목마다 하나뿐인 이름"
  }
  any_row["아무 행 하나"] {
    text row_key "테이블 이름과 기본 키"
  }
```

**그 밖의 기록**

```mermaid
erDiagram
  direction LR
  note {
    text kind PK "stale 하나뿐"
    text subject PK "근거로 쓴 원문: 소스와 해시"
    text reason "원본이 바뀌었다는 말"
    text noticed_at "처음 알아챈 때"
  }
  schema_migration {
    text version PK "변경 번호"
    text pack "어느 팩의 변경인가"
    text applied_at "적용한 때"
    text sha256 "변경 파일의 해시"
  }
```

| `row_key`가 있는 테이블 | 가리킬 수 있는 행 |
|---|---|
| `evidence` | `node`, `edge`, `chunk_node`, `concept`, `concept_rel`, `term`, `node_concept` |
| `review` | `node`, `edge`, `chunk_node`, `concept`, `concept_rel`, `term`, `node_concept` |
| `row_time` | `source`, `node`, `edge`, `chunk_node`, `concept`, `concept_rel`, `term`, `node_concept` |
| `deleted_row` | `node`, `edge` |

<!-- /tables -->

- 모든 기본값·규격은 [`kag.yaml`](../kag.yaml)(또는 `<kb_dir>/kag.yaml`)에서 수정할 수 있습니다.
- 도메인별 타입·관계·키워드 씨앗·검토 체크리스트는 `packs/<이름>/`에서 무코드로 커스터마이징합니다.
- 직접 만든 팩은 지식 베이스 옆에 두고 함께 커밋하세요. `uv run scripts/init.py --pack ../team-wiki/my-pack --kb ../team-wiki/kb`로 만들면 `kb.toml`에 `pack = "my-pack"`이라고 적힙니다. 저장소를 어디에 받아도 같은 팩을 찾습니다.
- `kb.toml`의 `pack`은 궁예위키 폴더, KB 폴더, KB를 담은 폴더, 명령을 실행한 폴더 순서로 찾습니다. 궁예위키에 이름이 같은 팩이 있으면 그쪽을 쓰므로, 직접 만든 팩에는 다른 이름을 붙이세요.

### 한 위키에 팩 여러 개 쓰기

코드가 담긴 위키에 티켓과 화면도 함께 담으려면 팩을 더합니다.

```bash
uv run scripts/pack.py add packs/jira-tickets --kb <dir>
uv run scripts/pack.py remove jira-tickets --kb <dir>
```

- 더하면 `kb.toml`이 `pack = ["packs/code-repo", "packs/jira-tickets"]`로 바뀝니다. 저장된 사실은 그대로입니다. 새 팩 때문에 확정된 사실을 다시 검토해야 하면 종류와 개수를 먼저 알려 주고 멈춥니다. 그래도 더하려면 `--apply`를 붙입니다.
- 두 팩의 타입은 역할(`role`)이 맞을 때 이어집니다. 예를 들어 티켓은 함수를 바꾸고(`changes`), 화면은 경로를 부릅니다(`requests`). 한 팩 안에서는 그 팩이 정한 짝만 받습니다.
- 두 팩이 같은 이름을 다르게 정하면 아무것도 쓰지 않고, 어느 팩이 무엇을 다르게 정했는지 알려 줍니다.
- 첫 팩 다음에 더하는 작은 팩은 `pack.toml`과 `types.toml`만 있어도 됩니다. 타입에 `role = "rule"`처럼 역할을 적으면 다른 팩의 타입과 이어집니다. id와 조건으로만 찾는 기록 타입은 `looked_up_by_fields = true`를 적습니다([적을 때 바로 이어 넣기](guide/link-when-writing.md)).
- 관계에도 값을 적을 수 있습니다. `types.toml`의 관계 아래에 `fields = { reason = "text?", since = "date?" }`처럼 선언합니다. 모두 비워 둘 수 있는 값이라 `?`를 붙입니다. 형식이 `sqldump-5`나 `sqldump-6`인 위키에서만 저장됩니다.
- 팩을 빼는 일은 그 팩이 필요한 사실이 하나라도 있으면 거절됩니다. 팩이 가져온 단어는 남습니다.
- 두 사람이 서로 다른 브랜치에서 팩을 하나씩 더했다면 합칠 때 `kb.toml`과 `dumps/`에서 충돌이 납니다. 먼저 `kb.toml`에 두 팩 이름을 모두 적고, `dumps/`는 손으로 고치지 말고 [안내서](guide/update.md#병합-버튼이-충돌이라고-할-때)대로 `migrate.py --merge`로 합치세요. 팩 이름 하나를 빠뜨리면 어느 팩이 빠졌는지 알려 줍니다. `pack.py add`로 다시 더하면 됩니다.

## 영향 보고서 렌더러 (`mark_diagram.py`, `mark_screen.py`)

- `uv run scripts/mark_diagram.py IMPACT.json OUT.html`은 통합 영향 JSON을 HTML 지도로 그립니다. 파일을 나눈 경우 `uv run scripts/mark_diagram.py architecture.json marks.json OUT.html`을 실행합니다. 기존 호출 형식인 `uv run scripts/mark_diagram.py architecture.json diagram.html marks.json OUT.html`도 받습니다. 이때 `diagram.html` 인자는 호환을 위해 받으며 출력은 `OUT.html`에 씁니다.
- `uv run scripts/mark_screen.py [--screen SCREEN] spec output`은 `screen.json` 또는 통합 영향 JSON으로 전후 화면 HTML을 만듭니다. 통합 JSON에서 특정 화면을 고를 때 `--screen`에 화면 ID를 줍니다.

[영향 보고서 JSON 형식](impact-report-format.md)

## 검토한 행 확정과 가져온 관계 분류

`uv run scripts/promote.py [row_key ...] [--all-passed] [--dry-run] [--kb KB]`는 행 키를 여러 개 받습니다. `--all-passed`는 최신 검토가 통과한 미확정 행을 대상으로 삼고, `--dry-run`은 확정 가능 여부와 거절 사유만 보여 줍니다.

`check`와 `review`는 가져온 관계를 읽기 전용으로 분류합니다. 도구가 같은 관계를 찾았는지(`same_as_tool`), 호출자가 다른지(`different_caller`), DB 그룹이 다른지(`different_db`), 도구 결과와 어긋나는지(`mismatch`), 근거 줄에 이름이 있는지(`named_on_line`), 코드에서 확인할 수 없는지(`not_visible`)를 표시합니다.

## Figma·Confluence·Jira 규격

모든 외부 출처 단위(`.unit.md`)는 **원본 링크(`origin_url`)가 필수**이며 `scripts/answer.py` 근거 명세표에 클릭 가능한 링크로 출력됩니다.

- **Figma 그룹 단위 규격**: `SECTION` / `FRAME` / `COMPONENT` / `COMPONENT_SET`만 허용, **`node-id=` 포함 `origin_url` 필수**, `<= 4096px`.
- **Confluence 페이지 규격**: 표준 섹션(`개요` · `결정 및 규칙` · `연관 코드·화면`), **`origin_url` 및 라벨 필수**, 리비전은 `connect.py confluence status`로 확인.
- **Jira 티켓 규격**: 표준 섹션(`배경 및 목적` · `요구사항 및 완료 조건` · `연관 코드·문서·화면`), **`/browse/<KEY>` `origin_url` 필수**, 상태/라벨 키워드 자동 추출.
- **서비스에 이미 있는 연결**: 가져올 때 방향이 있는 관계로 저장하고, 사본의 `link_<n>:` 줄을 근거로 답니다. 티켓 사이의 연결, 상위 페이지와 하위 페이지, 본문의 페이지 링크와 티켓 링크, Figma 프로토타입의 화면 이동이 여기에 듭니다. 나란히 놓였을 뿐인 화면은 잇지 않습니다. 상대를 가져오지 않았으면 이름만 두고 `아직 가져오지 않음`이라고 적습니다. 티켓으로 가는 링크는 위키에 `jira-tickets` 팩도 있어야 저장됩니다.
- **원본에서 지운 연결**: 그 연결이 적힌 사본을 다시 가져오면 빠집니다. 양쪽에 적히는 티켓 연결은 한쪽만 다시 가져오면 「한쪽에만 있는 연결」로 남고, 다른 쪽도 다시 가져와야 빠집니다. 페이지의 링크는 링크를 건 페이지에, 상위 페이지는 하위 페이지에 적히므로 그 페이지를 다시 가져오면 됩니다.
- **외부 캐시 전용 보관**: 바이너리 이미지는 `~/.cache/gungye-wiki/design-units/`(`0700`/`0600`)에만 저장하고, `.unit.md` 및 `export-bundle`/`import-dir`로 이식합니다.
- 상세 규격: [docs/conventions.md](conventions.md)

```bash
uv run scripts/design_unit.py save --kb kb --source ui-src --unit-id refund-modal \
  --title "환불 확인 모달" --unit-kind component --keywords "환불,모달" \
  --url "https://www.figma.com/design/<fileKey>/App?node-id=12-34" --image /tmp/modal.png --text "사유 선택 후 확인 활성화"
uv run scripts/connect.py confluence sync "https://docs.example.com/wiki/spaces/ENG/pages/1001" --kb kb --source wiki-src
uv run scripts/connect.py jira sync "https://jira.example.com/browse/PROJ-101" --kb kb --source jira-src
```

## 에이전트별 기본 모델

설정 파일은 [`agent-src/models.toml`](../agent-src/models.toml)입니다.

아래 표는 저장소를 clone 해서 쓸 때의 모델입니다. Claude Code에 플러그인으로 설치하면 `kb-reader`, `kb-part-reader`, `kb-finder`만 표와 같은 가벼운 모델을 쓰고, `kb-writer`와 `kb-reviewer`는 메인 대화의 모델을 씁니다. `kb-reader`의 모델은 이렇게 바꿉니다.

- **clone:** `agent-src/models.toml`의 `[claude]`에서 `reader_model`을 고치고 `uv run scripts/project.py`를 실행합니다.
- **Codex 계정 로그인:** OpenAI API 키 대신 ChatGPT 계정 로그인으로 Codex CLI를 쓸 때는 계정에서 지원하는 모델 이름이 다를 수 있으므로, `agent-src/models.toml`의 `[codex]` 항목을 바꾸거나 실행 시 `-m <모델>`로 지정합니다.
- **플러그인:** 환경 변수 `CLAUDE_CODE_SUBAGENT_MODEL`에 모델 이름을, `CLAUDE_CODE_SUBAGENT_MODEL_FORCE`에 `1`을 넣고 Claude Code를 다시 켭니다. 그러면 다른 플러그인의 것까지 모든 보조 에이전트가 그 모델을 씁니다. Claude Code 2.1.257 이상에서 됩니다.

| 역할 | Claude Code | Codex CLI | Antigravity (`agy`) | Gemini CLI | 로컬 무료 |
|---|---|---|---|---|---|
| 기본(리드) | `sonnet` | `gpt-5.4` | `Orchestrator (Neon)` / `flash` | `gemini-2.5-pro` | - |
| 읽기 (`kb-reader`, `kb-part-reader`, `kb-finder`) | **`haiku`** | `gpt-5.1-codex-mini` | `flash_lite` | `gemini-2.5-flash-lite` | **`ollama`** (`qwen2.5:3b`) |
| 쓰기 (`kb-writer`) | `haiku` | `gpt-5.1-codex-mini` | `flash` | `gemini-2.5-flash` | `ollama` |
| 독립 검토 (`kb-reviewer`) | `sonnet` | `gpt-5.4` | `pro` | `gemini-2.5-pro` | - |

## 선택형 키워드 분류기 (Jev)

궁예위키의 기본 원칙은 **Zero API Key**입니다. 색인, `query`, `answer`, 영향·`NULL` 추적, SHA-256 변경 감지, `check`, `log`는 모두 API 키 없이 로컬에서 실행됩니다.

다만 `gye words --kb <위키> --ask`로 일상어·식별자 단어를 위키 키워드에 매핑할 때, 규칙으로 확실히 묶이지 않는 남은 단어들을 AI 에이전트 토큰 대신 **저비용 외부 분류기(Jev, TypeSafe)**로 처리하고 싶다면 사용자가 직접 켤 수 있습니다. **기본값은 꺼짐**입니다.

### 설정 방법

1. 내 설정 폴더(`~/.config/gungye-wiki`, `GUNGYE_WIKI_CONFIG_DIR` 지정 시 그 폴더)에 `keyword-chooser.toml`을 권한 `0600`으로 만듭니다. 다른 사용자가 쓸 수 있는 권한이면 무시되며, AI 도구가 이 파일을 직접 수정하지 못하도록 가드가 보호합니다.

   ```toml
   use = "jev"
   # 선택: 읽기 전용 AI CLI 키워드 자동화 ("codex" 또는 "agy")
   # auto_cli = "codex"
   # auto_model = ""
   # 선택: 비공개 위키도 사용자 지정으로 허용 (기본값은 꺼짐)
   # allow_private = true
   # allow_kbs = ["my-notes"]
   # 선택: 공개·허용 설정보다 우선해 항상 제외할 이름·경로·소스 패턴
   # deny_kbs = ["*work-internal*"]
   ```

2. 환경 변수 `TYPESAFE_API_KEY`를 설정하고 실행합니다(키를 직접 export하지 않고 시크릿 보관소 등으로 주입하는 방식을 권장합니다).

   ```sh
   gye words --kb <위키> --ask
   ```

   출력 형식: `words: program <규칙 처리 수>, Jev <Jev 처리 수 또는 off>, left <남은 수>`. 규칙이 확실한 단어를 먼저 처리하고, 남은 단어만 Jev로 보내며, 처리하지 못한 단어는 열려 남아 `build-terms` 스킬로 이어집니다.

모델에 맡기기 전에 `gye words --jev`를 실행하면 전송할 수 있는 미분류 단어를 모두 Jev에 먼저 묻습니다. 한 묶음에는 최대 200개를 담습니다. 주제를 나타내지 않는다는 답(`SAYS_NOTHING`)과 그 밖의 답은 키워드 목록 해시를 기준으로 기억합니다. 같은 목록에서는 기억한 답을 재사용하고, `SAYS_NOTHING`으로 분류된 단어는 모델에도 보내지 않습니다.

별도 CA 인증서가 필요한 환경에서는 `keyword-chooser.toml`의 `ca_file`에 인증서 경로를 지정할 수 있습니다. 경로의 `~`는 홈 디렉터리로 펼칩니다. `ca_file`을 따로 지정하지 않을 때는 `SSL_CERT_FILE`도 사용할 수 있습니다. `gye doctor`는 Jev에 대한 TLS 핸드셰이크를 확인합니다.

### 보안·공개 범위 가드 (`gungye_wiki/adapters/chooser/jev.py`)

- **기본은 공개(`public`) 위키 전용:** `use = "jev"`만 적으면 `kb.toml`에 `visibility = "public"`이 적힌 위키에서만 작동하고 비공개(`private`) 위키는 차단됩니다. 사용자가 개인 비공개 위키에 쓰려면 `allow_private = true` 또는 `allow_kbs = ["<위키 이름>"]`으로 직접 opt-in합니다.
- **최우선 제외(`deny_kbs`):** `deny_kbs` 패턴에 위키 이름·ID·폴더 경로·소스 이름/경로가 일치하면 `visibility = "public"`·`allow_private`·`allow_kbs`와 상관없이 항상 차단됩니다.
- **잘못된 설정 fail-closed:** `allow_private`·`allow_kbs`·`deny_kbs` 형식이 잘못되면 아무것도 전송하지 않고 이유를 알립니다.
- **가드 보호:** `keyword-chooser.toml`은 AI 에이전트가 수정·삭제할 수 없는 사용자 보호 설정 파일 목록에 들어 있습니다.
- **최소 전송:** `https://api.typesafe.ai/v1/systemone`(모델 `jev-latest`, HTTPS 전용·리다이렉트 금지)에 **이름에서 뽑은 단어와 키워드 이름만** 보냅니다. 코드, 파일 경로, 행 ID, 본문 원문, 키·개인정보처럼 보이는 단어는 전송하지 않습니다.
- **타임아웃·실패 안전:** 요청당 10초, 전체 30초, 응답 최대 1 MiB 제한이 있으며 실패 시 오류 본문(헤더 포함 가능) 대신 종류만 표시하고 남은 단어는 그대로 둡니다.

### 읽기 전용 AI CLI 키워드 자동화 (`gye words --auto` · `gye update`)

`keyword-chooser.toml`에 `auto_cli = "codex"` 또는 `auto_cli = "agy"`(및 선택적 `auto_model`)를 설정하면, 대기 중인 낱말 분류·새 키워드 제안·독립 검토를 한 번에 자동 실행할 수 있습니다.

```sh
gye words --kb <위키> --auto
gye words --kb <위키> --auto --cli codex --model <모델>
```

- **`gye update` 자동 연결:** `use = "jev"` 또는 `auto_cli`가 설정되어 있으면 `gye update` 끝에 대기 중인 낱말이 남아 있을 때 별도 옵션 없이 자동으로 이어서 처리합니다.
- **공개·비공개 가드 동일 적용:** 기본값은 공개(`public`) 위키 전용이며, **명시적으로 `--cli`를 준 호출까지 포함해** 모든 호출에서 개인 비공개 위키는 `allow_private = true` 또는 `allow_kbs = ["<이름>"]`으로 직접 허용해야 합니다. `deny_kbs` 패턴은 모든 설정보다 우선해 차단합니다.
- **최소 환경변수·읽기 전용 격리:** 자식 AI CLI에는 최소 환경변수 허용목록(`PATH`, 로케일, 도구 홈/인증 등)만 전달해 관련 없는 비밀 환경변수가 새어 나가지 않게 차단합니다. 쓰기 권한을 여는 `--add-dir` 없이 읽기 전용 격리 실행(`codex`: `--sandbox read-only --skip-git-repo-check --ephemeral`, `agy`: `--sandbox`)만 사용합니다.
- **독립 검토 및 단일 트랜잭션:** 키워드·일상어 제안과 별도의 읽기 전용 호출로 독립 검토를 수행한 뒤, `gye words --judge`와 같은 단일 덤프 트랜잭션으로 판정과 승격을 적용합니다.

---

## KAG에서 가져온 것

출처는 [KAG 논문](https://arxiv.org/abs/2409.13731)입니다.

- **세 겹의 지식:** 검토를 통과한 사실, 아직 미확인인 사실, 원문 조각을 나눠 둡니다.
- **지식과 원문 잇기:** 사실에서 원문으로, 원문에서 사실로 바로 갑니다.
- **말 맞추기:** 뜻이 같은 다른 말을 등록해 두면 함께 찾습니다.
- **단계로 나눠 찾기:** 검색 순서를 정하면 프로그램이 그대로 실행하고, 부족하면 AI가 최대 3번 다시 계획합니다.

벡터 검색, 계획 전용 모델, 페이지랭크 방식의 순위 매기기는 가져오지 않았습니다.
