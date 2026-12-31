# 저장소를 연결하고 지도 그리기

화면 저장소와 서버 저장소를 지식 베이스에 등록하고, 화면의 요청이 서버를 지나 테이블까지 가는 길을 그립니다. 이 길을 "지도"라고 부릅니다.

[팀 지식 베이스 시작하기](start-a-team-kb.md)에서 만든 `team-wiki`를 이어서 씁니다. 예제는 지어낸 서점(`examples/bookshop`)이고, 화면은 TypeScript, 서버는 Spring입니다.

## 1. 언어 서버 준비하기

지도는 언어 서버가 그립니다. 편집기가 "정의로 이동"에 쓰는 것과 같은 프로그램입니다. 무엇이 깔려 있는지 먼저 보세요.

```bash
uv run scripts/gye.py list
```

서점 예제에는 `typescript`, `java`, `spring`이 필요합니다. 아래 명령은 출처와 크기만 보여 주고 내려받지 않습니다.

```bash
uv run scripts/gye.py install typescript java spring
```

괜찮으면 `--yes`를 붙여 내려받습니다. 모두 합쳐 약 165 MB이고, Node 20 이상과 Java 21 이상이 있어야 합니다. Spring은 `java`와 `spring`이 둘 다 필요합니다.

```bash
uv run scripts/gye.py install typescript java spring --yes
```

내 폴더 아래 `~/.local/share/gungye-wiki/`에만 깔립니다. 지울 때는 `uv run scripts/gye.py uninstall <이름>`을 씁니다.

### Python 코드만 읽을 때

언어 서버가 없어도 됩니다. 저장소를 [2단계](#2-저장소-등록하기)처럼 등록한 뒤 이 명령을 실행하세요.

```bash
uv run scripts/update.py --no-map --kb ../team-wiki/kb
```

이 안에서 `extract.py`가 Python의 함수와 클래스, 함수끼리의 호출을 찾습니다. 다른 언어의 함수와, 화면에서 서버를 지나 테이블까지 가는 길은 지도를 그려야 나옵니다.

## 2. 저장소 등록하기

`../../gungye-wiki`는 궁예위키를 `git clone`으로 받은 폴더입니다. 한 줄로 설치했다면 [examples](https://github.com/ko-itbuddy/gungye-wiki/tree/main/examples)를 받아 그 안의 `bookshop/` 경로를 적으세요.

```bash
uv run scripts/add_source.py web ../../gungye-wiki/examples/bookshop/web --kind code --branch main --kb ../team-wiki/kb
uv run scripts/add_source.py api ../../gungye-wiki/examples/bookshop/api --kind code --branch main --settings '{"ddl":{"dialect":"mysql","schema":"bookshop"}}' --kb ../team-wiki/kb
uv run scripts/fetch.py --kb ../team-wiki/kb
```

- `web`과 `api`는 저장소에 붙인 이름입니다. 답에 이 이름이 나옵니다.
- 위치는 지식 베이스 폴더에서 본 경로로 적습니다. 예제처럼 저장소의 하위 폴더를 등록해도 됩니다.
- `ddl`은 테이블 정의도 읽으라는 설정입니다. 테이블이 없는 저장소에는 `--settings`를 빼세요.

### 내 저장소를 등록할 때

이름(`web`, `api`), 위치, 브랜치 이름을 바꿉니다. `team-wiki` 옆에 `my-api`를 내려받았다면 위치는 `../../my-api`입니다.

- **위치는 내 컴퓨터에 내려받은 폴더입니다.** 웹 주소는 쓸 수 없습니다. 그 폴더에서 `git fetch`가 되면 비공개 저장소도 읽습니다. 팀원도 같은 저장소를 같은 위치 관계로 내려받아야 합니다.
- **원격에 올린 내용만 읽습니다.** 커밋하지 않았거나 올리지 않은 코드는 읽지 않고 경고합니다.
- **빌드는 필요 없습니다.** 공개 Spring 예제도 내려받은 그대로, 빌드하지 않고 읽었습니다.

저장소 안에 다른 저장소(submodule)가 있으면 그 폴더를 따로 등록합니다. 등록하지 않은 submodule은 `update.py`가 이름과 등록하는 명령을 알려 줍니다. 등록하고 지도를 그리면 바깥 코드가 부르는 submodule의 함수까지 이어집니다. 바깥 저장소가 가리키는 커밋을 바꾸면 다음 `update.py`가 다시 잇습니다.

- **바깥 저장소가 가리키는 커밋을 읽습니다.** submodule의 최신 커밋이 아닙니다. 그 submodule의 `--branch`는 쓰지 않습니다.
- **내려받지 않은 submodule은 가져오지 않습니다.** `git submodule update --init` 명령을 알려 줍니다. 내려받은 것에 그 커밋이 없으면 평소 쓰는 git 로그인으로 가져옵니다.

`ddl`에는 아래 항목을 적습니다. 모두 생략할 수 있습니다.

| 항목 | 뜻 |
|---|---|
| `dialect` | `mysql` 또는 `postgres` |
| `schema` | SQL에 스키마 이름이 없을 때 쓸 이름 |
| `paths` | 읽을 폴더. 예: `["db/migration"]` |

`.sql` 파일(Flyway 포함)과 Laravel 마이그레이션을 읽습니다. Liquibase의 XML·YAML은 읽지 않습니다. DB에는 접속하지 않습니다. JPA 코드만 있고 테이블 정의가 없으면 함수와 테이블이 이어지지 않습니다. 정의가 다른 저장소에 있으면 그 저장소도 등록하세요.

## 3. 지도 그리기

```bash
uv run --extra map --extra ddl scripts/map.py --kb ../team-wiki/kb
uv run scripts/build.py --kb ../team-wiki/kb
```

서점 예제는 처음 그릴 때 20초쯤 걸립니다. 결과에서 이 두 줄을 보세요.

```text
ok map calls=2 routes=2 links=0 open_gaps=1 ...
ok tables table=2 column=4 references=1 reads=0 creates=0 updates=0 deletes=0 writes=0 open_gaps=1 ...
```

화면의 요청 2개, 서버가 받는 API 2개, 테이블 2개를 찾았습니다. 그런데 이어진 것(`links`)은 0개입니다. 화면 코드에는 `/api`라고만 적혀 있어서, 그 요청이 어느 서버로 가는지 도구가 확신할 수 없기 때문입니다. `reads`는 함수가 테이블을 읽는 연결의 수이고, `creates`·`updates`·`deletes`는 행을 넣고 고치고 지우는 연결의 수입니다. `writes`는 `save`처럼 넣는지 고치는지 코드에 적혀 있지 않은 연결입니다. 어느 DB인지 아직 정해지지 않아 0입니다.

### 서버 여러 개가 DB를 같이 쓸 때

같은 DB를 쓰는 서버 소스에는 각 소스의 `ddl` 설정에서 같은 `group` 값을 지정합니다. 별도 DB는 다른 값으로 구분합니다. 지도는 다른 DB 그룹의 테이블을 연결 후보에서 제외합니다. 설정을 바꾼 뒤에는 `uv run --extra map --extra ddl scripts/ddl.py --kb ../team-wiki/kb --dry-run`으로 재배치 건수를 먼저 확인할 수 있습니다.

### 0.9.5에서 더 읽는 코드와 설정

- Java의 Lombok, 람다, 메서드 참조, 사용자 정의 `NamingStrategy`, JPA의 `cascade`와 `orphanRemoval`, 매퍼 인터페이스 없이 쓰는 MyBatis `SqlSession`, Spring의 `profiles.group`과 `include`
- Laravel `Facade`, Python 기본 클래스의 `@property`와 의존성 주입
- `.tsx` 템플릿 리터럴, Express의 `export namespace`, 환경 변수에서 가져오는 `baseURL`

### C# · Unity 및 Lua · Luau (Roblox)

- **C# · Unity:** `gye install csharp --yes`로 `csharp-ls`를 설치하면(.NET 10 이상) C# 소스의 호출·관계 지도를 그릴 수 있습니다.
- **Lua · Luau (Roblox):** `gye install luau --yes`로 `luau-lsp` 1.71.0을 설치하면(별도 런타임 불필요, 4.3-7.9 MB) `.lua`/`.luau` 호출 관계와 Rojo `default.project.json` 트리, `RemoteEvent`/`RemoteFunction`, `DataStoreService`, `MarketplaceService`, `CollectionService` 연결을 정규식 코드 파서 없이 읽습니다.

### 0.10.0 코드 관계

Roblox와 Unity 6의 자산·스크립트 관계, 서버 템플릿 경로, `job`·`topic`, 브로커, 미들웨어, SQL 루틴, ORM DDL을 지도에 그립니다. 클론을 찾지 못한 관계는 따로 표시합니다. 확인된 주석 줄도 인용할 수 있습니다.

### 읽지 못하는 프레임워크의 API

궁예위키가 직접 읽는 서버 API는 Spring, Laravel, FastAPI, NestJS, Express의 것입니다. Gin, Rails, Flask, Fastify 같은 다른 프레임워크의 API는 [OWASP Noir](https://owasp.org/www-project-noir/)가 설치돼 있으면 그 결과로 채웁니다. 1.6.0으로 시험했습니다. Noir는 직접 설치해야 하고, 없으면 이 API 없이 지도를 그립니다.

Noir에는 커밋된 파일만 줍니다. AI를 쓰거나 서버에 요청을 보내는 기능은 켜지 않으며, 내 Noir 설정 파일도 읽지 않습니다. Noir가 읽은 API에는 `read by OWASP Noir 1.6.0`이라고 표시하고 `미확인`으로 둡니다. 다음과 같은 한계가 있기 때문입니다.

- 서버가 실제로 등록하지 않은 API도 나올 수 있습니다.
- 앞 주소를 환경 변수에서 가져오면 그 부분이 빠질 수 있습니다. Noir가 빠졌다고 알려 준 주소는 API로 적지 않고 빈 곳으로 남깁니다.
- 하나도 찾지 못했다고 해서 API가 없다는 뜻은 아닙니다. 읽다가 오류가 나면 `could not read all of it`이라고 나오고 빈 곳이 하나 남습니다.

Noir가 없는 컴퓨터에서 지도를 다시 그려도 전에 Noir가 찾은 API는 그대로 남고, 이번에는 다시 확인하지 않았다는 안내가 나옵니다. Noir가 읽다가 오류를 낸 때도 같습니다. 이 API는 Noir가 끝까지 읽고도 찾지 못했을 때, 또는 그 API가 있던 파일이 없어졌을 때 지도에서 빠집니다. Noir를 쓰지 않으려면 환경 변수 `GUNGYE_WIKI_NOIR=off`를 줍니다.

### 값 하나를 따라가기

어떤 열이 비면(NULL) 어디가 영향을 받는지 알고 싶을 때 그 열을 지정합니다. 테이블을 읽어 둔 뒤에 실행하세요.

```bash
uv run --extra map --extra ddl scripts/map.py --kb <dir> --follow orders.receiver_name
```

코드에 적힌 SQL마다 그 값을 가져다 쓰는 함수(`uses_value`)와 정하는 함수(`sets_value`)를 저장하고, 값이 비었을 때 생기는 일을 `if_empty`에 적습니다.

| `if_empty` | 값이 비면 |
|---|---|
| `refused` | 데이터베이스가 저장을 거절합니다 |
| `passed-on` | 빈 값이 그대로 넘어갑니다 |
| `replaced` | 다른 값으로 바뀝니다 |
| `row-left-out` | 그 행이 결과에서 빠집니다 |
| `not-counted` | 합계나 개수에 들어가지 않습니다 |
| `unconfirmed` | 도구가 확인하지 못했습니다. 안전하다는 뜻이 아닙니다 |
| `differs` | SQL마다 다릅니다. 근거에 하나씩 적혀 있습니다 |

그 값이 지나갈 수 있는 API와 요청은 본문의 항목(`field`)도 저장합니다. 한쪽이 보내고 다른 쪽이 받는 같은 항목은 `same_value`로 잇습니다. 저장된 요청(`requests`)이 두 프로그램을 잇고 양쪽 본문의 같은 자리에 같은 이름이 있을 때만 잇습니다. 이름만 같으면 잇지 않습니다. 형식이 적혀 있지 않은 본문은 `field-untyped` 빈 곳으로 남습니다. 값을 쓰는 함수가 부르는 함수까지만 요청을 찾으므로, 그보다 더 안쪽에서 보내는 요청은 빠질 수 있습니다.

본문의 어느 항목에 그 컬럼 값이 들어가는지는 도구가 증명하지 못합니다. 그래서 항목 목록을 단 빈 곳(`field-not-tied`)으로 남깁니다. 어느 항목인지 알면 그 항목도 따라가게 하세요. `map.py --follow`에 컬럼과 함께 항목의 id를 적으면 됩니다. 그러면 그 항목과 `same_value`로 이어진 항목을 어느 함수가 쓰고 어느 함수가 채우는지 언어 서버에 묻습니다. 빈 값일 때를 나타내는 말은 위 표와 같습니다. 언어 서버가 답하지 못한 것은 `field-use-open` 빈 곳으로 남고, 언어 서버가 없을 때도 마찬가지입니다. 그러니 관계가 없다고 해서 그 항목을 쓰지 않는다는 뜻은 아닙니다.

SQL이 보이지 않는 접근(JPA 등)에는 이 관계 대신 확인하지 못한 곳(`value-unread`)이 남습니다. `map.py --kb <dir> --gaps --reason value-unread`로 볼 수 있습니다. 관계가 없다고 그 값을 쓰지 않는다고 볼 수는 없습니다. 그만 따라가려면 `kb.toml`의 `[values]` 아래 `follow` 목록에서 열을 빼고 지도를 다시 그리세요.

## 4. 못 이은 곳 보기

지도에서 여러 곳을 하나로 묶으면 첫 위치 아래에 나머지 파일과 줄을 표시합니다. 한 건만 보려면 `--gaps` 대신 `--gap <id>`를 쓰세요. `--gaps --json`의 `places`에 전체 위치가 들어갑니다. 이전에 만든 지도는 `--full`로 다시 그려야 빠진 위치를 복구할 수 있습니다.

`check`의 C15는 소스와 사유별로 빈 곳과 제외 건수를 보여 줍니다. `map --status`에서 제외한 폼과 라이브러리 호출의 위치를 확인할 수 있습니다. HTML 폼만 읽는 도구에는 `[fallback_ok]` 사유가 필요 없습니다.

```bash
uv run scripts/map.py --kb ../team-wiki/kb --gaps
```

```text
open gaps (2)
  [base-unbound] api:src/main/java/bookshop/BookStore.java:14 db:default (needs binding, closed by model, waits 2) candidates: schema.api/bookshop
  [base-unbound] web:src/api.ts:6 /api (needs binding, closed by model, waits 2) candidates: api:src/main/java/bookshop/BookController.java:19, ...
```

두 곳이 비어 있습니다. 첫 줄은 서버가 쓰는 DB가 어느 스키마인지, 둘째 줄은 화면의 `/api`가 어느 서버인지 모른다는 뜻입니다. `closed by model`은 AI에게 맡길 수 있다는 뜻이지 이미 채워졌다는 뜻이 아닙니다. `candidates`는 후보이고, `waits 2`는 이것이 정해지면 풀리는 곳이 2개라는 뜻입니다.

## 5. 다른 팀 위키와 잇기

다른 팀의 지식 베이스를 내 컴퓨터에 받아 둔 뒤 목록에 올립니다. `scan`은 두 위키에 같은 번호의 Jira 티켓, 위키 페이지, Figma 화면이 있는지 찾아 보여 주기만 하고, `--apply`를 붙이면 저장합니다.

```bash
uv run scripts/peers.py add <상대 위키의 kb 폴더>
uv run scripts/link.py scan <상대 위키 이름> --kb ../team-wiki/kb
uv run scripts/link.py scan <상대 위키 이름> --kb ../team-wiki/kb --apply
```

AI에게는 "다른 위키랑 연결해 줘"라고 말하면 됩니다. 이을 수 있는 항목을 먼저 보여 주고, 좋다고 하면 저장합니다. "최신으로 맞춰 줘"라고 한 뒤에도 이을 항목이 있으면 알려 줍니다.

저장한 뒤에는 `build.py`를 실행합니다. 이렇게 이은 연결은 검토를 통과해야 확정됩니다.

상대 항목이 바뀌거나 없어지면 답에 `changed`나 `gone`으로 나오고 `check.py`가 실패합니다. 내용을 확인한 뒤 `link.py add`를 다시 실행하면 지금 내용으로 맞춰집니다. 상대 위키가 내 컴퓨터에 없으면 `unchecked`로 나옵니다. 직접 잇는 방법은 [참고 문서][reference]에 있습니다.

## 6. GitHub 이슈와 PR 가져오기

이슈, PR, 마일스톤, Discussion, Projects의 글을 위키에서 찾고 원본 링크와 함께 답하게 합니다. 코드 저장소를 등록하는 것과는 따로입니다.

먼저 터미널에서 `gh auth login`으로 GitHub에 로그인합니다. `gh`가 없으면 환경 변수 `GITHUB_TOKEN`에 토큰을 설정합니다. 토큰을 AI와의 대화에 붙여 넣지 마세요. 요청은 `github.com`과 `GH_HOST`에 적은 서버로만 보냅니다.

먼저 `packs/github-projects` 팩을 추가해 `design` 소스 종류를 쓸 수 있게 하고, 가져온 글을 담을 폴더를 위키 저장소에 만들어 한 번만 등록합니다.

```bash
uv run scripts/pack.py add packs/github-projects --kb ../team-wiki/kb
mkdir -p ../team-wiki/github
uv run scripts/add_source.py github ../github --kind design --kb ../team-wiki/kb
```

가져오는 명령은 하나이고, 한 번에 한 항목을 가져옵니다.

```bash
uv run scripts/connect.py github sync 'https://github.com/<소유자>/<저장소>/issues/<번호>' --kb ../team-wiki/kb --source github
```

PR은 주소의 `issues` 자리가 `pull`, 마일스톤은 `milestone`, Discussion은 `discussions`입니다. Projects는 `https://github.com/orgs/<조직>/projects/<번호>`처럼 적습니다.

가져온 파일을 커밋한 뒤 위키에 반영합니다. 커밋한 내용만 읽습니다.

```bash
git -C ../team-wiki add github kb
git -C ../team-wiki commit -m "GitHub 이슈 가져오기"
uv run scripts/update.py --kb ../team-wiki/kb
```

**어디에 무엇이 남나**

- 가져온 글은 `team-wiki/github/`에 항목마다 파일 하나(`gh-<소유자>-<저장소>-issue-<번호>.unit.md`)로 남습니다. 커밋하면 위키 저장소를 읽을 수 있는 사람이 모두 이 글을 읽습니다. 비공개 이슈를 공개 저장소에 올리지 마세요.
- 위키의 `kb/dumps/`에는 어느 파일의 어디인지만 적고 글은 옮겨 적지 않습니다. 검색에 쓰는 글은 내 컴퓨터의 데이터베이스에 있습니다.
- 토큰은 궁예위키가 저장하지 않습니다.
- 댓글의 글은 가져오지 않습니다. 이슈에 댓글이 있으면 `WARN` 줄로 개수를 알려 줍니다. PR의 리뷰는 판정만, Project는 처음 50개 항목의 번호와 제목만 가져옵니다. 키처럼 보이는 글이 있는 항목은 저장하지 않고 `refused` 줄로 알려 줍니다.

원본이 바뀌면 같은 `sync` 명령을 다시 실행하고 커밋한 뒤 `update.py`를 실행합니다.

**되돌리기**

항목 하나를 빼려면 그 파일을 지우고 커밋한 뒤 `update.py`를 실행합니다(폴더에 다른 파일이 남아 있을 때만 됩니다; 마지막 파일이었다면 `update.py`가 빈 폴더를 거부(종료 코드 4)하므로 아래처럼 소스를 뺍니다). 모두 빼려면 소스를 뺍니다. 첫 줄은 빠질 것을 보여 주기만 합니다.

```bash
uv run scripts/add_source.py github --remove --kb ../team-wiki/kb
uv run scripts/add_source.py github --remove --apply --kb ../team-wiki/kb
```

`team-wiki/github/`의 파일은 남으므로 직접 지우고 커밋합니다. git 이력에는 지난 글이 남습니다. GitHub 로그인까지 끝내려면 `gh auth logout`을 실행합니다.

다음: [빈 곳 채우기](fill-gaps.md)

[reference]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md
