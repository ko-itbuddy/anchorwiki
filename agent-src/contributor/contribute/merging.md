# Merging and pushing

- Put tasks that do not overlap on one PR branch as separate commits, pass the chosen tests first and push once; while its checks run, push nothing and gather the repairs. Send only an urgent repair of a guard or a hook by itself. <!-- lesson:17d7be --><!-- lesson:c03919 -->
- After a merge or a move, and before the wide tests, find the names that tests give as text, such as in `mock.patch("...")`, and that are gone. <!-- lesson:3cd86c -->

## Maintainers

- Before you merge somebody else's pull request, run every check of the push on its commits (author, private words in messages and in diffs, audit), so that all exceptions are asked for at once. <!-- lesson:66fcc2 -->
- Merge a PR when GitHub's checks are green, run the Windows tests after the merge and repair forward, and go on with other work while checks run. <!-- lesson:10e874 -->

## 커밋 검증

- 합치거나 묶음을 적용한 직후 모듈 import, mypy, 정규식 제한, 출력의 명령 표기, 명령 목록을 확인한다. 변수 이름이나 분기를 손볼 때도 `possibly-undefined` 검사가 켜진 상태로 mypy 종료 코드 0을 확인한다. `run_git` 호출을 추가할 때는 `git_env.py`의 허용 옵션을 읽고 `rev-parse`에 어댑터가 추가하는 플래그를 반복하지 않는다. <!-- lesson:c3393f --><!-- lesson:b3a58e --><!-- lesson:b78fec --><!-- lesson:03132f -->
- 비공개 낱말 검사는 `settings_dir()`에서 목록을 찾아 기준 이후 커밋의 메시지와 변경을 모두 검사한다. `runpy.run_path`로 `tests/verify.py`의 `places_with`를 불러올 수 있다. 출력에는 발견 건수만 남긴다. <!-- lesson:f7a29a --><!-- lesson:b3aba3 --><!-- lesson:9e06f9 -->
