# 팀 지식 베이스 시작하기

팀이 함께 쓸 지식 베이스를 만들고, 문서 하나를 넣어 물어봅니다. 지식 베이스는 팀의 Git 저장소 하나에 저장합니다.

## 기존 팀 지식 베이스에 합류하기

팀에 이미 지식 베이스가 있으면 아래만 하고, 그 뒤의 단계는 하지 마세요. 직접 준비하기 어려우면 AI 에이전트 설치를 포함해 팀 개발자에게 부탁하세요.

1. [Git](https://git-scm.com/)과 [uv](https://docs.astral.sh/uv/)를 설치합니다.
2. 한 폴더에 `anchorwiki`와 `team-wiki`를 나란히 내려받습니다. 이미 받은 것은 건너뜁니다. 팀 저장소 주소는 팀에서 받으세요.

   ```bash
   git clone https://github.com/ko-itbuddy/anchorwiki.git
   git clone <팀 저장소 주소> team-wiki
   ```

3. 지식 베이스에 등록된 코드 저장소도 모두 내려받습니다. 지식 베이스를 만든 사람과 같은 위치 관계로 두어야 하니 폴더 배치를 팀에 물어보세요. 저장소가 제자리에 없어도 `answer.py`는 지식 베이스에 저장된 내용으로 답합니다. `codec`이 `sqldump-5`인 지식 베이스는 문단의 글을 저장소에서 읽으므로, 저장소가 없으면 그 글은 찾지 못하고 답이 그렇게 말합니다. 대신 어느 저장소가 이 컴퓨터에 없고 어디에 두어야 하는지 `읽지 못한 원본`에 적습니다. 원본이 그사이 바뀌었는지는 확인하지 못한 답입니다.
4. `anchorwiki` 폴더에서 [물어봅니다](ask.md). AI 에이전트도 이 폴더에서 엽니다. [플러그인으로 설치](../reference.md#플러그인으로-설치하기)했다면 어느 폴더에서 열어도 됩니다. 처음에는 `names places outside its own repository`가 나오며 멈출 수 있습니다. 지식 베이스가 옆에 있는 코드 저장소를 읽어도 되는지 컴퓨터마다 한 번 묻는 것입니다. 메시지에 나온 폴더가 3번에서 받은 저장소가 맞는지 보고, 터미널 창에서 `uv run scripts/trust.py --kb ../team-wiki/kb`를 직접 실행하세요. 하나씩 보여 주고 허락할지 묻습니다. 모두 답한 뒤 다시 물어보세요. 에이전트는 이 질문에 대신 답하지 않습니다.
5. `build.py`와 언어 서버는 필요 없습니다. 새 지식은 `git -C ../team-wiki pull`로, AnchorWiki의 새 버전은 `git pull`로 받습니다. 버전은 팀이 함께 올리세요. 올린 뒤 할 일이 있으면 [변경 기록](../../CHANGELOG.md)에 적혀 있습니다.

## 1. 저장소와 지식 베이스 만들기

여기부터는 지식 베이스를 새로 만드는 사람을 위한 내용입니다. [README](../../README.md#5분-안에-해-보기)대로 `anchorwiki`를 내려받은 뒤 시작하세요. 명령은 모두 `anchorwiki` 폴더에서 실행하고, AI 에이전트도 이 폴더에서 엽니다.

`anchorwiki` 옆에 `team-wiki` 저장소를 새로 만들고 그 안에 지식 베이스를 둡니다.

```bash
git init -b main ../team-wiki
uv run scripts/init.py --pack packs/code-repo --kb ../team-wiki/kb
```

`packs/code-repo`는 코드와 문서를 함께 다루는 기본 양식입니다.

### 저장소마다 하나, 또는 여러 저장소를 하나로

- **저장소마다 하나:** 한 저장소의 코드와 문서만 묻는다면 지식 베이스를 그 저장소 안에 둡니다.
- **여러 저장소를 하나로:** 화면과 서버처럼 저장소를 건너는 질문이 있으면, 저장소들 옆에 위키 저장소를 따로 둡니다.

저장소 안에 둘 때:

```bash
uv run scripts/init.py --pack code-repo --name <이름> --visibility private --kb <저장소 폴더>/kb
uv run scripts/add_source.py <이름> .. --kind code --branch main --kb <저장소 폴더>/kb
```

옆에 따로 둘 때. `<폴더>`는 위키 폴더와 나란히 있는 저장소 폴더의 이름이고, `add_source.py`는 저장소마다 한 번씩 실행합니다.

```bash
git init -b main ../<이름>-wiki
uv run scripts/init.py --pack code-repo --name <이름> --visibility private --kb ../<이름>-wiki/kb
uv run scripts/add_source.py <폴더> ../../<폴더> --kind code --branch main --kb ../<이름>-wiki/kb
```

`add_source.py`에 적는 폴더 위치는 지식 베이스 폴더(`kb`)에서 본 위치입니다. 두 방식 모두 `kb/`의 파일을 커밋합니다. 저장소 안에 두면 코드와 같은 저장소에 올라가서, 그 저장소를 읽는 사람이 위키도 읽습니다. 옆에 두면 위키 저장소에만 올라가고 코드 저장소에는 아무것도 생기지 않습니다. 어느 방식이든 공개 저장소로 push하면 AnchorWiki가 멈춥니다. `uv run scripts/peers.py add <kb 폴더>`로 목록에 올려 두면 `--kb` 뒤에 폴더 대신 이름을 쓸 수 있습니다.

### 나중에 방식 바꾸기

옆에 둔 위키를 저장소 안으로 옮기거나, 저장소 안의 위키를 밖으로 옮길 수 있습니다. `--apply`가 없으면 무엇을 할지 보여 주기만 합니다.

```bash
uv run scripts/move_wiki.py --kb <지금 kb 폴더> --to <새 kb 폴더>
uv run scripts/move_wiki.py --kb <지금 kb 폴더> --to <새 kb 폴더> --apply
```

- 사실, id, 검토 기록, 지운 기록, 시각을 복사하고 양쪽이 같은지 비교합니다. 상대 경로로 적은 소스는 같은 폴더를 가리키게 고칩니다.
- 새 폴더는 비어 있어야 합니다. 공개 저장소이거나 공개인지 알 수 없는 저장소 안으로는 옮기지 않습니다.
- 지금 위키는 지우지 않습니다. 새 위키를 확인한 뒤 직접 휴지통으로 옮깁니다. git 이력은 원래 저장소에 남습니다.
- 내 위키 목록과 허락한 폴더 목록은 바꾸지 않습니다. 실행해야 할 명령을 알려 줍니다.

## 2. 저장소에 무엇이 올라가는지 알아 두기

원본은 `kb/dumps/`의 SQL 파일입니다. `kb.db`는 그 파일로 언제든 다시 만들 수 있으니 올리지 않습니다. `init.py`가 만든 `kb/.gitignore`가 `kb.db`와 이 컴퓨터에서만 쓰는 `.state/` 폴더를 빼 줍니다.

이 SQL 파일에는 문단이 있는 자리, 체크섬, 요약이 들어갑니다. 요약은 원문의 첫 문장(200자까지)일 수 있습니다. 글 자체가 들어가는지는 `kb.toml`의 `codec`에 달려 있습니다.

- `sqldump-5`: 문단의 글은 들어가지 않습니다. 각 컴퓨터가 원본에서 다시 읽습니다. 그래서 이 위키를 받는 사람에게도 원본이 있어야 합니다. 읽지 못하면 답과 `check.py`가 빠진 것이 있다며 소스와 이유를 알려 줍니다. 8 MiB보다 큰 테이블은 `dumps/<테이블>/` 폴더에 여러 파일로 나뉘므로, 폴더째 커밋하세요.
- `sqldump-4`: 문단의 글도 들어갑니다. `uv run scripts/migrate.py --format --kb <dir>`가 `sqldump-5`로 옮기며 빼냅니다.

한 번 커밋한 글은 git 이력에 남습니다.

그 밖에 등록한 것에서 다음 내용이 들어갑니다.

- **문서(`sqldump-4`):** 본문 전체가 조각으로 들어갑니다.
- **Python 코드(`sqldump-4`):** 함수와 클래스의 본문이 그대로 들어갑니다. 함수도 클래스도 없는 파일은 통째로 들어갑니다.
- **다른 언어의 코드:** 파일 경로와 줄 번호, 함수·API·테이블·컬럼·메시지 큐의 이름, 컬럼의 타입, 테이블과 컬럼에 달린 설명(COMMENT) 전체, 코드가 호출하는 서버의 주소, 짧은 요약, 커밋 번호와 체크섬이 들어갑니다. Java, TypeScript, Vue, PHP, SQL, MyBatis 코드를 언어 서버 없이 읽혀 보았을 때 본문은 들어가지 않았습니다.
- **소스의 위치:** 등록할 때 적은 폴더 위치가 그대로 들어갑니다. 전체 경로를 적으면 컴퓨터의 사용자 이름이 보일 수 있으니, 아래 3번처럼 `../docs` 같은 상대 위치로 적으세요.
- **다른 KB와의 연결:** 상대 KB의 이름과 id, 공개 여부, 가장 최근에 바뀐 때가 들어갑니다. 그 KB가 든 저장소의 주소, 브랜치, 폴더도 알 수 있으면 들어갑니다. 이어 둔 항목은 id, 종류, 이름, 웹 주소(있으면), 체크섬이 들어갑니다. 상대가 비공개 KB여도 마찬가지입니다.
- **직접 기록한 내용:** 사람이나 AI가 적은 그대로 들어갑니다. 항목과 관계를 새로 적으려면 등록한 소스를 근거로 대야 합니다. 아직 어디에도 없는 내용은 git 폴더의 문서에 쓰고 커밋한 뒤 그 폴더를 소스로 등록해 인용하세요.

이 내용을 읽으면 안 되는 사람에게는 `team-wiki` 접근 권한을 주지 마세요.

## 3. 문서 넣기

`team-wiki/docs/orders.md` 파일을 만들고 아래 내용을 넣으세요.

```markdown
# 주문 규칙

## 취소

주문은 출고 전까지만 취소할 수 있다.
```

문서 폴더를 등록하고 읽습니다. 무엇을 넣고 누구에게 보여 줄지는 넣는 사람이 정하고 책임집니다([면책](../../README.md#면책)).

```bash
uv run scripts/add_source.py rules ../docs --kind doc --kb ../team-wiki/kb
uv run scripts/fetch.py --kb ../team-wiki/kb
uv run scripts/ingest.py --kb ../team-wiki/kb
uv run scripts/build.py --kb ../team-wiki/kb
```

`rules`는 이 문서 폴더에 붙인 이름입니다. `../docs`는 지식 베이스 폴더(`team-wiki/kb`)에서 본 위치입니다. 이렇게 적어 두면 다른 팀원의 컴퓨터에서도 그대로 맞습니다.

## 4. 물어보기

```bash
uv run scripts/answer.py --kb ../team-wiki/kb "주문은 언제까지 취소할 수 있어?"
```

답에 아래 두 줄이 보이면 성공입니다.

```text
- **`orders.md#주문 규칙 > 취소:1`** (`sha:0d411c17c3c1`):
  > 주문은 출고 전까지만 취소할 수 있다.
```

표에는 `[heuristic:미확인]`이라고 붙습니다. 문서에서 그대로 가져왔지만 아직 아무도 검토하지 않았다는 뜻입니다. 확정된 사실로 남기고 싶으면 에이전트에게 "이 규칙을 사실로 적고 검토까지 해 줘"라고 말하세요.

## 5. 팀에 나누기

```bash
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "Start the team wiki"
```

팀이 쓰는 Git 서버에 **비공개** 저장소를 비어 있는 채로 만들고 그 주소로 올립니다.

```bash
git -C ../team-wiki remote add origin <팀 저장소 주소>
git -C ../team-wiki push -u origin main
```

저장소가 공개 저장소이면 AnchorWiki가 push를 멈추고 할 일을 알려 줍니다. 이 확인은 `init.py`가 넣어 두었고, 팀원의 컴퓨터에는 `update.py`를 처음 실행할 때 들어갑니다. 공개 저장소인지 알아내지 못할 때도 멈춥니다. 비공개 저장소가 맞다면 메시지에 나온 명령을 터미널에서 한 번 실행하고 답하세요. 이 확인은 기본으로 켜져 있고, 원하면 터미널에서 `uv run scripts/push_check.py --off --kb ../team-wiki/kb`로 끌 수 있습니다. 끈 사람의 컴퓨터에서만 꺼지고 다른 팀원에게는 그대로 켜져 있습니다. 막지 못하는 경우는 [공개 저장소에 올라가지 않게 막기](../reference.md#공개-저장소에-올라가지-않게-막기)에 있습니다.

팀원이 준비할 것은 [기존 팀 지식 베이스에 합류하기](#기존-팀-지식-베이스에-합류하기)에 있습니다.

지금 `uv run scripts/check.py --kb ../team-wiki/kb`로 검사하면 `NOT YET`이 여러 줄 나오고 종료코드 0으로 끝납니다. 기록하거나 검토한 내용이 아직 없어서 그 검사는 하지 않았다는 뜻입니다. 다음에 할 일도 함께 나옵니다.

다음: [저장소를 연결하고 지도 그리기](connect-repositories.md)
