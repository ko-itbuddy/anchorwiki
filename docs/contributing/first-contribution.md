# 처음 기여하기

[English](first-contribution.en.md)

fork부터 draft PR까지의 순서입니다. 명령은 macOS, Linux, Windows(PowerShell)에서 같습니다. `<...>`는 자기 값으로 바꿉니다.

## 1. 준비

- [git](https://git-scm.com/downloads), [uv](https://docs.astral.sh/uv/getting-started/installation/), GitHub 계정이 필요합니다. Python은 uv가 받아 옵니다.
- [GitHub CLI](https://cli.github.com/)(`gh`)가 있으면 PR을 명령으로 열 수 있습니다. 없으면 웹에서 엽니다.

## 2. 이슈 고르기

1. 현황판의 「할 일」이나 [이슈 목록](https://github.com/ko-itbuddy/gungye-wiki/issues)에서 고릅니다. 현황판의 작업은 관련 이슈를 묶은 것이라, 처음이라면 그 안의 이슈 하나만 해도 됩니다. 다른 사람이 「하는 중」인 작업의 이슈는 그 사람에게 먼저 물어보세요. 원하는 것이 없으면 새 이슈에 무엇을 왜 바꾸고 싶은지 적습니다. 오타는 이슈 없이 해도 됩니다.
2. 시작하기 전에 이슈에 「제가 할게요」라고 댓글을 답니다. 같은 일을 두 사람이 하지 않게 하려는 것입니다. 관리자가 그 이슈의 담당자로 정하고, 이슈가 묶인 작업에도 누가 하는지 댓글로 남깁니다.
3. 이슈의 마일스톤을 봅니다. `vX.Y.Z`이면 `release/X.Y.Z`에서 작업합니다. 아래의 `<버전>`에는 그 `X.Y.Z`를 넣습니다. 이슈에 마일스톤이 없으면 묶인 작업의 것을 봅니다. 둘 다 없거나 그 브랜치가 아직 없으면 이슈에 물어보세요. 규칙은 [기여 가이드](../../CONTRIBUTING.md#작업은-이슈에서-시작합니다)에 있습니다.
4. [어느 파일을 고치나](areas.md)에서 그 일에 속한 폴더를 봅니다. 다른 폴더도 고쳐야 하면 이슈에 먼저 적습니다.

## 3. fork 하고 브랜치 만들기

[저장소](https://github.com/ko-itbuddy/gungye-wiki)에서 **Fork**를 누른 뒤 실행합니다. 저장소에 쓰기 권한이 있으면 fork 하지 않고 `<내 계정>` 자리에 `ko-itbuddy`를 넣습니다. 나머지는 모두 같습니다.

```bash
git clone https://github.com/<내 계정>/gungye-wiki.git
cd gungye-wiki
git remote add upstream https://github.com/ko-itbuddy/gungye-wiki.git
git fetch upstream release/<버전>
git switch --no-track -c feat/<what-changes> upstream/release/<버전>
```

브랜치 이름은 `feat/`, `fix/`, `perf/`, `docs/` 중 하나에 무엇이 바뀌는지를 영어 낱말 두 개에서 네 개로 붙입니다. 예: `feat/group-by-calls`

커밋에는 이름과 메일 주소가 들어가고 누구나 볼 수 있습니다. 쓸 값을 먼저 정합니다. 메일을 숨기려면 [GitHub 이메일 설정](https://github.com/settings/emails)에 나오는 `noreply` 주소를 씁니다.

```bash
git config user.name "<이름>"
git config user.email "<메일 주소>"
```

AI와 함께 작업한다면 브랜치를 만든 뒤 아래 명령으로 이 폴더에 기여자용 스킬을 설치하세요.

```bash
uv run scripts/project.py
```

설치가 끝나면 이 폴더에서 Claude Code, Codex, Gemini CLI 또는 Antigravity를 열고 「12번 이슈에 기여하고 싶어」처럼 말하세요. AI는 `contribute`를 읽고 나머지 순서를 따릅니다. 푸시하거나 PR을 열기 전에 먼저 허락을 구합니다.

## 4. 테스트부터 쓰고 고치기

개발 중에는 고친 동작을 확인하는 빠른 테스트 파일 1-3개만 실행합니다. 같은 버전의 서로 독립적인 수정은 커밋을 나눠 PR 하나로 묶으면 검토할 때 같은 설명을 반복하거나 CI를 여러 번 돌릴 필요가 없습니다.

마일스톤에 속한 이슈나 고정한 릴리스 이슈에 해당 영역을 표시합니다(`perf:search`, `perf:store`, `perf:ingest`, `perf:map`, `perf:cli`). 부하 시험(`--load`, `--perf`)과 `tests/bench.py`는 Windows에서만 시작합니다. 예를 들어 검색과 CLI를 바꿨다면 릴리스 직전에 Windows에서 `tests/verify.py COMMIT --base PREV --record DIR --perf search cli`와 `tests/bench.py --area search cli --against PREV --json DIR/COMMIT/bench.json`을 실행합니다. `performance` 라벨은 다섯 영역을 모두 선택합니다.

1. `tests/test_<무엇에 관한 것>.py`에 테스트를 씁니다. 첫 부분에 `import tests`를 넣습니다. 그래야 테스트가 내 설정을 건드리지 않습니다. 자료는 지어낸 것만 쓰고 네트워크에 접속하지 않습니다. 새 파일은 첫 줄에 무엇을 시험하는지 적고, `tests/groups.toml`에서 맞는 주제에 이름을 한 줄 넣습니다. 비슷한 시험이 이미 있는지는 `uv run python tests/list_tests.py`로 봅니다.
2. 테스트가 예상한 이유로 실패하는지 봅니다.

   ```bash
   uv run python -m unittest discover -s tests -p test_<이름>.py
   ```

3. 테스트가 통과할 때까지 코드를 고칩니다.
4. 작게 나누어 커밋합니다. `-s`는 [서명](../../CONTRIBUTING.md#서명dco)을 붙입니다.

   ```bash
   git add <고친 파일>
   git commit -s -m "feat(grouper): group functions by their calls"
   ```

일의 종류마다 따로 볼 문서는 [어느 파일을 고치나](areas.md)에 있습니다. 묶음 알고리즘은 [묶음 알고리즘 끼우기](../grouper.md)를 봅니다.

## 5. 올려도 되는지 확인하기

```bash
uv run --extra map --extra ddl python tests/ready_for_pr.py
```

브랜치 이름, 최신 `release/<버전>`, 서명, 토큰과 키, 바꾼 파일과 관련된 테스트를 봅니다. 아무것도 고치거나 보내지 않습니다. 회사나 고객의 이름, 내부 주소는 찾지 못하니 `git diff upstream/release/<버전>...HEAD`로 직접 살펴보세요. `MISSING` 줄 아래의 `->`에 고치는 방법이 나옵니다. 마지막 줄이 `READY`가 될 때까지 고칩니다. 어느 버전의 브랜치인지 알 수 없다고 하면 명령 끝에 `--base release/<버전>`을 붙입니다.

다 만들기 전에도 PR을 열 수 있습니다. 그때는 무엇이 남았는지 PR에 적습니다.

## 6. draft PR 열기

```bash
git push -u origin HEAD
gh pr create --repo ko-itbuddy/gungye-wiki --base release/<버전> --draft
```

`gh`가 없으면 푸시할 때 나온 주소를 웹에서 엽니다.

1. **base**를 `main`에서 `release/<버전>`으로 바꿉니다.
2. 양식을 채웁니다. 사용자에게 달라지는 점을 한 문장으로 적어 주세요. 관리자가 `CHANGELOG.md`에 옮깁니다.
3. **Create draft pull request**를 고릅니다.

## 7. 그다음

- **검사:** 처음 여는 PR은 관리자가 승인해야 검사가 시작됩니다. `ready`는 5단계와 같은 것을 보고, `tests`는 바꾼 것과 관련된 시험을 Linux 여덟 대에 나눠 돌립니다. 빨간색이면 그 검사의 Summary에 나온 명령으로 그 시험만 돌려 고친 뒤 다시 푸시합니다.
- **`release/<버전>`이 바뀌었을 때:** 브랜치에 합치고 5단계를 다시 합니다. 충돌하면 두 쪽의 뜻을 모두 살립니다.

  ```bash
  git fetch upstream release/<버전>
  git merge --signoff FETCH_HEAD
  ```

- **그 버전이 먼저 나왔을 때:** 관리자가 PR의 base를 다음 버전으로 옮기고 PR에 알립니다. 작업한 브랜치는 그대로 있습니다. 위 명령에 새 버전을 넣어 합치고, 5단계의 명령에는 `--base release/<새 버전>`을 붙입니다.

- **다 됐을 때:** PR에서 **Ready for review**를 누릅니다.

검토하는 사람은 다음을 봅니다.

- 이슈에 적힌 「끝났다는 증거」가 있는지
- 고친 것을 빼면 실패하는 테스트가 있는지
- 맡은 폴더 밖을 고쳤다면 이슈에 이유가 있는지
- 회사 데이터, 내부 주소, 비밀번호, 토큰이 없는지
- 새 패키지를 더했다면 이슈에서 먼저 정했는지

막히면 이슈나 PR에 실행한 명령과 나온 메시지를 적어 주세요. 올리기 전에 비공개 정보는 지웁니다.
