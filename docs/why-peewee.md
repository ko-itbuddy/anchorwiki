# SQLite를 Peewee로 다루는 이유

Gungye Wiki는 터미널에서 명령으로 쓰는 지식 베이스다. 자료를 SQLite에 넣어 두고 찾는다. SQLite를 읽고 쓸 때는 Python 라이브러리 [Peewee](https://github.com/coleifer/peewee) 4.5.4를 쓴다. 표를 클래스로 적으면 SQL을 만들어 주는 라이브러리(ORM) 네 개 가운데, 필요한 기능을 모두 갖추고 첫 조회가 가장 빨리 시작되기 때문이다. 불러오는 시간이 나머지 세 라이브러리의 5분의 1 아래다. 2026년 12월 25일에 프로젝트 소유자가 정했다.

이 문서는 저장하는 코드를 고치는 사람과, 다른 라이브러리로 바꿀지 따져 보는 사람을 위해 썼다.

## 코드를 고칠 때

- 표와 칸의 이름은 `gungye_wiki/domain/model.py`의 `TABLE_SPECS`에 적는다. `gungye_wiki/adapters/store/models.py`가 이것을 읽어 Peewee 클래스를 만든다. 표를 만들고 넣고 고치고 지우는 SQL이 모두 거기서 나온다. 트리거와 뷰는 `gungye_wiki/adapters/store/tables.py`에 SQL로 적는다.
- 칸을 더하면 저장 형식이 바뀐다. 이미 만든 위키도 `scripts/migrate.py --format`으로 옮길 수 있어야 하므로 새 형식의 이름과 옮기는 방법을 이슈에서 먼저 정하고 코드를 쓴다.
- Peewee는 `gungye_wiki/adapters/store`, `gungye_wiki/adapters/cache`, `gungye_wiki/adapters/log_rows.py`에서만 부른다. 다른 곳에서 부르면 `tests/test_layers.py`가 실패한다.
- 행은 묶어서 넣는다. `gungye_wiki/adapters/store/rows.py`의 `add`가 행을 알맞은 크기로 나눠 `insert_many`로 넣는다. `save()`나 `create()`처럼 한 행씩 저장하는 호출은 `tests/test_layers.py`가 막는다.
- 많은 행을 읽을 때는 객체로 바꾸지 않고 값만 받는다. `gungye_wiki/adapters/store/opened.py`의 `pairs`가 그렇게 읽는다.

## 필요한 것

1. 표의 정의가 한곳에 있어야 한다. 넣고 고치고 지우는 SQL도 거기서 나와야 한다. 라이브러리를 쓰는 이유가 이것이다.
2. 첫 조회가 빨라야 한다. 명령을 실행할 때마다 프로그램이 새로 뜨므로 사용자는 라이브러리를 불러오는 시간까지 기다린다. 몇 ms 안이어야 한다는 상한은 정하지 않았다. 후보끼리 비교해서 가장 빠른 것을 골랐다.
3. SQLite의 기능을 쓸 수 있어야 한다. 전문 검색(FTS5), 칸의 타입을 엄격히 지키는 표(STRICT), 여러 행을 한 번에 넣거나 고치기(upsert)가 필요하다.
4. 설치가 가벼워야 한다. Python 3.11에서 돌고 함께 설치되는 패키지가 적으며 라이선스가 배포를 막지 않아야 한다.

## 비교한 결과

| | sqlite3 (Python 기본) | Peewee 4.5.4 | SQLAlchemy 2.1.10 | SQLModel 0.0.51 | Django 6.1.4 |
|---|---|---|---|---|---|
| 새로 떠서 첫 행을 찾기까지 (가) | 3.2 ms | 31.9 ms | 161.3 ms | 안 잼 | 안 잼 |
| 이름으로 한 행 더 찾기 (가) | 0.004 ms | 0.048 ms | 0.061 ms | 안 잼 | 안 잼 |
| 라이브러리 불러오기 (나) | 2 ms | 52 ms | 322 ms | 422 ms | 281 ms |
| 새 행 10,000개 넣기 (나) | 252 ms | 351 ms | 315 ms | 358 ms | 423 ms |
| 10,019행 읽기 (나) | 13 ms | 35 ms | 19 ms | 16 ms | 20 ms |
| FTS5 표를 다루는 기능 | SQL로 직접 | 있음 | 없음 | 없음 | 없음 |
| STRICT 표 | SQL로 직접 | 있음 | 있음 | 있음 | 없음 |
| 여러 행을 한 번에 넣거나 고치기 | SQL로 직접 | 있음 | 있음 | 있음 | 있음 |
| 설치 크기 | 0 | 0.8 MB | 10.2 MB | 0.1 MB + SQLAlchemy, Pydantic | 23.9 MB |
| 함께 설치되는 패키지 | 없음 | 없음 | 1개 | 3개 | 3개 |
| Python | | 3.8부터 | 3.11부터 | 3.11부터 | 3.12부터 |
| 라이선스 | Python에 들어 있음 | MIT | MIT | MIT | BSD-3-Clause |

- 시간은 Apple M3 Pro에서 도구를 번갈아 돌려 잰 중앙값이다. (가)와 (나)는 따로 한 시험이고 그때 컴퓨터에서 돌던 다른 작업의 양이 달랐다. 그래서 불러오기만 잰 (나)가 첫 행까지 잰 (가)보다 크게 나왔다. 같은 줄 안에서만 비교한다.
- (가)는 항목 30,000개짜리 위키로 9번 쟀다. sqlite3와 비교할 라이브러리로 Peewee와 SQLAlchemy만 골라 쟀다. SQLModel은 SQLAlchemy를 불러오므로 그보다 빠를 수 없고 Django는 불러오는 데만 Peewee의 다섯 배가 걸렸다.
- (나)는 짧은 행으로 7번 쟀다(Python 3.13.16, SQLite 3.55.0).
- FTS5와 Django의 STRICT는 설치한 패키지의 코드에 그 기능이 있는지로 확인했다. 없는 기능은 SQL로 직접 써야 한다.

## 다른 것을 고르지 않은 이유

- 라이브러리 없이 sqlite3만 쓰면 가장 빠르다. 하지만 칸을 하나 더할 때마다 손으로 쓴 SQL을 여러 곳에서 고쳐야 하고 한 곳을 빠뜨려도 바로 드러나지 않는다.
- SQLAlchemy는 많은 행을 한꺼번에 읽을 때 Peewee보다 빠르다. 우리 명령은 대부분 몇 행만 찾고 끝나는데, 첫 행을 찾기까지 다섯 배가 걸린다.
- SQLModel은 표 정의와 입력 검사를 클래스 하나로 끝낸다. SQLAlchemy 위에서 돌기 때문에 불러오는 시간이 가장 길다.
- Django는 웹 서비스를 위한 틀이라 크고 6.1은 Python 3.11에서 돌지 않는다.

## Peewee를 써서 생기는 부담

- 명령마다 첫 행을 찾기까지 약 29 ms가 더 걸린다. sqlite3만 쓰면 3.2 ms, Peewee는 31.9 ms다.
- 그다음 조회는 한 번에 평균 0.15 ms쯤 더 걸린다. Gungye Wiki가 쓰는 조회 28가지를 sqlite3에서 Peewee로 옮겨 149번 불러 보니 합계가 7.4 ms에서 28.7 ms가 됐다. SQL 문장을 만드는 시간이다. 표의 0.048 ms는 조건이 하나뿐인 가장 짧은 조회라서 더 작다.
- 한 행씩 저장하면 느리다. 항목 10,000개를 넣는 데 한 행씩은 1,246 ms, 1,000행씩 묶으면 350 ms가 걸렸다(5번의 중앙값).
- Peewee를 만들고 관리하는 사람이 한 명이다. 그래서 버전을 고정하고 부르는 곳을 위의 세 곳으로 좁혔다.

## 다시 따져 볼 때

- 새 Python이나 새 SQLite에서 우리 시험이 실패하는데 그것을 고친 Peewee가 나오지 않을 때, 또는 Peewee의 관리가 끝났을 때
- Gungye Wiki가 계속 떠 있는 프로그램으로 바뀔 때. 그러면 불러오는 시간은 더 이상 이유가 되지 않는다.
- 위키를 통째로 읽는 명령이 많아져서 읽는 시간이 불러오는 시간보다 길어질 때
- 자료를 SQLite가 아닌 곳에 두거나, 명령이 SQLite를 읽기만 하게 될 때

바꾸자고 하려면 [이슈](https://github.com/ko-itbuddy/gungye-wiki/issues/new/choose)를 열고 두 가지를 적는다. 하나는 빈 프로그램에서 그 라이브러리를 불러오는 시간을 Peewee와 같은 컴퓨터에서 번갈아 잰 값이다. 다른 하나는 위 표의 기능과 설치 항목이다. 위 표를 만든 코드는 저장소에 없으므로 숫자를 그대로 다시 만들 필요는 없다. 시험 삼아 바꾼 브랜치가 있으면 `uv run python tests/bench.py --against <커밋>`이 명령 전체의 시간을 전과 후로 나란히 재 준다.

## 다른 라이브러리로 바꾸는 방법

1. `gungye_wiki/ports/rows.py`를 읽는다. 행을 읽는 `Look`과 쓰는 `Change`가 인터페이스로 적혀 있고 저장소 밖의 코드는 이것만 안다.
2. `pyproject.toml`의 `dependencies`에서 Peewee를 새 라이브러리로 바꾸고 버전을 고정한다. `uv lock`으로 `uv.lock`도 새로 만든다.
3. Peewee를 부르는 세 곳을 새 라이브러리로 구현한다. `cache`와 `log_rows.py`는 이 인터페이스와 상관없는 작은 표라서 따로 바꾼다.
4. `gungye_wiki/domain/layer_rules.py`의 `STORE_ONLY`에 새 라이브러리의 이름을 넣는다. 정해진 곳 밖에서 부르면 `tests/test_layers.py`가 실패한다.
5. 인터페이스를 지키는지 확인한다. `tests/test_rows_contract.py`는 `codec()`이 돌려준 객체의 `look()`과 `change()`로 `Look`과 `Change`를 얻는다. 이 시험에서 `codec()`이 새 구현을 돌려주게 하고 아래를 돌린다.

```
uv run python -m unittest discover -s tests -p "test_rows_contract.py"
```

6. PR을 올리기 전에 바꾼 기능의 시험과 `tests/ready_for_pr.py`를 돌린다(전체 시험과 부하·속도 벤치마크는 릴리스 직전에만 돌린다). 방법은 [기여 안내](../CONTRIBUTING.md)에 있다.

Gungye Wiki의 원본은 git에 저장하는 `dumps/*.sql` 파일이고 SQLite 데이터베이스는 그 파일에서 만든다. 파일의 모양은 Peewee가 아니라 Gungye Wiki가 정한다. 그래서 라이브러리를 바꿔도 같은 자료는 바이트까지 같은 파일로 저장되어야 한다. `tests/test_codec_contract.py`가 이것을 확인한다.
