<img src="docs/assets/banner.svg" alt="누가 근거 없이 말하였는가?" width="100%">

# 궁예위키 · Gungye Wiki

> **한국어** | [English](docs/i18n/README.en.md) | [日本語](docs/i18n/README.ja.md) | [简体中文](docs/i18n/README.zh-CN.md) | [Español](docs/i18n/README.es.md) | [Deutsch](docs/i18n/README.de.md) · [문서 사이트](https://ko-itbuddy.github.io/gungye-wiki/)

> **누가 근거 없이 말하였는가?**

출처가 있는 사실만 증명하고, 근거 없는 짐작은 관심법 `heuristic` 배지로 격리하는 제로 환각 위키입니다.

AI 에이전트는 대화가 초기화되거나 요약될 때마다 어제 정한 결정을 잊고, 비슷한 이름을 추측으로 이어 틀린 답을 내며, 같은 실수로 밤새 토큰을 태웁니다. 사람이 관리하는 위키는 다음 날부터 낡고, 클라우드 AI 코드 위키에는 사내 비공개 저장소를 올리기 어렵습니다.

**궁예위키**는 **내 컴퓨터 안에서 정적 분석으로 여러 저장소의 코드·문서·티켓·화면·작업 일지를 하나로 잇고, 모든 답에 `파일:줄 번호·커밋 해시`를 걸어 주는 로컬 KAG(지식 증강 생성) 지식 베이스**입니다. 서버도, 벡터 DB도, 필수 API 키도 없습니다(선택형 저비용 Jev 분류기는 기본으로 공개 위키에서만 동작하며, 비공개 개인 위키는 사용자가 직접 허용하고 회사 위키는 `deny_kbs`로 최우선 차단할 수 있습니다). 확인되지 않은 말에는 반드시 `미확인`이라고 적습니다.

<!-- release-overview:start -->
## 근거를 확인하는 네 단계

1. **“누가 출처도 없이 사실 소리를 내었는가?”** `gye answer`는 확인된 사실에 파일·줄 번호·커밋을 붙입니다.
2. **“이 답변 속에는 마구니(환각·추측)가 가득 찼구나!”** 근거를 확인하지 못한 주장은 `heuristic` / `미확인`으로 구분합니다.
3. **“짐의 관심법(gye check)으로 보니 원본 코드는 이미 바뀌었구나!”** `gye check`는 근거가 가리키는 커밋 SHA와 현재 원본을 대조해 변경을 찾습니다.
4. **“네 주장을 네 스스로 사실이라 올리지 마라 — 독립 검증기 철퇴”** 독립 검증기가 원문으로 주장을 반박해 본 뒤 사실로 승격합니다.

## 0.10.0 전환과 CLI 설치

`anc`는 폐기됐습니다. 호환 shim은 제공하지 않습니다. 이제 `gye`를 쓰세요. `gye setup`은 `LEGACY_SHIM_MARK`로 확인한 `~/.local/bin/anc`(Windows는 `anc.cmd`)만 자동으로 지우고 다른 프로그램의 `anc`는 보존합니다. 예전 설정 폴더가 있고 새 폴더가 없으면 실제로 있는 설정 파일만 `~/.config/gungye-wiki/`로 복사하라고 안내합니다. 저장소는 `ko-itbuddy/gungye-wiki`, Python 패키지는 `gungye_wiki/`, 환경 변수는 `GUNGYE_WIKI_*`, CLI는 `gye`입니다. `kb.toml`, `kag.yaml`, `sqldump-6`는 그대로 호환됩니다.

0.9.5에서 올린 뒤에는 예전 `~/.config/anchorwiki/`와 `~/.local/share/anchorwiki/program/`이 남습니다. 두 설정 폴더에 이미 같은 이름의 파일이 있는지 먼저 확인하고, 새 폴더를 `install -d -m 700 ~/.config/gungye-wiki`로 만든 다음 예전 폴더에서 존재하는 파일만 복사하세요. 복사한 파일은 각각 `chmod 600`으로 보호합니다. 위키를 처음 검사하기 전에 `gye build --kb <이름 또는 경로>`를 한 번 실행하세요. `gye self uninstall` 기본 실행은 새 프로그램, `gye` 명령, AI 연동을 제거하지만 KB와 두 설정 폴더, 예전 프로그램 폴더는 남깁니다. 각 위키의 푸시 검사를 옮겨 확인할 때까지 예전 프로그램을 남겨 두세요. 설정과 작업 일지 연결을 확인하고, 필요한 언어 서버는 다시 설치하세요. 자세한 절차는 [설치 안내](docs/guide/install.md#0100-전환과-cli-설치)와 [업데이트 안내](docs/guide/update.md#095에서-0100으로-올리기)를 보세요.

아래 설치 명령 중 하나를 OS와 패키지 관리자에 맞춰 실행하세요.

npm은 PATH에 있는 `gye`를 먼저 실행합니다. `gye`가 없으면 uv를 설치해야 하며, npm은 `uvx`로 실행합니다.

```sh
uv tool install gungye-wiki
pipx install gungye-wiki
npm i -g gungye-wiki
npx gungye-wiki --version
brew install ko-itbuddy/tap/gungye-wiki
scoop bucket add gungye-wiki https://github.com/ko-itbuddy/scoop-bucket && scoop install gungye-wiki
```

WinGet 설치는 커뮤니티 카탈로그에 등록된 뒤 이용할 수 있습니다. 등록 진행 상황은 [#575](https://github.com/ko-itbuddy/gungye-wiki/issues/575)에서 확인하세요.

```sh
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh
```

```powershell
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex
```

## v0.10.0 변경 사항

- **1차 · 자료와 코드 읽기.** 여러 위치의 코드를 한 번에 읽고 Java Lombok, 반박된 인용 보기, 클론이 없는 코드 관계를 처리합니다. Lua/Luau(`luau-lsp`)와 Roblox 어댑터, `.hwp`·`.apkg` 문서, macOS 네이티브 Git을 지원합니다.
- **2차 · 저장과 지도.** 선택형 Rust 가속기 `gungye_wiki_rs`, Git에서 병합할 수 있는 압축 덤프 `sqldump-6`, `init --ci` 경량 검사, 오프라인·수동 동기화, `cache stats`·`cache prune`, `words --export`, 로컬 전용 커밋 경고(C8)를 추가했습니다. Roblox·Unity 6 어댑터, 대체된 결정과 가이드 우선 검색, 서버 템플릿 경로, 근거로 인정되는 주석 줄을 지원합니다.
- **3차 · 일부 원본을 읽을 수 없을 때.** `LazySourceCache`는 필요한 원본만 열고, 접근할 수 없는 원본을 표시하면서 확인 가능한 근거로 답합니다 (#567). `job`·`topic`, 브로커·미들웨어·SQL 루틴·ORM DDL 관계, `packs/marketing`과 `ops_facts`, 읽기 전용 Jira/Confluence MCP, Amplitude·Braze를 지원합니다 (#568, #135, #182).
- **3차 · 검색·협업·배포.** 그룹 검색어 (#51), 스킬과 교훈 충돌 감지, 워크플로 노드와 새 스킬 5개(공개 스킬 총 20개, #107, #570, #294, #342), context-pack 인계, 표준 JSON 페이지 나누기, `former_name`을 해석하는 `--after` 커서 (#105, #138), 동반 도구 SemVer 2.0.0 진단 (#130), 패키징·삭제 수정 (#96, #220), Rust 네이티브 검토 창 (#275)을 추가했습니다.
<!-- release-overview:end -->

## 60초 시작 — 자동 설치 · 업데이트 · 깔끔 삭제 (Claude Code · Codex · Antigravity)

한 줄 설치를 실행하면 `gye` CLI 설치와 동시에 내 컴퓨터에 초기화된 **Claude Code(`claude`), Codex CLI(`codex`), Antigravity(`agy`)**를 자동 감지해 **20개 스킬 · 5개 훅 · 서브에이전트 · 지시문**을 한 번에 설정합니다(Codex는 첫 설치 후 `/hooks` 1회 허용, 각 AI 도구 재시작).

```sh
# macOS · Linux 자동 설치 (CLI + Claude Code · Codex · Antigravity 플러그인·스킬·훅 자동 설정)
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh

# Windows (PowerShell) 자동 설치
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex

# 파서 패키지 1회 준비
gye install parsers --yes
```

설치 뒤에는 아래 세 명령으로 모든 AI 도구의 스킬·훅·플러그인을 한 번에 관리합니다.

```sh
gye self plugins --yes        # 설치된 AI 도구(claude·codex·agy) 플러그인·스킬·훅 자동 설치·동기화
gye self update               # CLI + 모든 AI 도구 플러그인·훅·위키 pre-push 훅을 한 번에 최신 버전으로 업데이트
gye self uninstall --dry-run  # 제거할 프로그램·플러그인·훅과 보존될 위키(KB)·일지·GitHub 자료 미리 보기 (--yes로 깔끔 제거)
```

설치 스크립트가 CLI만 설치하고 플러그인 설치·동기화를 건너뛰게 하려면 `GUNGYE_WIKI_SKIP_PLUGINS=1`을 설정한 뒤 설치 명령을 실행하세요. 나중에 동기화하려면 `gye self plugins --yes`를 실행합니다.

**AI에게 그대로 시키기 (복사해서 붙여 넣기)**

| 하고 싶은 일 | AI에게 보낼 문장 |
|---|---|
| **설치 · 자동 설정** | `macOS/Linux면 "curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh \| sh", Windows면 "irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 \| iex" 를 실행해 궁예위키와 내 AI 도구(Claude Code, Codex, Antigravity) 플러그인·스킬·훅을 자동 설정하고, "gye install parsers --yes" 와 "gye doctor --no-lsp" 결과를 알려줘.` |
| **업데이트** | `"gye self update" 와 "gye doctor --no-lsp" 를 실행해 궁예위키와 설치된 모든 AI 도구(Claude Code, Codex, Antigravity) 플러그인·스킬·훅을 최신 버전으로 맞추고 결과를 알려줘.` |
| **깔끔 삭제** | `먼저 "gye self uninstall --dry-run" 으로 제거될 프로그램·AI 플러그인·훅 목록과 그대로 보존되는 내 위키(KB)·작업 일지·GitHub 자료를 보여 주고, 확인하면 "gye self uninstall --yes" 로 깔끔하게 제거해줘.` |

<details>
<summary><b>플러그인만 수동으로 개별 설치할 때</b></summary>

```sh
# Claude Code
claude plugin marketplace add ko-itbuddy/gungye-wiki
claude plugin install gungye-wiki@gungye-wiki-marketplace

# Codex CLI
codex plugin marketplace add ko-itbuddy/gungye-wiki
codex plugin add gungye-wiki@gungye-wiki-marketplace

# Antigravity (agy) · Gemini CLI (압축을 푼 폴더 경로)
agy plugin install <폴더>
gemini extensions install <폴더>
```

</details>

자세한 설정과 주의점은 [설치 · 업데이트 · 삭제 가이드](docs/guide/install.md#ai-플러그인으로-설치하기)와 [스킬·훅·프롬프트 가이드](docs/guide/hooks-and-prompts.md)에 있습니다.

**두 가지 사용법**

| | 여는 방법 | 언제 쓰나 |
|---|---|---|
| 협업 세션 | `gye claude` / `gye codex` / `gye agy` | 위키를 만들고 고치고 검토할 때 |
| 플러그인 | 일하던 폴더에서 AI 도구를 평소처럼 실행 | 내 코드에서 일하다가 위키에 묻거나 적을 때 |

협업 세션은 [궁예위키 폴더에서 AI 도구 열기](docs/guide/open-ai.md)에서 설명합니다.

<details>
<summary><b>AI 없이 내장 쇼핑몰 예제로 5분 체험 · 실제 5단 출력 보기</b></summary>

```bash
git clone https://github.com/ko-itbuddy/gungye-wiki.git
cd gungye-wiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

`examples/shop`은 지어낸 쇼핑몰입니다. `answer.py`는 AI를 쓰지 않고 아래 다섯 부분으로 근거와 원문을 돌려줍니다(`…`는 긴 줄을 줄인 표시).

````text
## 1. 핵심 결과 (DB Query Summary)
…
- 조회 건수: 근거 사실 **16건**, 관계 경로 **20건**, …
…
## 2. 근거 명세표 (Provenance Table)
모든 행 · 2026-12-21 또는 그 이전부터 이 저장소에 있음 · …
…
| 신뢰도 | ID (타입) | 출처 (Repo/Space) | 위치 (파일:라인/조항/노드) | 원본 링크 | 버전·커밋 해시 | 요약 |
…
| `[confirmed:model]` | `fn.shop-code/refunds.py::check_refund_window` (function) | `shop-code` | `refunds.py:12-14` | - | `git:e50ad5b5f4f6 …` | Allow refunds only within 7 days after payment. … |
…
## 3. 관계 경로 (Cross-Repo / Graph Edges)
…
## 4. 원문 발췌 (Verified Excerpts)
- **`refunds.py:12-14`** (`git:e50ad5b5f4f6 …`) …:
  > ```
  > def check_refund_window(order: Order) -> bool:
  >     """Allow refunds only within 7 days after payment."""
  >     return 0 <= order.paid_days_ago <= REFUND_WINDOW_DAYS
  > ```
…
## 5. 미확인 · 주의사항 (Unverified / Drift Notes)
- `[confirmed:model]` 행은 다른 모델이 근거와 대조해 통과시킨 것이고, 사람이 확인한 것은 아닙니다.
…
````

AI 에이전트는 이 결과를 읽어 신뢰도 표시(`[confirmed:model]`, `[heuristic:미확인]`)와 `파일:줄·커밋`을 그대로 옮겨 답합니다. 형식 검사는 `gye answer --validate-file <파일> --against <출력>`으로 할 수 있습니다.

</details>

## 핵심 1 · 화면에서 테이블까지 정적 근거(Provenance) · 영향 추적 · 위키 간 연결

```sh
gye answer "check_refund_window 지우면 어디가 깨져?"
gye answer "orders 테이블 바꾸면 뭐 봐야 해?"
gye map --follow orders.receiver_name
gye answer "orders.receiver_name 이 비면 어디서 문제가 돼?"
gye answer --every-kb "환불 규정이 뭐야?"
gye link add rule.refund_api team-docs rule.refund_policy --rel refers_to
```

- **화면 → API → 함수 → 테이블 연결:** 요청이 어느 서버의 어느 함수를 거쳐 어떤 테이블을 읽고 쓰는지 단계마다 결정론적 인용(Deterministic Citation)으로 근거를 겁니다.
- **직접 관계와 진입점 (`1a`)**. 첫 홉에서 직접 이어지는 모든 관계와 이 항목으로 들어오는 화면·API·작업을 보여 줍니다.
- **멀티홉 영향(`1b`) · `CRUD` · `NULL` 흐름(`1c`):** 지우거나 바꾸면 닿는 저장소 간 영향 그래프(Cross-Repo Impact Graph / 변경 파급 범위, 화면·API·예약 작업·큐)와 열이 빌 때의 전파 경로까지 정적으로 추적합니다.
- **시각적 영향 보고서**. `impact-report` 스킬과 `gye mark_diagram`, `gye mark_screen`으로 영향 지도와 화면 변경을 HTML/SVG로 그립니다. [영향 보고서 형식](docs/impact-report-format.md)
- **v0.9.5 정적 분석 범위 확대**. Java Lombok·람다·메서드 참조(`Class::method`), 사용자 지정 `NamingStrategy`, JPA `cascade`·`orphanRemoval`, 인터페이스 없는 MyBatis XML과 `SqlSession`, Laravel `Facade`(`getFacadeAccessor`), Python 상위 클래스의 `@property`와 의존성 주입, 여러 소스가 공유하는 DB `group`을 분석합니다. 라우트 분석에는 `.tsx` 템플릿 리터럴, Spring `profiles.group`·`include`, Express `export namespace`, 환경 변수 기반 `baseURL`이 추가됐습니다.
- **추측 금지 & 변경 즉시 감지(`4b`):** 이름이 비슷하다고 잇지 않고 못 이은 곳은 `gap`으로 남깁니다(환각 방지 그라운딩). 원본이 바뀌면 AI 호출 0회로 SHA-256을 대조해 정적 드리프트 감지(Static Drift Detection)로 옛 내용과 지금 내용을 나란히 보여 줍니다.
- **위키 간 연결 (`gye link`):** 상대 위키 원문을 복사하지 않고 고유 `kb.id`로 `refers_to`/`same_as` 연결을 관리하며, `C20_links`가 `same`·`changed`·`gone`·`unchecked` 상태를 감시합니다. GitHub·GitLab·사내 Git이 섞이거나 이름이 겹쳐도 `--as <별칭>`으로 충돌 없이 잇습니다.
- **외부 도구 & 보안 경계:** Figma·Confluence·Jira를 함께 잇습니다. 궁예위키 프로그램 자체는 코드를 외부로 보내지 않으며, AI 에이전트로 질문할 때만 읽은 내용이 그 AI 제공사 약관을 따라 전송됩니다.
- **선택형 키워드 분류기 (Jev, 기본 꺼짐):** 색인·조회·영향 추적·변경 감지·점검은 모두 API 키 없이 로컬에서 끝납니다. 기본 `use = "jev"`는 **공개(`public`) 위키**의 키워드 매핑(`gye words --ask`)만 허용하고, 개인 비공개 위키는 사용자가 가드로 보호되는 `keyword-chooser.toml`에 `allow_private = true` 또는 `allow_kbs = ["<이름>"]`으로 직접 opt-in할 때만 씁니다(회사 위키는 `deny_kbs`로 최우선 차단, 이름의 단어와 키워드 이름만 전송, 코드·경로·본문 제외). 자세한 내용: [Jev 분류기][reference-선택형-키워드-분류기-jev] Jev를 켜면 모델 호출 전에 `gye words --jev`를 실행해야 합니다. 사내 TLS 검사 환경에서는 `ca_file`을 지정한 뒤 `gye doctor`로 연결을 확인합니다.
- **분야·제외 필터, 실행 상태, 깔끔한 제거:** `gye query`/`gye answer`에서 `--category`/`--only`, `--exclude-category`, `--exclude-source`로 원하는 영역만 빠르게 거르고, 플러그인 훅이 `SessionStart` 배너와 `gye`/`kb-*` 실행 상태·소요 시간을 보여 줍니다. `gye self uninstall --dry-run`으로 플러그인·훅·캐시·LSP를 정리할 때도 위키·작업 일지·GitHub 자료는 절대 지우지 않습니다.

## 핵심 2 · 틀린 길로 밤새지 않는 자가 발전 루프 (`gye log`)

**잘못된 방향으로 밤새 수십만 토큰을 태우는 것보다, 시작 전에 맞는 길을 짚고 가는 편이 훨씬 싸고 빠릅니다.**

| 교훈 없이 작업할 때 | `gye log` 자가 발전 루프와 함께할 때 |
|---|---|
| 1. 토큰을 아낀다며 지난 실수를 안 보고 바로 착수 | 1. 시작 전 `gye log lessons --files <수정 파일>` 호출 |
| 2. 이미 겪었던 환경·예외 함정을 다시 밟음 | 2. **지금 만지는 파일에 걸린 교훈만 원문 그대로**(스킬·규칙에 이미 담긴 것은 열 파일을 알리는 한 줄로, 원본 위치·전체 가운데 몇 건인지·클러스터 승격) 정확히 주입(컨텍스트 엔지니어링) |
| 3. 틀린 가설로 밤새 돌며 시간·토큰을 날리고 원복 | 3. 첫 턴부터 맞는 방향으로 진행해 재작업 차단 |

**4개 CLI의 자동 교훈 조회 훅**이 Claude Code, Codex, Antigravity, Gemini CLI에 관련 교훈을 다시 넣습니다. `SessionStart`는 컨텍스트를 압축하거나 지운 뒤 교훈을 복구하고, 새 프롬프트는 단어로 교훈을 찾으며, `PreToolUse`·`BeforeTool`은 편집 전에 대상 파일의 교훈을 찾습니다. 현재 clone에 맞춰 프로젝트 범위를 자동으로 정하며, 한 번에 최대 **50건·24,000자**를 보여 줍니다.

```sh
gye log learn "중복 웹훅으로 결제가 두 번 잡혔다" "결제 웹훅은 멱등성 키를 먼저 검사한다" \
  --project pay --when "결제 웹훅을 고칠 때" --files src/pay/webhook.py
gye log lessons --files src/pay/webhook.py
gye log add done "[pay] 결제 타임아웃 재시도 조건 정리"
gye log ask --when 7d
gye log share <id> --to @team-lessons
```

시키지 않아도 수정 요청·반복 실패를 즉시 기록하고, 적은 세션이 스스로 확정하지 못하도록 멀티에이전트 적대적 검증(독립 검토)을 거치며, 교훈을 적은 뒤 코드가 바뀌면 낡았다고 경고합니다. 사용자가 적거나 확정한 교훈은 사용자의 말 없이는 뒤집히지 않습니다(`--corrects`와 `--said`). 자세한 내용: [작업 일지와 교훈](docs/work-log.md)

## 다른 위키·코드 지식 도구와 비교

| 비교 항목 | 수동 팀 위키<br>(Notion · Confluence) | 클라우드 AI 위키<br>(DeepWiki류) | 벡터 코드 검색 · RAG<br>(임베딩 DB) | 로컬 마크다운 기억<br>(`CLAUDE.md` · Obsidian) | **궁예위키**<br>(정적 KAG + Git SQL) |
|---|---|---|---|---|---|
| **실행 위치·보안** | 클라우드 서버 | 외부 업로드 필요 | 임베딩 API·벡터 DB | 내 컴퓨터 | **100% 로컬** (서버·벡터 DB·API 키 0개) |
| **화면→API→DB 추적** | 수동 작성 | AI 설명 문장 | 비슷한 조각만 검색 | 추적 없음 | **멀티홉 영향·`CRUD`·`NULL` 정적 확정** |
| **근거·환각 통제** | 수동 링크 | 추측 혼재 가능 | "근처" 청크 제시 | 프롬프트 의존 | **`파일:줄·커밋` 고정 + `미확인`/`gap` 분리** |
| **변경 다음 날 신선도** | 즉시 낡음 | 재색인 전 옛 설명 | 구/신 청크 혼재 | 직접 수정 전까지 유지 | **AI 0회 SHA-256 비교·옛/새 나란히 대조** |
| **다중 레포·티켓·화면** | 문서만 분리 | 단일 레포 중심 | 코드 청크 위주 | 폴더 메모 위주 | **다중 Git + Figma·Confluence·Jira 통합** |
| **교훈·자가 발전**(에피소드·절차 기억) | 수동 정리 | 없음 | 없음 | 파일 비대화·토큰 급증 | **`gye log lessons` 맞는 교훈을 원문 그대로, 안 보여 준 개수까지·유통기한 경고** |

**정직한 선택 기준**
- **잘 맞는 곳:** 여러 저장소·정책 문서·티켓을 AI 에이전트와 매일 정확히 조회하고 검증하는 팀.
- **다른 도구가 나은 곳:** 비개발 직군용 자유 서사 포털은 Notion·Confluence, 공개 오픈소스 훑어보기는 클라우드 AI 위키가 편합니다. 미지원 언어·동적 SQL은 추측하지 않고 `gap`/`모름`으로 남깁니다.

## 하고 싶은 일별 안내

1. [팀 지식 베이스 시작하기](docs/guide/start-a-team-kb.md) · 2. [저장소 연결·지도 그리기](docs/guide/connect-repositories.md) · 3. [빈 곳 채우기](docs/guide/fill-gaps.md) · 4. [물어보기](docs/guide/ask.md) · 5. [바뀐 뒤에 맞추기](docs/guide/update.md)
6. [답에 붙는 표시 읽기](docs/guide/badges.md) · 7. [다른 도구에서 옮겨 오기](docs/guide/import-items.md) · 8. [위키 나누기 vs 하나로 묶기](docs/guide/one-wiki-or-many.md)
9. [작업 일지와 교훈](docs/work-log.md) · 10. [회사 환경·Git 서비스별 보안 설정](docs/guide/company-security.md) · 11. [대용량 파일·클라우드 저장소 (git-annex · S3 · NCP · Drive)](docs/guide/large-files.md) · 12. [스킬·훅 동작과 실전 프롬프트 가이드](docs/guide/hooks-and-prompts.md)

더 자세한 규격: [자세한 설정][reference] · [아키텍처][architecture] · [RAG vs CAG vs KAG][rag-vs-cag-vs-kag] · [변경 기록](https://github.com/ko-itbuddy/gungye-wiki/blob/main/CHANGELOG.md) · [기여하기][contributing]

<details>
<summary><b>필요한 것 · 언어 서버 · 검증 범위</b></summary>

| 하려는 일 | 필요한 것 |
|---|---|
| 문서·코드 모아 묻기 | Git, uv, Python 3.11 이상 |
| 지도 그리기 | 위 항목 + 언어별 언어 서버 (`gye install <이름> --yes`) |

| 읽을 코드 | 설치 이름 | 크기 | 선행 조건 |
|---|---|---|---|
| TypeScript·JavaScript | `typescript` | 26 MB | Node 20+ |
| Java / Spring | `java` (51 MB) · `spring` (88 MB) | 내려받기 기준 | Java 21+ |
| PHP·Laravel | `php` | 4.8 MB | PHP 8.2+ (`mbstring`, `posix`, `tokenizer`; Windows는 파서만 사용) |
| Vue / Angular / Python | `vue` (48 MB) · `angular` (53 MB) · `python` (19 MB) | 설치 크기 | Node (`angular`는 22.22.3+, 24.15+, 26+) |
| C# · Unity | `csharp` | 22 MB | .NET 10+ |
| Lua · Luau (Roblox) | `luau` | 4.3-7.9 MB | 별도 런타임 불필요 (`luau-lsp` 1.71.0) |

- **공개 실제 코드로 확인:** TS/Angular → Spring·Laravel 연결, FastAPI·NestJS·Express API, 함수 호출, Java/Laravel/Python 테이블 접근, MySQL·PostgreSQL DDL.
- **지어낸 예제로만 확인:** Django·SQLAlchemy·Prisma·TypeORM, TS 내 SQL, 큐(RabbitMQ·Kafka·SQS), React Native, OWASP Noir 연동.
- **측정 요약:** 함수-테이블 연결 251개 오탐 0개, 빈 곳 채우기 57개 중 53개 응답(정답 대조 오답 0개·4개 보류), 고의 오답 10개 중 확정 0개(표본이 작아 완전 무오류를 뜻하진 않음). Kotlin·Go 및 동적 SQL은 아직 읽지 못합니다.

</details>

<details>
<summary><b>막혔을 때 (종료코드 4 · 사내 인증서 · Windows UTF-8 · hooks)</b></summary>

- **종료코드 `4`:** 원격 저장소를 확인하지 못해 멈춘 것입니다. 접속을 확인하거나 `git was not started`가 나오면 [처음 여는 폴더][reference-처음-여는-폴더와-받은-kb]를 보세요.
- **`check.py`가 `empty input`으로 실패:** 새 위키에서는 정상입니다.
- **`UnknownIssuer` 오류:** 사내 보안 프록시 환경입니다. 명령 앞에 `UV_SYSTEM_CERTS=1`(PowerShell: `$env:UV_SYSTEM_CERTS = "1"`)을 붙이고, `gye install parsers` 실패 시 `--system-certificates`를 쓰세요. 언어 서버는 `SSL_CERT_FILE` / `NODE_EXTRA_CA_CERTS`에 사내 PEM 경로를 지정합니다.
- **Windows PowerShell 한글 깨짐:** `[Console]::OutputEncoding = [Text.Encoding]::UTF8`을 실행하세요.
- **`map.py` 언어 서버 누락:** `gye install <이름> --yes`로 설치하세요.
- **`build.py` 중단:** `kb.db` 직접 수정이 감지된 것입니다. 버려도 되면 `build.py --discard-db-changes`를 실행하세요.

</details>

<details>
<summary><b>어떻게 저장되나 (Git SQL + 로컬 SQLite)</b></summary>

<!-- tables: written by tests/draw_tables.py -->

```mermaid
erDiagram
  direction LR
  source ||--o{ chunk : "글을 나눈다"
  source ||--o{ evidence : "근거가 나온 곳"
  node ||--o{ edge : "잇는다"
  node ||..o{ evidence : "근거"
  node ||..o{ review : "검토"
  node ||..o{ row_time : "때"
  source {
    text name PK "소스 이름"
    text location "폴더나 주소"
  }
  chunk {
    text source FK "어느 소스에서"
    text text "원문 조각"
  }
  node {
    text id PK "하나뿐인 이름"
    text label "사람이 읽는 이름"
    text summary "한 줄 설명"
    text confidence "확인됐는지"
  }
  edge {
    text src PK, FK "어느 사실에서"
    text rel PK "무슨 관계로"
    text dst PK, FK "어느 사실로"
  }
  evidence {
    text row_key PK "무엇의 근거인지"
    integer seq PK "몇 번째 근거"
    text kind "근거의 종류"
    text source FK "어느 소스에서"
  }
  review {
    text row_key PK "무엇을 봤는지"
    text verdict "통과, 반박, 보류"
    text reviewed_at "검토한 때"
  }
  row_time {
    text row_key PK "무엇의 때인지"
    text created_at "처음 적은 때"
    text updated_at "바뀐 때"
  }
```

<!-- /tables -->

팩의 종류마다 그 종류의 표가 따로 있어, 종류마다 다른 값은 JSON 한 칸이 아니라 값마다 칸 하나에 둡니다. 팩이 모르는 값은 그런 값을 위한 표에 들어갑니다.

원본은 Git에 저장하는 `dumps/*.sql`(`sqldump-6`, JSON 컬럼 0개) 텍스트이고, 검색용 `kb.db`(SQLite)는 각 컴퓨터에서 이 파일로 다시 만듭니다. 모든 조회는 헥사고날 `StorePort`를 거치며 기본으로 상주 데몬 없는 로컬 SQLite(커버링 인덱스·배치 `IN` 페칭)를 쓰고, 도메인·애플리케이션 로직을 바꾸지 않고 외부 RDBMS 어댑터를 연결할 수 있습니다. 원문 전체는 Git에 올라가지 않으며 위치·해시·요약만 공유됩니다.

</details>

## 면책 · 라이선스

궁예위키는 있는 그대로 제공됩니다. 비밀값 탐지는 완벽하지 않으므로 공개 범위(`visibility`)와 보안 설정은 사용자가 직접 확인해야 합니다([보안 문제 알리기](SECURITY.md)). 라이선스는 **[Elastic License 2.0](LICENSE)** 입니다(업무·사내 무료 사용·수정·배포 가능, 호스팅/클라우드 서비스 제공 및 Anthropic, PBC와 계열사는 유료 라이선스 필요 · [제3자 라이선스](THIRD_PARTY_LICENSES.md)).

[reference-선택형-키워드-분류기-jev]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#선택형-키워드-분류기-jev
[reference]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md
[architecture]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/architecture.md
[rag-vs-cag-vs-kag]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/rag-vs-cag-vs-kag.md
[contributing]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/CONTRIBUTING.md
[reference-처음-여는-폴더와-받은-kb]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#처음-여는-폴더와-받은-kb
