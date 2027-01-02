# Changing what is stored or indexed

- When you change how rows are stored, keep one test that takes every kind of row that can have evidence, a review or times through the store; the example wikis do not hold every kind. <!-- lesson:091a5d -->
- When you change what is stored or indexed, run `uv run scripts/eval.py --kb <folder>` before and after, and do not push when fewer answers are right. <!-- lesson:b46eaf -->
- When something you added made answers worse, take it out or repair it there; do not hide it by changing another part, such as the ranking. <!-- lesson:719085 -->
- Before a large replacement, measure on real records how much it gains, and leave it when that is little. <!-- lesson:44d41b -->
- Before a shared wiki is pushed, register its sources by a place relative to the wiki, and check in a fresh clone that the search finds them. <!-- lesson:557f62 -->
- In domain helpers that read row attributes (such as `attrs_of`), handle both missing `attrs_json` keys on normalized `sqldump-6` rows (`row.get("attrs_json")`) and in-memory `Mapping` values. <!-- lesson:15111f -->
- When writing a reader for a new storage format, list everything the old reader refused, plant each case in the real shape of the new format, and verify that the refusal message and file stay the same. <!-- lesson:6c9323 -->
- Never set `git merge=union` on files whose lines can be deleted or renamed; test a merge where one side deletes or renames a line while the other adds beside it. <!-- lesson:54b0a1 -->
- A setting that changes what is read of a source belongs in the digest of the source state (`source_states` in `update_uc.py`). Test it: update, change the setting, update again. <!-- lesson:d927cf -->
- A mark that decides the order of a queue has to outlive the pruning of the history. Run the real ordering over a span longer than the keep period. <!-- lesson:b71ce8 -->

## 팩, 검색, 캐시

- 새 팩의 초기 마이그레이션은 `uv run scripts/pack.py new`가 만드는 `0001_init.toml`을 쓴다. 기존 타입과 관계를 공유하면 `code-repo`와 writer를 맞추고 `test_several_packs`, `test_category_filters`, `test_relation_catalogue`, `test_skill_examples_run`을 확인한다. 코덱 대역에서도 원래 팩을 사용하고 적용할 마이그레이션이 없다는 성공 결과를 제공한다. <!-- lesson:c56550 --><!-- lesson:92010c --><!-- lesson:4b24fc -->
- 새 팩 노드가 검색에 참여하면 실제 원문 종류와 열 타입을 선언한 픽스처로 SQLite를 재구축하고 기존 인용과 함께 결과를 확인한다. 반박된 행을 제외한 뒤 같은 개념의 다른 말이 여전히 실제 answer 경로에서 검색되는지 확인한다. 제목 전용 원본은 표시된 강한 chunk와 추출된 DOCUMENT를 함께 본다. <!-- lesson:9c0b3a --><!-- lesson:dd5964 --><!-- lesson:6d323c -->
- 문서 우선순위 변경에서는 정책, 열린 결정, 확정 행과 발췌를 섞고 입력을 뒤집는다. 쿼리의 `document_first`가 붙은 우선 발췌가 이동해도 일반 발췌는 바로 앞 행과 함께 있는지 최종 번들에서 확인한다. <!-- lesson:834914 --><!-- lesson:d5aac4 --><!-- lesson:c030ff -->
- 캐시나 상태 형식이 바뀌면 파일 이름을 바꾸고 같은 캐시에서 구판·신판·구판의 종료 코드 0을 확인한다. 개발판의 HOME, 설정, 캐시 경로는 분리한다. 증분 문서 캐시는 문서마다 크기 하한을 두지 않고 전체 용량, 통계, purge로 관리하며 작은 문서의 원본 읽기 횟수를 확인한다. <!-- lesson:b5eef8 --><!-- lesson:b8401c --><!-- lesson:3767c0 -->
- 캐시 팩터리에 실패를 주입해 원본 읽기가 계속되고 실패한 초기화를 반복하지 않는지 확인한다. 정리·교체에서 `lstat`의 `FileNotFoundError`만 부재로 처리한다. 새 사본 게시 후 백업을 지우고 POSIX에서는 단계별 `dir_fd`를 사용한다. <!-- lesson:45d5e3 --><!-- lesson:294a33 -->
- 래퍼의 `__getattr__` 범위를 줄이면 실제 위임 대상도 확인하고 `test_codec_contract`, `test_many_sessions`를 실행한다. 복원 작업을 앱으로 옮길 때 임시 경로와 스냅샷 생명주기는 조립 코드에서 관리하고 앱에 주입한다. 통합 시험에 앞서 `test_layers`로 확인한다. <!-- lesson:562738 --><!-- lesson:9a3483 -->
