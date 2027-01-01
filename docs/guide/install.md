# 설치하기 (AI 플러그인 · 한 줄 CLI)

## 0.10.0 전환과 CLI 설치

`anc`는 폐기됐습니다. 호환 shim은 제공하지 않습니다. 이제 `gye`를 쓰세요. `gye setup`은 `LEGACY_SHIM_MARK`로 확인한 `~/.local/bin/anc`(Windows는 `anc.cmd`)만 자동으로 지우고 다른 프로그램의 `anc`는 보존합니다. 예전 설정 폴더가 있고 새 폴더가 없으면 실제로 있는 설정 파일만 `~/.config/gungye-wiki/`로 복사하라고 안내합니다. 저장소는 `ko-itbuddy/gungye-wiki`, Python 패키지는 `gungye_wiki/`, 환경 변수는 `GUNGYE_WIKI_*`, CLI는 `gye`입니다. `kb.toml`, `kag.yaml`, `sqldump-6`는 그대로 호환됩니다.

0.9.5에서 올린 뒤에는 예전 `~/.config/anchorwiki/`와 `~/.local/share/anchorwiki/program/`이 남습니다. 두 설정 폴더에 이미 같은 이름의 파일이 있는지 먼저 확인하고, 새 폴더를 `install -d -m 700 ~/.config/gungye-wiki`로 만든 다음 예전 폴더에서 존재하는 파일만 복사하세요. 복사한 파일은 각각 `chmod 600`으로 보호합니다. 위키를 처음 검사하기 전에 `gye build --kb <이름 또는 경로>`를 한 번 실행하세요. `gye self uninstall` 기본 실행은 새 프로그램, `gye` 명령, AI 연동을 제거하지만 KB와 두 설정 폴더, 예전 프로그램 폴더는 남깁니다. 각 위키의 푸시 검사를 옮겨 확인할 때까지 예전 프로그램을 남겨 두세요. 설정과 작업 일지 연결을 확인하고, 필요한 언어 서버는 다시 설치하세요. 자세한 절차는 [업데이트 안내](update.md#095에서-0100으로-올리기)를 보세요.

아래 설치 명령 중 하나를 OS와 패키지 관리자에 맞춰 실행하세요.

npm은 PATH에 있는 `gye`를 먼저 실행합니다. `gye`가 없으면 uv를 설치해야 하며, npm은 `uvx`로 실행합니다.

```sh
uv tool install gungye-wiki
pipx install gungye-wiki
npm i -g gungye-wiki
npx gungye-wiki --version
brew install ko-itbuddy/tap/gungye-wiki
scoop bucket add gungye-wiki https://github.com/ko-itbuddy/scoop-bucket && scoop install gungye-wiki
```

WinGet 설치는 커뮤니티 카탈로그에 등록된 뒤 이용할 수 있습니다. 등록 진행 상황은 [#575](https://github.com/ko-itbuddy/gungye-wiki/issues/575)에서 확인하세요.

```sh
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh
```

```powershell
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex
```

## AI 플러그인으로 설치하기

아래 [한 줄로 설치하기 (CLI)](#한-줄로-설치하기-cli)(macOS/Linux `install.sh`, Windows `install.ps1`) 또는 `gye self plugins --yes`를 실행하면 이 컴퓨터에 초기화된 `claude`·`codex`·`agy`의 플러그인·스킬·훅을 한 번에 설정합니다. 아래 도구별 명령은 수동 설치용입니다. AI 도구에 플러그인을 한 번 설치하면 저장소를 따로 복제하지 않고도 어느 프로젝트 폴더에서나 평소 말로 묻고 작업 일지·교훈을 남길 수 있습니다. 한 줄 설치 전에 Git과 uv를 설치하세요. 처음 쓸 때 필요한 패키지(약 5 MB)를 한 번 내려받습니다.

```sh
# Claude Code
claude plugin marketplace add ko-itbuddy/gungye-wiki
claude plugin install gungye-wiki@gungye-wiki-marketplace

# Codex CLI
codex plugin marketplace add ko-itbuddy/gungye-wiki
codex plugin add gungye-wiki@gungye-wiki-marketplace

# Antigravity (agy): 내려받아 압축을 푼 폴더 경로로 설치
agy plugin install <폴더>

# Gemini CLI: 내려받아 압축을 푼 폴더 경로로 설치 (폴더 신뢰 여부 1회 확인)
gemini extensions install <폴더>

# 파서 패키지 1회 준비
gye install parsers --yes
```

회사 프록시 때문에 파서 설치에서 TLS 인증서 오류가 나면 `gye install parsers --yes --system-certificates`로 다시 실행하세요.

- 설치한 뒤 에이전트를 새로 시작하세요. Codex CLI에서는 `/hooks`에서 보호 장치를 허락해야 켜집니다.
- 질문할 KB는 폴더 경로 또는 내 컴퓨터 KB 목록(`gye peers list`)의 이름으로 말합니다.
- 에이전트가 `trust`를 실행하라고 하면, 출력된 명령을 터미널에 직접 붙여 넣어 확인하세요. 허락은 사람만 합니다.
- 플러그인을 지웠다가 다시 설치해도 KB와 작업 일지(`@work`)는 그대로 남습니다.
- 설치 뒤 자동으로 돌아가는 5개 훅·20개 스킬과 실전 질문 예시는 [스킬·훅 동작과 실전 프롬프트 가이드](hooks-and-prompts.md)에 있습니다.
- 위키를 만들고 고칠 때는 [궁예위키 폴더에서 AI 도구를 바로 열 수](open-ai.md) 있습니다.

---

## 한 줄로 설치하기 (CLI)

Mac과 Linux에서 명령 한 줄로 설치하고, 어느 폴더에서나 `gye`로 씁니다. [Git](https://git-scm.com/)과 [uv](https://docs.astral.sh/uv/)가 먼저 있어야 합니다. 없으면 무엇이 필요한지 알려 주고 멈춥니다. 대신 설치하지는 않습니다.

```bash
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh
```

실행하기 전에 [install.sh](../../install.sh)를 읽어 볼 수 있습니다. 버전을 고르려면 끝을 `| sh -s -- X.Y.Z`로 바꿉니다. 현재 스크립트는 0.10.0부터 설치합니다. 이전 버전은 해당 태그의 설치 스크립트를 사용하세요. 예를 들어 0.9.5는 [v0.9.5/install.sh](https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/v0.9.5/install.sh)로 설치합니다.
CLI만 설치하고 플러그인 자동 설치·동기화를 건너뛰려면 `GUNGYE_WIKI_SKIP_PLUGINS=1`을 설정하세요. 나중에 `gye self plugins --yes`로 동기화할 수 있습니다.

설치가 끝나면 이렇게 묻습니다.

```bash
gye ask "환불 가능 기간은 어디서 검사해?" --kb ../team-wiki/kb
```

- **Windows (PowerShell):** 아래 한 줄로 설치합니다. 실행하기 전에 [install.ps1](../../install.ps1)을 읽어 볼 수 있습니다.
  ```powershell
  irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex
  ```
  직접 받으려면 [README](../../README.md#5분-안에-해-보기)대로 `git clone` 뒤 `uv run scripts/gye.py setup`을 실행하세요.
- **예제 지식 베이스:** 이렇게 설치하면 예제와 시험 코드는 받지 않습니다. 예제를 해 보려면 [examples](https://github.com/ko-itbuddy/gungye-wiki/tree/main/examples)를 받아 그 README를 따르세요.

## 내 컴퓨터에서 바뀌는 것

| 곳 | 무엇 |
|---|---|
| `~/.local/share/gungye-wiki/program` | 프로그램. `GUNGYE_WIKI_HOME`을 정했으면 그 아래 `program` |
| `~/.local/bin/gye` (Windows는 `~/.local/bin/gye.cmd`) | 명령 |
| `~/.cache/gungye-wiki` | 다시 만들 수 있는 임시 파일 |

macOS와 Linux에서는 일반 사용자로 실행하세요. `sudo` 사용 여부와 관계없이 UID 0이면 멈춥니다. Windows에서 파일을 받을 때는 `curl.exe`가 필요합니다. 셸 설정 파일은 그대로 두며, `~/.local/bin`이 `PATH`에 없으면 추가하라고 알려 줍니다. 설치기는 Python 3.11 이상을 사용합니다. 쓸 수 있는 버전이 없으면 uv로 내려받습니다.

`GUNGYE_WIKI_HOME`을 지정할 때는 현재 홈 안에 있는 절대 경로를 사용하세요. 계정 홈 아래에서 별도의 `HOME` 또는 `USERPROFILE`을 사용한다면 그 안에 두세요. 프로그램과 `gye` 명령을 설치할 경로에 심볼릭 링크나 Windows 정션이 있으면 멈춥니다. 같은 계정에서 설치를 동시에 실행하면 먼저 시작한 설치가 끝난 뒤 다시 실행하세요. 강제 종료 뒤 `.gungye-wiki-install.lock` 폴더가 남았다면 실행 중인 설치기가 없는지 확인하고 계정 홈의 빈 잠금 폴더를 지운 뒤 다시 실행하세요.

설치 직후에도 예전 버전이 실행되면 macOS·Linux에서는 `command -v gye`로, PowerShell에서는 `Get-Command gye`로 경로를 확인하세요. 새 명령이 있는 홈의 `.local/bin`을 기존 설치의 명령 경로보다 앞에 두고 새 터미널을 여세요.

## 무엇을 확인하고, 무엇은 확인하지 못하나

공개된 릴리스의 압축 파일을 받아 SHA-256을 같은 릴리스의 `SHA256SUMS`와 비교합니다. 다르면 설치하지 않습니다.

파일 하나를 내려받는 데 최대 10분을 기다립니다. 압축 파일은 200 MB, `SHA256SUMS`는 64 KiB까지 받습니다. 압축 안에는 최대 20,000개 항목을 허용하며, 푼 파일의 내용은 합계 500 MB, 헤더와 패딩을 포함한 tar 데이터는 512 MB까지 허용합니다. 명령 등록이나 첫 실행 확인에 실패하면 기존 관리 명령을 복구하고, 이번 설치가 놓은 뒤 변경되지 않은 프로그램 파일을 제거합니다. 설치가 중단되었거나 배포 파일 목록(`.shipped`)에 있는 파일이 빠졌으면 설치를 다시 실행하세요. 남은 사용자 파일을 보존하면서 프로그램 파일을 채웁니다. 이미 설치된 버전에서는 필수 프로그램 파일과 목록에 적힌 파일의 존재를 확인합니다. 이 단계에서는 파일 내용을 비교하지 않습니다. 빠진 파일을 채우는 도중 배포 파일과 같은 경로에 내용이 다른 파일을 발견하면 복구를 멈춥니다.

- **알 수 있는 것:** 받는 도중에 파일이 깨지거나 바뀌지 않았습니다.
- **알 수 없는 것:** 누가 만들었는지는 증명하지 못합니다. 두 파일이 같은 곳에 있어서, 릴리스를 바꿀 수 있는 사람은 둘 다 바꿀 수 있습니다. `install.sh`도 같은 저장소에서 옵니다. 결국 이 GitHub 저장소를 믿는 것입니다.

## 새 버전 받기

```sh
gye self           # 지금 버전, 폴더, 자동 업데이트 상태
gye self update    # 더 높은 버전이 공개됐으면 설치하고, 설치된 AI 도구(claude·codex·agy) 플러그인·스킬·훅도 함께 갱신
gye self update --no-plugins  # CLI만 업데이트
gye self plugins --yes  # 설치된 AI 도구(claude·codex·agy) 플러그인·지시문·스킬·훅 자동 설치·동기화 (--dry-run으로 명령만 확인)
```

`gye self update`는 CLI 폴더를 바꾼 뒤 터미널과 AI 세션(비대화형 실행) 모두에서 설치된 AI 도구(Antigravity, Claude Code, Codex, 이미 로컬 확장으로 설치된 Gemini CLI)의 플러그인·지시문·스킬·훅을 함께 맞춥니다(`--no-plugins`를 주면 건너뜀). 하루 1회 백그라운드 자동 업데이트(`gye self auto on`)만 플러그인을 직접 바꾸지 않고 `gye self plugins` 안내를 남깁니다. 플러그인을 갱신한 뒤에는 해당 AI 도구를 다시 시작해야 새 지시문이 적용됩니다.

**AI에게 바로 시키기:**
- 설치·자동 설정: `install.sh`(또는 Windows `install.ps1`)를 실행해 궁예위키와 내 AI 도구(Claude Code, Codex, Antigravity) 플러그인·스킬·훅을 자동 설정하고, "gye install parsers --yes" 와 "gye doctor --no-lsp" 결과를 알려줘.
- 업데이트: `"gye self update" 와 "gye doctor --no-lsp" 를 실행해 CLI와 모든 AI 도구 플러그인·스킬·훅을 최신 버전으로 맞추고 결과를 알려줘.`
- 깔끔 삭제(위키·일지·GitHub 보존): `"gye self uninstall --dry-run" 으로 삭제 대상과 보존 대상을 보여 주고, 확인하면 "gye self uninstall --yes" 로 제거해줘.`

- **Antigravity(`agy plugin install`):** `program/versions/<버전>/` 폴더에 `.venv` 심볼릭 링크가 있으면 `agy`가 외부 심볼릭 링크 오류로 설치를 거부합니다. `gye self plugins`는 `.venv`·`.git`·심볼릭 링크를 뺀 임시 복사본으로 설치합니다. 직접 설치할 때는 배포 압축 파일을 풀거나 `.venv`를 제외한 폴더를 넘기세요.

자동 업데이트는 **꺼져 있습니다.** 켜기는 사람이 터미널에서만 할 수 있습니다.

```bash
gye self auto on
gye self auto off
```

켜면 하루에 한 번까지, `gye` 명령이 끝난 뒤에 새 버전을 찾습니다. 켜 둔 동안에는 이 저장소에 공개되는 새 버전을 다시 묻지 않고 설치합니다.

- 지금보다 높은 공개 버전만, 위와 똑같이 비교하고 설치합니다. 맨 앞 숫자가 바뀌는 버전(1.x에서 2.x)은 알리기만 합니다.
- 다른 `gye` 명령이 실행 중이면 바꾸지 않습니다. 새 버전은 다음 명령부터 씁니다. `gye` 없이 스크립트를 직접 실행한 것은 알지 못하지만, 새 버전은 다른 폴더에 놓이므로 그 파일이 바뀌지는 않습니다.
- 새 버전이 시작되지 않으면 쓰던 버전을 그대로 씁니다. 바로 전 버전은 남기고 더 오래된 것은 지웁니다.
- 무엇을 했는지, 왜 못 했는지는 다음 명령이 한 번 알려 줍니다. `gye self`로 다시 볼 수 있습니다.
- 지식 베이스는 옮기거나 고치지 않습니다. 새 버전에서 할 일이 있으면 [변경 기록](https://github.com/ko-itbuddy/gungye-wiki/blob/main/CHANGELOG.md)에 적혀 있습니다.

`git clone`이나 플러그인으로 설치했다면 `gye self`는 아무것도 바꾸지 않습니다. clone은 `git pull`로, 플러그인은 AI 도구에서 새 버전을 받습니다.

## 지우기

**사용자 위키(KB)·작업 일지(`@work`)·GitHub 저장소 자료는 어떤 옵션으로도 절대 삭제하지 않습니다.**

```sh
gye self uninstall --dry-run   # 지워질 항목과 보존 항목을 먼저 미리 보기
gye self uninstall             # 프로그램, gye 명령, AI 도구 플러그인·훅 제거
gye self uninstall --all       # 위 항목 + 캐시, 언어 서버, 설정 폴더까지 제거
```

0.9.5에서 0.10.0으로 옮긴 경우 기본 제거는 새 프로그램, `gye` 명령, AI 연동만 제거합니다. `~/.local/share/anchorwiki/program/`의 예전 프로그램과 `~/.config/anchorwiki/`, `~/.config/gungye-wiki/`의 설정은 남습니다. 예전 프로그램을 정리하기 전에 [각 위키의 푸시 검사](update.md#095에서-0100으로-올리기)를 옮겨 확인하세요.

필요한 것만 고르려면 `--cache`, `--lsp`, `--config`, `--no-plugins`, `--yes`를 조합합니다. 비대화형 환경에서는 확인 없이 지우지 않도록 `--yes`가 필요하며, 다른 `gye` 명령이 실행 중이면(`commands.lock`) 거부하고 남은 항목과 수동 삭제 명령을 안내합니다. 프로그램 폴더 안에 직접 만든 파일이 있으면 그 버전의 폴더는 지우지 않고 어디인지 알려 줍니다.
