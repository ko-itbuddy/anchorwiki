# 다른 도구의 지식 베이스 옮겨 오기

다른 도구로 정리해 둔 항목과 관계를 JSON 파일 하나로 옮겨 옵니다. AI는 쓰지 않습니다. 도구마다 저장 형식이 다르므로, 아래 형식으로 바꾸는 일은 직접 해야 합니다.

지식 베이스와 코드 저장소가 먼저 등록되어 있어야 합니다. 방법은 [저장소를 연결하고 지도 그리기](connect-repositories.md)에 있습니다. 예시는 지어낸 가게이고, 저장소 `../shop`을 `shop`이라는 이름으로 등록했다고 봅니다.

## 1. 파일 만들기

저장소에 `pay.py`가 있습니다.

```python
def total(prices):
    return sum(prices)


def charge(order):
    amount = total(order.prices)
    return amount
```

`old-wiki.json`은 이렇게 씁니다.

```json
{
  "format": 1,
  "tool": "old-wiki",
  "names": {
    "kinds": {"method": "function", "db_table": "table"},
    "relations": {"invokes": "calls"},
    "repositories": {"shop-api": "shop"},
    "values": {"db": "database"}
  },
  "items": [
    {"ref": "m1", "kind": "method", "name": "total", "signature": ["prices"], "summary": "adds the prices up",
     "repository": "shop-api", "file": "pay.py", "line": 1, "passage": "def total(prices):\n    return sum(prices)",
     "review": {"by": "backend lead", "on": "2026-11-02", "verdict": "pass", "reason": "read the function",
                "saw": "def total(prices):\n    return sum(prices)"}},
    {"ref": "m2", "kind": "method", "name": "charge",
     "repository": "shop-api", "file": "pay.py", "line": 5, "passage": "def charge(order):\n    amount = total(order.prices)",
     "review": {"verdict": "pass"}},
    {"ref": "t1", "kind": "db_table", "name": "orders", "values": {"db": "shop", "schema": "shop"}}
  ],
  "relations": [
    {"from": "m2", "kind": "invokes", "to": "m1",
     "repository": "shop-api", "file": "pay.py", "line": 6, "passage": "    amount = total(order.prices)"},
    {"from": "m2", "kind": "reads", "to": "t1"}
  ]
}
```

| 칸 | 뜻 |
|---|---|
| `tool` | 옮겨 온 도구의 이름. 옮긴 관계 옆에 `[옮겨 옴: old-wiki]`로 보입니다. |
| `names` | 그쪽 이름 = 여기 이름. `kinds`는 종류, `relations`는 관계, `repositories`는 등록한 소스, `values`는 `values` 안의 칸 이름입니다. 같으면 적지 않습니다. |
| `ref` | 파일 안에서만 쓰는 항목 이름. 관계의 `from`과 `to`가 이것을 가리킵니다. |
| `repository`, `file`, `line`, `passage` | 근거가 되는 코드의 자리와 그 줄의 글자 그대로. 함수는 전체를 넣는 편이 좋습니다. 코드 줄이 없는 항목은 네 칸을 모두 뺍니다. |
| `signature` | 파라미터의 타입. 이름이 같은 함수가 여럿일 때 구분합니다. |
| `values` | 종류가 요구하는 값. 테이블에는 `database`와 `schema`가 필요합니다. |
| `review` | 확인한 쪽(`by`), 날짜(`on`), 판정(`verdict`: `pass`, `refuted`, `unresolved`), 이유(`reason`), 확인할 때 본 줄(`saw`). `by`에는 사람 이름 대신 역할을 씁니다. |

`names`는 TOML 파일로 따로 두고 `--names <파일>`로 줄 수도 있습니다. 이때 `[kinds]`, `[relations]`, `[repositories]`, `[values]`로 나눠 씁니다.

코드 줄이 없는 항목과 관계는 이 파일의 자기 자리를 근거로 삼습니다. 그래서 파일을 등록한 저장소에 커밋해야 하고, 원격이 있으면 푸시까지 해야 합니다.

## 2. 시험해 보기

```bash
uv run scripts/import_items.py ../shop/old-wiki.json --kb ../team-wiki/kb
```

아무것도 저장하지 않고 개수와 이유만 보여 줍니다.

```text
a trial: nothing was written
new: 3 item(s), 2 relation(s); of these 2 only in the imported list
there already: 0 item(s), 0 relation(s)
not taken over: 0
reviews in the file: 2 = 1 that hold and are not taken + 1 that do not hold + 0 not used
reviews that do not hold: 1
  line 15: method charge: its review lacks by, on, reason, saw
whole reviews in the file: 1 by backend lead; not taken, so nothing is confirmed. A person can take them in a terminal: uv run scripts/import_items.py ../shop/old-wiki.json --apply --with-reviews --kb ../team-wiki/kb
```

줄 번호는 `old-wiki.json`의 줄입니다. 이유가 많으면 앞의 20개만 나옵니다. `--all`을 붙이면 모두 나옵니다.

## 3. 저장하기

```bash
uv run scripts/import_items.py ../shop/old-wiki.json --apply --kb ../team-wiki/kb
uv run scripts/build.py --kb ../team-wiki/kb
```

시험에서 보여 준 만큼만 한 번에 저장합니다. 같은 파일을 다시 넣어도 늘지 않습니다. 이미 있는 항목은 고치지 않습니다. 저장한 것은 모두 `미확인`입니다.

지도(`map.py`)가 이미 그린 표·API 주소·스키마·DB·열과 같은 식별 정보(`database`/`schema`/이름, `method`/`path`)를 적으면 같은 ID로 합쳐지며, 도구 행은 덮어쓰지 않고 가져온 관계만 붙입니다. 예전 버전에서 이미 두 개로 갈라진 위키는 `record.py`로 관계를 지도 쪽 ID에 옮긴 뒤 `delete.py --apply`로 중복 행을 정리하세요.

## 4. 파일에 든 검토 받기

그쪽에서 이미 확인한 항목을 여기서도 확인된 것으로 받으려면 터미널에서 직접 실행합니다.

```bash
uv run scripts/import_items.py ../shop/old-wiki.json --apply --with-reviews --kb ../team-wiki/kb
```

검토 개수와 검토한 쪽, 확인된 것이 될 행을 근거 파일·줄과 함께 보여 주고 한 번 묻습니다. 행이 많으면 앞의 20개와 나머지 개수만 보이고, `--all`을 붙이면 모두 보입니다. `y`라고 답해야 저장합니다. AI는 이 명령을 실행할 수 없습니다. 3번에서 먼저 저장했어도 그 뒤 바뀌지 않은 항목은 여기서 확인됩니다.

## 무엇이 확인된 것이 되나

- 4번에서 받은 검토만 셉니다. `review`의 다섯 칸이 모두 있고 `saw`가 지금 코드와 같아야 합니다. 나머지는 `미확인`입니다.
- 파일에 든 검토는 하나도 빠짐없이 셉니다. `reviews in the file` = 받은 수(4번을 하기 전에는 받을 수 있는 수) + 맞지 않는 수 + 쓰지 않는 수입니다. 뒤의 둘은 까닭과 함께 보여 주고, `--all`을 붙이면 줄마다 보입니다.
- 코드를 읽어 저장한 행은 검토를 받지 않습니다. 까닭은 `already certain from the code`(코드로 이미 확실함)입니다. 여기서 이미 검토했거나 확인된 행도 그대로 둡니다.
- 이미 있는 `미확인` 행(전에 가져온 것, 손으로 적은 것)은, 파일과 같은 내용이고 `saw`의 바로 그 줄을 근거로 두고 있으면 4번에서 그 검토를 받습니다. 행의 내용은 고치지 않습니다.
- 옮겨 온 함수 호출은 AI가 검토해서 확인할 수 없습니다. `map.py`가 코드에서 같은 호출을 찾으면 도구가 찾은 것으로 바뀝니다. 찾지 못하면 사람이 확인합니다.
- 코드 줄이 없는 항목은 요약에 `only in the imported list`(옮겨 온 목록에만 있음)가 붙고 늘 `미확인`입니다.
- 함수 호출은 근거로 든 줄에 그 호출이 보여야 확인된 것이 됩니다.
- 이 도구가 함수를 찾아 읽지 못하는 언어의 함수와 클래스는 `미확인`으로 남습니다. 그 줄이 그 함수의 것인지 알 수 없기 때문입니다.

## 옮기지 않는 것

- 근거로 든 코드가 파일에서 없어진 항목. 줄이 밀렸을 뿐이면 새 줄 번호로 옮깁니다.
- 근거로 든 줄이 그 함수나 클래스의 줄이 아닌 항목, 부르는 함수 밖의 줄을 근거로 든 호출
- 같은 글자가 여러 곳에 있어 어느 자리인지 알 수 없는 항목
- 이름이 같은데 `signature`로도 구분되지 않는 함수
- 이 위키에 없는 종류나 관계, 양쪽 항목 가운데 하나라도 옮기지 못한 관계
- 이 위키에서 지운 항목
