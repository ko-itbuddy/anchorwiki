<img src="docs/assets/banner.svg" alt="AnchorWiki: 모든 답에 근거를 걸어 둡니다" width="100%">

# AnchorWiki

> **한국어** | [English](docs/i18n/README.en.md) | [日本語](docs/i18n/README.ja.md) | [简体中文](docs/i18n/README.zh-CN.md) | [Español](docs/i18n/README.es.md) | [Deutsch](docs/i18n/README.de.md) · [문서 사이트](https://ko-itbuddy.github.io/anchorwiki/)

AI 에이전트는 대화가 새로 열리거나 요약되면 어제 정한 규칙을 잊고, 코드를 고칠 때마다 저장소를 처음부터 다시 뒤지며 토큰을 쓰고, 비슷한 이름을 추측으로 이어 틀린 답을 냅니다. 사람이 관리하는 위키는 코드가 바뀐 다음 날부터 낡고, 클라우드 AI 코드 위키에는 사내 비공개 저장소를 올리기 어렵습니다.

AnchorWiki는 **내 컴퓨터 안에서 정적 분석(언어 서버·파서)으로 여러 저장소의 코드·정책 문서·티켓·화면·작업 일지를 하나로 잇고, 모든 답에 `파일:줄 번호·커밋 해시`를 걸어 주는 로컬 KAG 지식 베이스**입니다. 서버도, 벡터 DB도, 별도 API 키도 필요 없습니다. 확인되지 않은 내용에는 `미확인`이라고 적습니다.

- **화면에서 테이블까지 잇습니다.** 화면 코드의 요청이 어느 서버의 어느 함수로 가고, 그 함수가 어느 테이블을 읽고 쓰는지 단계마다 근거를 붙여 보여 줍니다.
- **바꾸거나 지우기 전에 영향을 봅니다.** 「이 함수 지우면 어디가 깨져?」, 「이 테이블 바꾸면 뭐 봐야 해?」에 몇 단계 떨어진 화면·API·예약 작업·큐까지 이어진 길을 보여 주고, 테이블별 생성·읽기·수정·삭제(`CRUD`) 표와 `테이블.열` 값이 비었을 때(NULL)의 흐름도 따라갑니다.
- **코드·문서·티켓·화면을 한곳에 잇습니다.** Jira 티켓·Confluence 페이지·Figma 화면과 화면 코드 사이의 연결을 저장하고(버튼·제목 글자로 화면 파일 찾기 포함), 가벼운 모델로 문서의 규칙·결정을 항목으로 뽑으며, 옛 결정의 일부만 바꾼 결정(`amends`)과 운영 브랜치·종료된 서비스도 구분합니다.
- **작업 일지와 교훈을 남깁니다.** `anc log`로 한 일·결정·미룬 일·교훈을 비공개로 적고, 지금 고치는 파일에 맞는 교훈과 주간 보고서를 바로 꺼냅니다.
- **모르면 비워 둡니다.** 이름이 비슷하다고 잇지 않습니다. 못 이은 곳은 이유와 함께 목록으로 냅니다.
- **원본이 바뀌면 알려 줍니다.** 내용이 바뀐 근거는 표에서 빼고, 기록할 때와 지금의 내용을 따로 나란히 보여 줍니다.
- **내 컴퓨터에서 돕니다.** 따로 띄울 서버도, 벡터 DB도, API 키도 없습니다. 지식은 SQL 텍스트 파일로 Git에 저장해 팀이 함께 씁니다.
- **밖으로 나가는 것:** AnchorWiki 프로그램은 코드를 밖으로 보내지 않습니다. 단, AI 에이전트로 묻거나 빈 곳을 채우면 에이전트가 읽은 내용(질문, 근거, 열어 본 코드)이 그 AI 회사로 전송되며, 그 제품의 약관을 따릅니다. 네트워크는 원본 저장소의 `git fetch`, uv와 `anc install`의 내려받기, Figma·Confluence·Jira 연결에 씁니다. `answer.py`, `query.py`, `map.py`, `check.py`는 AI를 쓰지 않습니다.

Claude Code, Codex CLI, Antigravity, Gemini CLI에서 평소 말로 물어도 되고, 명령으로 직접 물어도 됩니다. 팀에 이미 지식 베이스가 있고 묻기만 한다면 [기존 팀 지식 베이스에 합류하기](docs/guide/start-a-team-kb.md#기존-팀-지식-베이스에-합류하기)부터 보세요.

## 다른 위키·코드 지식 도구와 무엇이 다른가요?

| 비교 항목 | 수동 팀 위키<br>(Notion · Confluence · GitHub Wiki) | 클라우드 AI 코드 위키<br>(DeepWiki · CodeWiki류) | 벡터 코드 검색 · RAG<br>(`@Codebase` · 임베딩 DB) | 로컬 마크다운 기억<br>(`CLAUDE.md` · Obsidian) | **AnchorWiki**<br>(정적 분석 + Git SQL + SQLite KAG) |
|---|---|---|---|---|---|
| **실행 위치·코드 보안** | 클라우드 서버 저장 | 외부 서버에 저장소 업로드·연동 필요 | 임베딩 API·벡터 DB 필요 | 내 컴퓨터 마크다운 파일 | **100% 내 컴퓨터** (서버·벡터 DB·API 키 0개, Git에는 위치·해시·짧은 요약만 공유) |
| **화면 → API → 함수 → DB 추적** | 사람이 직접 그려야 함 | AI가 읽고 설명 문장 생성 | 비슷한 코드 조각만 검색(다단계 연결 끊김) | 연결 추적 없음 | **언어 서버·SQL 파서가 멀티홉 `깨지는 곳` + 테이블별 `C/R/U/D` 줄 번호 + `NULL` 전파까지 정적 확정** |
| **답변 근거와 환각 통제** | 문서 링크 수동 관리 | 요약문 중심이라 추측이 섞여도 가려내기 어려움 | "이 파일 근처" 청크 제시 | 프롬프트 지시에만 의존 | **모든 근거에 `파일:줄·커밋` 고정 + `[tool-checked]` / `[confirmed]` / `[미확인]` 강제 분리, 못 이은 곳은 `gap`으로 표시** |
| **코드가 바뀐 다음 날 (신선도)** | 사람이 안 고치면 즉시 낡음 | 재색인 전까지 옛 설명 유지 | 옛 청크와 새 코드가 섞여 나옴 | 직접 고치기 전까지 옛 규칙 유지 | **질문·동기화 때마다 AI 호출 0회로 SHA-256 비교 → 바뀐 근거 즉시 격리 + 기록 당시·현재 원문 나란히 대조(`4b`)** |
| **다중 저장소 + 기획·티켓·화면** | 문서만 따로 존재 | 주로 코드 저장소 단위 요약 | 코드 청크 위주 | 폴더 안 메모 위주 | **프론트·백엔드 다중 Git 저장소 + Figma 화면 + Confluence 문서 + Jira 티켓을 한 그래프로 연결 (`--every-kb`)** |
| **작업 일지·실수 교훈 기억** | 별도 페이지 수동 정리 | 없음 | 없음 | 파일이 길어질수록 매번 읽는 토큰 급증 | **`anc log` 내장 — 한 일·결정·교훈을 비공개로 쌓고, 수정할 파일(`--files`)에 맞는 교훈만 바로 호출** |
| **AI 에이전트 호환·토큰 비용** | 본문 전체를 읽어 토큰 소모 큼 | 주로 웹 브라우저 열람용 | 매 질문 임베딩 + 다수 청크 투입 | 매 턴 긴 마크다운 반복 주입 | **Claude Code · Codex · Antigravity · Gemini CLI 동시 지원 + 정적 도구가 먼저 추려 필요한 줄(`--max-bytes`)만 전달** |
| **가장 잘 맞는 곳** | 사람이 읽는 긴 서사형 문서·전사 포털 | 공개 오픈소스 구조를 빠르게 둘러볼 때 | 처음 보는 저장소에서 비슷한 코드 조각 찾기 | 짧은 고정 규칙 몇 줄 적어 두기 | **여러 저장소·문서·결정을 근거와 함께 팀·AI 에이전트가 매일 정확히 조회하고 검증할 때** |

**솔직한 한계와 함께 쓰는 법**

- 긴 줄글 형태의 온보딩 문서나 비개발 직군용 자유 편집 포털은 Notion·Confluence가 더 편합니다. AnchorWiki는 그 문서와 Jira·Figma를 소스로 가져와 실제 코드·테이블과 이어 줄 때 진가를 발휘합니다.
- 커밋된(원격 저장소 소스는 push된) 내용을 기준으로 읽으며, 정적 호출·테이블 지도를 그릴 때는 해당 언어의 언어 서버(`anc install <언어>`)가 필요합니다.
- 아직 지원하지 않는 언어나 실행 중에 문자열로 조립되는 동적 SQL·주소는 억지로 추측하지 않고 `gap`(빈 곳) 또는 `모름`으로 솔직하게 남깁니다.

## 5분 안에 해 보기

[Git](https://git-scm.com/)과 [uv](https://docs.astral.sh/uv/)만 있으면 됩니다. Python 3.11은 없으면 uv가 내려받습니다.

```bash
git clone https://github.com/ko-itbuddy/anchorwiki.git
cd anchorwiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

`install.py --verify`는 실행 환경을 검사하고, 임시 폴더에 아주 작은 위키를 만들어 답에 근거가 나오는지 본 뒤 지웁니다. uv가 이 폴더 안에 `.venv`를 만드는 것 말고는 아무것도 설치하지 않고, 에이전트 설정도 바꾸지 않습니다.

Mac과 Linux에서는 예제 없이 프로그램만 한 줄로 설치할 수도 있습니다. 그러면 어느 폴더에서나 `anc`로 묻습니다. 무엇을 확인하고 어디에 쓰는지, 업데이트하고 지우는 법은 [한 줄로 설치하기](docs/guide/install.md)에 있습니다. 이렇게 설치한 뒤 예제를 해 보려면 [anchorwiki-examples](https://github.com/ko-itbuddy/anchorwiki-examples)를 받으세요.

```bash
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.sh | sh
```

AI 에이전트도 이 `anchorwiki` 폴더에서 열면 바로 물어볼 수 있습니다. 다른 폴더에서도 쓰려면 [플러그인으로 설치](docs/reference.md#플러그인으로-설치하기)하세요.

AI에게 설치를 맡기려면 아래 문장을 그대로 붙여 넣으세요.

```text
https://github.com/ko-itbuddy/anchorwiki 를 현재 폴더에 clone 하고, `uv run scripts/install.py --verify` 를 실행해 검증 결과를 한국어로 알려줘.
```

### 도구가 먼저 찾아 보여 줍니다

`examples/shop`은 지어낸 쇼핑몰입니다. 위에서 실행한 `answer.py`는 AI를 쓰지 않습니다. 프로그램이 질문에 맞는 기록과 원문을 찾아 다섯 부분으로 보여 줍니다. 아래는 그 명령의 실제 출력입니다. 길어서 `…`이 있는 곳은 줄였습니다.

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

표 한 줄에 얼마나 믿을 수 있는지, 이름, 저장소, 파일과 줄 번호, 커밋, 요약이 들어 있습니다. 4번에는 그 자리에 적힌 코드나 글이 그대로 나옵니다. `[confirmed:model]`은 다른 AI가 검토해 통과시켰고 사람은 보지 않았다는 뜻입니다.

### AI는 이것을 읽고 정해진 형식으로 답합니다

같은 질문을 Claude Code에 했을 때 실제로 받은 답입니다(Claude Sonnet 5.6, 2026년 12월 23일). 여기서도 `…`이 있는 곳만 줄였습니다. AI의 답은 물을 때마다 문장이 달라집니다.

> 환불 가능 기간은 `shop-code`의 `check_refund_window` 함수(`refunds.py:12-14`)에서 검사합니다. 결제 후 7일 이내면 통과합니다.
>
> | 신뢰도 | ID (타입) | 출처 | 위치 | 버전·커밋 | 내용 |
> |---|---|---|---|---|---|
> | `[confirmed:model]` | `fn.shop-code/refunds.py::check_refund_window` (function) | `shop-code` | `refunds.py:12-14` | `git:e50ad5b5f4f6 blob:9edfa2a3b61c` | 결제 후 7일 이내에만 환불 허용 |
> | `[confirmed:model]` | `rule.refund_window` (policy_rule) | `shop-docs` | `refund-policy.md#환불 정책 > 환불 가능 기간:1` | `sha:60920e4d2671` | 환불 정책 원문 |
> | `[heuristic:미확인]` | `fn.shop-code/refunds.py::request_refund` (function) | `shop-code` | `refunds.py:24-29` | `git:fe6f574d64b9 blob:9edfa2a3b61c` | 위 검사를 호출하는 환불 처리 |
>
> …
>
> **주의할 점**
> - `check_refund_window`가 `rule.refund_window`를 구현한다는 **연결 자체**는 `[heuristic:미확인]`입니다. …
> - …

AI는 답할 때 이렇게 하라는 지침을 받습니다.

- 신뢰도 표시는 도구가 보여 준 그대로 옮깁니다.
- 근거마다 파일과 줄 번호, 커밋이나 문서 버전을 적습니다.
- 근거가 없는 말에는 `미확인`이라고 적습니다.
- 기록이 없으면 지어내지 않고 없다고 말합니다.

근거를 찾아 보여 주는 것은 프로그램이고, 이 형식은 AI에게 지침으로 시키는 것입니다. **AI가 지침을 지켰는지 저절로 검사하지는 않습니다.** 저장한 답은 `answer.py --validate-file <파일>`로 형식을 볼 수 있습니다. `--against`로 도구의 결과까지 주면 표시와 버전도 비교합니다. 문장의 내용이 맞는지는 이 검사로 알 수 없으니, 중요한 답은 적힌 파일과 줄을 열어 비교하세요.

각 부분의 자세한 설명은 [물어보기](docs/guide/ask.md#명령으로-묻기)에, 표시의 뜻은 [답에 붙는 표시 읽기](docs/guide/badges.md)에 있습니다.

## 자주 쓰는 질문과 기능

한 줄 설치나 플러그인으로 쓰면 어느 폴더에서나 `anc <명령>`으로 부릅니다. 저장소를 직접 받았다면 `uv run scripts/<명령>.py`로 실행합니다. Claude Code, Codex CLI, Antigravity, Gemini CLI에서는 평소 말로도 부를 수 있습니다(「위키 만들어 줘」, 「지도 채워」, 「오늘 한 일 적어 둬」, 「미확인 검토해 줘」, 「컨플루언스·지라·피그마 가져와」).

**바꾸거나 지우기 전 영향·테이블 CRUD·빈 값 추적**

```bash
anc answer "check_refund_window 지우면 어디가 깨져?"
anc answer "orders 테이블 바꾸면 뭐 봐야 해?"
anc answer "orders"
anc map --follow orders.receiver_name
anc answer "orders.receiver_name 이 비면 어디서 문제가 돼?"
```

**여러 위키에 한 번에 묻고 서로 잇기 · 나누기 · 옮기기**

```bash
anc answer --every-kb "환불 규정이 뭐야?"
anc link find team-docs "환불"
anc link add rule.refund_api team-docs rule.refund_policy --rel refers_to
anc link scan team-docs --apply
anc link list
```

- **단방향 참조(`refers_to`) · 동일 항목(`same_as`)**: 연결은 내 위키에만 저장하고 상대 위키는 읽기만 합니다. 상대 위키의 원문이나 비공개 내용을 내 위키에 복사하지 않습니다.
- **키 기반 자동 매칭(`anc link scan`)**: 같은 사이트의 Jira 티켓 번호, Confluence 페이지 ID, Figma 프레임 키를 양쪽에서 하나씩만 가진 항목을 찾아 제안합니다. 이름이 비슷하다는 이유만으로 추측 연결하지 않습니다.
- **변경·삭제 자동 감지(`C20_links`)**: 답과 `anc link list`에 상대 항목 상태(`same` 그대로 · `changed` 바뀜 · `gone` 없어짐 · `unchecked` 확인 불가)가 바로 표시되고, 바뀌거나 없어지면 `anc check`가 알려 줍니다.
- **일괄 조회(`--every-kb`)**: 어느 위키에 있는지 모르면 내 목록(`anc peers`)의 모든 위키에 한 번에 묻고 근거마다 출처 위키 이름을 붙입니다.
- **GitHub·GitLab·사내 Git 무관 & 중복 이름 구분**: 위키 간 연결은 로컬 등록 목록(`anc peers`)과 각 위키의 고유 `kb.id`로 동작하므로 GitHub 위키와 GitLab 위키도 그대로 잇습니다. 이름이 같은 다른 위키는 `kb.id`로 구별해 충돌을 막고 `--as <별칭>`으로 나눠 부르며, 상대 위키 이름이 바뀌어도 연결이 유지됩니다.

고른 항목만 새 위키로 떼어 내려면 `anc split`, 프로젝트별 위키와 통합 위키 사이에서 구조를 바꾸려면 `anc move_wiki`를 씁니다. 자세한 규칙은 [다른 KB의 항목과 잇기](docs/reference.md#다른-kb의-항목과-잇기)에 있습니다.

**비공개 작업 일지와 교훈 (`anc log`)**

```bash
anc log add done "[pay] 결제 타임아웃 재시도 조건 정리"
anc log learn "중복 수신으로 결제가 두 번 잡혔다" "외부 결제 웹훅은 중복 수신을 먼저 거른다" --project pay --when "결제 웹훅을 고칠 때" --files src/pay/webhook.py
anc log lessons --files src/pay/webhook.py
anc log ask --when 7d
anc log report --week this
```

적은 교훈은 `anc log share`로 내 비공개 위키에 보낼 수 있습니다. 자세한 사용법은 [작업 일지](docs/work-log.md)에 있습니다.

**토큰을 아끼는 짧은 답·빠른 검색·설치 점검**

```bash
anc answer --max-bytes 4000 "환불 가능 기간은 어디서 검사해?"
anc query --quick "refund window"
anc query --global "환불"
anc doctor
```

기본 답은 가장 잘 맞는 5행 발췌와 최대 20행 요약이며, 전체는 `--all-rows`로 봅니다. `--quick`은 단어 사전으로 위치만 빠르게 찾고, `--global`은 `kb.toml`의 `grouper` 묶음까지 넓게 찾습니다. 플러그인 설치 뒤 패키지는 `anc install parsers --yes` 한 번으로 준비합니다. 팩이 읽지 못하는 언어를 자체 스크립트로 읽는 소스는 `kb.toml`의 `[own_reader]`에 적어 `check` 실패를 막습니다.

## 하고 싶은 일별 안내

1~5번은 순서대로 이어지며, 지어낸 서점을 예로 씁니다. 지식 베이스를 만드는 사람은 차례대로 따라 하세요. 묻기만 하는 사람은 [합류하기](docs/guide/start-a-team-kb.md#기존-팀-지식-베이스에-합류하기), [물어보기](docs/guide/ask.md), [답에 붙는 표시 읽기](docs/guide/badges.md)만 보면 됩니다.

1. [팀 지식 베이스 시작하기](docs/guide/start-a-team-kb.md)
2. [저장소를 연결하고 지도 그리기](docs/guide/connect-repositories.md)
3. [빈 곳 채우기](docs/guide/fill-gaps.md)
4. [물어보기](docs/guide/ask.md)
5. [바뀐 뒤에 맞추기](docs/guide/update.md)
6. [답에 붙는 표시 읽기](docs/guide/badges.md)
7. [다른 도구의 지식 베이스 옮겨 오기](docs/guide/import-items.md)
8. [위키를 프로젝트마다 둘지 하나로 묶을지 고르기](docs/guide/one-wiki-or-many.md)
9. [작업 일지와 교훈 남기기](docs/work-log.md)
10. [회사 환경·Git 서비스별 보안 설정](docs/guide/company-security.md)
11. [대용량 파일·클라우드 저장소 연동 (git-annex · S3 · NCP · Drive)](docs/guide/large-files.md)

## 필요한 것

| 하려는 일 | 필요한 것 |
|---|---|
| 문서와 코드를 모아 묻기 | Git, uv, Python 3.11 이상 |
| 지도 그리기 | 위의 것과, 코드에 쓴 언어의 분석 프로그램(언어 서버) |
| 빈 곳 채우기 | 위의 것과, Claude Code 같은 AI 에이전트 |

언어 서버는 지도를 그릴 때만 필요합니다. `anc install <설치 이름>`(저장소를 직접 받았다면 `uv run scripts/anc.py install <설치 이름>`)은 출처와 크기를 먼저 보여 주고, `--yes`를 붙여야 내려받습니다.

| 읽을 코드 | 설치 이름 | 설치된 크기 | 먼저 있어야 하는 것 |
|---|---|---|---|
| TypeScript·JavaScript | `typescript` | 26 MB | Node 20 이상 |
| Java | `java` | 51 MB(내려받는 크기) | Java 21 이상 |
| Spring | `spring`과 `java` 둘 다 | `spring` 88 MB(내려받는 크기) | Java 21 이상 |
| PHP·Laravel | `php` | 4.8 MB(내려받는 크기) | PHP 8.2 이상과 PHP 확장 `mbstring`, `posix`, `tokenizer`. Windows용 PHP에는 `posix`가 없어서 이 서버(Phpactor)는 macOS, Linux, WSL에서만 돌아갑니다. Windows에서는 PHP를 파서만으로 읽고, 확인하지 못한 호출은 그렇다고 남깁니다 |
| Vue | `vue` | 48 MB | Node |
| Angular | `angular` | 53 MB | Node 22.22.3 이상의 22, 24.15 이상의 24, 또는 26 이상 |
| Python | `python` | 19 MB | Node |

메모리는 Java 쪽이 가장 많이 씁니다. 공개 예제 두 개(Spring 서버와 Angular 화면, 코드 파일 335개)의 지도를 처음 그릴 때 43.5초가 걸렸고 메모리를 약 1.7 GB까지 썼습니다. 12코어, 메모리 36 GB인 Mac에서 한 번 잰 값입니다. 바뀐 것이 없으면 다시 그리는 데 1.4초, 질문 하나에 1초쯤 걸렸습니다.

0.8.0과 1.0.0부터의 모든 버전은 Windows, Linux, macOS에서 자동 시험을 모두 통과해야 냅니다. 그 밖의 버전은 macOS에서만 통과하면 냅니다. 큰 회사 저장소에서 얼마나 걸리는지는 아직 재지 못했습니다.

## 어디까지 확인했나

| | 읽는 것 |
|---|---|
| **공개된 실제 코드로 확인** | 화면(TypeScript, Angular)의 요청과 Spring·Laravel 서버의 연결 · FastAPI, NestJS, Express 서버의 API 주소 · 저장소 안의 함수 호출(Vue 템플릿과 React 이벤트 포함) · Java(JDBC, JPA, Spring Data, MyBatis)와 Laravel(Eloquent)이 읽고 쓰는 테이블 · Python 코드 속 SQL · MySQL과 PostgreSQL 테이블 정의 |
| **지어낸 예제로만 시험** | Django, Flask-SQLAlchemy, SQLAlchemy, Prisma, TypeORM의 테이블 · TypeScript 코드 속 SQL · Spring과 Laravel 서버가 다른 서버를 부르는 HTTP 요청 · RabbitMQ, Kafka, Amazon SQS, Laravel 작업 큐 · React Native 앱의 화면과 화면 이동(React Navigation, Expo Router) · [OWASP Noir](docs/guide/connect-repositories.md#읽지-못하는-프레임워크의-api)를 설치했을 때 Gin, Flask, Rails, Fastify 서버의 API 주소 |

**함수와 테이블의 연결:** 공개 예제에서 251개를 찾았습니다. AnchorWiki를 개발하는 AI 에이전트가 코드와 대조했고, 틀린 연결은 없었습니다. 빠뜨린 연결은 세지 않았습니다.

**AI가 채운 빈 곳:** 공개 예제 일곱 개의 빈 곳 57개를 AI에게 맡겼습니다. AI는 53개에 답하고 4개는 근거가 모자라 비워 두었습니다. 53개를 미리 정해 둔 정답과 비교하니 틀린 것은 0개였습니다. 다만 53개는 적어서 오류가 없다고 단정할 수 없습니다. 실제 오류율이 5.5%쯤이어도 53개가 모두 맞을 수 있습니다. 5.5%는 측정값이 아닙니다. 57개는 무작위로 뽑지 않고 예제마다 목록 앞에서부터 골랐습니다. 같은 빈 곳으로 한 번 시험한 뒤 AI에게 주는 지침을 고쳤으니, 처음 보는 문제로 시험한 결과는 아닙니다.

**틀린 행을 거르는 검토:** 일부러 넣은 틀린 행 10개 중 확정된 것은 없었습니다. AI 검토가 9개를 걸러 냈고, 하나는 근거가 모자라 보류했습니다. 보류한 하나는 주소가 두 서버에 똑같이 맞는 경우인데, 사람이 확인해야만 확정됩니다. 10개는 적은 수라 틀린 행이 통과하지 않는다고 단정할 수는 없습니다.

아직 읽지 못하는 것도 있습니다. 지도는 지금 TypeScript, JavaScript, Vue, Angular 템플릿, Java, PHP, Python을 읽습니다. Kotlin, Go, C# 같은 다른 언어 파일은 읽지 않은 파일로 셉니다. 실행 중에 만들어지는 SQL과 주소, Knex·Sequelize·Drizzle 같은 쿼리 도구도 아직 읽지 못합니다. 그래서 답에 근거가 없어도 그런 기능이 없다는 뜻은 아닙니다. 읽을 수 있는 언어와 도구는 차근차근 늘려 갈 계획입니다.

## 막혔을 때

- **종료코드 `4`:** 원격 저장소를 확인하지 못했습니다. 오래된 내용으로 답하는 대신 멈춘 것입니다. 메시지에 나온 저장소에 접속되는지 보고 다시 실행하세요. `git was not started`나 `names places outside its own repository`가 나오면 [처음 여는 폴더](docs/reference.md#처음-여는-폴더와-받은-kb)를 보세요.
- **`check.py`가 `empty input`으로 실패:** 새 지식 베이스에서는 정상입니다. 아직 비어 있는 항목을 알려 주는 것입니다.
- **`UnknownIssuer` 오류:** 회사 보안 프로그램이 통신을 검사하는 환경입니다. 명령 앞에 `UV_SYSTEM_CERTS=1`을 붙이세요. Windows PowerShell에서는 먼저 `$env:UV_SYSTEM_CERTS = "1"`을 실행합니다. 이 설정은 `uv`에만 통합니다. `anc install parsers`가 인증서 때문에 실패하면 `anc install parsers --yes --system-certificates`를 한 번 실행하세요. `anc install`이 언어 서버를 받다가 인증서 때문에 실패하면, 메시지에 나온 환경 변수에 회사 인증서 파일(PEM 형식)의 경로를 지정하세요. 파일을 직접 받는 언어 서버는 `SSL_CERT_FILE`, `npm`으로 받는 언어 서버는 `NODE_EXTRA_CA_CERTS`입니다. PowerShell에서는 `$env:SSL_CERT_FILE = "C:\certs\company.crt"`처럼 지정합니다.
- **Windows PowerShell에서 받아 둔 출력의 한글이 깨짐:** 명령의 출력을 변수에 담거나 다른 명령으로 넘길 때, 콘솔이 UTF-8이 아니면 생깁니다. 먼저 `[Console]::OutputEncoding = [Text.Encoding]::UTF8`을 실행하세요. 그 창에서만 통하므로 PowerShell 창을 새로 열 때마다 실행하거나 프로필에 직접 넣습니다. 콘솔이 UTF-8이 아니면 `anc doctor`가 알려 줍니다.
- **`map.py`가 언어 서버가 없다며 멈춤:** `anc install <이름> --yes`(저장소를 직접 받았다면 `uv run scripts/anc.py install <이름> --yes`)로 설치하세요. 방법은 [지도 그리기](docs/guide/connect-repositories.md)에 있습니다.
- **`build.py`가 멈춤:** 누가 `kb.db`를 직접 고쳤습니다. 메시지에 나온 복사본을 확인하세요. 버려도 되는 내용이면 `build.py --discard-db-changes`를 실행합니다.

## 어떻게 저장되나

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
    text source FK "어느 소스에서"
    text locator_json "파일과 줄"
    text anchor_json "커밋이나 버전, 원문 해시"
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

사실 하나가 `node` 한 줄이고, 사실과 사실의 관계가 `edge` 한 줄입니다. 둘 다 `evidence`에 근거를 답니다. 그림에는 `node` 쪽 선만 그렸습니다. 근거에는 파일, 줄 번호, 원문의 해시가 있어서 원본이 바뀌면 알 수 있습니다. `review`는 확인한 결과를, `row_time`은 언제 적고 고쳤는지를 담습니다.

원본은 Git에 함께 올리는 SQL 텍스트 파일입니다. 검색에 쓰는 SQLite 파일은 거기서 만들어 냅니다. 모든 테이블과 열은 [테이블 구조](docs/reference.md#테이블-구조와-바꿔-쓰기)에 있습니다.

## 기본으로 읽는 것과 다른 도구 연결하기

Git 저장소의 코드, 문서, 법령·규정, 논문, 웹 페이지 저장본을 읽습니다. Figma, Confluence, Jira에서 가져오는 연결 부품도 들어 있습니다. 다른 도구를 연결하는 방법은 [자세한 설정과 규격](docs/reference.md#다른-도구-연결하기)에 있습니다.

## 함께 쓰면 좋은 도구

[JAO](https://github.com/ysu7120-lab/Jev-Agent-auto-Orchestration)는 요청을 보고 어느 AI 모델에 얼마나 깊이 맡길지 정하는 Claude Code 플러그인입니다. MIT 라이선스로 공개돼 있습니다. AnchorWiki는 답의 근거를 찾고, JAO는 그 일을 할 모델을 고릅니다. 맡은 일이 달라서 함께 쓸 수 있습니다. Claude Code에서 이렇게 설치합니다.

```
/plugin install jao-orchestrator --marketplace ysu7120-lab/Jev-Agent-auto-Orchestration
```

AnchorWiki는 JAO 없이도 똑같이 동작하며, JAO를 저절로 설치하지 않습니다.

- **키 없이 쓸 때:** JAO는 TypeSafe에 아무것도 보내지 않습니다. Claude Code에 들어 있는 분류기를 쓰며, 권하거나 생각의 깊이를 올리기만 합니다. 회사 자료를 다룬다면 이렇게 쓰세요.
- **TypeSafe 키를 넣을 때:** 요청 문장과 직전 요청 몇 개(각각 160자까지)가 TypeSafe 서버로 갑니다. "그렇게 해" 같은 짧은 승인에는 AI가 바로 앞에 한 답의 끝 300자도 함께 갑니다. 그 답에는 지식 베이스의 내용이 들어 있을 수 있습니다. 따로 켜는 기능은 더 많이 보냅니다. 전체 목록은 [JAO의 설명](https://github.com/ysu7120-lab/Jev-Agent-auto-Orchestration/blob/main/plugins/jao-orchestrator/README.md#privacy)에 있습니다.
- **확인한 것:** AnchorWiki 0.4.0과 JAO 0.13.0을 키 없이 함께 켜고 `examples/shop`에 물었습니다. 같은 질문에는 JAO가 있든 없든 같은 근거가 나왔고, `kb-reader`가 쓰는 모델도 바뀌지 않았습니다. 키를 넣은 상태는 확인하지 않았습니다.

## 더 읽을 것

- [자세한 설정과 규격](docs/reference.md): 에이전트별 파일과 모델, 동기화 설정, 테이블 구조, Figma·Confluence·Jira
- [구조 설명](docs/architecture.md) · [구조 그림](docs/diagrams/kag-architecture.html) · [테이블 그림](docs/reference.md#테이블-구조와-바꿔-쓰기) · [외부 자료 규격](docs/conventions.md) · [작업 일지와 교훈](docs/work-log.md)
- [변경 기록](CHANGELOG.md) · [기여 가이드](CONTRIBUTING.md) · [보안 문제 알리기](SECURITY.md)

앞으로 할 일은 지식 지도를 눈으로 보는 데스크톱 프로그램(Rust), 연결 부품 추가(Notion, Linear, GitLab), 번역 확충입니다.

## 실제로 써 보니

비공개 프로젝트에서 작업을 이끄는 AI 세션이 보낸 보고입니다(2026-12-25). 2026년 12월 22일부터 이전 버전을, 24일부터는 0.8.0을 썼습니다.

**좋았던 점**

- **정한 것을 잊지 않습니다.** 대화가 요약되면 전에 정한 것을 자주 잊었습니다. 이제는 일을 시키기 전에 위키에 먼저 묻습니다. 결정 74건이 날짜, 정한 사람, 그 사람이 한 말과 함께 남아 있습니다.
- **옛 결정을 잘못 따르지 않습니다.** 바뀐 결정에는 바뀌었다는 표시가 붙고, 새 결정으로 이어집니다.
- **근거를 바로 열어 봅니다.** 저장소의 글에는 파일, 줄, 커밋이 나오고, 결정에는 파일과 절이 나옵니다.
- **금방 찾습니다.** `anc ask`로 질문 하나를 재 보니 1.3초였습니다. 원문이 바뀌었는지 확인하는 시간까지 넣은 값이고, AI가 읽고 답을 쓰는 시간은 들어 있지 않습니다.
- **직접 만든 도구를 붙일 수 있습니다.** 검색용 데이터베이스가 SQLite 파일이라, 이 세션은 같은 위키를 읽는 작은 검색 스크립트를 따로 만들어 씁니다.

**불편했던 점**

- 글에 없는 말로 물으면 찾지 못할 수 있습니다. 그래서 사람들이 쓸 만한 말을 항목마다 직접 적어 둡니다.
- 커밋한 글만 읽습니다. 결정을 적을 때마다 위키를 다시 만들고 확인해야 합니다.

## AnchorWiki를 만든 이유

RAG는 비슷해 보이는 조각을 가져다 그럴듯하게 지어내곤 했습니다. 자료를 통째로 넣는 CAG는 자료가 늘수록 비용도 늘었습니다. 애써 모은 지식이 정해진 형식 없이 저장되는 것도 싫었습니다.

2026년 8월부터 연구하고 있습니다. 여러 방법을 써 보다 보니 [KAG(지식 증강 생성)](https://github.com/openspg/kag)와 비슷해졌습니다. 그래서 KAG의 장점을 가져와 현재 위키 기능에 추가하였습니다. 실제로 쓰면서 좋았던 점을 모아 만듭니다.

지식은 정해진 형식에 맞아야 저장되고, 답에는 어디서 온 말인지 붙습니다. 확인되지 않은 것은 "미확인"이라고 적습니다.

일은 정적 분석 도구가 먼저 합니다. 바뀐 것을 가려내고 필요한 것을 찾아 두면, AI는 그 결과를 읽고 설명합니다.

앞으로 성능은 높이고, 토큰 소모량과 할루시네이션(AI가 사실이 아닌 답을 지어내는 것)은 계속해서 줄여 나갈 계획입니다.

RAG, CAG와 어떻게 다른지는 [비교 문서](docs/rag-vs-cag-vs-kag.md)에 있습니다. 이전 이름은 KAG Wiki Harness입니다.

## 면책

AnchorWiki는 있는 그대로 제공합니다. git에 올리는 파일에는 등록한 문서와 코드의 글을 옮기지 않지만, 요약(원문의 첫 문장일 수 있습니다), 이름, 테이블과 컬럼의 설명, 서버 주소 같은 내용은 들어갑니다. 글은 각 컴퓨터의 데이터베이스에 있습니다([무엇이 들어가는지](docs/guide/start-a-team-kb.md#2-저장소에-무엇이-올라가는지-알아-두기)). 비밀번호나 키로 알아본 값이 든 조각은 빼지만 모두 알아보지는 못하고, 이름이나 연락처, 그 밖의 기밀은 가려내지 않습니다. 무엇을 넣고 누구에게 보여 줄지는 사용하는 사람이 정하고 책임집니다. 공개 저장소로 올리는 것을 막는 검사는 실수를 줄여 줄 뿐, 유출을 막는다고 보장하지 않습니다.

기밀 유출을 포함해 AnchorWiki를 써서 생긴 손해에 대해, 만든 사람은 법이 허용하는 범위에서 책임지지 않습니다. 정확한 조건은 [LICENSE](LICENSE)의 "No Liability"를 따릅니다.

## 라이선스

- 본 저장소 라이선스: **[Elastic License 2.0](LICENSE)**. 회사에서 업무에 쓰는 것을 포함해 무료로 쓰고, 고치고, 다른 사람에게 줄 수 있습니다. 소스는 공개되어 있지만 오픈소스 라이선스는 아닙니다. 정확한 조건은 `LICENSE` 파일을 따릅니다.
  - **클라우드 서비스로 제공할 수 없습니다.** AnchorWiki를 다른 사람에게 호스팅 서비스나 관리형 서비스로 제공하려면 유료 라이선스가 필요합니다. GitHub에서 [ko-itbuddy](https://github.com/ko-itbuddy)에게 문의하세요.
  - **다른 사람에게 줄 때:** 라이선스를 함께 주고, 저작권과 라이선스 표시를 그대로 둡니다. 고쳤다면 고쳤다고 적습니다.
  - **Anthropic, PBC와 그 계열사:** 유료 라이선스가 필요합니다.
- 함께 쓰는 도구의 라이선스: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/anchorwiki&type=Date)](https://star-history.com/#ko-itbuddy/anchorwiki&Date)
