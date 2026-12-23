# Figma · Confluence · Jira 작성·제작 규격 (원본 링크 필수 + `kag.yaml` 커스터마이징)

모든 외부 출처 단위(`.unit.md`)는 **원본 링크(`origin_url`)가 필수**이며, 근거 조회(`scripts/answer.py`)와 AI 검증(`--validate-file`)에서 그대로 인용됩니다. 모든 기본값은 루트 [`kag.yaml`](../kag.yaml)(또는 `<kb_dir>/kag.yaml`)에서 수정할 수 있습니다.

## 1. Figma 제작 규격 (`conventions.figma`)

| 항목 | 기본값 (`kag.yaml`) | 이유 |
|---|---|---|
| **원본 링크 필수** | `require_origin_url: true` | `figma.com/` 및 **`node-id=` 포함 필수** (전체 캔버스 링크 거부) |
| **허용 그룹 단위** | `SECTION`, `FRAME`, `COMPONENT`, `COMPONENT_SET` | 추적 가능한 화면·컴포넌트 단위 유지 |
| **최대 이미지 크기** | `max_dimension_px: 4096`, `max_bytes: 10485760` (10 MiB) | `design_unit.py`가 헤더 파싱으로 초과 시 거부 |
| **이름 규칙** | `naming_regex: "^[A-Za-z0-9가-힣._-]+(?:/[A-Za-z0-9가-힣._-]+)*$"` | OS 간 파일명 안전성 보장 |
| **표준 본문 양식** | `## 요약`, `## 구성 및 문구`, `## 상태 및 동작` | 비정형 텍스트 입력 시 자동 래핑 |

## 2. Confluence 작성 규격 (`conventions.confluence`)

| 항목 | 기본값 (`kag.yaml`) | 이유 |
|---|---|---|
| **원본 링크 필수** | `require_origin_url: true` | `http(s)://.../pages/<id>` 또는 `?pageId=<id>` 필수 |
| **표준 본문 양식** | `## 개요`, `## 결정 및 규칙`, `## 연관 코드·화면` | 규칙과 Cross-Repo 연결 즉시 추출 |
| **라벨 필수** | `require_labels: true` | Confluence 라벨 → KAG 키워드 스키마(`concept`·`term`·`node_concept`) |
| **리비전 선확인** | `revision_check_first: true` | `?expand=version` 1회 호출로 변경 페이지만 재수집 |
| **첨부 이미지 한도** | `max_image_px: 4096` | 바이너리는 외부 캐시(`0700`/`0600`) 전용 보관 |

## 3. Jira 티켓 작성 규격 (`conventions.jira`)

| 항목 | 기본값 (`kag.yaml`) | 이유 |
|---|---|---|
| **원본 링크 필수** | `require_origin_url: true` | `http(s)://<host>/browse/<TICKET-KEY>` 형식 및 키 일치 검증 |
| **티켓 키 규칙** | `key_regex: "^[A-Z][A-Z0-9_]*-[0-9]+$"` | 예: `PROJ-101` |
| **표준 본문 양식** | `## 배경 및 목적`, `## 요구사항 및 완료 조건`, `## 연관 코드·문서·화면` | ADF 본문 변환 시 자동 구조화 + 연결 티켓·원본 링크 기록 |
| **라벨 또는 상태 필수** | `require_labels_or_status: true` | 라벨/컴포넌트/상태 → KAG 키워드 스키마 등록 |
| **첨부 이미지 한도** | `max_image_px: 4096` | 바이너리는 외부 캐시(`0700`/`0600`) 전용 보관 |

### Jira 표준 양식 예시
```markdown
# [PROJ-101] 환불 확인 모달 정책 정리
unit_id: jira-proj-101
unit_kind: ticket
version: 2026-12-20T09:00:00Z
connector: jira
origin_url: https://jira.example.com/browse/PROJ-101
ticket_key: PROJ-101
ticket_status: In Review
keywords: 환불, 결제, in review

## 배경 및 목적
결제 취소 요청 시 사유 선택 없이 환불이 진행되는 문제를 막는다.

## 요구사항 및 완료 조건
- 환불 사유를 선택해야 확인 버튼이 활성화된다.

## 연관 코드·문서·화면
- 원본 링크: https://jira.example.com/browse/PROJ-101
- Figma: https://www.figma.com/design/DemoFile123/App?node-id=12-34
- Confluence: https://docs.example.com/wiki/spaces/ARCH/pages/1001
```

## 4. 규격 검사 & 커스터마이징
```bash
uv run scripts/sync.py config --kb kb
```
`kag.yaml`(전체 기본값) 또는 `kb/kag.yaml`(특정 KB만 덮어쓰기)을 편집해 섹션 이름·최대 해상도·명명 규칙을 팀에 맞게 바꾸세요. `answer`의 `unverified_badge`·`require_locator`·`require_commit_or_version`은 루트 `kag.yaml`에서만 읽습니다. 받은 KB가 답의 표시를 바꾸지 못하게 하기 위해서입니다.
