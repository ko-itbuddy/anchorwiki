# 바뀐 뒤에 맞추기

코드나 문서가 바뀌면 지식 베이스를 다시 맞춥니다. 바뀐 것만 다시 읽습니다.

## 맞추기 전에 물으면

묻기만 하는 사람은 아래 "맞추기" 명령을 실행하지 않아도 됩니다. `answer.py`가 답하기 전에 원격 저장소의 최신 내용과 기록을 비교합니다.

- **줄만 밀렸으면** 새 줄 번호로 답합니다.
- **내용이 바뀌었으면** 그 근거를 표에서 빼고, "4b. 바뀐 원본" 항목에 기록할 때와 지금의 내용을 함께 보여 줍니다.
- **원본을 열 수 없으면** 바뀌었다고 하지 않고, "4d. 확인하지 못한 원본" 항목에 이유와 함께 보여 줍니다. 연결하지 않은 드라이브에 있는 폴더가 그런 예입니다.

새로 생긴 함수와 연결은 지식 베이스를 관리하는 사람이 아래처럼 맞춘 뒤에 나옵니다. 최근에 만든 기능이 안 나오면 그 사람에게 맞춰 달라고 하세요.

## 맞추기

한 번에 한 사람만 하세요. 두 사람이 동시에 맞추면 `kb/dumps`에서 Git 충돌이 날 수 있습니다.

에이전트에게 "KB 최신으로 맞춰 줘. KB 폴더는 ../team-wiki/kb 야."라고 하거나, 직접 실행합니다.

```bash
uv run scripts/update.py --kb ../team-wiki/kb
```

새 커밋 확인부터 문서 읽기, 지도 그리기, 검색 준비, 검사까지 차례로 하고, 단계마다 결과를 한 줄씩 보여 줍니다. 지도를 다시 그릴 때 언어 서버가 필요합니다. 지도를 그대로 두려면 `--no-map`을 붙이세요.

마지막에는 사람이나 AI가 할 일이 몇 개 남았는지 나옵니다. 아무 문제가 없으면 종료코드가 0입니다. 새 지식 베이스에서는 `NOT YET`이 나올 수 있습니다. 기록하거나 검토한 내용이 아직 없어서 그 검사는 하지 않았다는 뜻이고, 종료코드는 0입니다. 다음에 할 일도 함께 나옵니다. `FAIL C3_inputs_present`에 `chunks=0 from`이나 `nodes=0 from`과 소스 이름이 나오면 그 소스에서 아무것도 읽지 못한 것입니다. 폴더와 등록할 때 고른 종류가 맞는지 확인하세요.

읽지 못한 저장소나 파일이 있어도 나머지는 업데이트됩니다. 읽지 못한 것은 `NOT UP TO DATE` 아래에 이유와 함께 한 줄씩 나오고, 전에 저장한 내용이 그대로 남습니다. 이유를 해결하고 같은 명령을 다시 실행하세요. `STOPPED at`으로 멈췄다면 지식 베이스 파일 자체에 문제가 있는 것이라 다시 실행해도 풀리지 않습니다. 위에 나온 `FAIL` 줄을 에이전트에게 보여 주고 원인을 찾아 달라고 하세요.

근거로 든 원본이 바뀌면 확정했던 답은 `미확인`으로 내려갑니다. 사람이 확인한 답도 같습니다. [빈 곳 채우기](fill-gaps.md)에 나온 말로 AI에게 다시 맡기고, 사람의 확인도 다시 남기세요.

## 틀린 내용 지우고 되살리기

에이전트에게 말로 부탁하세요.

```text
보증금 3만 원은 잘못 적은 거야. 지워 줘.
아까 지운 거 되살려 줘.
이거 누가 언제 지웠어?
```

- **바로 지우지 않습니다.** 먼저 무엇이 함께 지워지는지 보여 주고, 그래도 된다고 답해야 지웁니다. 이유도 물어봅니다. 이유는 지운 기록에 남습니다.
- **내용이 바뀐 것이라면 지울 필요가 없습니다.** 새 결정이 생겼으면 새 결정을 적어 달라고 하세요. 옛 결정은 새 결정으로 바뀌었다는 표시가 붙어 남습니다.
- **되살린 내용은 미확인으로 돌아옵니다.** 전에 확정했던 것도 다시 검토해야 합니다.
- **원본 문서나 코드는 그대로입니다.** 문서에 틀린 내용이 있으면 문서를 고친 뒤 위의 "맞추기"를 하세요.
- **지운 글은 Git 기록과 팀원이 받아 간 복사본에 남습니다.** 비밀번호나 토큰을 적었다면 지우는 것으로 끝나지 않습니다. 그 값을 먼저 못 쓰게 만드세요.

지운 것도 아래처럼 팀에 나눠야 다른 사람에게서 사라집니다. 명령으로 직접 하는 방법은 [행을 지우고 되살리기](../reference.md#행을-지우고-되살리기)에 있습니다.

## 자주 묻는 말에 아직 답하는지 확인하기

내용을 더 적으면 비슷한 낱말이 늘어, 잘 나오던 답이 뒤로 밀릴 수 있습니다. 자주 묻는 말과 나와야 할 항목을 파일에 적어 두면 명령 하나로 확인합니다. 함께 들어 있는 쇼핑몰 예제로 해 보려면 아래를 `eval.try.json`으로 저장하세요.

```json
{
  "floor": {"first5": 2},
  "questions": [
    {"question": "환불은 며칠까지 돼?", "expected": ["rule.refund_window"]},
    {"question": "출고 전에 주문을 취소할 수 있어?", "expected": ["rule.cancel_before_ship"]}
  ]
}
```

```bash
uv run scripts/build.py --kb examples/shop/kb
uv run scripts/eval.py --kb examples/shop/kb --eval eval.try.json
```

`expected`에는 나와야 할 항목의 ID를 적습니다(답의 근거 명세표 둘째 열). `"first5": 2`는 5번째 안에 나오는 질문이 2개 이상이어야 한다는 뜻이고, `first`는 1번째, `first20`은 20번째 안입니다. 통과하면 `ok eval`로 시작하는 줄이 나오고 종료코드는 0입니다.

실패를 보려면 `floor`를 `{"first": 2}`로, 첫 질문의 `expected`를 `["rule.partial_refund"]`로 바꿔 다시 실행하세요. 종료코드 1과 함께 이런 줄이 나옵니다.

```text
FAIL eval eval.try.json is below its floor: first 1 < 2
FAIL eval eval.try.json: "환불은 며칠까지 돼?" expected rule.partial_refund, now place 4 (needed 1)
```

4번째에 나오는데 1번째여야 한다는 뜻입니다. 20번째 안에 없으면 `not among the first 20`이라고 나옵니다. 고치는 방법은 둘 중 하나입니다.

- 적어 둔 항목이 맞는 답이면 낱말을 붙입니다. 에이전트에게 "이렇게 물으면 이 항목이 나오게 낱말을 붙여 줘"라고 질문과 ID를 알려 주세요. 붙인 낱말은 검토를 통과해야 순위에 반영됩니다.
- 답이 바뀌어 다른 항목이 맞다면 파일의 `expected`를 고칩니다.

내 지식 베이스의 질문 파일은 KB 폴더 옆의 `eval.json`(`../team-wiki/eval.json`)입니다. 커밋하기 전에 실행하고, 종료코드가 0이 아니면 먼저 고치세요. 자동으로 실행하는 장치는 설치하지 않습니다.

```bash
uv run scripts/eval.py --kb ../team-wiki/kb
```

## 팀에 나누기

```bash
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "Update the team wiki"
git -C ../team-wiki push
```

이제 팀원은 `git -C ../team-wiki pull`로 받은 뒤 바로 물어보면 됩니다.

### 병합 버튼이 충돌이라고 할 때

브랜치를 합치는데 GitHub 같은 곳의 병합 버튼이 `deleted_row.sql`, `row_time.sql`, `note.sql`, `review.sql`에서 충돌을 알리면 내 컴퓨터에서 합칩니다. 내 컴퓨터의 Git은 이 파일들을 양쪽 다 남기며 합칩니다.

```bash
git -C ../team-wiki fetch origin
git -C ../team-wiki switch <내 브랜치>
git -C ../team-wiki merge origin/main
uv run scripts/build.py --kb ../team-wiki/kb
uv run scripts/check.py --kb ../team-wiki/kb
git -C ../team-wiki push
```

올리고 나면 병합 버튼이 다시 눌립니다.

셋째 명령이 `CONFLICT`로 멈추면 두 사람이 같은 줄이나 바로 옆 줄을 고친 것입니다. 먼저 두 사람이 무엇을 했는지 보세요.

**둘 다 새로 더하기만 했다면** 양쪽 줄을 모두 남기고 `<<<<<<<`, `=======`, `>>>>>>>`로 시작하는 줄만 지웁니다. 그다음 `update.py`를 실행하면 줄 순서까지 맞춰집니다. 같은 것을 똑같이 적었다면 하나로 읽습니다. 다르게 적었다면 어느 파일의 몇째 줄인지 알려 주고 멈추니, 틀린 줄을 지우세요.

```bash
uv run scripts/update.py --kb ../team-wiki/kb
git -C ../team-wiki add -A
git -C ../team-wiki commit --no-edit
git -C ../team-wiki push
```

**지우거나 고친 것이 있다면** 파일을 손으로 고치지 마세요. 다른 사람의 상태에서 새 브랜치를 만들어 내 작업을 다시 합니다. 이전 브랜치는 그대로 남습니다. 내가 지운 것이 있었다면 이렇게 합니다.

```bash
git -C ../team-wiki merge --abort
uv run scripts/delete.py --list --kb ../team-wiki/kb
git -C ../team-wiki log --oneline origin/main..HEAD
git -C ../team-wiki switch -c <새 브랜치> --no-track origin/main
uv run scripts/delete.py 'node:<이름>' --reason "<같은 이유>" --kb ../team-wiki/kb --apply
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "겹친 삭제를 다시 적용"
git -C ../team-wiki push -u origin <새 브랜치>
```

- 둘째 명령은 지운 것과 이유, 지운 사람을 보여 줍니다. 그중 내가 지운 것만, 목록에 나온 이름(`node:`나 `edge:`로 시작) 그대로 다시 지웁니다. 셋째 명령은 아직 `main`에 없는 내 커밋을 모두 보여 줍니다.
- `main`에서 바로 작업했다면 넷째 명령 대신 `git -C ../team-wiki branch -m main <이전 작업>`과 `git -C ../team-wiki switch -c main origin/main`을 차례로 실행하고, 마지막은 `git -C ../team-wiki push origin main`으로 올립니다.
- 삭제가 아닌 변경도 따라오지 않습니다. 새 브랜치에서 같은 명령으로 다시 하세요. 되살린 것이었다면 `delete.py` 대신 `uv run scripts/restore.py 'node:<이름>' --kb ../team-wiki/kb --apply`를 씁니다.
- `is deleted already`가 나오면 다른 사람도 같은 것을 지운 것이니 더 할 일이 없습니다.
- 두 사람이 같은 것을 서로 다르게 바꾸려 했다면 먼저 어느 쪽이 맞는지 정하세요.

다 올린 뒤에는 이전 브랜치 대신 새 브랜치를 합칩니다.

**웹 편집기에서 한쪽만 고르지 마세요.** 다른 사람이 지운 기록이 흔적 없이 사라져, 지운 내용을 명령으로 되살릴 수 없고 누가 왜 지웠는지도 알 수 없게 됩니다. 날짜도 함께 사라집니다.

## 옛 형식의 지식 베이스 옮기기

0.1.0에서 만든 지식 베이스는 새 형식으로 옮겨야 날짜로 찾고, 틀린 내용을 지우고 되살릴 수 있습니다. 옮긴 뒤에는 0.2.0 이상에서만 열리니 팀원 모두 AnchorWiki를 먼저 올리세요. 그다음 한 사람이 터미널에서 차례로 실행합니다. 두 `migrate.py` 명령은 `--apply`를 빼면 바뀔 내용만 보여 줍니다.

```bash
printf '.state/\nkb.db\nkb.db-*\n' >> ../team-wiki/kb/.gitignore
git -C ../team-wiki/kb rm -r --cached --ignore-unmatch .state kb.db 'kb.db-*'
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "내 컴퓨터에만 두는 파일 빼기"
uv run scripts/trust.py --kb ../team-wiki/kb
uv run --extra map scripts/migrate.py --ids --apply --kb ../team-wiki/kb
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "함수 이름을 새 형식으로"
uv run scripts/migrate.py --times --apply --kb ../team-wiki/kb
uv run scripts/build.py --kb ../team-wiki/kb
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "행의 날짜 저장"
```

- **처음 네 줄은 컴퓨터마다 따로 만드는 파일을 Git에서 뺍니다.** 0.1.0은 검색용 파일 `kb.db`와 `.state` 폴더까지 커밋하게 두었습니다. 파일은 컴퓨터에 그대로 남습니다. 이미 빠져 있으면 넷째 줄에서 커밋할 것이 없다고 나올 수 있으니 다음 줄로 넘어가세요.
- **`trust.py`에는 사람이 답합니다.** 그다음 명령이 함수의 정확한 이름을 원본 코드에서 읽으므로, 그 폴더를 읽어도 되는지 묻습니다. 한 번 허락하면 폴더를 옮기거나 폴더의 Git 설정이 바뀔 때까지 다시 묻지 않습니다.
- **다른 곳에 복사한 지식 베이스는 다시 묻습니다.** 자기 저장소 밖의 폴더를 읽는다면 복사한 자리에서 새로 허락해야 합니다.
- **내 컴퓨터의 폴더에서 `git clone`한 저장소도 묻습니다.** 원격 주소가 서버가 아니라 폴더라서, Git이 그 폴더까지 열기 때문입니다.
- **날짜가 모두 `unknown`이어도 고장이 아닙니다.** 날짜는 Git 기록에서 정확히 알 수 있는 것만 가져옵니다. 지식 베이스 파일이 커밋 하나로 한꺼번에 들어왔다면, 그 전에 언제 적었는지는 기록에 없습니다. 옮긴 뒤에 바뀌는 행에는 정확한 시각이 남습니다.
- **직접 만든 팩을 쓰면 `kb.toml`의 `pack`을 확인하세요.** `pack directory not found`가 나오면 팩 폴더를 팀 저장소의 지식 베이스 옆에 두고 `pack = "my-pack"`처럼 적으세요. 0.2.0과 0.2.1은 이렇게 적은 팩을 찾지 못하니, 팀이 모두 0.3.0으로 올린 다음 바꾸세요.

## 자주 보는 메시지

| 메시지 | 뜻 |
|---|---|
| `uncommitted or unpushed changes ... were not read` | 아직 원격에 올리지 않은 코드는 읽지 않았습니다. 올린 뒤 다시 맞추세요. |
| 종료코드 `4` | 원격 저장소를 확인하지 못했습니다. 접속을 확인하고 다시 실행하세요. |
| `git was not started` · `names places outside its own repository` | 이 컴퓨터에서 아직 허락하지 않은 설정이나 폴더입니다. [처음 여는 폴더](../reference.md#처음-여는-폴더와-받은-kb)를 보세요. |
| `KB repository is behind` | 팀 저장소에 더 새로운 지식이 있습니다. `git -C ../team-wiki pull`로 먼저 받으세요. |

다음: [답에 붙는 표시 읽기](badges.md)
