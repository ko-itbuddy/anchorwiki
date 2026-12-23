# 새 버전 내기

AnchorWiki 관리자가 새 버전을 낼 때 따라 하는 순서입니다. AnchorWiki를 쓰기만 한다면 읽지 않아도 됩니다.

사용자는 `main`에서 `git pull`을 받고, 플러그인도 `main`에서 설치됩니다. 평소 작업은 `next`에 모으고 **`main`은 버전을 낼 때만 옮깁니다.** 그래서 사용자는 세 운영체제에서 검사를 통과한 버전만 받습니다.

## 누가 하나

| 할 일 | 누가 |
|---|---|
| 버전 번호 바꾸기, 변경 기록 쓰기, 검사, 릴리스 글 만들기 (1~4단계) | 관리자나 관리자의 에이전트 |
| 태그 붙이기, `main` 옮기기, 릴리스 공개 (5~6단계) | 저장소 주인. 주인이 그 버전과 커밋을 보고 허락하면 대신 할 수 있습니다 |
| 공개한 릴리스의 표시 바꾸기, 저장소 설정과 `main`·`next` 보호 규칙 바꾸기 | 저장소 주인 |

푸시한 태그를 옮기거나 지우지 않고, `main`과 `next`에 강제 푸시하지 않습니다. 이미 받은 사람의 것과 달라지기 때문입니다.

어떤 기능을 어느 버전에 넣을지는 GitHub 마일스톤에 있습니다. 계획하는 방법은 [계획 순서](../agent-src/maintainer/plan-release/SKILL.md)(영어)를 보세요.

## 처음 한 번: 0.2.1을 내면서 나누기

지금까지는 `main` 하나에 모두 올렸습니다. 0.2.1부터 둘로 나눕니다. 저장소 주인이 차례대로 합니다.

1. 0.2.1은 `main`에서 냅니다. 아래 1~6단계를 그대로 하되 `next`가 나오는 곳을 `main`으로 바꿔 읽고, `tests/verify.py`에는 `--base origin/main`을 붙입니다. `main`은 이미 그 커밋에 있으니 5단계에서 옮기지 않습니다.
2. 태그를 붙인 커밋에서 `next`를 만듭니다.

   ```bash
   git fetch origin --tags
   git push origin 'v0.2.1^{commit}:refs/heads/next'
   ```

3. GitHub 설정의 Rules에서 `main`에 걸린 규칙(강제 푸시와 삭제 막기)에 `next`도 더합니다. 기본 브랜치는 `main` 그대로 둡니다.
4. 이제부터 이 페이지와 기여 가이드의 규칙대로 합니다. 열려 있는 PR은 대상을 `next`로 바꾸고, 이 절은 지웁니다.

이미 설치한 사람은 할 일이 없습니다. 전처럼 `main`을 받으면 됩니다.

## 1. 번호를 정하고 바꾸기

번호를 정하는 기준은 [기여 가이드](../CONTRIBUTING.md#버전과-릴리스)에 있습니다. 이 페이지의 `X.Y.Z`는 새 번호로 바꿔 넣으세요.

1. `kagkit/__init__.py`의 `__version__`과 `pyproject.toml`의 `version`을 `X.Y.Z`로 고칩니다. 끝에 `.dev0`이 있으면 지웁니다. `.dev0`은 아직 내지 않은 버전이라는 표시입니다.
2. 나머지는 명령이 고칩니다.

   ```bash
   uv lock
   uv run scripts/project.py
   ```

   `uv.lock`, `gemini-extension.json`, `.claude-plugin/plugin.json`, `plugins/anchorwiki/plugin.json`, `plugins/anchorwiki/.claude-plugin/plugin.json`이 바뀝니다.
3. `CHANGELOG.md` 맨 위에 `## X.Y.Z` 항목을 씁니다. 이 항목이 그대로 릴리스 글이 됩니다. 사용자가 해야 할 일이 있으면 앞쪽에 적습니다.
4. 빠진 곳이 없는지 확인합니다.

   ```bash
   uv run python -m unittest tests.test_version tests.test_release_notes
   ```

버전을 내기 전에 `next`의 번호를 먼저 올려 두려면 `X.Y.Z.dev0`으로 적습니다. Claude Code는 번호가 달라질 때만 플러그인을 바꾸므로, 표시 없이 `X.Y.Z`로 두면 그사이에 `next`에서 설치한 사람은 완성된 `X.Y.Z`를 업데이트로 받지 못합니다.

`packs/*/pack.toml`의 `version`은 팩의 번호라서 함께 올리지 않습니다.

## 2. 검사하고 `next`에 푸시하기

바꾼 것을 커밋하고, macOS 컴퓨터에서 모두 돌립니다. 둘 다 종료코드 0이어야 합니다.

```bash
uv run scripts/security_audit.py --include-git-history
uv run python tests/verify.py
git push origin HEAD:refs/heads/next
```

이어서 같은 Mac에서 Apple이 넣어 둔 git으로 한 번 더 봅니다. Homebrew git으로만 시험하면, 기본 git만 있는 Mac에서 첫 질문부터 멈추는 문제를 놓칩니다. 버전을 낼 때마다, 그리고 `kagkit/adapters/vcs/git_env.py`를 고칠 때마다 합니다. `<커밋>`은 위에서 검사한 커밋의 줄이지 않은 번호(`git rev-parse HEAD`), `<내 폴더>`는 지금 폴더의 전체 경로입니다.

```bash
PATH="/usr/bin:$PATH" git --version
PATH="/usr/bin:$PATH" uv run python -m unittest tests.test_untrusted_folders tests.test_trust tests.test_origin_check
git clone https://github.com/ko-itbuddy/anchorwiki.git ../apple-git-check
cd ../apple-git-check
git fetch <내 폴더> <커밋>
git checkout -B main FETCH_HEAD
PATH="/usr/bin:$PATH" uv run scripts/install.py --verify
PATH="/usr/bin:$PATH" uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

첫 명령에 `Apple Git`이 보여야 합니다. 보이지 않으면 이 검사는 하지 않은 것입니다. 나머지는 모두 종료코드 0이어야 합니다. 테스트만으로는 부족합니다. 테스트는 대부분 컴퓨터의 git 설정을 끄고 돌기 때문에, 새로 받은 폴더에서 하는 마지막 두 명령을 빼면 안 됩니다. 끝나면 원래 폴더로 돌아와 `apple-git-check` 폴더를 지웁니다.

보안 점검은 다른 브랜치의 커밋도 봅니다. 푸시한 뒤에는 되돌릴 수 없으니 꼭 푸시하기 전에 돌리세요. 푸시하기 전에 볼 것은 [게시 순서](../agent-src/maintainer/publish/SKILL.md)(영어)에 자세히 있습니다.

## 3. 같은 커밋을 Linux와 Windows에서도 검사하기

버전은 세 운영체제에서 모두 통과한 커밋으로만 냅니다. 평소에는 한 곳에서만 돌리므로, 다른 운영체제의 문제는 여기서 처음 보일 수 있습니다. 아래의 `<커밋>`은 2단계에서 검사하고 푸시한 커밋의 전체 번호입니다.

1. Linux 컴퓨터의 AnchorWiki 폴더에서 돌립니다.

   ```bash
   git fetch origin
   uv run python tests/verify.py <커밋>
   ```

2. Windows는 GitHub에서 돌립니다.

   ```bash
   gh workflow run ci.yml --ref next
   gh run list --workflow ci.yml --commit <커밋> --json databaseId,event,status,conclusion
   gh run watch <번호> --exit-status
   ```

   둘째 명령에 나온 `databaseId`를 셋째 명령의 `<번호>`에 넣습니다. 조금 기다려도 목록이 비어 있으면 그사이 `next`가 나아가 다른 커밋을 검사하고 있는 것입니다. 그 커밋으로 버전을 내려면 2단계부터 다시 합니다.

하나라도 실패하면 이미 푸시한 커밋을 지우지 말고, 고친 새 커밋을 올려 **세 곳을 모두** 다시 돌립니다. 원인을 찾는 순서는 [검사가 실패했을 때](../agent-src/maintainer/release/SKILL.md#when-a-run-is-red)(영어)에 있습니다.

쓸 수 있는 Mac이 없으면 푸시한 뒤 `gh workflow run macos.yml --ref next`로 대신합니다. GitHub가 컴퓨터를 배정하지 않아 시작하지 못할 때가 많습니다.

## 4. 릴리스 글 만들기

```bash
uv run scripts/release_notes.py X.Y.Z --out ../release-X.Y.Z.md
```

`CHANGELOG.md`에서 그 버전의 항목을 꺼내고, 저장소 안을 가리키는 링크를 태그의 전체 주소로 바꿉니다. 그 주소는 태그를 푸시한 뒤에 열립니다. 1단계의 번호가 `X.Y.Z`와 다르거나 `.dev0`이 남아 있으면 멈춥니다. 글을 고치고 싶으면 이 파일이 아니라 `CHANGELOG.md`를 고치고 2단계부터 다시 합니다.

## 5. 태그를 붙이고 `main` 옮기기 (저장소 주인)

태그는 두 가지가 끝난 뒤에 붙입니다. **새로 넣은 것 전부를 만들지 않은 사람이나 에이전트가 따로 살펴봤고, 릴리스를 바로 공개할 수 있어야 합니다.** 0.2.0은 태그를 먼저 푸시한 뒤에 보안 문제가 나와서, 공개하지 못하고 0.2.1로 다시 냈습니다.

3단계에서 본 커밋 번호를 직접 적습니다. 그사이 `next`가 나아갔어도 검사한 커밋에 붙습니다.

```bash
git show <커밋>:kagkit/__init__.py
git ls-remote --tags origin vX.Y.Z
git tag -a vX.Y.Z <커밋> -m "AnchorWiki X.Y.Z"
git push origin vX.Y.Z
```

첫 명령에 `__version__ = "X.Y.Z"`가 보여야 합니다. `.dev0`이 붙어 있으면 태그를 붙이지 말고 1단계부터 다시 합니다. 둘째 명령은 아무것도 나오지 않아야 합니다. 무언가 나오면 이미 쓴 번호입니다.

이제 `main`을 같은 커밋으로 옮깁니다. **이때부터 사용자가 새 버전을 받습니다.**

```bash
git push origin <커밋>:refs/heads/main
```

거절되면 `main`에 `next`에 없는 커밋이 있는 것입니다. 강제로 밀지 말고, `main`을 `next`에 합친 뒤 2단계부터 다시 합니다. 이미 푸시한 태그는 그대로 두고 다음 번호를 씁니다. 이런 일이 없도록 태그를 붙이기 전에 `git fetch origin`과 `git merge-base --is-ancestor origin/main <커밋>`이 종료코드 0인지 봅니다.

태그를 푸시해도 저절로 시작하는 검사는 없습니다. 릴리스는 만들어지지 않고, 어디에 올라가는 것도 없습니다.

## 6. 릴리스 공개하기 (저장소 주인)

```bash
gh release create vX.Y.Z --verify-tag --draft --title "AnchorWiki X.Y.Z" --notes-file ../release-X.Y.Z.md
gh release edit vX.Y.Z --draft=false --latest
```

첫 명령은 초안만 만듭니다. GitHub의 Releases 화면에서 글과 링크를 확인한 뒤 둘째 명령으로 공개하세요.

## 급하게 고칠 때

`next`에 아직 내지 않을 변경이 있는데 낸 버전을 바로 고쳐야 하면 `main`에서 시작합니다.

1. `main`에서 `fix/<짧은 영어 이름>` 브랜치를 만들어 고치고 `PATCH`를 올립니다.
2. 1~6단계를 그 브랜치로 합니다. `next`가 나오는 곳에는 그 브랜치 이름을 넣고, `tests/verify.py`에는 `--base origin/main`을 붙입니다. 세 운영체제를 모두 검사하는 것은 같습니다.
3. 낸 뒤 바로 `main`을 `next`에 합칩니다. 빠뜨리면 다음 버전에서 고친 것이 사라지고, `main`을 옮기는 명령도 거절됩니다.

## 잘못된 릴리스를 되돌릴 때

같은 번호를 다시 쓰지 않고 다음 번호로 고칩니다.

1. 문제의 커밋을 `git revert <커밋>`으로 되돌리거나 고친 커밋을 만듭니다. 합친 커밋을 되돌릴 때는 `git revert -m 1 <커밋>`입니다.
2. `PATCH`를 하나 올리고 1단계부터 다시 합니다. `CHANGELOG.md`에는 어느 버전에 무슨 문제가 있었고 사용자가 무엇을 해야 하는지 적습니다.
3. 고친 버전이 나오기 전까지 주인이 잘못된 릴리스에 표시를 답니다. 글 맨 위에 문제와 피하는 방법을 적은 파일을 만들어 넣습니다.

   ```bash
   gh release edit vX.Y.Z --prerelease --notes-file <고친 글>
   ```

- **이미 받은 사람:** 고친 버전으로 `main`을 옮기면 다음 `git pull`에서 고친 것을 받습니다. 이전 버전의 코드로 돌아가라고 권하기 전에, 그 버전에 알려진 보안 문제가 없는지 변경 기록에서 확인하세요.
- **새 버전이 KB의 형식을 바꿨다면:** AnchorWiki만 되돌리면 옮긴 KB를 이전 버전이 읽지 못할 수 있습니다. 옮긴 KB도 읽는 고친 버전을 내는 쪽이 안전합니다.
- **비밀 값이 나갔다면:** 되돌려도 기록에 남습니다. 그 값을 먼저 못 쓰게 만들고 주인에게 알리세요.
