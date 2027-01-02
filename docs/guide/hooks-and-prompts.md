# 스킬·훅 동작과 실전 프롬프트 가이드

궁예위키 플러그인을 설치하면 AI 에이전트(Claude Code, Codex CLI, Antigravity, Gemini CLI)에 **21개 스킬**과 **5개 자동 훅**이 함께 연결됩니다. 이 문서는 "내 뒤에서 무엇이 자동으로 돌아가는지"와 "어떻게 물으면 토큰을 아끼고 정확한 답을 얻는지"를 정리합니다.

## 1. 플러그인 설치 후 자동으로 돌아가는 흐름

```mermaid
flowchart LR
  U["사용자 메시지"] --> H1["SessionStart<br/>(session_start.py)"]
  U --> H2["Prompt 훅<br/>(skill_hint.py)"]
  H2 --> A["AI 에이전트<br/>+ 맞는 스킬 선택"]
  A --> H3["도구 가드 훅<br/>(guard.py / plugin_guard.py)"]
  H3 --> C["gye 명령 실행<br/>(로컬 SQLite · dumps/*.sql)"]
  C --> P["Git push 전<br/>pre-push 훅 (push_check.py)"]
```

| 훅 | 언제 실행되나 | 하는 일 | 보안·비용 특징 |
|---|---|---|---|
| **시작 알림** (`session_start.py`) | `SessionStart` | 연결 상태를 배너로 표시하고 드리프트·새 소식을 알림. 대화가 압축되거나 초기화되면 세션의 `shown.tsv` 기록을 초기화하고, 교훈을 찾는 명령을 한 줄로 안내 | 네트워크·서브프로세스 없이 동작 · 실패 시 통과 |
| **작업·소요 시간 표시** (`activity.py`) | `gye` 명령·`kb-*` 서브에이전트 실행 직후 (`PostToolUse`) | 지금/방금 실행한 작업과 대상 위키(`@이름`), 소요 시간(`0.4s`, `1m23s`)을 화면에 표시 (`agy`는 다음 `PreInvocation` 인라인 `user_markdown`, Claude/Codex는 `systemMessage`) | 명령 원문·질문·프롬프트 저장 안 함 · 실패 시 조용히 통과 |
| **스킬·교훈 힌트** (`skill_hint.py`) | 메시지를 보낼 때마다 (`UserPromptSubmit` / `BeforeAgent` / `PreInvocation`) | 스킬을 최대 1개 제안하고, 질문과 맞는 프로젝트·공용 교훈 원문을 함께 전달. 클론에서는 프로젝트 범위를 자동으로 선택하고 교정 표현이 있으면 교훈 기록을 안내 | 도구 실행을 차단하지 않음 · 2,000자 초과 긴 붙여넣기는 생략 |
| **도구 가드** (`guard.py` · `plugin_guard.py`) | `PreToolUse` / `BeforeTool` | 파일을 읽거나 고치기 전에 해당 파일의 교훈을 전달하고, `dumps/*.sql`·`kb.db` 직접 수정, `gye trust` 대리 실행, `git push --no-verify`, 보호 설정 변경 등을 차단 | `ApartLog`로 교훈 범위를 격리. Windows 하위 프로세스에서는 표준 라이브러리만 사용 (Codex CLI는 `/hooks`에서 1회 허락 필요) |
| **공개 push 검사** (`push_check.py`) | 위키 저장소에서 `git push` 직전 | `visibility = "public"`이 아닌 위키가 공개 원격 저장소로 올라가려 하면 차단 | `gye init` / `gye update`가 설치 · 기존 다른 훅이 있으면 덮어쓰지 않고 안내 |

> **왜 훅이 필요한가요?** "위키 파일을 직접 만지지 마", "교훈을 먼저 봐"를 매번 프롬프트에 쓰지 않아도 되도록, **반복 지시는 훅에 맡기고 사용자는 질문과 결정에만 집중**할 수 있게 해 줍니다.

## 2. 함께 설치되는 21개 스킬 (평소 말로 자동 호출)

| 분류 | 스킬 | 이렇게 말하면 자동으로 연결됩니다 |
|---|---|---|
| **찾기·질문** | `ask` | "어디서 처리해?", "근거가 뭐야?", "지난주 결정", "값이 비면" |
| **구축·수집** | `add-source` | "위키 만들어 줘", "이 저장소 추가해", "이 부분만 나눠 줘" |
| | `map` | "지도 채워", "다 연결됐어?", "어느 화면이 이 API를 호출해?" |
| | `impact-report` | "영향 지도와 전후 화면 보고서를 만들어" |
| | `new-pack` | "우리 분야용으로 팩 만들어 줘" |
| **외부 도구** | `figma-read` | "피그마 읽어", "시안 가져와" |
| | `confluence-read` | "컨플루언스 가져와" |
| | `jira-read` | "지라 티켓 가져와" |
| | `move-originals` | "이 파일들 드라이브로 옮겨" |
| **기록·유지** | `record` | "이 사실 적어 둬", "위키에 남겨", "다른 위키와 연결해 줘" |
| | `refresh` | "낡은 것 같아", "최신으로 맞춰", "연결해 둔 위키 바뀌었어?" |
| | `review` | "미확인 검토해 줘", "이거 믿어도 돼?" |
| | `delete` | "이거 지워 줘", "지운 거 되살려 줘", "누가 지웠어?" |
| | `build-terms` | "검색에 안 나와", "같은 말로 묶어 줘" |
| **기억·협업** | `log` | "오늘 한 일 적어 둬", "지난주에 뭐 했지?", "이 파일 교훈 있어?" |
| | `collab-space` | "다른 탭에 맡겨", "별도 스페이스에서 돌려 줘" |
| 워크플로 | `before-change` | 코드를 바꾸기 전에 영향과 근거 확인 |
|  | `context-pack` | 다른 세션에 작업과 근거 인계 |
|  | `grounded-pr-review` | 변경 주장을 원문 근거로 검토 |
|  | `lesson-harvest` | 교훈 후보와 스킬 충돌 확인 |
|  | `wiki-hygiene` | 누락·변경·검토 상태 점검 |

## 3. 토큰을 아끼고 정확한 답을 얻는 프롬프트 습관 4가지

1. **정확한 이름을 함께 적습니다.** `함수명`, `테이블.열`, `POST /api/...`를 넣으면 전체 검색 대신 `1a`/`1b`/`1c` 정적 그래프를 타서 훨씬 빠르고 누락이 없습니다.
2. **수정 전에 교훈과 영향을 한 번에 묻습니다.** 코드를 고치기 전에 `gye log lessons --files ...`와 영향 범위를 먼저 확인하면 틀린 방향으로 토큰을 태우는 재작업을 막습니다.
3. **넓은 질문은 분야·제외 필터로 좁힙니다.** "코드만 봐 줘(`--category code`)" 또는 "일지는 빼고(`--exclude-category log`)"처럼 범위를 주면 짧은 출력으로 답을 얻습니다.
4. **"없다"는 확인 범위를 함께 요구합니다.** "위키에 없음"과 "원본 전체에 없음"은 다릅니다. 지우거나 결론 내리기 전에 `search_originals`를 쓰라고 지시합니다.

## 4. 바로 복사해 쓰는 실전 프롬프트 10선

### (0) 설치 · 업데이트 · 깔끔 삭제를 AI에게 바로 시키기
| 작업 | 자동 실행 명령 | AI에게 보낼 문장 |
|---|---|---|
| **자동 설치 · 설정** | `install.sh` / `install.ps1` (`gye self plugins --yes` 포함) | `OS에 맞는 한 줄 설치(macOS/Linux install.sh, Windows install.ps1)로 궁예위키와 Claude Code·Codex·Antigravity 플러그인·스킬·훅을 자동 설정하고, "gye install parsers --yes" 와 "gye doctor --no-lsp" 결과를 알려줘.` |
| **통합 업데이트** | `gye self update` | `"gye self update" 와 "gye doctor --no-lsp" 로 CLI와 모든 AI 도구(Claude Code·Codex·Antigravity) 플러그인·스킬·훅을 최신 버전으로 맞추고 결과를 알려줘.` |
| **깔끔 삭제** | `gye self uninstall --dry-run` → `--yes` | `먼저 "gye self uninstall --dry-run" 으로 제거 대상과 보존되는 위키·작업 일지·GitHub 자료를 보여 주고, 확인하면 "gye self uninstall --yes" 로 제거해줘.` |

### (1) 코드 바꾸기 전 영향 범위 확인
```text
check_refund_window 함수(또는 orders 테이블)를 바꾸려고 해. 위키 기준으로 지우거나 바꾸면 깨질 수 있는 화면·API·작업과 확인되지 않은(gap/미확인) 구간까지 파일:줄·커밋과 함께 알려 줘.
```

### (2) 값이 비는(NULL) 경우 추적
```text
orders.receiver_name 이 비면 어디서 문제가 돼? 생길 수 있는지(모름 포함) 근거 줄과 함께 확인하고, 운영 DB에서 직접 세어 볼 조회 SQL도 제안해 줘.
```

### (3) 정말 안 쓰는 코드/값인지 끝까지 확인
```text
legacy_discount_code 가 등록된 원본 전체에서 정말 하나도 없는지 끝까지 찾아 줘. 읽지 못한 파일이 있으면 "없다"고 말하지 말고 그 목록을 알려 줘.
```

### (4) 저장소 추가 및 지도 그리기
```text
현재 폴더의 저장소를 이 위키(또는 ../team-wiki/kb)에 소스로 추가하고, 지도를 그려서 연결 안 된 빈 곳(gap) 목록을 정리해 줘. trust가 필요하면 실행할 명령만 알려 줘.
```

### (5) 분야를 좁혀 토큰 아끼며 검색
```text
환불 정책을 코드와 결정 기록에서만(--category code,decision) 찾고, 작업 일지는 빼고(--exclude-category log) 짧게 요약해 줘.
```

### (6) 키워드·일상어 매핑 (opt-in 시 Jev · 읽기 전용 AI CLI 활용)
```text
검색에 잘 안 걸리는 낱말이 있는 것 같아. gye words --ask(또는 keyword-chooser.toml에 auto_cli를 켰다면 gye words --auto)로 확실한 단어와 자동 분류·검토된 단어를 먼저 정리하고, 남은 애매한 단어만 검토 절차대로 연결해 줘.
```

### (7) 수정할 파일의 교훈 먼저 확인
```text
src/pay/webhook.py 를 고치기 전에 관련 교훈이 있는지 원문 그대로 보여 주고, 적용할 점을 한 줄로 먼저 말해 줘.
```

### (8) 실수·수정을 바로 교훈으로 고정
```text
아니, 결제 웹훅은 멱등성 키 검사부터 해야 한다고 했잖아. 이 교훈을 src/pay/webhook.py 파일에 걸어서 바로 남겨 줘.
```

### (9) 영향 지도와 전후 화면 보고서 만들기
```text
impact-report 스킬로 환불 정책 변경의 영향 지도와 전후 화면 보고서를 만들어 줘. mark_diagram.py와 mark_screen.py로 HTML을 만들고, 각 변경의 근거와 아직 확인하지 못한 연결을 표시해 줘.
```

> **팁:** `gye words --ask`와 선택형 Jev 분류기 설정은 [자세한 설정과 규격][reference-선택형-키워드-분류기-jev]을 보세요. CLI로 직접 `--category`·`--quick`·`--max-bytes`를 쓰는 법은 [물어보기](ask.md)에 있습니다.

[reference-선택형-키워드-분류기-jev]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#선택형-키워드-분류기-jev
