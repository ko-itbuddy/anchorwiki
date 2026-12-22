# 묶음 알고리즘 끼우기

함수·테이블·라우트를 관련 있는 것끼리 묶는 알고리즘을 더하는 방법입니다. 어댑터 파일 하나와 등록 한 곳만 바꿉니다. 기본값은 `none`이고 아무것도 묶지 않습니다.

**지금은 알고리즘을 끼울 자리만 있습니다.** `kb.toml`에서 고른 어댑터를 불러오지만, 그 결과를 KB에 저장하는 명령은 아직 없습니다. 결과를 담을 노드 종류 `cluster`와 관계 `groups`는 `code-repo` 팩에 있습니다.

## 순서

1. `kagkit/adapters/grouper/<이름>.py`에 클래스를 만듭니다. 상속은 필요 없습니다.

   ```python
   from kagkit.domain.grouping import Group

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
   from kagkit.adapters.grouper.mine import MyGrouper
   from tests.grouper_contract import GrouperContract

   class TestMyGrouper(GrouperContract, unittest.TestCase):
       make = staticmethod(MyGrouper)
   ```

4. KB의 `kb.toml`에 `grouper = "mine"`을 적습니다. 목록에 없는 이름이면 명령이 멈춥니다.

## 지켜야 할 것

- 같은 입력이면 순서가 달라도 결과가 같습니다. 난수를 쓰면 시드를 고정합니다.
- 구성원은 받은 노드의 id뿐입니다. 한 노드가 여러 묶음에 들어가거나 어디에도 안 들어가도 됩니다.
- `key`는 겹치지 않고, 코드가 조금 바뀌어도 같은 묶음이면 그대로여야 합니다. 순번은 쓰지 않습니다. 이 항목은 계약 테스트가 잡지 못합니다.
- 받은 목록을 고치지 않고, 구성원이 없는 묶음은 돌려주지 않습니다.
- 외부 패키지가 필요하면 `pyproject.toml`에 선택 설치로 버전을 고정해 더하고, 어댑터 안에서만 불러옵니다.
