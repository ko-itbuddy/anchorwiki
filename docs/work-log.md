# 작업 일지

하루에 한 일, 결정, 미룬 일, 답을 기다리는 일, 교훈을 날짜별 파일에 한 줄씩 적으면, `anc log index`가 한 줄을 KB의 행 하나로 옮깁니다. 그러면 날짜·프로젝트·마감일로 찾을 수 있고, 답에 파일과 줄 번호가 나옵니다. AI를 부르지 않고, git과 네트워크도 쓰지 않습니다.

## 시작하기

일지는 비공개 KB에만 적을 수 있습니다. 팀 KB와 따로 만드세요.

```bash
uv run scripts/init.py --pack packs/work-log --kb ~/anchorwiki/work
uv run scripts/peers.py name --name work --visibility private --kb ~/anchorwiki/work
mkdir ~/anchorwiki/work/log
```

`log` 폴더에 `2026-12-14.md`처럼 날짜로 된 파일을 만들고 적은 뒤 실행합니다.

```bash
uv run scripts/log.py index --kb ~/anchorwiki/work
uv run scripts/build.py --kb ~/anchorwiki/work
```

## 한 줄 적는 법

```markdown
# 2026-12-14

## 한 일
- [shop] 환불 기한 계산을 고침 (result: 시험 12개 통과, by: person) ^k3f9

## 결정
- [shop] 환불 기한은 7일로 한다 (decided_by: 운영 담당, why: 5일은 짧다는 문의가 많음, rejected: 5일 (배송이 늦으면 모자람))

## 미룬 일
- [library] 연체 알림 문구 다듬기 (due: 2026-12-18) ^t5m1

## 답 대기
- [shop] 부분 환불도 받나? (whom: 운영 담당, default: 받지 않음)

## 교훈
- [shop] 공휴일을 빼지 않아 하루 짧았다 -> 공휴일이 든 주로 먼저 시험한다 (when: 날짜 계산을 고칠 때, from: ^k3f9)
```

- 줄은 `- [프로젝트] 내용`으로 시작합니다. 괄호 안의 `이름: 값`은 없어도 되고, 줄 끝에 둡니다.
- 줄 끝의 `^k3f9`는 그 줄의 번호입니다. 적지 않으면 `index`가 파일에 써 넣고 알려 줍니다.
- 들여 쓴 줄은 바로 위 줄에 딸린 설명이 됩니다.
- 교훈은 `일어난 일 -> 다음에 할 일`로 적고, 양쪽이 다 있어야 합니다.

| 제목 | 쓸 수 있는 이름 |
|---|---|
| 모든 줄 | `by`, `on`(파일 날짜와 다른 날), `ticket`, `link`, `repo`, `commits`, `files`, `sessions`, `from`(이어진 줄의 번호) |
| 한 일 | `result`, `ends`(끝낸 일의 번호) |
| 결정 | `decided_by`, `why`, `rejected`(여러 번 가능), `replaces`(바꾼 결정의 번호), `state`, `question`, `owner`, `default` |
| 미룬 일 | `due`, `remind_on` |
| 답 대기 | `whom`, `default` |
| 교훈 | `when`, `check_on`, `corrects`(바로잡은 교훈의 번호) |

미룬 일이나 답 대기를 끝내려면 옛 파일을 고치지 않고, 끝낸 날의 「한 일」에 `(ends: ^t5m1)`이라고 적습니다.

## 누가 적었는지와 신뢰도

| `by` | 답에 나오는 표시 |
|---|---|
| `person` | `tool-checked` |
| `git` | `tool-checked`. `repo`와 `commits`를 함께 적어야 합니다. `index`는 git을 부르지 않으므로 커밋이 정말 있는지는 확인하지 않습니다 |
| `agent` | `미확인`. 사람이 검토해 확정하기 전까지 그대로입니다 |
| 없음 | `미확인` |

`tool-checked`는 행이 그 줄에 적힌 대로라는 뜻이지, 적힌 내용이 사실이라는 뜻이 아닙니다. 누가 `by: person`이라고 적었는지도 프로그램은 알 수 없습니다. AI가 끝냈다고 적은 일은, 사람이 적은 일이었더라도 `미확인`이 됩니다.

## 읽지 못한 줄

읽지 못한 줄은 파일과 줄 번호, 이유를 알려 주고 뺍니다. 나머지 줄은 들어갑니다. 빠진 줄의 내용은 출력하지 않습니다.

| 종료코드 | 뜻 |
|---|---|
| 0 | 모든 줄이 들어감 |
| 5 | 일부 줄이 빠지고 나머지는 들어감 |
| 1 | KB에 아무것도 쓰지 않음(비공개가 아닌 KB, 합치다 생긴 충돌 표시, 날짜 파일 없음, 읽는 동안 바뀐 파일) |

- 비밀번호나 토큰처럼 보이는 값이 있는 줄은 뺍니다. 값은 일지 파일에 그대로 남아 있으니 직접 지우세요.
- 줄을 지워도 행은 남고, 지금 내용으로는 보이지 않습니다. 행까지 없애는 명령은 `index`가 알려 줍니다.
- 같은 파일을 다시 넣으면 아무것도 바뀌지 않습니다.
