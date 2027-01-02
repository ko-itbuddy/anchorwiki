# 대용량 파일·클라우드 저장소 연동 (git-annex · S3 · NCP · Google Drive)

Git 저장소에 큰 바이너리·영상·디자인 원본·데이터셋을 직접 커밋하면 복제와 push가 느려지고 저장소 호스트의 용량 한도에 걸립니다. 궁예위키의 `dumps/` 디렉터리도 Git 한도(100MB)를 피하려고 테이블별로 자동 분할 저장됩니다.

대용량 파일은 **Git 바깥의 클라우드 저장소**에 두고, Git에는 작은 포인터 파일과 메타데이터 문서만 남기세요.

## 1. 어떤 도구를 고를까?

| 도구 | Git에 올라가는 것 | Google Drive | AWS S3 / NCP Object Storage | 잘 맞는 상황 |
|---|---|---|---|---|
| **git-annex** | 작은 심볼릭 링크·포인터 | `type=rclone`으로 **네이티브 지원** | `type=S3`로 **네이티브 지원** | 여러 클라우드·로컬 디스크를 섞어 쓰거나, 필요한 파일만 선택 다운로드(`get`/`drop`), LFS 요금을 피하고 싶을 때 |
| **Git LFS** | 130B 텍스트 포인터 | 직접 미지원 | 커스텀 transfer 필요 | GitHub/GitLab 팀 협업, Windows 포함 바이너리 관리(단, 호스트 무료 LFS 용량·대역폭 확인) |
| **DVC** | `.dvc` 포인터 파일 | `gdrive://` 네이티브 | `s3://` + NCP endpoint | ML 데이터셋·모델 버전 관리 |

> **Windows 참고:** `git-annex`는 Windows 네이티브 지원이 제한적입니다. Windows 사용자가 함께 작업한다면 `WSL` 안에서 쓰거나 `DVC` · `Git LFS`를 우선 검토하세요.

## 2. 궁예위키와 함께 쓸 때 꼭 지킬 규칙

- **`kb/dumps/*.sql`, `kb.db*`는 절대 `git-annex`나 `Git LFS`로 감싸지 마세요.** 궁예위키는 무결성을 위해 `dumps/` 안의 심볼릭 링크를 거부합니다.
- **DDL·코드 소스**는 심볼릭 링크를 건너뛰므로 일반 Git 파일로 두세요. `git-annex`는 영상·이미지·원본 데이터 같은 **큰 파일**과, 옮기고 싶은 문서에 적용합니다. 위키가 원문으로 읽는 문서는 먼저 일반 파일로 커밋한 뒤에 옮기세요.
- 궁예위키에는 대용량 파일 자체가 아니라 요약·목적·경로·원본 링크를 담은 문서만 등록해 검색하세요. (외부 드라이브/영상 주소 링크 근거는 이슈 `#127`, 로컬 미보유 `git-annex` 포인터 감지는 이슈 `#364`에서 다룹니다.)
- **위키가 원문으로 읽는 문서가 `git-annex` 파일일 때:** 내용이 이 컴퓨터에 있으면 읽어서 근거를 다시 확인합니다. 내용이 없으면 행은 그대로 두고, 같은 문서의 git 기록(지금 확인하는 커밋까지, 같은 경로)을 보고 아래처럼 알립니다. 파일 이름을 바꾸기 전의 기록은 따라가지 않습니다.

  | 내용이 없는 문서의 git 기록 | `update`·`check` | 병합 검사(`check --gate merge`) |
  | --- | --- | --- |
  | 인용한 글이 있는 일반 파일 버전이 있고, 지금 커밋한 키와 크기·해시가 같음 | 0, 「다른 곳에 있음」 경고 | 0, 경고 |
  | 일반 파일 버전에 인용한 글은 있지만 해시가 같은 버전이 없음 | 1, 「바뀜」 | 1 |
  | 인용한 글이 있는 일반 파일 버전이 없음 | 0, 「확인할 수 없음」 경고 | 1 |
  | 얕은 복제이거나 git 객체가 빠져 같은 버전을 못 찾음 | 0, 기록이 완전하지 않다는 경고 | 1 |
  | git 밖의 일반 폴더, 또는 키에 `SHA256` 이 없음 | 0, 「확인할 수 없음」 경고 | 1 |

  「확인할 수 없음」이면 내용을 가져온 뒤 `check` 를 다시 돌리면 됩니다. 커밋한 것과 크기나 해시가 다른 내용은 읽지 않고 실패(1)로 알립니다.
  - 읽는 키는 `SHA256` 과 `SHA256E` 뿐입니다. 키에 적힌 크기와 해시가 내용과 같을 때만 읽습니다. 다른 키는 여기서 읽을 수 없다고만 알립니다.
  - 읽는 파일은 문서 확장자(`.md`, `.txt`, `.pdf`, `.docx` 등)이고 20 MB 이하인 것뿐입니다. 소스 코드나 영상 같은 다른 파일은 복사하지 않고, 내용이 있어도 여기서 읽지 않는다고 알립니다.
  - 이름 때문에 열지 않는 파일(키·비밀번호로 보이는 이름)의 내용은 다른 이름으로 가리켜도 읽지 않습니다. 그런 파일을 예전에 지웠다면 이 프로그램은 그 내용을 알아보지 못하므로, 복제본에서도 내용을 지우세요(`git annex drop`).
  - `origin` 이 없는 저장소의 잠금 해제 파일은 작업 폴더의 파일을 그대로 읽습니다. git-annex 가 보관한 객체가 손상돼 있어도 알리지 않습니다.
  - 저장소 밖의 일반 폴더에서 다른 저장소를 가리키는 링크는 근거를 다시 확인하지 않습니다.
  - Windows 의 동작은 확인하지 않았고, 시험은 키와 포인터 파일을 흉내 낸 것입니다.
- **자격 증명은 Git에 넣지 마세요.** 액세스 키·비밀 키·`rclone.conf`는 환경 변수나 로컬 설정에만 둡니다.
- **최초 1회 신뢰 승인(`gye trust`):** `git-annex`는 저장소 `.git/config`에 `annex.*`, `remote.*.annex-*`, `filter.annex.*` 키를 추가하므로 궁예위키의 `gye check`/`gye eval`/`gye update`가 `exit 4`(`not_trusted`)로 멈출 수 있습니다. 본인이나 사용 중인 도구가 쓴 설정인지 확인한 뒤 사람 터미널에서 `gye trust --kb <KB경로>`를 한 번 실행해 승인하세요(에이전트가 대신 승인하지 않습니다).

## 3. `git-annex` 설정 예시 (AWS S3 · NCP Object Storage · Google Drive)

기본 준비:

```sh
git annex init "<이 머신 이름>"
git rm --cached assets/demo-video.mp4   # git이 이미 추적하는 파일일 때만
git annex add assets/demo-video.mp4
git annex lookupkey assets/demo-video.mp4   # 키가 안 나오면 멈춤
git commit -m "chore: track demo-video.mp4 with git-annex"
```

### AWS S3 (`type=S3`)

```sh
export AWS_ACCESS_KEY_ID="<액세스 키>"
export AWS_SECRET_ACCESS_KEY="<시크릿 키>"

git annex initremote s3-assets type=S3 \
  bucket=<버킷명> \
  datacenter=ap-northeast-2 \
  fileprefix=annex/ \
  chunk=50MiB \
  encryption=none
```

### NCP Object Storage (`type=S3` + 호환 endpoint)

Naver Cloud Platform Object Storage는 S3 호환 API를 쓰므로 `host`와 `requeststyle=path`를 함께 적습니다.

```sh
export AWS_ACCESS_KEY_ID="<NCP Access Key>"
export AWS_SECRET_ACCESS_KEY="<NCP Secret Key>"

git annex initremote ncp-assets type=S3 \
  host=kr.object.ncloudstorage.com \
  protocol=https \
  requeststyle=path \
  bucket=<버킷명> \
  region=kr-standard \
  fileprefix=annex/ \
  chunk=50MiB \
  encryption=none
```

### Google Drive (`type=rclone` 네이티브)

먼저 `rclone config`로 `gdrive` 리모트를 만들어 둔 뒤 연결합니다(`git-annex 10+` · `rclone ≥ 1.67`).

```sh
git annex initremote gdrive-assets type=rclone \
  rcloneremotename=gdrive \
  rcloneprefix=git-annex/<프로젝트명> \
  rclonelayout=lower \
  chunk=50MiB \
  encryption=none
```

*(구형 `git-annex-remote-rclone` 래퍼는 `type=external externaltype=rclone target=gdrive prefix=... rclone_layout=lower` 옵션을 씁니다. 민감한 파일이면 `encryption=hybrid`(GPG)나 `rclone` crypt 리모트를 사용하세요.)*

### 일상 명령

```sh
git annex lookupkey assets/demo-video.mp4            # 키가 나오고 종료코드 0이어야 git-annex 파일
git annex copy --to <리모트> assets/demo-video.mp4   # 클라우드에 업로드
git annex find --not --in <리모트> assets/demo-video.mp4   # 아무것도 안 나와야 올라간 것
git annex fsck --from <리모트> assets/demo-video.mp4 # 올라간 사본의 내용 검사 (0이어야 함)
git annex drop assets/demo-video.mp4                 # 위 검사를 통과한 뒤에만 로컬 비우기
git annex get assets/demo-video.mp4                  # 필요할 때 다시 받기
```

`git annex drop`은 원격에 파일이 있는지만 보고 내용은 보지 않습니다. `git annex fsck --from <리모트>`가 0으로 끝나지 않으면 비우지 마세요.

### 옮긴 컴퓨터에서 올리고, 새로 받은 저장소에서 가져오기

옮긴 컴퓨터에서는 파일을 원격에 올리고 커밋한 뒤, 링크가 든 브랜치와 `git-annex` 브랜치를 함께 push 합니다. 새 클론은 `git-annex` 브랜치를 보고 원격과 파일 위치를 압니다.

```sh
git push origin HEAD git-annex
```

새로 받은 저장소에서는 원격을 켜고, 설정을 눈으로 확인해 승인한 뒤에 파일을 가져옵니다.

```sh
git annex init
git annex enableremote <리모트>                 # type=directory 는 directory=<폴더> 를 함께 줍니다
git annex verifyremote <리모트>                 # 원격 설정을 보여 주고 `--safe <번호>` 를 알려 줍니다
git annex verifyremote <리모트> --safe <번호>   # 설정이 내가 아는 저장소일 때만
git annex get --from <리모트> assets/demo-video.mp4
```

- `verifyremote` 전에는 `get` 이 실패합니다(git-annex 10.20261221 에서 확인). 공식 설명은 [git-annex verifyremote](https://git-annex.branchable.com/git-annex-verifyremote/) 에 있습니다.
- 번호는 `verifyremote` 를 부를 때마다 새로 나옵니다. 방금 본 설정의 번호를 쓰세요.
- `autoenable=true` 로 만든 원격은 `enableremote` 없이 켜지지만, 올리기(`copy --to`)와 push 는 확인하기 전까지 막힙니다.
- 궁예위키가 읽는 저장소라면 `git annex init` 뒤의 첫 `gye update` 는 종료코드 4 로 멈춥니다. 새 설정을 확인한 사람이 터미널에서 `gye trust --kb <KB경로>` 를 한 번 실행한 뒤 `gye update --kb <KB경로>` 와 `gye check --kb <KB경로>` 를 실행합니다.

### Unity 등 게임 엔진 주의사항

- **`unlocked` 모드에서 `Assets/` 내부 `git annex drop` 금지:** 파일을 비우면 약 100B 포인터 텍스트로 바뀌어 Unity 임포트 오류가 납니다. 쓰지 않는 에셋은 `Assets/` 바깥 아카이브 폴더(예: `ArchiveAssets/`)로 옮긴 뒤, 위 「일상 명령」의 확인을 거쳐 `git annex drop`하세요.
- **텍스트·엔진 메타 파일 제외:** `.gitattributes`에 아래 확장자를 `annex.largefiles=nothing`으로 고정해 일반 Git 추적을 유지하세요.

```gitattributes
*.meta annex.largefiles=nothing
*.shader annex.largefiles=nothing
*.hlsl annex.largefiles=nothing
*.cginc annex.largefiles=nothing
*.asmdef annex.largefiles=nothing
*.cs annex.largefiles=nothing
*.json annex.largefiles=nothing
```

## 4. `Git LFS`와 `push_check` 훅 함께 쓰기

궁예위키 KB 저장소에서 나중에 `git-lfs`를 켜면 `pre-push` 훅이 겹칠 수 있습니다.

1. `gye push_check --off --kb <KB경로>`
2. `git lfs install`
3. `gye push_check --on --kb <KB경로>` → 기존 `git-lfs` `pre-push` 훅에 넣을 한 줄이 출력됩니다.
4. 안내된 한 줄을 `.git/hooks/pre-push` 상단에 덧붙이세요.

`push_check`와 Git 호스트별 공개 범위 설정은 [회사 환경·Git 서비스별 보안 설정](company-security.md)을 함께 보세요.

## 5. 원본을 옮겨 달라고 말하기 (스킬 `move-originals`)

"이 파일들 드라이브로 옮겨", "이 파일들 S3로 옮겨"처럼 말하면 스킬이 처음부터 끝까지 안내합니다. 대상은 AWS S3, NCP Object Storage, 다른 S3 호환 저장소, rclone을 쓰는 Google Drive, Confluence입니다.

1. 옮길 파일을 인용하는 행과 그 파일을 링크한 문서를 먼저 보여 줍니다.
2. 저장소를 고릅니다.
3. git-annex를 쓰면, 사람이 터미널에서 `gye trust --kb <KB경로>`로 한 번 승인하기 전까지 `gye`가 `exit 4`로 멈춘다고 먼저 알립니다.
4. 사용자의 파일은 쓰지 않고 새로 만든 작은 사본 하나로 먼저 해 봅니다. `annex add`, `annex lookupkey`(키가 안 나오면 멈춤), `copy --to`, `fsck --from`(0이 아니면 아무것도 비우지 않고 멈춤), `drop`, `get --from` 순서이고, 전후의 sha256이 같아야 합니다. 사본은 묻지 않고 지우지 않습니다.
5. 나머지 파일은 git이 이미 추적하면 `git rm --cached`, 그다음 `annex add`, `annex lookupkey`, `copy --to` 순서로 올리고 링크를 커밋합니다. 중간에 끊겨도 내용은 이 컴퓨터에 남아 있으니 같은 파일부터 이어 합니다.
6. `git annex find --not --in <리모트> <파일>`이 아무것도 안 보여야 하고, `git annex fsck --from <리모트>`가 0으로 끝난 파일만, "네"를 받은 뒤에 `git annex drop`을 합니다. `--force`와 `rm`은 쓰지 않습니다.
7. 저장소에 `origin`이 있으면 "네"를 받고 링크가 든 브랜치를 push하고(이 브랜치가 위키가 읽는 브랜치일 때만 위키에 반영됩니다. 아니면 예를 들어 pull request를 합쳐 그 브랜치에 링크가 먼저 들어가야 합니다), 다시 "네"를 받고 `git-annex` 브랜치(저장소와 버킷 이름이 보입니다)를 push합니다. 첫 push 전에는 검사가 옮기기 전 파일을 읽습니다. 그다음 `update`, `check`, 질문으로 인용이 그대로인지 확인합니다.

알아 둘 것:

- **위키가 원본으로 읽는 문서도 git-annex 링크로 옮길 수 있습니다.** 먼저 일반 파일 그대로 git에 커밋한 뒤, 같은 경로에서 옮기세요. 로컬 사본을 비운 뒤에는 그 기록으로만 문서가 바뀌지 않았음을 확인할 수 있습니다. 내용이 있을 때, 비웠을 때, 바뀌었을 때, 기록이 없을 때 `update`·`check`·병합 검사가 어떻게 답하는지는 [2장의 표](#2-궁예위키와-함께-쓸-때-꼭-지킬-규칙)에 있습니다. 내용은 `git annex get <파일>`로 되가져옵니다. 위키가 읽는 코드와 DDL은 일반 파일로 두세요.
- 이미 커밋한 파일은 옮겨도 git 이력에 남습니다.
- 암호화를 끄면(`encryption=none`) git-annex는 S3 키를 그 복제본의 `.git/annex/creds/`에 읽을 수 있는 형태로 보관합니다.
- Confluence는 우리 커넥터가 읽기 전용이라 페이지와 첨부를 사람이 올립니다. 올린 페이지를 `confluence-read`로 등록하고 근거를 새 위치로 다시 건 뒤에 로컬 파일을 치웁니다.
- 저장소를 금융 등 규제 분야에서 써도 되는지는 스킬이 판단하지 않습니다. 회사 보안 규정을 따르세요.

**내 저장소 양식:** 스킬 폴더의 빈 양식 `agent-src/skills/move-originals/form.md`를 `~/.config/gungye-wiki/storage/`(`GUNGYE_WIKI_CONFIG_DIR`을 쓰면 그 안의 `storage/`)에 복사해 채우면 기본 양식과 함께 제시됩니다. 키·비밀번호는 적지 않습니다. 업데이트는 이 폴더에 쓰지 않습니다. `gye self uninstall`을 `--config`나 `--all`로 실행하면 설정 폴더와 함께 지워집니다.

로컬 S3 호환 시험 서버와 rclone 로컬 리모트로 시험했습니다. **실제 AWS, NCP, Google Drive, Confluence 계정에서는 시험하지 않았습니다.**
