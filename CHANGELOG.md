# 변경 기록 (Changelog)

## 0.2.0

**KB를 함께 쓰는 팀은 모두 같이 올려야 합니다.** 옮긴 KB는 코덱이 `sqldump-2`로 바뀌어 0.1.0에서는 `unknown codec adapter`로 멈춥니다.

올린 뒤 KB마다 한 번 실행합니다.

```bash
uv run scripts/migrate.py --ids --kb <dir>          # 미리 보기
uv run scripts/migrate.py --ids --apply --kb <dir>
```

- 코드 노드 id가 `fn.<소스>/<경로>::<전체 이름>` 형식으로 바뀝니다. 소스를 더해도 바뀌지 않지만 파일을 옮기면 바뀝니다. `extract.py`가 `stranded`로 알려 주면 `migrate.py --ids --resolve-path <소스>:<옛 경로>=<새 경로>`로 옮깁니다.
- 이름만 같으면 잇던 호출 연결을 없앴습니다. 분석기가 대상을 확인한 연결만 남고, 저장소 간 호출 연결은 생기지 않습니다. 팩의 정규식 `call` 규칙은 연결을 만들지 않으며 `pack.py lint`가 경고합니다.
- 옮길 대상이 하나로 정해지지 않는 검토·수작업 행은 옛 id에 남고(`held`) `--resolve <row_key>=<새 id>`로 고릅니다.
- 옮길 때 여러 행이 하나로 합쳐지면, 지금 내용이 검토를 통과한 행이 남습니다. 그다음이 사람이 고친 행, 그다음이 새 커밋의 행입니다. 통과한 내용이 서로 다르면 둘 다 `held`로 남깁니다.
- 옮긴 뒤 덤프를 다시 읽어 계획과 비교합니다. 다르면 해당 키를 알려 주고 종료코드 1로 끝납니다.
- 다시 추출해도 사람이 고친 행, 확정했거나 지금 내용으로 검토한 행은 덮어쓰지 않습니다. 원문이 바뀐 확정 행은 미확인으로 내립니다.
- 검토 3회 제한을 행이 아니라 행의 내용마다 셉니다.
- 같은 코드가 여러 곳에 있는지는 기록한 범위 안에서만 셉니다. `클래스.메서드` 심볼도 찾습니다.
- Python 코드는 표준 라이브러리 `ast`로 읽고, 모듈 요약은 docstring에서 가져옵니다.
- 0.1.0에서 만든 행이 git 병합으로 노드 없이 들어오면 `check.py`가 알려 주고 `migrate.py --ids`가 옮김 표를 보고 새 id로 옮깁니다. 표에 없으면 해당 행을 알려 주고 멈춥니다.
- 현재 Python이 읽지 못하는 파일의 행은 옮기지 않고 그대로 둡니다.
- `init.py`는 이미 있는 KB를 비우지 않습니다. 비우려면 `--force`를 붙입니다.
- 화면의 HTTP 호출을 Spring·Laravel 서버 라우트에 잇는 `scripts/map.py`를 더했습니다. 못 이은 호출은 이유와 함께 목록으로 냅니다. `--source <이름>=<폴더>`로 실행하면 미리 보기만 하고 아무것도 쓰지 않습니다.
- `map.py --kb <dir>`은 등록한 소스를 읽어 라우트·연결·못 이은 곳을 KB에 저장합니다. `--dry-run`은 쓰지 않고 바뀔 내용만, `--status`는 소스별 상태를, `--gaps`는 못 이은 곳을 보여 줍니다.
- KB에서는 바인딩을 `binding` 행으로 적습니다(`record.py node --gap <id>`). 검토를 통과하지 않은 바인딩으로 이은 연결은 미확인입니다.
- `map.py`는 언어 서버에 먼저 묻고, 서버가 답하지 못한 것만 파싱으로 읽습니다. 서버마다 몇 번 묻고 몇 번 답을 받았는지 한 줄씩 보여 줍니다. 필요한 서버가 없거나 실패하거나 고정한 버전이 아니면 그 소스는 저장하지 않고 종료코드 1로 끝납니다.
- Laravel 라우트는 PHP 언어 서버(`anc install php`)로 컨트롤러 메서드를 찾습니다. 부모 클래스와 트레이트에 있는 메서드, `'KiteController@index'`처럼 글자로 적은 컨트롤러도 찾습니다.
- 한 소스 안의 함수 호출을 읽는 도구(Java·TypeScript·Vue 스크립트·Angular 템플릿·PHP·Python)를 더했습니다. 정의한 곳을 언어 서버가 알려 준 호출만 잇고, 모르면 이유와 함께 비워 둡니다.
- 서버 없이 파싱만으로 저장하려면 `kb.toml`의 `[fallback_ok]`에 이유를 적습니다. `--servers off`는 서버에 묻지 않습니다.
- `map.py --kb`가 소스 안에서 어느 함수가 어느 함수를 부르는지(`calls`)와 어느 메서드가 인터페이스 메서드를 구현하는지(`overrides`)를 저장합니다. Java·TypeScript·JavaScript·Vue·Angular 템플릿·PHP·Python을 읽습니다. 확실한 것만 저장하고, 못 정한 호출은 소스마다 개수로 알려 줍니다.
- 도구가 확정하지 못한 호출을 모델이 하나씩 채울 수 있습니다. `map.py --gaps --fillable`이 후보와 함께 나눠 보여 주고, `record.py --gap <id>`로 적으면 미확인으로 저장됩니다. `review.py next --filled`는 이렇게 채운 행만 검토에 넘깁니다. 반박되면 다시 빈 곳이 됩니다. 지도를 다시 그려도 채운 행은 남고, 도구가 다른 대상을 찾으면 알려 줍니다. 채우기 전에는 KB에 아무것도 늘지 않습니다.
- 검토에서 반박된 행은 이제 `query.py`·`answer.py`에 나오지 않습니다. 미확인으로도 보이지 않고, 경로 찾기와 `ddl.py --touched-by`도 그 행을 지나가지 않습니다. 행과 검토 기록은 그대로 남으며, `--include-refuted`를 붙이면 `[refuted]` 표시와 함께 보여 줍니다.
- 부르는 대상의 타입이나 import가 소스 밖 패키지에서 온 호출은 라이브러리 호출로 보고, 채울 곳으로 묻지 않습니다. 대상의 클래스를 알면 그 클래스의 메서드만 후보로 냅니다. 테스트·스텁 파일의 정의는 운영 코드 호출의 후보로 내지 않습니다.
- 후보 중에 맞는 것이 없으면 `record.py none --gap <id>`로 적습니다. 다른 행처럼 검토를 받고, 호출이나 후보가 바뀔 때까지 같은 곳을 다시 묻지 않습니다.
- 서버 주소 바인딩은 실제 호출과 맞아야 확정됩니다. 모든 호출이 맞고 똑같이 잘 맞는 다른 주소가 없으면 모델의 검토로 확정됩니다. 일부만 맞거나 똑같이 맞는 주소가 또 있으면 사람이 확인해야 합니다. 맞는 호출이 하나도 없거나, 더 많은 호출에 맞는 경로가 있거나, 서버를 아직 색인하지 않았으면 `promote.py`가 거절하고 이유를 알려 줍니다.
- 도구가 이은 관계라도 사람이 확인하지 않은 서버 주소를 거쳤으면 `query.py`·`answer.py`가 그 옆에 `[address reviewed by a model only: ...]`처럼 표시합니다.
- 서버 설정에 적힌 앞부분 경로(Spring `server.servlet.context-path`·`spring.mvc.servlet.path`, Laravel 라우트 `prefix`)를 읽어 `map.py --gaps --fillable`에 후보로 보여 줍니다. 그 경로로 바인딩을 적으면 설정 줄이 근거로 함께 남습니다.
- 확정된 행에 누가 확인했는지 표시합니다. 모델이 검토한 행은 `[confirmed:model]`, 사람이 확인한 행은 `[confirmed:person]`입니다. 사람의 확인은 터미널에서 `review.py add --by-person`으로 남기며, 기록이 없으면 모델이 검토한 것으로 봅니다.
- `map.py --status`가 연결을 도구·모델·사람이 각각 몇 개 이었는지, 아직 못 이은 곳이 몇 개인지 보여 줍니다.
- `map.py`가 서버끼리의 HTTP 호출도 읽습니다. Spring(`RestTemplate`·`RestClient`·`WebClient`·`@FeignClient`·`@HttpExchange`), Laravel `Http`와 Guzzle, Python `requests`·`httpx`를 읽습니다. 화면 쪽 호출과 똑같이 기준 주소의 바인딩이 있을 때만 잇고, 경로가 같다는 이유만으로는 잇지 않습니다.
- 메시지를 보내는 곳(`publishes`)과 받는 곳(`consumes`)을 저장합니다. Spring의 RabbitMQ·Kafka와 Laravel 작업 큐를 읽습니다. 큐 이름이 설정에 있으면 소스 안의 설정 파일에서 찾고, 값을 하나로 정할 수 없으면 비워 둡니다. 다른 소스와는 `mq:rabbitmq`·`mq:kafka` 바인딩이 있을 때만 이어집니다.
- React의 `onClick={save}`와 Vue 템플릿의 `@click="save"`처럼 이름만 적은 이벤트 처리 함수도 호출로 잇습니다. 직접 만든 React 컴포넌트에 넘긴 함수는 실제로 불리는지 알 수 없어 잇지 않습니다.
- 한 번 실패한 언어 서버는 같은 실행에서 같은 소스에 다시 띄우지 않습니다.
- 이제 Python 소스도 `map.py`에 언어 서버가 필요합니다. `anc install python`으로 깔거나 `[fallback_ok]`에 이유를 적으세요.
- 바뀐 것이 없으면 `map.py`는 아무것도 다시 읽지 않습니다. 모두 다시 읽으려면 `--full`을 붙입니다. 일부만 바뀌었으면 바뀐 파일을 읽는 도구만 그 소스에서 다시 실행하고, 나머지 소스의 언어 서버는 띄우지 않습니다.
- `query.py`·`answer.py`·`check.py`가 근거로 쓰인 파일을 한꺼번에 읽어 빨라졌습니다.
- 색인에 언어 서버의 버전을 남깁니다. `lsp-servers.toml`의 버전과 다르면 `check.py`의 C15가 실패하므로 `map.py`를 다시 실행하세요.
- `scripts/map.py`는 `uv run --extra map`으로 실행합니다. TypeScript·JavaScript(Vue 포함)·Java·PHP를 버전을 고정한 tree-sitter 파서로 읽습니다.
- 화면 쪽 호출은 바인딩(기준 주소 → 서버 소스)이 있을 때만 서버 라우트와 잇습니다. 없으면 필요한 바인딩과 후보를 알려 줍니다.
- `origin`이 있는 소스는 로컬 폴더가 아니라 원격에 올라간 상태를 읽습니다.
- 글자 검색으로는 호출·라우트가 보이는데 하나도 읽지 못한 소스가 있으면 종료코드 1입니다.
- 등급 `tool-checked`를 더했습니다. 분석 도구가 코드에서 찾았고 같은 커밋에서 다시 돌리면 같은 결과가 나온다는 뜻입니다. `confirmed`의 뜻은 그대로입니다.
- 도구가 그리는 관계(`calls`·`imports`·`requests`·`routes`)는 손으로 바로 쓸 수 없습니다. 도구가 잇지 못한 곳(`gap`)을 `record.py --gap <id>`로 채우거나, 사람의 말이 담긴 문서를 근거로 붙여야 합니다. 문서와 결정 기록은 전과 같습니다.
- 코드 소스마다 어느 커밋을 읽었는지 남깁니다. 색인이 없으면 `check.py`의 C15가 실패합니다. 색인한 뒤 파일이 바뀐 것은 경고이고, `check.py --gate merge`에서만 실패합니다. 올린 뒤 `fetch.py`와 `extract.py`를 한 번 실행하세요.
- `code-repo` 팩에 DB 구조를 담을 종류(`database`·`schema`·`table`·`column`)와 관계(`has`·`references`)를 더했습니다.
- `scripts/ddl.py --kb <dir>`이 MySQL·PostgreSQL 정의 파일(`.sql`)과 Laravel 마이그레이션의 스키마·테이블·열·외래 키와, 코드의 어느 함수가 어느 테이블을 읽고 쓰는지를 저장합니다. MyBatis, JPA, Eloquent, SQLAlchemy, Django, Prisma, TypeORM, 코드 속 SQL(Java·PHP·Python·TypeScript)을 읽습니다. DB에는 접속하지 않습니다. 소스 설정에 `ddl`이 있어야 읽고, 그때는 `map.py`도 끝에 함께 실행하므로 `--extra map --extra ddl`이 필요합니다. 이름만 같다고 잇지 않습니다. 코드에 테이블 이름이 없으면 Spring Boot와 Laravel이 정한 기본 이름을 쓰되, 소스에 다른 이름 규칙이 있거나 그런 테이블이 없으면 잇지 않습니다. 어느 DB를 쓰는지 바인딩으로 알려 주기 전까지, 그리고 테이블 이름이 변수일 때는 빈 곳(`gap`)으로 남깁니다.
- PostgreSQL 정의는 스키마(`search_path`, 없으면 `public`), 파티션, 상속, `ALTER`, `COMMENT ON`, `serial`·`identity`, 외래 키를 읽습니다. 어느 DB의 SQL인지는 소스 설정 `ddl.dialect`(`mysql`·`postgres`)로 정하고, 설정이 없으면 한쪽에서만 쓰는 말이 파일에 있을 때만 정합니다. **그런 말이 없는 SQL 파일은 이제 MySQL로 보지 않고 빈 곳으로 남기니, `ddl.dialect`를 적으세요.** 함수가 실행 중에 만드는 정의는 읽지 못해 빈 곳으로 남깁니다.
- Django(`<앱>_<모델>`), Flask-SQLAlchemy, Prisma, TypeORM도 이름을 적지 않은 모델에는 프레임워크가 정한 기본 이름을 씁니다. 이 네 가지와 SQLAlchemy, TypeScript 속 SQL은 실제 코드가 아니라 지어낸 예제로만 시험했습니다. 속성을 읽을 때 뒤늦게 불러오는 행은 읽지 못합니다.
- `scripts/ddl.py --kb <dir> --touched-by <함수>`는 화면 함수에서 라우트와 서버 함수를 지나 테이블까지 가는 길을 단계마다 파일과 줄 번호를 붙여 보여 줍니다.
- 관련 있는 노드를 묶는 알고리즘을 끼울 자리를 만들었습니다(`kb.toml`의 `grouper`, 팩의 `cluster`·`groups`). 기본값은 묶지 않는 것이고, 묶은 결과를 저장하는 명령은 아직 없습니다. 더하는 방법은 `docs/grouper.md`에 있습니다.
- 한국어 검색이 붙여 쓴 말 속의 낱말도 찾습니다(`자동환불처리`에서 `환불`). 제목에 있는 말은 본문보다 앞에 나옵니다. **이미 만든 `kb.db`는 `uv run scripts/build.py --kb <dir>`을 한 번 실행해야 합니다.**
- `build.py`와 `check.py`는 덤프와 소스 파일을 명령마다 한 번만 읽어 빨라졌습니다.
- 명령 `anc`를 더했습니다. `uv run scripts/anc.py setup`을 한 번 실행하면 어디서나 `anc map`, `anc check`, `anc answer`처럼 씁니다. `uv run scripts/...`도 그대로 됩니다.
- 언어 서버를 `anc install`로 깔고 `anc uninstall`로 지웁니다. 받기 전에 출처·크기·라이선스·체크섬을 보여 주고, `--yes`를 붙여야 받습니다. `~/.local/share/anchorwiki/`에만 깔리고 시스템에는 손대지 않습니다. 버전은 `lsp-servers.toml`에 고정합니다.
- `anc list`는 깔린 서버와 파서를, `anc doctor`는 서버마다 답을 아는 질문을 던져 실제로 답하는지를 보여 줍니다.
- 지도를 읽는 코드가 TypeScript·Java 언어 서버에 먼저 묻습니다. 경로 별칭, 상속, 다른 파일의 상수, 합성 애노테이션, 인터페이스에서 물려받은 라우트를 따라갑니다. 서버가 답하지 못할 때만 파싱 결과를 쓰고, 서버가 없거나 실패하면 이유를 남깁니다.
- **같은 이름의 폴더가 겹친 소스에서 다른 파일의 내용을 적던 문제를 고쳤습니다.** 소스 폴더가 `code`이고 그 안에 다시 `code/`가 있을 때(`app/app`처럼), `code/code/app.py`의 자리에 `code/app.py`의 내용이 저장되었습니다. 인용 표시는 정상으로 보였습니다.
  - 해당하는 KB: 소스 폴더가 저장소의 하위 폴더이고, 그 안에 저장소 맨 위부터 적은 소스 폴더 경로가 한 번 더 있는 경우입니다. 소스 폴더가 저장소의 맨 위이면 해당하지 않습니다. 소스 폴더가 `services/app`이면 `services/app/app`은 괜찮고 `services/app/services/app`만 해당합니다.
  - 확인하는 법: 올린 뒤 `uv run scripts/check.py --kb <dir>`을 실행합니다. 해당하면 C7이나 C15가 실패하고 종료코드 1로 끝납니다. 잘못 적힌 행은 그때부터 검색에서 빠집니다.
  - 고치는 법: 아래를 차례로 실행합니다. `map.py`는 지도나 테이블을 저장한 KB에서만 실행합니다. 원본이 그대로여도 스스로 다시 읽으므로 `--full`은 필요 없습니다.

    ```bash
    uv run scripts/fetch.py --kb <dir>
    uv run scripts/ingest.py --kb <dir>
    uv run --extra map --extra ddl scripts/map.py --kb <dir>
    uv run scripts/extract.py --kb <dir>
    uv run scripts/build.py --kb <dir>
    uv run scripts/check.py --kb <dir>
    ```
  - `extract.py`는 도구가 잘못 적은 행을 지우고 무엇을 지웠는지 보여 줍니다. 사람이 적거나 검토했거나 다른 행이 기대는 행은 지우지 않습니다. 그런 행은 `check.py`가 계속 알려 주므로, 맞는 파일을 근거로 `record.py`로 다시 적거나(근거에 `"seq": 1`을 넣어야 틀린 근거가 바뀝니다), 틀린 행이면 검토에서 `refuted`로 판정하세요.
  - 저장소 맨 위부터 적은 옛 경로도 그대로 읽습니다. 다만 소스 안에 그 경로의 파일이 있으면 소스 안의 파일을 읽습니다. 나중에 그런 파일이 생기면 옛 인용은 바뀐 것으로 표시합니다.
- KB와 원본이 바뀌지 않았으면 마지막으로 검사한 결과를 다시 써서 검색이 빨라집니다. 원본이나 KB가 바뀌면 다음 검색에서 바뀐 파일의 근거만 다시 검사하고, 그대로라고 확인할 수 없는 근거는 모두 다시 검사합니다. 결과는 `~/.cache/kag-harness/views/`에 보관하며 언제든 지워도 됩니다. `kb.toml`에 `cache = "null"`을 쓰면 보관하지 않습니다.
- 가드 훅이 에이전트 시작도 살펴봅니다. 채울 빈 곳(`gap`)을 정해 주지 않고 코드를 읽으라고 시킨 위키 에이전트를 기록만 하고 막지는 않습니다. 기록에는 프롬프트 내용이 들어가지 않습니다. `guard.py --replay <파일>`로 지난 기록에서 몇 건이 걸리는지 셀 수 있습니다.
- "지도 채워 줘"라고 하면 에이전트가 지도를 먼저 그리고, 도구가 잇지 못한 곳만 받아 채웁니다. 근거가 모자라면 쓰지 않고 빈 곳으로 남기며, 채운 행만 다른 에이전트가 검토합니다.
- 에이전트가 사람 이름으로 확정하는 명령(`review.py add --by-person`)을 실행하면 가드 훅이 막습니다. 사람은 터미널에서 직접 실행합니다.

## 0.1.0

첫 릴리스입니다.

- 여러 Git 저장소의 코드와 문서, 법령·규정, 논문, 웹 페이지 저장본을 지식 베이스 하나로 묶습니다. Figma·Confluence·Jira 커넥터도 들어 있습니다.
- 답에는 근거 위치와 커밋·버전이 붙고, 확인되지 않은 내용은 "미확인"으로 표시합니다.
- 서버·벡터 DB·API 키 없이 Python 3.11 이상, SQLite, Git으로 동작합니다.
- KB와 다른 저장소의 `origin` 있는 Git 소스는 원격 최신 상태를 읽습니다. 원격을 확인하지 못하면 종료코드 4로 멈춥니다.
- 원문이 바뀌었거나 사라진 항목은 사실에서 빼고 따로 보여 줍니다. 읽기 명령은 덤프를 고치지 않습니다.
- SQL 덤프가 유일한 원본이며, `kb.db`는 덤프에서 만듭니다.
- 지식은 정해진 기록 도구로만 저장하고, 미확인 항목은 독립 검토를 거쳐 승격합니다.
- 비밀번호·토큰 값이 든 항목은 저장을 거부하고, 값 없이 `소스:줄`을 알려 준 뒤 종료코드 1로 끝납니다.
- Claude Code·Codex CLI·Antigravity·Gemini CLI용 플러그인과 설정을 `agent-src/` 하나에서 만듭니다.
