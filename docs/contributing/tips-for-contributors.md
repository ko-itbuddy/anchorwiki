# 기여 전 검증

1. `before-change`로 현재 저장소의 KB와 `@work`의 파일별 교훈을 확인한다. 작업 범위와 필요한 검사를 정하고, 변경 전 재현에 사용한 명령과 종료 코드를 기록한다.
2. 새 Linux 검증 트리에는 기준 커밋, 검사할 커밋, 실제 원격의 `main`을 준비한다. 잠금 파일대로 의존성을 설치하고 커밋 SHA별로 검사 결과를 남긴다. Mac에서는 diff와 AST, 비공개 낱말 검사를 실행한다.
3. 출력이나 저장 형식이 바뀌면 최소 표본을 실제 CLI와 저장 경계까지 통과시킨다. 기존 데이터와 새 데이터, 거절 사례, 재시도 결과를 확인한다.
4. `grounded-pr-review`에는 인용과 재현 명령을 남긴다. 이미 해결한 항목, 열린 항목, 다음 검증은 `context-pack`에 담는다.
5. 반복한 교훈은 `lesson-harvest`에서 모은다. 출처와 적용 범위를 확인하고, 기존 지시와 겹치는 문장은 그 자리에서 고친다. 스킬과 문서에 옮긴 교훈은 해당 문장에 원래 교훈 ID를 붙여 추적한다.

[테스트](../../agent-src/contributor/contribute/testing.md) · [저장과 검색](../../agent-src/contributor/contribute/stored.md) · [파서와 한도](../../agent-src/contributor/contribute/limits.md) · [커밋](../../agent-src/contributor/contribute/merging.md)
