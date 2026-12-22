# RAG vs CAG vs KAG — 왜 AnchorWiki인가?

AI 에이전트가 여러 Git 저장소(**Cross-Git-Repo**), Figma 화면·컴포넌트, Confluence 위키, 규정을 정확히 읽고 답하게 만드는 세 가지 대표 방식을 비교합니다.

## 1. 한눈에 비교

| 비교 항목 | RAG (Retrieval-Augmented Generation) | CAG (Cache/Context-Augmented Generation) | **KAG (Knowledge Augmented Generation — 본 저장소)** |
|---|---|---|---|
| **핵심 방식** | 문서를 임베딩해 벡터 DB에 넣고 유사 조각 검색 | 전체 문서·코드를 긴 컨텍스트 창/캐시에 통째로 적재 | **정규 그래프 DB(SQLite) + FTS5 + 키워드 개념망 + 결정론적 근거 앵커** |
| **Cross-Git-Repo 추적** | 레포 A→B 호출·계약 관계가 청크 경계에서 끊김 | 여러 레포가 커지면 창 한도·비용·주의력 저하 폭발 | `Expand` / `Path` 연산자로 **멀티홉 Cross-Repo 경로**를 정확히 추적 |
| **인프라·API 키** | 벡터 DB + 임베딩 모델 + GPU/API 키 | 대용량 프롬프트 캐시/고가 장기 컨텍스트 API | **서버 0 · 벡터 DB 0 · API 키 0** (Python stdlib + SQLite + Git) |
| **변경 감지(신선도)** | 바뀐 파일·조항이 구버전 청크와 섞여 오답 유발 | 매번 전체 재주입하거나 수동으로 캐시 무효화 | **Git 커밋 해시·문서 Revision·이미지 SHA-256**으로 정적 도구가 AI 호출 0회로 선제 동기화 |
| **근거·버전 정밀도** | "대략 이 문서 근처" 수준, 줄 번호·커밋 해시 부재 | 인용 누락/환각 발생 시 검증 비용이 높음 | **`AnswerPacket` DB 원천 출력**(`파일:라인` + `git:<sha>` / `rev:<n>` + `[confirmed:model]`·`[confirmed:person]`/`[heuristic:미확인]`) |
| **AI 토큰 비용** | 매 검색마다 임베딩 + 많은 청크 투입 | 매우 높음 (문서 규모에 비례해 폭증) | **최소** (정적 파이썬이 찾고 정렬하고 AI는 최종 해설만 수행) |

## 2. 왜 Cross-Git-Repo 환경에서 RAG와 CAG가 무너지는가?

1. **서로 다른 저장소와 문서의 연결 고리**
   - 예: `auth-repo`의 토큰 검증 함수 ↔ `order-repo`의 주문 생성 API ↔ Figma `refund-modal` 화면 ↔ Confluence 배포 정책 페이지.
   - RAG는 문장이 비슷한 조각을 뽑을 뿐 "누가 누구를 호출·참조하는지" 알지 못합니다.
2. **바뀐 코드·문서의 즉시 감지**
   - 코드 한 줄만 바뀌어도 커밋 해시(`git:<sha>`)와 블롭 해시(`blob:<sha>`)가 바뀝니다.
   - AnchorWiki는 `scripts/sync.py`가 **AI 호출 0회**로 커밋·리비전·이미지 해시 변화를 먼저 감지해, 이동된 라인은 자동으로 갱신하고 내용이 바뀐 행은 `heuristic`(미확인)으로 내립니다.
3. **DB 원천 결과 → AI 해설 분리**
   - AI가 기억이나 추측으로 답하는 대신 `scripts/answer.py`가 먼저 SQLite에서 **근거 명세표(출처·위치·버전·신뢰도)**를 만들고, AI는 그 검증된 패킷만 사용자 언어로 쉽게 설명합니다.

## 3. 정적 도구로 AI 토큰을 아끼는 4단계

1. **사전 동기화 (`sync.py`)**: Git `HEAD`, Confluence `?expand=version`, Figma `?depth=1`만 1회 가볍게 확인(AI 호출 0회).
2. **단위 저장 (`design_unit.py`)**: 전체 캔버스/위키 덤프 금지 — 변경된 Frame/Component/페이지 단위(`<= 4096px`)만 외부 캐시에 저장.
3. **결정론적 조회 (`answer.py`)**: FTS5 + 키워드 개념망(`term`→`concept`→`node_concept`) + BFS 그래프 경로로 결과 표를 생성(AI 호출 0회).
4. **경량 AI 해설·검토**: 읽기/요약은 `haiku` / `gpt-5.1-codex-mini` / `flash_lite` / `gemini-2.5-flash-lite` 또는 무료 로컬 `ollama`가 담당하고, `kb-reviewer`는 반박 검토에만 투입.
