# kag-harness-universal

## 1. 이게 뭔가요

내 자료(코드, 문서, 규정, 논문, 저장해 둔 웹 글)에 AI 에이전트가 **근거를 붙여 답하게 만드는** 작은 지식 창고입니다.

- **API 키가 필요 없습니다.** 판단은 이미 쓰고 계신 AI 코딩 에이전트(Claude Code, Codex CLI, Antigravity)가 맡고, 스크립트는 자료를 정리하고 찾고 검사하는 일만 합니다.
- **서버·도커·임베딩 모델이 필요 없습니다.** 파이썬(`uv`), 로컬 파일, `git`만 있으면 바로 동작합니다.
- **근거가 없으면 모른다고 답합니다.** 모든 사실은 출처와 위치(예: 파일 줄 번호, 조항 시행일)를 달고, 근거가 없는 내용은 「미확인」으로 표시합니다.
- **세 가지 에이전트에 같은 규칙을 씁니다.** `agent-src/` 한 곳에서 스킬·역할·안전 가드를 관리하고 `scripts/project.py`가 Claude Code, Codex CLI, Antigravity 형식으로 생성합니다.

## 2. 준비물

`git`, `uv`, 그리고 지원 에이전트 중 하나(Claude Code · Codex CLI · Antigravity)만 있으면 됩니다.

**macOS (Homebrew 기준)**

```bash
brew install git uv
```

**Windows (PowerShell, winget 기준)**

```powershell
winget install --id Git.Git -e && winget install --id astral-sh.uv -e
```

Codex CLI를 쓰실 때는 처음 한 번 `/hooks` 명령으로 `.codex/hooks.json` 보호 훅을 신뢰(trust)해 주세요.

TLS 검사 프록시(사내 보안 프록시 등) 환경에서 `uv`가 파이썬을 내려받을 때 `UnknownIssuer` 오류가 나면 `UV_SYSTEM_CERTS=1`을 붙여 실행하세요(Windows PowerShell: `$env:UV_SYSTEM_CERTS = "1"`).

## 3. 처음 해 보기

아래 명령을 순서대로 복사해 붙여 넣으면, 예시 온라인 가게 지식 창고를 내려받아 최신화하고 점검할 수 있습니다.

```bash
git clone https://github.com/ko-itbuddy/kag-harness-universal.git
cd kag-harness-universal
uv run scripts/fetch.py --kb examples/shop/kb
uv run scripts/build.py --kb examples/shop/kb
uv run scripts/check.py --kb examples/shop/kb
```

마지막 줄까지 모두 `ok`가 나오고 종료코드가 `0`이면 준비가 끝난 것입니다.

코드가 없는 규정 문서 예시도 같은 방식으로 바로 볼 수 있습니다.

```bash
uv run scripts/fetch.py --kb examples/town-library/kb
uv run scripts/build.py --kb examples/town-library/kb
uv run scripts/check.py --kb examples/town-library/kb
```

## 4. 에이전트에게 처음 할 말 세 가지

이 폴더에서 에이전트를 열고 아래 문장을 그대로 말해 보세요.

1. 「예시 가게에서 환불 가능 기간을 어디서 검사하는지 근거와 함께 알려줘」
2. 「내 문서 폴더 ~/문서/메모 를 지식 창고에 넣어줘」
3. 「방금 넣은 자료에서 쓰는 말과 이름을 이어 주는 용어를 만들고 검토까지 해줘」

마을 도서관 예시도 시험해 볼 수 있습니다.

- 「지금 대출 기간은 며칠이야?」 (2025-03-01 개정 조항을 먼저 보여 주고, 이전 2020년 조항은 `superseded` 표시로 함께 알려 줍니다.)

## 5. 답을 믿어도 되나요

지식 창고의 모든 정보에는 믿을 수 있는 정도가 표시됩니다.

- **`confirmed` (확인됨)**: 작성한 쪽이 아닌 별도의 검토자(`kb-reviewer`)가 근거 원문을 직접 읽어 반박을 시도하고 통과(`pass`)했으며, 내용 해시(`row_sha256`)가 그대로 일치하는 행입니다.
- **`heuristic` (추정 / 미확인)**: 자동 추출되었거나 아직 독립 검토를 거치지 않은 행입니다. 근거가 바뀌거나 사라진 경우에도 자동으로 `heuristic`으로 내려갑니다.
- **근거 없는 답**: 출처 기록이 없는 말은 「미확인」으로 표시합니다.

직접 확인해 보고 싶다면 아래 명령을 실행하세요.

```bash
uv run scripts/query.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
uv run scripts/eval.py --kb examples/shop/kb
```

## 6. 막혔을 때

스크립트가 끝날 때 내는 숫자(종료코드)만 보면 원인을 바로 알 수 있습니다.

- **종료코드 `4` (최신화 필요)**: 마지막 `fetch` 이후 30분이 지났거나 기록이 없습니다. 아래 명령을 다시 실행한 뒤 원래 명령을 반복하세요.
  ```bash
  uv run scripts/fetch.py --kb examples/shop/kb
  ```
- **종료코드 `1` (점검 실패)**: 출력에서 `FAIL`로 시작하는 줄을 그대로 복사해 에이전트에게 보여 주세요. 빈 지식 창고나 빠진 파일도 통과하지 않고 `FAIL ... empty input`으로 막아 줍니다.
  - **새 지식 창고에서의 정상 동작**: `init.py` 직후나 문서만 넣은(`ingest.py`) 직후에는 `query.py`로 문서 조각 검색이 바로 동작하지만, `check.py`는 빈 입력을 통과시키지 않으므로 `C3`, `C7–C10`에서 `FAIL ... empty input`이 나오는 것이 **정상**입니다. 문서만 있는 소스(`doc`)에서 `extract.py`가 추출 대상이 없어 종료코드 `1`을 내는 것도 정상입니다.
  - 아래 순서대로 한 번씩 채운 뒤 `build.py` → `check.py`를 다시 실행하면 모두 `ok`가 됩니다:
    1. `add_source.py` (소스 등록) → `fetch.py` → `ingest.py` (문서 조각)
    2. 코드/규정 소스는 `extract.py`, 문서 전용 소스는 `record.py node --evidence ...` (노드·근거)
    3. `record.py concept_rel` (`isA` 관계 1건 이상 → `C10` 해소)
    4. `review.py add` + `promote.py` (최소 1건 독립 검토·승격 → `C9` 해소)
- **종료코드 `2` (사용법 오류)**: 명령 인자나 JSON 형식이 맞지 않습니다. `--help`로 옵션을 확인하세요.
- **`uv` 파이썬 내려받기 시 `UnknownIssuer` 오류**: TLS 검사 프록시 환경일 수 있습니다. 시스템 인증서를 쓰도록 `UV_SYSTEM_CERTS=1`을 붙여 실행하세요.
  ```bash
  UV_SYSTEM_CERTS=1 uv run scripts/fetch.py --kb examples/shop/kb
  ```
  Windows PowerShell에서는 먼저 `$env:UV_SYSTEM_CERTS = "1"`을 실행합니다.

## 7. 지우고 싶을 때

- **로컬 원문 캐시 비우기**: 캐시는 저장소 밖(`~/.cache/kag-harness/cache.db`, 환경 변수 `KAG_CACHE_DIR`로 변경 가능)에만 저장됩니다.
  ```bash
  uv run scripts/cache.py purge
  ```
- **지식 창고 지우기**: `kb/` 폴더 하나만 지우면 됩니다. 저장소 안의 `kb.db*`와 `.state/`는 git에 올라가지 않는 임시 파일입니다.

---

## 내 분야로 바꾸기 (도메인 팩 안내)

코드는 분야를 모릅니다. 개념 종류, 관계, 근거 형식, 용어 씨앗, 검토 기준은 모두 `packs/<이름>/` 폴더의 설정 파일에 있습니다. 에이전트에게 아래 문장을 차례로 말하면 새 팩을 만들 수 있습니다.

- 「내 분야는 ○○이야. 자료는 ○○ 형태야. new-pack 스킬로 팩을 만들어 줘」
- 「우리 분야에서 중요한 것(사람·문서·조항·장비 등)을 종류로 정리하고, 서로 어떤 관계인지 표로 보여 줘」
- 「근거를 어떻게 가리킬지 정해 줘 — 파일 줄, 조항 번호, 논문 쪽수, 웹 주소 중에서」
- 「검토자가 무엇을 보면 '틀렸다' 고 판단하는지 체크리스트를 써 줘」
- 「예시 자료 다섯 개와 질문 열 개로 시험해 보고 결과를 알려 줘」
- 「종류를 하나 더 넣고 싶어 — 마이그레이션으로 추가해 줘」

만든 팩은 아래 명령으로 검사할 수 있습니다.

```bash
uv run scripts/pack.py lint packs/code-repo
uv run scripts/pack.py lint packs/policy-docs
```

에이전트 규칙이나 스킬을 고칠 때는 `agent-src/`만 수정한 뒤 투영을 다시 생성하세요.

```bash
uv run scripts/project.py
uv run scripts/project.py --check
```

## 기본 제공 저장소·코덱 어댑터

`kb/kb.toml`에서 저장소와 덤프 형식을 바꿀 수 있습니다.

```toml
pack = "packs/code-repo"
store = "sqlite"        # 또는 "jsonfile" (순수 파이썬 BM25)
codec = "sqldump"       # 또는 "jsonl"
cache = "sqlite-cache"  # 또는 "null"
```

개정 번호가 있는 문서 소스(`doc` 어댑터의 `RevisionedDocPort`)는 `refresh` 시 문서마다 `current_revision`을 한 번만 확인하고, 바뀐 문서만 다시 받아 블록 해시로 비교합니다. 바뀐 블록에 연결된 행만 `heuristic`으로 내리고, 바뀌지 않은 블록은 `confirmed`를 유지하며, 원격 본문은 8절 캐시 규칙을 통과한 경우에만 로컬 캐시에 보관하고 git에는 커밋하지 않습니다.
