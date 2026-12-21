# jira-tickets 검토자 체크리스트 (v1)

- `.unit.md`의 `ticket_key`와 `origin_url`(`https://.../browse/<KEY>`)이 실제 Jira 티켓과 일치하는지 확인한다.
- 본문에 `## 배경 및 목적`, `## 요구사항 및 완료 조건`, `## 연관 코드·문서·화면` 양식이 갖춰져 있는지 확인한다.
- 상태(`ticket_status`)나 설명 해시가 바뀌었는데 구버전을 근거로 삼았으면 `refuted` 로 판정한다.
- 근거가 비어 있거나 원본 링크로 확인되지 않는 주장은 `unresolved` 로 남긴다.
