## 변경 요약 / What changes
-

## 사용자에게 달라지는 점 / One sentence for users
<!-- 관리자가 CHANGELOG.md로 옮깁니다. A maintainer moves it into CHANGELOG.md. -->
-

## 이슈 / Issue
<!-- 맡은 작업의 번호와, 이 PR로 끝나는 이슈의 번호. 오타는 비워 둡니다. The task you took and the issues this settles; empty for a typo. -->
- #

## 관련 유형
- [ ] 새 도메인 팩 / 커넥터 / 어댑터
- [ ] 버그 수정 / 보안 / 테스트
- [ ] 문서 / 다국어 번역
- [ ] 플러그인 / 에이전트 투영 (`agent-src/`)

## PR 전 검증 (종료코드 0 확인)
- [ ] `uv run --extra map --extra ddl python tests/ready_for_pr.py`의 마지막 줄이 `READY`입니다 / its last line says `READY`

## 확인
- [ ] 이 PR의 대상 브랜치(base)가 이슈의 마일스톤과 같은 `release/X.Y.Z`입니다 / the base is the `release/X.Y.Z` of the issue's milestone
- [ ] 모든 커밋에 `Signed-off-by`가 있습니다 (`git commit -s`)
- [ ] 회사 데이터, 내부 주소, 비밀번호, 토큰이 들어 있지 않습니다
