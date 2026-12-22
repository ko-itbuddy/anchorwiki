# code-repo 검토자 체크리스트 (v1)

작성자의 설명을 보지 않고 대상 행과 근거 원문만으로 반박을 시도한다.

1. 근거 위치(`path:line@commit` 또는 `doc_id#section`)를 `Source` / `Drift` 로 직접 읽었을 때 내용이 실제 주장과 일치하는가?
2. `code` 근거의 경우 함수명·조건문·반환값이 `label` 및 `summary` 와 모순되지 않는가? (예: "7일 이내" 라고 적었는데 코드가 `> 14` 면 `refuted`.)
3. `Drift` 결과가 `changed` 또는 `gone` 이면 `refuted` 로 판정한다.
4. `term` 행은 해당 한국어·일상어 표현이 개념(`concept`)의 실제 의미와 정확히 맞는지 확인한다.
5. `gap` 행의 `state` 가 `none` 이면 "이 호출은 `candidates` 중 어느 것도 아니다" 라는 주장이다. 호출하는 값의 타입이나 import 를 직접 읽고, 후보 중 하나라도 맞으면 `refuted` 로 판정한다.
6. 근거가 없거나 원문만으로 진위를 가릴 수 없으면 `unresolved` 로 남긴다.
