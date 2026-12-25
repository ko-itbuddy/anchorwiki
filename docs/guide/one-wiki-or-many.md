# 위키를 프로젝트마다 둘까, 하나로 묶을까

두 방법 모두 말 한마디로 시작합니다. Claude Code, Codex CLI, Antigravity, Gemini CLI 에서 이렇게 말합니다.

- 「이 프로젝트에 위키 만들어 줘」: 저장소 안에 위키를 만듭니다.
- 「이 저장소들을 위키 하나로 묶어 줘」: 위키 하나가 여러 저장소를 읽습니다.

AI 는 만들기 전에 어디에 무엇을 만드는지 보여 주고 답을 기다립니다. 폴더를 허락하라는 말이 나오면, 나온 명령을 직접 터미널에서 실행합니다. AI 가 대신 하지 않습니다.

## 어느 쪽이 나은가

| | 프로젝트마다 하나씩 | 전체를 하나로 |
|---|---|---|
| 위키가 있는 곳 | 저장소 안 `kb/`, 코드와 함께 커밋 | 혼자 쓰면 `~/anchorwiki/<이름>`, 팀이 쓰면 팀의 git 저장소 |
| 잘 맞는 때 | 저장소마다 담당이 다르거나, 위키가 바뀐 것을 코드와 같이 검토할 때 | 화면과 API 처럼 저장소 사이의 연결을 묻거나, 여러 저장소를 한 번에 물을 때 |
| 받은 사람에게 필요한 것 | 그 저장소 | 위키, 그리고 위키가 읽는 저장소들 |

위키의 SQL 파일에는 원문이 없고 원문의 위치만 남습니다. 그래서 위키를 받은 사람에게도 읽는 저장소가 있어야 합니다.

어느 방법이든, 위키가 든 저장소를 공개 저장소로 push 하면 멈춥니다. 위키가 저장소 안 어느 폴더에 있어도 같습니다.

## 명령으로 만들기

아래 명령은 AnchorWiki 폴더에서 실행합니다. 예시의 저장소는 `$HOME/work/shop` 과 `$HOME/work/billing` 이고, 둘 다 커밋이 있습니다. 명령은 macOS·Linux 의 셸과 PowerShell 에서 그대로 씁니다. `~` 는 따옴표 안에서 홈 폴더로 바뀌지 않으므로 `$HOME` 을 씁니다.

### 프로젝트마다 하나씩

```bash
uv run scripts/init.py --pack code-repo --name shop --visibility private --kb "$HOME/work/shop/kb"
uv run scripts/add_source.py shop .. --kind code --kb "$HOME/work/shop/kb"
uv run scripts/peers.py add "$HOME/work/shop/kb"
uv run scripts/update.py --kb shop
uv run scripts/query.py 'late fee' --kb shop
git -C "$HOME/work/shop" add kb
git -C "$HOME/work/shop" commit -m "add the wiki"
```

`billing` 도 이름만 바꿔 똑같이 합니다.

### 하나로 묶기

```bash
git init -b main "$HOME/anchorwiki/all"
uv run scripts/init.py --pack code-repo --name all --visibility private --kb "$HOME/anchorwiki/all"
uv run scripts/add_source.py shop "$HOME/work/shop" --kind code --kb "$HOME/anchorwiki/all"
uv run scripts/add_source.py billing "$HOME/work/billing" --kind code --kb "$HOME/anchorwiki/all"
uv run scripts/peers.py add "$HOME/anchorwiki/all"
uv run scripts/update.py --kb all
uv run scripts/query.py 'late fee' --kb all
git -C "$HOME/anchorwiki/all" add -A
git -C "$HOME/anchorwiki/all" commit -m "add the wiki"
```

팀이 함께 쓰는 위키를 팀 저장소에 두는 방법은 [팀 지식 베이스 시작하기](start-a-team-kb.md)에 있습니다.

## 나중에 바꾸기

### 옆에 만든 위키를 저장소 안으로

「위키를 저장소 안으로 옮겨 줘」라고 말하거나 아래 명령을 씁니다. 예시는 `$HOME/anchorwiki/billing` 에 만들어 둔 `billing` 위키입니다. 첫 줄은 무엇을 할지 보여 주기만 합니다.

```bash
uv run scripts/move_wiki.py --kb "$HOME/anchorwiki/billing" --to "$HOME/work/billing/kb"
uv run scripts/move_wiki.py --kb "$HOME/anchorwiki/billing" --to "$HOME/work/billing/kb" --apply
uv run scripts/peers.py add "$HOME/work/billing/kb"
uv run scripts/update.py --kb billing
uv run scripts/query.py 'late fee' --kb billing
git -C "$HOME/work/billing" add kb
git -C "$HOME/work/billing" commit -m "move the wiki in"
```

검토 기록과 지운 기록은 그대로 옮겨집니다. 새 위키가 저장소 밖의 폴더를 읽으면 `update.py` 가 그 폴더를 허락하라고 합니다. 나온 명령을 직접 터미널에서 실행합니다. 옛 폴더는 바뀌지 않고 남습니다. 새 위키가 답하는 것을 확인한 뒤 직접 휴지통으로 옮깁니다. 옛 폴더가 따로 git 저장소였다면 바뀐 기록은 거기에만 있으니, 기록이 필요하면 지우지 않습니다.

### 프로젝트마다에서 하나로

위의 「하나로 묶기」를 그대로 합니다. 코드에서 읽는 내용은 다시 읽힙니다. 손으로 적은 사실, 검토 기록, 지운 기록은 따라오지 않습니다. 옛 위키를 지우지 않으면 이름으로 계속 물을 수 있습니다.

### 하나에서 프로젝트마다로

저장소마다 「프로젝트마다 하나씩」을 합니다. 코드에서 읽는 내용은 다시 읽힙니다. 손으로 적은 결정이나 규칙을 가져가려면 「이 부분만 나눠 줘」라고 말합니다. 고른 항목만 담은 새 위키가 따로 생기고, 만들기 전에 옮길 글을 직접 읽습니다. 근거와 검토는 따라가지 않아서 새 위키의 항목은 모두 미확인입니다. 코드에서 읽은 항목은 이 방법으로 옮겨지지 않습니다.
