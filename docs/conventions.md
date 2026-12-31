# Figma · Confluence · Jira 작성·제작 규격 (원본 링크 필수 + `kag.yaml` 커스터마이징)

모든 외부 출처 단위(`.unit.md`)는 **원본 링크(`origin_url`)가 필수**이며, 근거 조회(`scripts/answer.py`)와 AI 검증(`--validate-file`)에서 그대로 인용됩니다. 모든 기본값은 루트 [`kag.yaml`](../kag.yaml)(또는 `<kb_dir>/kag.yaml`)에서 수정할 수 있습니다.

## 1. Figma 제작 규격 (`conventions.figma`)

| 항목 | 기본값 (`kag.yaml`) | 이유 |
|---|---|---|
| **원본 링크 필수** | `require_origin_url: true` | `figma.com/` 및 **`node-id=` 포함 필수** (전체 캔버스 링크 거부) |
| **허용 그룹 단위** | `SECTION`, `FRAME`, `COMPONENT`, `COMPONENT_SET` | 추적 가능한 화면·컴포넌트 단위 유지 |
| **최대 이미지 크기** | `max_dimension_px: 4096`, 10 MiB (설정 없음) | `design_unit.py`가 헤더 파싱으로 초과 시 거부 |
| **이름 규칙** | `naming_regex: "^[A-Za-z0-9가-힣._-]+(?:/[A-Za-z0-9가-힣._-]+)*$"` | OS 간 파일명 안전성 보장 |
| **표준 본문 양식** | `## 요약`, `## 구성 및 문구`, `## 상태 및 동작` | 비정형 텍스트 입력 시 자동 래핑 |

## 2. Confluence 작성 규격 (`conventions.confluence`)

| 항목 | 기본값 (`kag.yaml`) | 이유 |
|---|---|---|
| **원본 링크 필수** | `require_origin_url: true` | `http(s)://.../pages/<id>` 또는 `?pageId=<id>` 필수 |
| **표준 본문 양식** | `## 개요`, `## 결정 및 규칙`, `## 연관 코드·화면` | 규칙과 Cross-Repo 연결 즉시 추출 |
| **라벨 필수** | `require_labels: true` | Confluence 라벨 → KAG 키워드 스키마(`concept`·`term`·`node_concept`) |
| **리비전 확인** | 설정 없음 | `connect.py confluence status`가 버전만 물어, 다시 가져올 페이지인지 알려 줌 |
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

---

## 5. 가져올 때 알아 둘 것

### 빠진 것은 알려 줍니다

`connect.py sync`와 `list`는 가져오지 않은 것을 `WARN connect <서비스> not taken: …`으로 알려 줍니다. 가져온 글에도 「가져오지 않은 것」 줄로 남습니다. 취소선을 그은 글은 `~~옛 기한 3일~~`처럼 표시해 지금 규칙과 구분합니다.

| 서비스 | 가져오는 것 | 가져오지 않고 알리는 것 |
|---|---|---|
| Figma | 화면에 보이는 모든 글자, 글자와 버튼에 걸린 주소, 주석, 개발 상태 메모, 컴포넌트 설명과 문서 주소, 화면 그림 | 숨긴 글자, 끼워 넣은 외부 화면, 받지 못한 그림, 부품 속성, 변수 이름 |
| Confluence | 본문의 글, 표, 코드, 할 일, 링크, 날짜, 본문 그림과 그 설명, 라벨 | 댓글, 그림이 아닌 첨부, 다른 곳의 내용을 보여 주는 매크로, 언급한 사람 이름 |
| Jira | 본문, 상태, 종류, 상위·하위·이어진 티켓과 그 관계, 그림 첨부 | 댓글, 그림이 아닌 첨부, 에픽 아래 티켓 목록, 내용이 있는 다른 칸의 이름 |

Jira의 담당자, 기한, 직접 만든 칸은 내용을 저장하지 않고, 어느 칸에 내용이 있었는지 이름만 알립니다. Figma의 댓글은 다른 요청으로만 읽을 수 있어 읽지도 알리지도 않습니다. Confluence 공간 목록에는 게시된 페이지만 나오고 블로그 글은 나오지 않습니다.

### 필요한 설정과 권한

| 서비스 | 환경 변수 | 권한 |
|---|---|---|
| Figma | `FIGMA_TOKEN` | 개인 토큰의 `file_content:read` 하나 |
| Confluence | `CONFLUENCE_BASE_URL`(Cloud는 `https://<사이트>.atlassian.net/wiki`), `CONFLUENCE_TOKEN`, Cloud는 `CONFLUENCE_EMAIL`도 | 읽을 공간을 볼 수 있는 계정 |
| Jira | `JIRA_BASE_URL`(`https://<사이트>.atlassian.net`), `JIRA_TOKEN`, Cloud는 `JIRA_EMAIL`도 | 읽을 프로젝트를 볼 수 있는 계정 |

Atlassian Cloud에서는 **읽기 권한만 있는 토큰**을 쓰세요. [API 토큰 화면](https://id.atlassian.com/manage-profile/security/api-tokens)에서 「Create API token with scopes」를 고르고, 아래 권한만 넣습니다. Jira와 Confluence는 토큰을 따로 만듭니다.

- **Jira:** `read:jira-work`
- **Confluence:** `read:page:confluence`, `read:space:confluence`, `read:attachment:confluence`, `read:comment:confluence`

범위(scope)를 정하지 않은 토큰도 됩니다. 다만 그 토큰은 계정이 할 수 있는 쓰기와 삭제까지 모두 할 수 있습니다.

범위를 정한 토큰은 `api.atlassian.com`에서만 받아들여집니다([Atlassian 안내](https://support.atlassian.com/confluence/kb/scoped-api-tokens-in-confluence-cloud/)). Gungye Wiki는 먼저 사이트에 묻고, 거절되면 그쪽으로 묻습니다. 따로 설정할 것은 없습니다. 토큰은 이 두 곳에만 보냅니다.

### 토큰을 넣는 곳

토큰은 **직접 연 터미널 창에서** 넣으세요. AI와 대화하는 창에는 넣지 마세요. 대화 기록에 토큰이 남고, AI가 실행한 `export`는 다음 명령까지 이어지지 않습니다.

```bash
read -rs JIRA_TOKEN && export JIRA_TOKEN    # 붙여 넣고 Enter. 화면에 보이지 않습니다
export JIRA_BASE_URL='https://<사이트>.atlassian.net' JIRA_EMAIL='<이메일>'
uv run scripts/connect.py jira sync '<티켓 주소>' --kb <폴더> --source '<이름>'
```

가져오기도 그 창에서 실행합니다. 가져온 글은 파일로 남으므로 그다음부터는 AI가 토큰 없이 읽습니다. Confluence와 Figma도 변수 이름만 바꾸면 같습니다.

### 비용과 요청 수

추가 요금이 드는 기능은 쓰지 않습니다. Jira와 Confluence는 사이트의 기본 REST 호출로만 읽고, Rovo나 Atlassian Intelligence는 부르지 않습니다. Figma도 유료 추가 기능 없이 읽습니다.

Confluence Cloud는 `/wiki/api/v2`로 읽고, 페이지 하나에 요청을 4번(본문, 첨부, 댓글 수 2번) 씁니다. Data Center는 `/rest/api`로 1번에 읽습니다. 그림은 하나에 1번씩 더 씁니다.

Figma는 요금제와 자리에 따라 요청 수를 제한합니다. 화면 하나를 가져오는 데 제한되는 요청을 2번 씁니다. 보기 전용 자리(View, Collab)는 **한 달에 20번**까지라 화면 10개쯤이 한도입니다([Figma 안내](https://developers.figma.com/docs/rest-api/rate-limits/)). 서비스가 요청이 많다고 하거나(429) 잠시 멈췄다며 시간을 알려 주면(5xx) 그만큼 기다렸다가 다시 묻습니다. 5분 넘게 기다려야 하면 멈추고 언제 다시 하면 되는지 말합니다.

### 내 계정으로 확인하기

빠지는 것이 있는지 한 번에 확인합니다. 주소를 한 줄에 하나씩, 3개까지 파일에 적습니다.

```bash
uv run scripts/connect.py confluence check --from addresses.txt
```

글, 제목, 주소는 화면에 나오지 않고 개수와 빠진 글자의 종류만 나옵니다. 가져온 것은 확인이 끝나면 지워지고, 지식 베이스는 바뀌지 않습니다.

실제 계정으로만 알 수 있는 것은 다음과 같습니다. 5분이면 됩니다.

1. **Confluence**: 표, 매크로, 그림이 있는 페이지 하나로 `confluence check`를 실행합니다. `missing=0`이고 `images`가 본문의 그림 수와 같아야 합니다.
2. **Jira**: 직접 만든 칸과 그림 첨부가 있는 티켓 하나로 `jira check`를 실행합니다. `missing=0`이고 「읽지 않은 칸」의 수가 화면에서 내용이 있는 칸과 맞아야 합니다.
3. **Figma**: 링크를 건 글자가 있는 화면 하나로 `figma check`를 실행합니다. `missing=0`, `images=1`이어야 합니다.
4. **목록**: 페이지가 250개를 넘는 공간에 `connect.py confluence list '<공간 주소>'`를 실행하고, 나온 수를 공간의 페이지 수와 비교합니다.
5. **거절**: 토큰의 끝 글자 하나를 바꾸고 1번을 다시 실행합니다. 무엇을 하면 되는지 말하고, 토큰과 주소는 나오지 않아야 합니다.

| 서비스 | 확인한 방법 | 결과 |
|---|---|---|
| Confluence Cloud | 2026-12-24, 로그인 없이 공개 페이지 4개를 `/wiki/api/v2`로 읽음 | 글자 묶음 623개 중 빠진 것 0개. 그림 내려받기는 확인하지 않음 |
| Confluence Data Center | 확인하지 않음 | 공식 문서의 모양으로 만든 시험만 통과 |
| Jira, Figma | 실제 계정으로 확인하지 않음 | 공식 문서의 모양으로 만든 시험만 통과 |
