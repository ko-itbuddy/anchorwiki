# 묶음 알고리즘 끼우기

함수·테이블·라우트를 관련 있는 것끼리 묶는 알고리즘을 더하는 방법입니다. 어댑터 파일 하나와 등록 한 곳만 바꿉니다. 기본값은 `none`이고 아무것도 묶지 않습니다.

`uv run scripts/group.py --kb <KB>`가 `kb.toml`에서 고른 알고리즘을 돌리고 결과를 KB에 저장합니다. 묶음 하나는 노드 `cluster`, 구성원 하나는 관계 `groups`가 됩니다. **묶음은 계산 결과일 뿐 근거가 아닙니다.** 그래서 검색에 걸리지 않고, 검토하거나 확정하거나 인용할 수도 없습니다. 답에 나온 항목이 묶음에 들어 있으면 답의 근거와 따로, 「계산된 묶음 (근거 아님)」이라고 적어 보여 줍니다. 보는 방법은 [자세한 설정과 규격](reference.md#함께-묶인-것-보기)에 있습니다.

## 들어 있는 예: `by-table`

`gungye_wiki/adapters/grouper/by_table.py`는 테이블마다 묶음을 하나 만듭니다. 테이블과, 그 테이블을 읽거나 쓰는 코드가 들어갑니다. 스무 줄 남짓이니 새 알고리즘을 만들 때 복사해서 시작하세요. `key`로 테이블의 id를 쓰기 때문에 코드가 바뀌어도 같은 묶음으로 남습니다.

쓰려면 `kb.toml`에 `grouper = "by-table"`을 적습니다. 코드와 데이터베이스를 잇는 연결 행이 아직 검토를 통과하지 않았다면 테이블을 쓰는 관계도 확정 전이라 묶음이 생기지 않습니다.

## 들어 있는 예: `by-calls`

`gungye_wiki/adapters/grouper/by_calls.py`는 서로 호출이 촘촘한 함수끼리 묶습니다(Louvain 방식). 관계는 `calls`만 보고, 방향과 횟수는 따지지 않습니다. 다른 함수와 호출로 이어지지 않은 함수는 어디에도 들어가지 않습니다. 구성원이 30개를 넘는 묶음은 그 안의 호출만 보고 다시 나눕니다. 나눌 틈이 없으면 그대로 둡니다.

쓰려면 `kb.toml`에 `grouper = "by-calls"`를 적습니다.

`key`는 묶음 안에서 가장 많은 함수와 이어진 함수의 id입니다. 수가 같으면 묶음 밖까지 더 많이 이어진 함수를, 그래도 같으면 id가 앞서는 함수를 고릅니다. 그래서 그 함수의 이름이나 파일이 바뀌거나, 다른 함수가 더 많이 이어지거나, 묶음이 나뉘거나 합쳐지면 `key`도 바뀔 수 있습니다.

## 순서

1. `gungye_wiki/adapters/grouper/<이름>.py`에 클래스를 만듭니다. 상속은 필요 없습니다.

   ```python
   from gungye_wiki.domain.grouping import Group

   class MyGrouper:
       name = "mine"
       version = "1"  # 같은 입력에 다른 결과가 나오게 고치면 올립니다

       def group(self, nodes, edges):
           # nodes: (id, type, label), edges: (src, rel, dst)
           return [Group("orders", "주문", ("fn.app/a.py::read", "table.db/shop/orders"))]
   ```

2. `scripts/_wiring.py`의 `make_grouper()`에 이름을 더합니다.
3. 계약 테스트를 돌립니다.

   ```python
   import unittest
   from gungye_wiki.adapters.grouper.mine import MyGrouper
   from tests.grouper_contract import GrouperContract

   class TestMyGrouper(GrouperContract, unittest.TestCase):
       make = staticmethod(MyGrouper)
   ```

4. KB의 `kb.toml`에 `grouper = "mine"`을 적습니다.
5. 저장하지 않고 먼저 돌려 봅니다: `uv run scripts/group.py --dry-run --kb <KB>`. 결과가 괜찮으면 `--dry-run`을 빼고 저장합니다.

목록에 없는 이름이면 `group.py`만 종료코드 2로 멈춥니다. 나머지 명령은 저장된 묶음을 읽기만 하므로 알고리즘이 없는 컴퓨터에서도 그대로 됩니다.

## 무엇을 받나

- 팩의 `groups` 관계가 담을 수 있는 종류의 노드와, 그 노드 사이의 관계를 받습니다.
- 도구가 확인했거나(`tool-checked`) 검토를 통과한(`confirmed`) 행만 받습니다. 확인되지 않은 추측이 묶음을 바꾸지 않게 하려는 것입니다. 함수나 테이블은 자신이 미확인이어도 확인된 관계로 이어져 있으면 받습니다. 반박되거나 지워진 것은 받지 않고, 묶음에 들어가도 미확인 표시는 그대로입니다. 지도를 그리지 않은 KB에서는 받는 것이 없을 수 있습니다. 먼저 `map.py`를 실행하세요.
- 파일이나 소스 이름이 필요하면 id를 직접 자르지 말고 `gungye_wiki.domain.node_id.place_of`를 쓰세요. id에는 이스케이프된 글자가 있어서 직접 자르면 틀릴 수 있습니다.

  ```python
  from gungye_wiki.domain.node_id import place_of

  place_of("fn.app/src/a.py::Order.read")  # ("fn", "app", "src/a.py", "Order.read")
  ```

## 지켜야 할 것

- 같은 입력이면 순서가 달라도 결과가 같습니다. 난수를 쓰면 시드를 고정합니다.
- 구성원은 받은 노드의 id뿐입니다. 한 노드가 여러 묶음에 들어가거나 어디에도 안 들어가도 됩니다.
- `key`는 겹치지 않고, 코드가 조금 바뀌어도 같은 묶음이면 그대로여야 합니다. 순번은 쓰지 않습니다. 이 항목은 계약 테스트가 잡지 못합니다. 대신 `group.py`가 구성원은 거의 그대로인데 `key`만 바뀐 묶음이 있으면 알려 줍니다.
- 받은 목록을 고치지 않고, 구성원이 없는 묶음은 돌려주지 않습니다.
- 외부 패키지가 필요하면 `pyproject.toml`에 선택 설치로 버전을 고정해 더하고, 어댑터 안에서만 불러옵니다.

`group.py`도 저장하기 전에 `key`의 안정성을 뺀 나머지를 확인합니다. 순서를 바꿔 한 번 더 돌려 결과가 같은지도 봅니다. 하나라도 어기면 아무것도 저장하지 않고 종료코드 1로 끝납니다.

## 실행하기

| 명령 | 하는 일 |
|---|---|
| `group.py` | 계산해서 저장합니다. 이전 결과는 통째로 바뀌고, 달라진 것이 없으면 아무것도 쓰지 않습니다. |
| `group.py --dry-run` | 계산만 하고 몇 행이 바뀔지 보여 줍니다. |
| `group.py --status` | 저장된 묶음이 지금 내용과 맞는지 보여 줍니다. 알고리즘은 돌리지 않습니다. |
| `update.py` | 묶음이 오래됐거나 알고리즘의 버전이 바뀌었을 때만 다시 계산합니다. 계산에 실패해도 나머지 단계는 끝까지 하고, 끝에 실패를 알리며 종료코드 1로 끝납니다. |
| `group.py --clear` | 저장된 묶음을 모두 지웁니다. `grouper = "none"`으로 바꾸기만 하면 지워지지 않습니다. |

- 알고리즘은 따로 띄운 프로세스에서 돕니다. 한 번에 300초를 넘기면 그 프로세스만 끝내고, 시간은 `--timeout <초>`로 바꿉니다. 멈추거나 죽어도 KB는 그대로입니다.
- 화면에 출력한 것은 결과에 섞이지 않습니다. 실패하면 마지막 줄을 오류 메시지에 보여 줍니다.
- `--json`을 붙이면 결과를 JSON으로 받습니다.
- 저장된 묶음이 지금 내용보다 오래됐으면 `check.py`의 C21이 경고하고, 여러 결과가 섞였으면 실패합니다. `group.py`를 다시 실행하면 풀립니다.
- 묶음에 붙인 검색어로 구성원을 찾을 수 있습니다. C21은 묶음이 오래됐거나 검색어가 사라진 묶음을 가리키면 경고합니다. `group.py`는 바뀌거나 사라진 묶음에서 뺀 검색어를 재확인 대상으로 알려 줍니다.
- 두 브랜치에서 각각 `group.py`를 돌렸다면 합칠 때 `grouping` 행 한 줄이 충돌할 수 있습니다. 아무 쪽이나 고른 뒤 `group.py`를 다시 실행하세요.
- 직접 만든 팩에서 쓰려면 `packs/code-repo/types.toml`에서 `cluster`, `grouping`, `groups`를 복사하세요.
