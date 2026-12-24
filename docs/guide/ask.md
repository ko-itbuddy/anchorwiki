# 물어보기

## 평소 말로 묻기

`anchorwiki` 폴더에서 Claude Code 같은 에이전트를 열고 그대로 물어보세요.

```text
주문하면 어느 테이블에 저장돼? 지식 베이스(KB) 폴더는 ../team-wiki/kb 야.
```

폴더를 다르게 두었다면 경로를 바꾸세요.

에이전트는 지식 베이스를 먼저 찾아보고, 찾은 근거를 붙여 설명합니다. 확인 표시는 근거에만 붙습니다. 근거가 붙지 않은 설명은 확인되지 않은 것으로 보세요.

## 날짜나 담당으로 묻기

찾는 낱말이 없어도 됩니다. 언제 적었는지, 누가 정했는지로 물어보세요.

```text
지난주에 적은 거 보여 줘.
12월에 바뀐 결정 알려 줘.
기획팀이 정한 것만 보여 줘.
```

"지난주"처럼 말하면 에이전트가 며칠부터 며칠까지로 찾았는지 함께 알려 줍니다. 날짜는 네 가지입니다: 위키에 적은 날, 마지막으로 바뀐 날, 결정한 날, 지운 날. 어느 날짜로 찾았는지 보고, 다르면 다시 말해 주세요.

"지난주에 지운 거 보여 줘"라고 하면 지운 것의 이름과 이유, 지운 시각만 따로 나옵니다.

날짜나 담당이 기록되지 않은 내용은 빠지고, 몇 건이 빠졌는지 나옵니다. 0.1.0에서 만든 지식 베이스에는 적은 날과 바뀐 날이 없습니다. 에이전트가 날짜를 넣을지 물으면, 함께 쓰는 사람이 모두 새 버전으로 올린 뒤에 그러라고 하세요.

## 명령으로 묻기

AI 없이도 근거를 찾을 수 있습니다. 이때는 문장으로 된 설명 대신 근거 표와 원문이 나옵니다.

```bash
uv run scripts/answer.py --kb ../team-wiki/kb "주문하면 어느 테이블에 저장돼?"
```

결과는 이렇게 읽습니다.

| 항목 | 내용 |
|---|---|
| 1. 핵심 결과 | 근거를 몇 건 찾았는지 |
| 1a. 물은 이름의 관계 | 질문에 테이블이나 함수의 정확한 이름이 있을 때만 나옵니다. 그 이름과 바로 이어진 관계를 하나도 빼지 않고 한 줄에 하나씩 보여 줍니다 |
| 2. 근거 명세표 | 근거마다 믿을 수 있는 정도, 파일과 줄 번호, 커밋 |
| 2a. 낱말만 겹치는 것 | 1a가 있을 때만 나옵니다. 질문의 낱말이 들어 있을 뿐이라 다른 이야기일 수 있는 행 |
| 3. 관계 경로 | 무엇이 무엇을 부르고, 읽고, 쓰는지 |
| 4. 원문 발췌 | 그 자리에 실제로 적힌 내용. 따로 친 칸 안의 글은 문서의 말이고 AnchorWiki의 말이 아닙니다 |
| 4b. 바뀐 원본 | 기록한 뒤 원본이 바뀐 근거. 바뀐 것이 있을 때만 나옵니다 |
| 4d. 확인하지 못한 원본 | 지금 원본을 열 수 없어서 바뀌었는지 모르는 근거. 그런 것이 있을 때만 나옵니다 |
| 5. 미확인 · 주의사항 | 조심해서 봐야 할 것 |

정확한 이름으로 물으면 관계의 수를 믿을 수 있습니다.

- `order_daily_info 테이블에 누가 써?`라고 물으면 쓰는 코드만 `30개 중 30개`처럼 모두 나옵니다. 읽는 코드나 부르는 곳도 같은 방법으로 묻습니다.
- 목록 머리의 화살표가 방향입니다. `order_daily_info ← *`는 저쪽이 이 테이블에 하는 일이고, `OrderService.place → *`는 이 코드가 저쪽에 하는 일입니다. 방향이 없는 관계는 `↔`입니다.
- 이름만 적으면 모든 관계가 종류별로 나옵니다.
- 테이블 이름만 적으면 코드 한 곳에 한 줄씩 CRUD 표가 나옵니다. 칸의 `:27`은 근거가 있는 줄입니다. 빈 칸은 읽었고 없다는 뜻이고, `?`는 코드에서 정하지 못했다는 뜻입니다.
- `30개 중 28개, 2개는 원본이 바뀜`이면 28개만 지금 믿을 수 있습니다. `--include-stale`을 붙이면 바뀐 것도 표시와 함께 나옵니다.
- `order`처럼 평소에 쓰는 낱말이 이름이면 `order 테이블`처럼 종류를 붙이거나 이름만 적습니다.

## 여러 위키에 한 번에 묻기

어느 위키에 답이 있는지 모르면 "내 위키 모두에 물어봐 줘"라고 말하세요. 명령으로는 이렇게 묻습니다.

```bash
uv run scripts/answer.py --kb examples/shop/kb --kb examples/town-library/kb "환불은 며칠까지 돼?"
```

`--kb` 대신 `--every-kb`를 쓰면 내 목록(`peers.py list`)에 있는 위키 모두에 묻습니다. 답은 위키마다 따로 나오고, 근거마다 위키의 이름이 붙습니다. 열지 못한 위키는 이름과 이유가 나옵니다. 그 위키에 답이 없다는 뜻이 아닙니다. 비공개 위키의 내용이 들어 있으면 답의 앞에서 알려 줍니다. 한 위키의 내용을 다른 위키에 저장하지 않습니다.

## 화면에서 테이블까지 한 번에 보기

함수 이름을 알면 그 함수가 어느 테이블까지 닿는지 볼 수 있습니다. [빈 곳 채우기](fill-gaps.md)까지 마친 서점 예제에서 실행한 결과입니다.

```bash
uv run --extra map --extra ddl scripts/ddl.py --kb ../team-wiki/kb --touched-by "placeOrder"
```

```text
creates table.api/bookshop/orders
  fn.web/src/api.ts::placeOrder -requests-> route.api/POST /api/orders  [tool-checked] web:src/api.ts:10
  route.api/POST /api/orders -routes-> fn.api/src/main/java/bookshop/OrderController.java::OrderController.create  [tool-checked] api:src/main/java/bookshop/OrderController.java:18
  fn.api/src/main/java/bookshop/OrderController.java::OrderController.create -calls-> fn.api/src/main/java/bookshop/OrderStore.java::OrderStore.save  [tool-checked] api:src/main/java/bookshop/OrderController.java:20
  fn.api/src/main/java/bookshop/OrderStore.java::OrderStore.save -creates-> table.api/bookshop/orders  [tool-checked] api:src/main/java/bookshop/OrderStore.java:14
```

화면의 `placeOrder`가 `orders` 테이블에 행을 넣습니다(`creates`). 줄마다 끝에 근거 위치가 있습니다. `fn.`은 함수, `route.`는 서버가 받는 API, `table.`은 테이블입니다. 이름이 같은 함수가 여럿이면 이름 대신 답의 근거 명세표 둘째 열(ID)에 나온 값(`fn.web/src/api.ts::placeOrder`)을 넣으세요.

## 알아 둘 점

- **답이 없는 질문에도 가까운 내용이 나옵니다.** 쇼핑몰 예제에 없는 "쿠폰 유효기간 정책"을 물으면 쿠폰과 환불에 관한 근거 15건이 나옵니다. 원문 발췌에 정말 답이 있는지 보고, 읽기 어려우면 개발자에게 물어보세요.
- **근거가 나오지 않아도 그런 기능이 없다는 뜻은 아닙니다.** 아직 등록하지 않았거나 읽지 못한 것일 수 있습니다.
- **짧은 낱말로 물으면 더 잘 찾을 때가 있습니다.** 원하는 것이 안 나오면 문서나 코드에 있을 법한 낱말로 다시 물어보세요.
- **등록된 저장소가 내 컴퓨터에 모두 있어야 합니다.** 답하기 전에 원본이 바뀌었는지 확인하기 때문입니다([합류하기](start-a-team-kb.md#기존-팀-지식-베이스에-합류하기)). 원격 저장소에 접속하지 못하면 답하지 않고 멈춥니다(종료코드 4).

다음: [바뀐 뒤에 맞추기](update.md)
