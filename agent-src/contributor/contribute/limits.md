# Text of strangers, limits, and what leaves the computer

- When every output is changed in one place, first list the places where a person decides by what is shown, and test that they still show all of it. <!-- lesson:e8ff0b -->
- In data that goes to others, copy no value that the program made (ids, hashes, numbers, keys): make new ones, and copy only text that a person has seen. <!-- lesson:5b59d6 -->
- Where untrusted text decides the amount of work, cap step counts, depth and length from the start, and assert step counts rather than wall-clock time in tests (`tests/test_slow_files.py`). <!-- lesson:068db4 -->
- In preflight checks such as `promote.py`, test specific person-refutation reasons (`_refused`) before generic non-pass review checks so the original refusal message is preserved. <!-- lesson:eb6821 -->
- Write numeric or time ranges with a hyphen (`15-25`) or words instead of a tilde (`~`), which Markdown can swallow as strikethrough. <!-- lesson:5445ee -->

## 파서와 위치 정보

- 코드·템플릿·에셋 리더에서는 구문 트리, 표준 파서, 문자열 연산을 쓴다. `tests.test_fewer_regular_expressions`를 실행하고, 리뷰에는 기준 SHA와 대상 SHA의 AST 호출 수 및 델타를 적는다. 반복이 든 선택 분기는 빈 대안을 사용하고 컴파일된 패턴 트리에서 중첩 수량자를 검사한다. <!-- lesson:46d69e --><!-- lesson:f3dc2b --><!-- lesson:652c39 -->
- 중첩 식은 순회 중 열린 식과 닫힌 구간을 따로 기록하고 입력 끝에 남은 열린 식만 진단한다. 정상 속성과 다음 태그를 삼킨 속성의 트리를 비교한 뒤 손상 구간만 바이트 위치를 보존해 상한을 두고 재파싱한다. 여러 줄 정상 태그와 연속 오류 뒤 정상 태그까지 참조 및 원래 줄을 대조한다. <!-- lesson:cf852a --><!-- lesson:3b64da --><!-- lesson:4f4501 --><!-- lesson:6f2bdc --><!-- lesson:78bc18 -->
- UXML에는 접두사가 없는 self-closing `Style` 두 개를 연달아 넣는다. 오류 노드의 태그와 닫힘 토큰을 확인하고, 그룹 끝까지 순회해 두 참조와 줄을 반환하는지 검사한다. PHP는 네임스페이스가 서로 다른 두 클래스에 같은 `use` 별칭을 붙여 검증한다. <!-- lesson:6f7853 --><!-- lesson:ac3da4 --><!-- lesson:6c5fa2 --><!-- lesson:47f03a -->
- HTML·HTM 프로토타입 주석은 마스킹된 바이트를 비교한다. 인용 속성 안과 `textarea`, `script` 안의 표식은 구문 노드와 조상을 확인한다. 내부 주석 뒤 속성에 양쪽 표식을 넣고 실제 바깥 종료 표식의 유무를 시험한다. 일반 링크 경로와 줄은 XHTML 픽스처에서 확인한다. <!-- lesson:407339 --><!-- lesson:35abf5 --><!-- lesson:21b27b --><!-- lesson:2c8ca1 --><!-- lesson:4a2394 -->
- 한국어 낱말 경계는 목적격 등 조사가 붙은 이름과 영문·숫자로 끝나는 기술 용어에서 확인한다. 값 가림과 제어 문자 표시는 정상 값의 탐지를 먼저 확인한 뒤 값 범위 밖에 제어 문자를 넣어 출력까지 확인한다. <!-- lesson:bc6828 --><!-- lesson:261869 --><!-- lesson:c6a6b5 -->
