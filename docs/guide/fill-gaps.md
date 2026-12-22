# 빈 곳 채우기

도구가 확신하지 못해 비워 둔 곳을 AI에게 맡깁니다. AI가 채운 것은 다른 AI가 따로 검토하고, 통과한 것만 확정됩니다.

[저장소를 연결하고 지도 그리기](connect-repositories.md)를 마친 상태에서 시작합니다.

## 1. 맡기기

`anchorwiki` 폴더에서 Claude Code 같은 에이전트를 열고 이렇게 말하세요.

```text
지도 채워 줘. KB 폴더는 ../team-wiki/kb 야.
```

에이전트가 하는 일은 이렇습니다.

1. 지도를 다시 그려 도구가 이을 수 있는 것을 먼저 잇습니다.
2. 남은 곳만 하나씩 받아 코드를 읽고 답을 적습니다. 근거가 모자라면 적지 않고 비워 둡니다.
3. 다른 에이전트가 그 답이 틀렸다는 근거를 찾아봅니다. 찾지 못한 답만 확정합니다.

Claude Code(Sonnet)로 실행했을 때 서점 예제의 빈 곳 2개는 약 3분 20초에 0.65~0.97달러, 빈 곳 60개는 12분에 2.43달러가 들었습니다. 한두 번 재어 본 값입니다.

서점 예제에서는 빈 곳 2개를 모두 채웠습니다. 실행할 때마다 결과가 조금 다를 수 있습니다. 채우지 못한 곳은 [사람이 알려 주면 됩니다](#3-사람이-확인하기).

| 빈 곳 | 채운 답 |
|---|---|
| 화면의 `/api` | `api` 서버의 `/api` |
| 서버의 DB | `bookshop` 스키마 |

이 둘이 정해지자 화면의 요청 2개가 서버와 이어지고, 서버 함수 2개가 테이블과 이어졌습니다. 연결을 그은 것은 도구입니다. AI는 `/api`가 어느 서버인지, DB가 어느 스키마인지만 정했습니다.

## 2. 결과 보기

```bash
uv run scripts/build.py --kb ../team-wiki/kb
uv run scripts/map.py --kb ../team-wiki/kb --status
uv run scripts/check.py --kb ../team-wiki/kb
```

`build.py`는 채운 내용을 검색에 반영합니다. `--status`의 마지막 줄은 이렇게 나옵니다.

```text
relations drawn by tool=16 model=0 person=0, not reviewed 0 | open 0, for a model 0
```

연결 16개를 모두 도구가 그었고, 남은 빈 곳(`open`)이 없다는 뜻입니다. 내 저장소에서는 `open`이 0이 아니어도 괜찮습니다. 무엇이 왜 남았는지는 `--gaps`로 보세요.

## 3. 사람이 확인하기

어느 주소가 어느 서버인지는 코드에 안 적혀 있을 때가 많습니다. 답을 아는 사람이 확인을 남기세요.

AI가 비워 두었거나 틀리게 골랐다면 에이전트에게 사실을 알려 주세요. 예: "web의 /api는 api 서버야. 확인하고 채워 줘." 그다음 아래처럼 사람의 확인을 남깁니다.

먼저 확인할 행의 번호(row key)를 찾습니다.

- 답에 `[address reviewed by a model only: bind.web//api]`가 붙었으면 row key는 `node:bind.web//api`입니다.
- 답의 근거 명세표 둘째 열(ID)에 `bind.`로 시작하는 이름이 있으면 그 앞에 `node:`를 붙입니다.
- 채웠지만 아직 `미확인`인 행은 아래 명령이 하나씩 `row_key`와 함께 보여 줍니다. 남은 것이 없으면 아무 행도 나오지 않습니다.

```bash
uv run scripts/review.py next --filled --kb ../team-wiki/kb
```

아래 명령은 **사람이 터미널에서 직접** 실행합니다. 에이전트가 첫 명령을 실행하면 막힙니다. 내 row key와 확인한 이유로 바꿔 넣으세요. 첫 명령은 row key를 한 번 더 입력하라고 묻습니다.

```bash
uv run scripts/review.py add --kb ../team-wiki/kb --row-key "node:bind.web//api" --verdict pass --reason "배포 설정에서 확인했다" --by-person
uv run scripts/promote.py "node:bind.web//api" --kb ../team-wiki/kb
```

틀렸으면 `pass` 대신 `refuted`를 적습니다. 그러면 답에서 빠지고 다시 빈 곳이 됩니다.

확인한 사람의 이름은 저장되지 않습니다. 사람이 확인했다는 것과 이유, 시각만 남습니다. 누가 했는지는 `team-wiki`의 커밋에서 볼 수 있습니다.

다음 두 경우는 AI의 검토만으로 확정되지 않아 사람의 확인이 꼭 있어야 합니다. 같은 주소를 두 서버가 똑같이 받을 수 있을 때, 그리고 고른 서버가 그 주소의 요청 중 일부만 받을 수 있을 때입니다. 주소에 `https://api.example.org` 같은 호스트가 있으면, 그 서버의 설정에 이 호스트가 적혀 있거나 사람이 확인해야 확정됩니다.

## 얼마나 믿을 수 있나

시험 결과는 [README](../../README.md#어디까지-확인했나)에 있습니다. 중요한 결정에 쓸 연결이라면 근거 줄을 직접 열어 보세요.

채운 뒤에는 [바뀐 뒤에 맞추기](update.md#팀에-나누기)처럼 커밋하고 올려야 팀원에게도 보입니다.

다음: [물어보기](ask.md)
