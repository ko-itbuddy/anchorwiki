## 변경 요약
-

## 관련 유형
- [ ] 새 도메인 팩 / 커넥터 / 어댑터
- [ ] 버그 수정 / 보안 / 테스트
- [ ] 문서 / 다국어 번역
- [ ] 플러그인 / 에이전트 투영 (`agent-src/`)

## PR 전 검증 (종료코드 0 확인)
- [ ] `uv run python -m unittest discover -s tests`
- [ ] `uv run scripts/project.py --check`
- [ ] `uv run scripts/check.py --kb examples/shop/kb`
- [ ] `uv run scripts/security_audit.py`

## 확인
- [ ] 모든 커밋에 `Signed-off-by`가 있습니다 (`git commit -s`)
- [ ] 회사 데이터, 내부 주소, 비밀번호, 토큰이 들어 있지 않습니다
