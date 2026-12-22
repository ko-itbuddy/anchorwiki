# 바뀐 뒤에 맞추기

코드나 문서가 바뀌면 지식 베이스를 다시 맞춥니다. 바뀐 것만 다시 읽습니다.

## 맞추기 전에 물으면

묻기만 하는 사람은 아래 "맞추기" 명령을 실행하지 않아도 됩니다. `answer.py`가 답하기 전에 원격 저장소의 최신 내용과 기록을 비교합니다.

- **줄만 밀렸으면** 새 줄 번호로 답합니다.
- **내용이 바뀌었으면** 그 근거를 표에서 빼고, "4b. 바뀐 원본" 항목에 기록할 때와 지금의 내용을 함께 보여 줍니다.

새로 생긴 함수와 연결은 지식 베이스를 관리하는 사람이 아래처럼 맞춘 뒤에 나옵니다. 최근에 만든 기능이 안 나오면 그 사람에게 맞춰 달라고 하세요.

## 맞추기

한 번에 한 사람만 하세요. 두 사람이 동시에 맞추면 `kb/dumps`에서 Git 충돌이 날 수 있습니다.

에이전트에게 "KB 최신으로 맞춰 줘. KB 폴더는 ../team-wiki/kb 야."라고 하거나, 직접 실행합니다.

```bash
uv run scripts/fetch.py --kb ../team-wiki/kb
uv run scripts/ingest.py --kb ../team-wiki/kb
uv run --extra map --extra ddl scripts/map.py --kb ../team-wiki/kb
uv run scripts/build.py --kb ../team-wiki/kb
uv run scripts/check.py --kb ../team-wiki/kb
```

- `fetch.py`는 원격의 새 커밋을 확인합니다.
- `ingest.py`는 문서를 다시 읽습니다. 문서를 하나도 등록하지 않았으면 종료코드 1로 끝나니 이 줄은 빼세요.
- `map.py`는 지도를 다시 그립니다. 바뀐 것이 없으면 다시 읽지 않습니다.
- `check.py`는 근거가 지금 원본과 맞는지 검사합니다.

근거로 든 원본이 바뀌면 확정했던 답은 `미확인`으로 내려갑니다. 사람이 확인한 답도 같습니다. [빈 곳 채우기](fill-gaps.md)에 나온 말로 AI에게 다시 맡기고, 사람의 확인도 다시 남기세요.

## 팀에 나누기

```bash
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "Update the team wiki"
git -C ../team-wiki push
```

이제 팀원은 `git -C ../team-wiki pull`로 받은 뒤 바로 물어보면 됩니다.

## 자주 보는 메시지

| 메시지 | 뜻 |
|---|---|
| `uncommitted or unpushed changes ... were not read` | 아직 원격에 올리지 않은 코드는 읽지 않았습니다. 올린 뒤 다시 맞추세요. |
| 종료코드 `4` | 원격 저장소를 확인하지 못했습니다. 접속을 확인하고 다시 실행하세요. |
| `KB repository is behind` | 팀 저장소에 더 새로운 지식이 있습니다. `git -C ../team-wiki pull`로 먼저 받으세요. |

다음: [답에 붙는 표시 읽기](badges.md)
