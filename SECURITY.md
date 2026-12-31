# 보안 정책

## 신고 방법

보안 문제는 공개 이슈나 PR에 적지 말고 GitHub의 비공개 취약점 신고(private vulnerability reporting)로 알려 주세요.

- [비공개 신고 양식](https://github.com/ko-itbuddy/gungye-wiki/security/advisories/new)

신고에는 문제가 생기는 버전, 재현 순서, 예상되는 영향을 적어 주세요. 회사 데이터, 비밀번호, 토큰 값은 붙이지 말고 가짜 값으로 바꿔 주세요.

## 지원 버전

최신 릴리스만 지원합니다.

## 응답 시간

응답하거나 고치는 데 걸리는 시간은 약속하지 않습니다.

## 책임의 범위

공개 저장소로 올리는 것을 막는 검사와 비밀번호·키를 걸러 내는 기능은 실수를 줄여 줄 뿐, 유출을 막는다고 보장하지 않습니다. 기밀 유출을 포함한 손해에 대한 책임은 [README의 면책](README.md#면책)과 [LICENSE](LICENSE)의 "No Liability"를 따릅니다.

## github.com에 직접 묻는 요청

소스로 등록한 저장소의 `origin`이 github.com이면, 브랜치에 새 커밋이 있는지 볼 때 `https://api.github.com/repos/<소유자>/<저장소>/commits/<브랜치>`에 묻습니다. `gh`가 설치돼 있고 로그인돼 있으면 `gh auth token --hostname github.com`이 내주는 토큰(`GH_TOKEN`을 정해 두었으면 그 값)을 함께 보냅니다. 받은 커밋 번호와 ETag는 이 컴퓨터의 캐시 폴더에만 둡니다. 이 요청만 끄는 설정은 없습니다. `gh`가 없거나 github.com에서 로그아웃돼 있으면 토큰 없이 묻고, 답을 못 받으면 `git ls-remote`로 묻습니다.

**Requests to github.com.** When the `origin` of a source repository is on github.com, Gungye Wiki asks `https://api.github.com/repos/<owner>/<repository>/commits/<branch>` whether the branch has a new commit. If `gh` is installed and signed in, it sends the token that `gh auth token --hostname github.com` prints (the value of `GH_TOKEN` where you set one). The commit and the ETag of the answer stay in the cache folder of this computer. No setting turns off this request alone. Without `gh`, or signed out of github.com, it asks without a token, and with no answer it asks by `git ls-remote`.
