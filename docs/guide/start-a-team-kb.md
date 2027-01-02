# 팀 지식 베이스 시작하기

팀이 함께 쓸 지식 베이스를 만들고, 문서 하나를 넣어 물어봅니다. 지식 베이스는 팀의 Git 저장소 하나에 저장합니다.

## 기존 팀 지식 베이스에 합류하기

팀에 이미 지식 베이스가 있으면 아래만 하고, 그 뒤의 단계는 하지 마세요. 직접 준비하기 어려우면 AI 에이전트 설치를 포함해 팀 개발자에게 부탁하세요.

1. [Git](https://git-scm.com/)과 [uv](https://docs.astral.sh/uv/)를 설치합니다.
2. 한 폴더에 `gungye-wiki`와 `team-wiki`를 나란히 내려받습니다. 이미 받은 것은 건너뜁니다. 팀 저장소 주소는 팀에서 받으세요.

   ```bash
   git clone https://github.com/ko-itbuddy/gungye-wiki.git
   git clone <팀 저장소 주소> team-wiki
   ```

3. 지식 베이스에 등록된 코드 저장소도 모두 내려받습니다. 지식 베이스를 만든 사람과 같은 위치 관계로 두어야 하니 폴더 배치를 팀에 물어보세요. 저장소가 제자리에 없어도 `answer.py`는 지식 베이스에 저장된 내용으로 답합니다. 다만 문단의 글은 저장소에서 읽으므로 찾지 못하고, 답이 그렇게 말합니다. 어느 저장소가 이 컴퓨터에 없고 어디에 두어야 하는지 `읽지 못한 원본`에 적습니다. 원본이 그사이 바뀌었는지는 확인하지 못한 답입니다.
4. `gungye-wiki` 폴더에서 [물어봅니다](ask.md). AI 에이전트도 이 폴더에서 엽니다. [플러그인으로 설치][reference-플러그인으로-설치하기]했다면 어느 폴더에서 열어도 됩니다. 처음에는 `names places outside its own repository`가 나오며 멈출 수 있습니다. 지식 베이스가 옆에 있는 코드 저장소를 읽어도 되는지 컴퓨터마다 한 번 묻는 것입니다. 메시지에 나온 폴더가 3번에서 받은 저장소가 맞는지 보고, 터미널 창에서 `uv run scripts/trust.py --kb ../team-wiki/kb`를 직접 실행하세요. 하나씩 보여 주고 허락할지 묻습니다. 모두 답한 뒤 다시 물어보세요. 에이전트는 이 질문에 대신 답하지 않습니다.
5. `build.py`와 언어 서버는 필요 없습니다. 새 지식은 `git -C ../team-wiki pull`로, 궁예위키의 새 버전은 `git pull`로 받습니다. 버전은 팀이 함께 올리세요. 올린 뒤 할 일이 있으면 [변경 기록](https://github.com/ko-itbuddy/gungye-wiki/blob/main/CHANGELOG.md)에 적혀 있습니다.

## 1. 저장소와 지식 베이스 만들기

여기부터는 지식 베이스를 새로 만드는 사람을 위한 내용입니다. [README](../../README.md#5분-안에-해-보기)대로 `gungye-wiki`를 내려받은 뒤 시작하세요. 명령은 모두 `gungye-wiki` 폴더에서 실행하고, AI 에이전트도 이 폴더에서 엽니다.

`gungye-wiki` 옆에 `team-wiki` 저장소를 새로 만들고 그 안에 지식 베이스를 둡니다.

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

`add_source.py`에 적는 폴더 위치는 지식 베이스 폴더(`kb`)에서 본 위치입니다. 두 방식 모두 `kb/`의 파일을 커밋합니다. 저장소 안에 두면 코드와 같은 저장소에 올라가서, 그 저장소를 읽는 사람이 위키도 읽습니다. 옆에 두면 위키 저장소에만 올라가고 코드 저장소에는 아무것도 생기지 않습니다. 어느 방식이든 공개 저장소로 push하면 궁예위키가 멈춥니다. `uv run scripts/peers.py add <kb 폴더>`로 목록에 올려 두면 `--kb` 뒤에 폴더 대신 이름을 쓸 수 있습니다.

### 나중에 방식 바꾸기

옆에 둔 위키를 저장소 안으로 옮기거나, 저장소 안의 위키를 밖으로 옮길 수 있습니다. `--apply`가 없으면 무엇을 할지 보여 주기만 합니다.

```bash
uv run scripts/move_wiki.py --kb <지금 kb 폴더> --to <새 kb 폴더>
uv run scripts/move_wiki.py --kb <지금 kb 폴더> --to <새 kb 폴더> --apply
```

- 사실, id, 검토 기록, 지운 기록, 시각을 복사하고 양쪽이 같은지 비교합니다. 상대 경로로 적은 소스는 같은 폴더를 가리키게 고칩니다.
- 새 폴더는 비어 있어야 합니다. 공개 저장소이거나 공개인지 알 수 없는 저장소 안으로는 옮기지 않습니다.
- 지금 위키는 지우지 않습니다. 새 위키를 확인한 뒤 직접 휴지통으로 옮깁니다. git 이력은 원래 저장소에 남습니다.
- 지금 위키의 폴더에는 새 위치를 적은 표시가 남습니다. 그 뒤로 옛 폴더를 고치는 명령은 새 위치를 알려 주고 멈추고, 읽는 명령은 새 위치를 먼저 알려 줍니다. 표시는 git이 올리지 않는 `.state` 폴더에 있어서 이 컴퓨터에서만 통합니다. 옛 폴더를 다시 쓰려면 `uv run scripts/move_wiki.py --kb <옛 kb 폴더> --use-again`으로 표시를 뺍니다.
- 내 위키 목록과 허락한 폴더 목록은 바꾸지 않습니다. 실행해야 할 명령을 알려 줍니다.

### 고른 것만 새 위키로 나누기

일부만 다른 팀이나 공개 위키로 내보낼 때 씁니다. 먼저 나갈 글을 전부 파일 하나에 적어 줍니다. 읽고 나서 그 파일로 새 위키를 만듭니다.

```bash
uv run scripts/split.py --type policy_rule --out ~/chosen.md --kb <지금 kb 폴더>
uv run scripts/split.py --apply ~/chosen.md --to <새 kb 폴더> --kb <지금 kb 폴더>
```

1. 고릅니다. `--type`, `--state`, `--where`처럼 `query.py`에 있는 필터나 `--row <id 또는 이름>`을 씁니다. 고른 항목 사이의 관계도 함께 갑니다.
2. `chosen.md`를 일반 텍스트로 끝까지 읽습니다. 글을 고치거나, 빼고 싶은 항목은 `## `으로 시작하는 제목부터 통째로 지웁니다. 다른 항목을 대신하는 새 결정을 지울 때는 옛 결정도 함께 지웁니다. 파일은 위키와 git 저장소 밖에 둡니다.
3. `--apply`로 만듭니다. 파일에 없는 것은 가지 않습니다. 원래 id, 근거, 검토 기록, 소스 이름, 경로, 시각은 옮기지 않습니다.
4. 새 폴더는 독립된 git 저장소로 시작합니다. 첫 커밋까지 만들어지고 원격 주소는 없습니다. 커밋에는 내 git에 설정된 이름과 이메일이 들어갑니다. 설정이 없거나 커밋 훅이나 서명을 쓰고 있으면 파일만 만들고, 직접 실행할 줄을 알려 줍니다. 이미 git 저장소 안에 있는 폴더라면 새 저장소를 만들지 않습니다. 아무것도 push하지 않습니다.
5. `update.py`를 돌린 뒤 질문해 봅니다.

- 새 위키의 항목은 모두 미확인이고, 출처는 `다른 위키에서 옮김, 여기서 확인 안 함`이라고 적힌 그 파일입니다.
- 사람이 읽는 글이 아닌 속성은 남고, 이름을 알려 줍니다. 꼭 필요하면 `--attribute <이름>`을 붙입니다. `doc_id`, `section`, `path`처럼 원본의 위치를 적은 속성은 붙여도 가지 않습니다.
- 함수나 화면처럼 원본의 위치로 구분하는 항목, 도구가 뽑은 항목, 이메일 같은 개인정보나 비밀값이 든 항목, 새 결정을 빼고 고른 옛 결정은 가지 않습니다. 이유를 알려 줍니다. 원본이 바뀌었거나 검토에서 틀렸다고 나온 항목은 가지만, 무엇인지 알려 줍니다.
- 새 위키는 비공개로 시작합니다. `--visibility public`은 사람이 터미널에서 직접 답해야 합니다.
- 어느 위키에서 왔는지는 이 컴퓨터의 내 위키 목록에만 적힙니다. 원래 항목이 바뀌어도 새 위키에는 알리지 않습니다.

## 2. 저장소에 무엇이 올라가는지 알아 두기

원본은 `kb/dumps/`의 SQL 파일입니다. `kb.db`는 그 파일로 언제든 다시 만들 수 있으니 올리지 않습니다. `init.py`가 만든 `kb/.gitignore`가 `kb.db`와 이 컴퓨터에서만 쓰는 `.state/` 폴더를 빼 줍니다.

이 SQL 파일에는 문단이 있는 자리, 체크섬, 요약이 들어갑니다. 요약은 원문의 첫 문장(200자까지)일 수 있습니다. 문단의 글은 들어가지 않습니다. 각 컴퓨터가 원본에서 다시 읽습니다. 그래서 이 위키를 받는 사람에게도 원본이 있어야 합니다. 읽지 못하면 답과 `check.py`가 빠진 것이 있다며 소스와 이유를 알려 줍니다.

8 MiB보다 큰 테이블은 `dumps/<테이블>/` 폴더에 여러 파일로 나뉘므로, 폴더째 커밋하세요.

옛 위키의 형식이 `sqldump-4`이면(`kb.toml`의 `codec`) 문서와 코드의 글도 들어 있습니다. [형식을 옮기면](update.md#이전-형식의-지식-베이스-옮기기) 빠집니다.

그 밖에 등록한 것에서 다음 내용이 들어갑니다.

- **코드:** 파일 경로와 줄 번호, 함수·API·테이블·컬럼·메시지 큐의 이름, 컬럼의 타입, 테이블과 컬럼에 달린 설명(COMMENT) 전체, 코드가 호출하는 서버의 주소, 짧은 요약, 커밋 번호와 체크섬이 들어갑니다.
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

커밋한 뒤 문서 폴더를 등록하고 읽습니다. git 폴더에서는 커밋한 내용만 읽습니다. 무엇을 넣고 누구에게 보여 줄지는 넣는 사람이 정하고 책임집니다([면책](../../README.md#면책)).

```bash
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "Add the order rules"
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

답에 아래처럼 문서 위치와 문장이 보이면 성공입니다.

````text
- **`orders.md#주문 규칙 > 취소:1`** (`sha:0d411c17c3c1`):
  > ```
  > 주문은 출고 전까지만 취소할 수 있다.
  > ```
````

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

저장소가 공개 저장소이면 궁예위키가 push를 멈추고 할 일을 알려 줍니다. 이 확인은 `init.py`가 넣어 두었고, 팀원의 컴퓨터에는 `update.py`를 처음 실행할 때 들어갑니다. 공개 저장소인지 알아내지 못할 때도 멈춥니다. 비공개 저장소가 맞다면 메시지에 나온 명령을 터미널에서 한 번 실행하고 답하세요. 이 확인은 기본으로 켜져 있고, 원하면 터미널에서 `uv run scripts/push_check.py --off --kb ../team-wiki/kb`로 끌 수 있습니다. 끈 사람의 컴퓨터에서만 꺼지고 다른 팀원에게는 그대로 켜져 있습니다. 막지 못하는 경우는 [공개 저장소에 올라가지 않게 막기][reference-공개-저장소에-올라가지-않게-막기]에 있습니다.

팀원이 준비할 것은 [기존 팀 지식 베이스에 합류하기](#기존-팀-지식-베이스에-합류하기)에 있습니다.

지금 `uv run scripts/check.py --kb ../team-wiki/kb`로 검사하면 `NOT YET`이 여러 줄 나오고 종료코드 0으로 끝납니다. 기록하거나 검토한 내용이 아직 없어서 그 검사는 하지 않았다는 뜻입니다. 다음에 할 일도 함께 나옵니다.

## 경량 CI와 운영 자료

`gye init --ci github`와 `gye init --ci gitlab`은 기본으로 경량 검사를 설정합니다. 전체 재빌드 검사에는 `--full`을 더합니다. 운영과 마케팅 자료는 `ops_facts`와 `packs/marketing`을 참고하세요. Jira/Confluence MCP는 읽기 전용이며, 마케팅 팩은 Amplitude와 Braze 자료를 연결합니다.

## 6. 합치기 전에 서버가 검사하게 하기

팀원이 위키를 고친 요청(GitHub는 PR, GitLab은 MR)을 `main`에 합치기 전에 서버가 검사하게 할 수 있습니다. AI와 API 키는 쓰지 않습니다.

```bash
uv run scripts/init.py --ci github --kb ../team-wiki/kb
```

GitLab이면 `--ci gitlab`이라고 적습니다. 이 명령은 검사 파일만 만듭니다. 만든 파일을 커밋해 올리세요. GitHub는 `.github/workflows/gungye-wiki.yml`, GitLab은 `.gitlab/gungye-wiki.yml`입니다. `.gitlab-ci.yml`이 이미 있으면 고치지 않고, 넣을 한 줄을 알려 줍니다. 궁예위키를 업데이트하면 같은 명령을 다시 실행해 검사에 쓰는 버전도 올립니다.

검사는 요청을 `main`과 합친 결과를 봅니다.

1. SQL 파일만으로 SQLite를 새로 만듭니다. 없는 항목을 가리키는 관계처럼 규칙에 어긋나는 줄이 있으면 파일과 줄 번호를 알려 주고 실패합니다.
2. 새 SQLite가 다시 쓴 파일이 원래 파일과 같은지 봅니다.
3. `check.py --gate merge`의 나머지 검사를 합니다.

`check.py --gate merge`는 위키가 원본보다 뒤처져도 실패합니다. 코드 소스가 읽은 뒤에 바뀌었을 때, 그리고 문서 소스(`doc`)에 커밋한 새 문서나 바뀐 문서를 위키가 아직 읽지 않았거나 커밋으로 지운 문서의 단락이 위키에 남아 있을 때입니다. 문서는 소스 이름과 새 문서, 바뀐 문서의 수를 알려 주고, 지운 문서는 파일 이름도 알려 줍니다. `update.py`를 실행하고 커밋하면 통과합니다. `--gate merge` 없이 검사하면 경고만 합니다.

- 커밋하지 않은 문서는 세지 않습니다. 원격이 있는 다른 저장소의 문서는 push한 것만 셉니다. 위키 폴더 안의 문서는 `update.py`처럼 커밋 전에도 읽습니다.
- git이 보관하지 않는 폴더와 이 컴퓨터에서 볼 수 없는 소스는 비교하지 않고, 이 때문에 실패하지 않습니다. C15 줄에 소스 이름이 나옵니다.
- 읽지 못하는 파일은 C15 줄에 파일 이름과 이유가 나옵니다. 나머지 문서는 그대로 셉니다.
- 지운 문서의 단락이 모두 사람이 검토한 것이면 세지 않습니다. `update.py`가 그 단락을 남기기 때문입니다.
- 소스 폴더가 없거나 비어 있으면 아무것도 지운 것으로 세지 않습니다. 디스크가 연결되지 않은 것과 구별할 수 없어서입니다.
- 검사 한 번에 읽는 문서는 모든 소스를 합해 200개, 32 MB까지입니다. PDF와 오피스 파일도 파일 크기 그대로 셉니다. 넘는 문서는 비교하지 않고 C15 줄에 수와 이름을 적습니다. 이 때문에 실패하지는 않습니다.
- PDF는 페이지 내용을 풀어 합한 크기가 16 MB를 넘으면 읽지 않고 이유를 알려 줍니다.
- 이름에 `secret`이나 `credential`이 든 마크다운은 열지 않습니다. 사람이 파일을 읽어 본 뒤 `kb.toml`에 `[[open_by_name]]`과 `source`, `reason`을 적으면 그 소스에서는 엽니다. AI 도구가 이 줄을 고치려 하면 가드가 막습니다. 다만 가드는 울타리일 뿐입니다. 미리 만든 파일을 `cp`·`mv`로 덮는 것, `python -c`, 셸에서 만들어 낸 파일 이름은 알아보지 못하므로, 허락이 적혀 있어도 사람이 적었다는 증거는 아닙니다(`defer_promotion`도 같습니다). 검사가 글로 풀어 쓴 비밀번호를 다 찾지는 못합니다.
- 그렇게 열어 준 마크다운에 값이 생기면 `update.py`가 그 문단을 빼야 하므로 바뀐 문서로 세어 실패합니다.

아직 확정을 올리지 않기로 한 위키는 사람이 `kb.toml`에 `[check]`와 `defer_promotion = "까닭"`을 적습니다. 확정된 사실이 없다는 C9가 실패에서 경고로 바뀌고 까닭과 검토를 통과한 개수가 나옵니다. AI 도구가 이 줄을 고치려 하면 가드가 막습니다.

같은 검사를 내 컴퓨터에서 하려면 작업 브랜치에 `main`을 합친 뒤 실행합니다.

```bash
uv run scripts/check.py --as-merged --kb ../team-wiki/kb
```

### 요청이 충돌이라고 나올 때

두 요청이 같은 종류의 내용을 더하면, 하나를 합친 뒤 GitHub가 다른 하나를 충돌이라고 알릴 수 있습니다. 그 요청의 브랜치에 `main`을 합치고 `update.py`를 실행한 뒤 커밋해서 올립니다.

```bash
git -C ../team-wiki fetch origin
git -C ../team-wiki switch <내 브랜치>
git -C ../team-wiki merge origin/main
uv run scripts/update.py --kb ../team-wiki/kb
git -C ../team-wiki add -A
git -C ../team-wiki commit -m "Update after the merge"
git -C ../team-wiki push
```

`update.py`는 합치면서 어긋난 줄 순서를 바로잡습니다. 원본이 없거나 인터넷이 끊겨도 순서는 바로잡습니다. 바뀐 파일이 없으면 커밋은 건너뜁니다. 올리면 검사가 다시 돌고, 통과하면 합칠 수 있습니다.

셋째 명령이 `CONFLICT`로 멈추면 [행을 하나씩 합치는 명령](update.md#병합-버튼이-충돌이라고-할-때)을 씁니다.

### 저장소 관리자가 켤 설정

파일만 올리면 검사가 실패해도 합칠 수 있습니다. 아래 설정까지 켜야 막힙니다.

- **GitHub:** 저장소의 Settings > Rules > Rulesets에서 `main`에 적용할 규칙을 만들고 세 가지를 켭니다.
  - Require a pull request before merging
  - Require status checks to pass. 검사 이름은 `gungye-wiki`입니다.
  - Require branches to be up to date before merging. 따로 통과한 두 요청이 합쳐지면 어긋나는 경우를 막습니다.
- **GitLab:** Settings > Repository > Protected branches에서 `main`에 바로 push할 수 있는 사람을 No one으로 둡니다. Settings > Merge requests에서 Pipelines must succeed를 켜고, Merge method를 Fast-forward merge로 고릅니다. 그러면 `main`이 바뀐 요청은 최신 `main` 위로 다시 올려야 합칠 수 있고, 그때 검사도 다시 돕니다.

검사 파일도 요청에서 고칠 수 있습니다. 이 파일을 고친 요청은 사람이 읽고 합치세요.

### 서버가 원본을 읽지 못할 때

위키 저장소 밖에 있는 원본은 검사 서버에 없습니다. 그 근거는 통과로 세지 않고 `NOT LOOKED AT` 뒤에 개수와 소스 이름, 이유를 적습니다. 그대로 두면 검사는 실패합니다.

그 소스는 서버에서 보지 않기로 정했다면, 검사 파일의 `check.py` 줄 끝에 `--may-be-unread <소스 이름>`을 붙입니다. 검사는 이 소스 때문에 실패하지 않지만, 보지 않은 근거의 개수는 계속 나옵니다. 그 근거는 원본이 있는 컴퓨터에서 `check.py`로 확인하세요. `init.py --ci`를 다시 실행해도 붙인 말은 남습니다.

다음: [저장소를 연결하고 지도 그리기](connect-repositories.md)\n\n## 막 만든 위키\n\n`init` 다음에 허락이 필요하면 `gye trust --kb <폴더>` 한 줄이 나옵니다. 사람이 터미널에서 실행합니다. 아직 아무것도 없는 위키에서 `check`는 다음에 할 명령을 한 줄로 알리고 종료 코드 `1`로 끝납니다.\n

거절된 폴더는 이 컴퓨터에 적어 둡니다. 내 터미널에서 `gye trust`만 실행하면 하나씩 보여 주고 묻습니다. 한꺼번에 허락하는 답은 없습니다. AI 세션은 무엇이 기다리는지 볼 수만 있고(`gye doctor`) 답할 수는 없습니다.

[reference-플러그인으로-설치하기]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#플러그인으로-설치하기
[reference-공개-저장소에-올라가지-않게-막기]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#공개-저장소에-올라가지-않게-막기
