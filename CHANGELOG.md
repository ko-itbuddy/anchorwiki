# 변경 기록 (Changelog)

## 0.10.3

[English](#0103-in-english)

- 원격 저장소가 있는 위키에 0.9.5가 읽지 못하는 기록을 처음 넣을 때는 멈춥니다. 위키를 읽는 컴퓨터와 자동화를 모두 0.10.0 이상으로 올린 뒤 같은 명령에 `--readers-updated`를 붙여 진행하세요 ([#586](https://github.com/ko-itbuddy/gungye-wiki/issues/586), [업데이트 안내](docs/guide/update.md)).
- 병합 전 검사(`check --gate merge`)가 위키가 아직 읽지 않은 새 문서와 바뀐 문서를 알리고 실패합니다. 전에 통과하던 위키가 여기서 멈추면 `gye update`를 실행한 뒤 다시 검사하세요 ([#591](https://github.com/ko-itbuddy/gungye-wiki/issues/591)).
- 예전 작업 일지가 `~/anchorwiki/work`의 하위 폴더에 있어도 새 일지를 만들지 않고, 그 일지를 연결하는 명령을 알려 줍니다 ([#587](https://github.com/ko-itbuddy/gungye-wiki/issues/587)).
- 함수 안에서 `require`를 쓰는 Luau 출처가 `gye update` 하나로 색인되고, 병합 전 검사가 더는 막히지 않습니다. 팩이 잇지 않는 두 유형 사이의 관계는 그 관계만 빼고 `NOTE map`으로 알리며, `gye extract`는 사실을 얻지 못한 출처의 이름과 까닭을 알려 줍니다 ([#592](https://github.com/ko-itbuddy/gungye-wiki/issues/592)).
- 스킬이나 규칙에 이미 담긴 교훈은 전문 대신 한 줄로 들어오고, 저장소 훅과 플러그인 훅이 함께 있어도 같은 교훈이 두 번 들어오지 않습니다 ([#593](https://github.com/ko-itbuddy/gungye-wiki/issues/593)).
- 병합 전 검사가 문서 출처에서 지운 문서도 알립니다. 확정된 사실이 없는 까닭을 `kb.toml`에 적으면 그 항목은 실패가 아니라 경고가 됩니다 ([#599](https://github.com/ko-itbuddy/gungye-wiki/issues/599), [#563](https://github.com/ko-itbuddy/gungye-wiki/issues/563)).
- 이름에 `secret`이나 `credential`이 든 마크다운은 사람이 `kb.toml`에서 그 출처를 허락하면 읽습니다. 가드는 같은 파일을 가리키는 다른 표기도 똑같이 다루고, 보호된 경로를 글에서 언급만 한 메모는 막지 않습니다 ([#560](https://github.com/ko-itbuddy/gungye-wiki/issues/560)).
- 교훈이 많이 쌓이면 AI가 몇 건씩 스킬로 옮깁니다. 대화가 압축된 뒤에도 교훈 파일 전체를 다시 읽게 하지 않고, 하는 일에 맞는 교훈만 다시 보여 줍니다. 보조 에이전트에게 보여 준 교훈은 더는 본 대화에서 빠지지 않습니다 ([#589](https://github.com/ko-itbuddy/gungye-wiki/issues/589), [#600](https://github.com/ko-itbuddy/gungye-wiki/issues/600)).
- 내용이 다른 저장소에 있는 git-annex 문서를 인용한 사실을 지우지 않습니다. 문서의 git 기록으로 같은 원본인지 확인하고, 확인하지 못하면 병합 전 검사가 실패합니다 ([#614](https://github.com/ko-itbuddy/gungye-wiki/issues/614), [큰 파일 안내](docs/guide/large-files.md)).
- "이 파일들 드라이브로 옮겨"처럼 말하면 새 스킬 `move-originals`가 인용과 내용을 잃지 않게 원본을 옮기는 순서를 안내합니다. 실제 AWS, NCP, Google Drive 계정으로는 시험하지 않았습니다 ([#615](https://github.com/ko-itbuddy/gungye-wiki/issues/615)).

알려진 제한:

- 바뀐 git-annex 문서는 `gye ingest`가 종료코드 0으로 끝나고 `gye check`가 잡습니다.
- 경로에 드라이브 글자가 있는 Windows 폴더에는 내용을 받아 오는 명령 대신 설명만 나옵니다.
- Windows에서 이름 때문에 읽지 않는 git-annex 문서의 자리표시 파일이 없으면 그 문서는 수집하지 않습니다.

### 0.10.3 in English

- A wiki with a remote now stops before its first record that 0.9.5 cannot read. Update every computer and automation that reads the wiki to 0.10.0 or later, then run the same command again with `--readers-updated` ([#586](https://github.com/ko-itbuddy/gungye-wiki/issues/586), [Update guide](docs/guide/en/update.md)).
- The merge gate (`check --gate merge`) now names committed documents that are new or changed and not yet read by the wiki, and fails. If a wiki that passed before stops here, run `gye update` and check again ([#591](https://github.com/ko-itbuddy/gungye-wiki/issues/591)).
- An old work log in a folder below `~/anchorwiki/work` no longer gets replaced by a new empty log; the command now shows how to connect it ([#587](https://github.com/ko-itbuddy/gungye-wiki/issues/587)).
- A Luau source with a `require` inside a function is now indexed by `gye update` alone, and no longer keeps the merge gate red. A relation between two types that the pack does not join is left out and named in a `NOTE map` line, and `gye extract` names a source it got no facts from, with the reason ([#592](https://github.com/ko-itbuddy/gungye-wiki/issues/592)).
- A lesson that a skill or rule already holds now arrives as one line instead of its full text, and the clone's hook and the plugin's hook no longer both add it ([#593](https://github.com/ko-itbuddy/gungye-wiki/issues/593)).
- The merge gate now also names documents that were deleted from a document source. When `kb.toml` says why nothing is confirmed, that point is a warning instead of a failure ([#599](https://github.com/ko-itbuddy/gungye-wiki/issues/599), [#563](https://github.com/ko-itbuddy/gungye-wiki/issues/563)).
- Markdown with `secret` or `credential` in its name is read once a person allows that source in `kb.toml`. The guards treat other spellings of the same file name alike, and no longer stop a note that only mentions a protected path ([#560](https://github.com/ko-itbuddy/gungye-wiki/issues/560)).
- When lessons pile up, the AI moves a few at a time into skills. After a conversation is compacted, it is no longer told to read all lesson files again; the lessons that fit the work are shown again. A lesson shown to a helper agent is no longer missing from the main conversation ([#589](https://github.com/ko-itbuddy/gungye-wiki/issues/589), [#600](https://github.com/ko-itbuddy/gungye-wiki/issues/600)).
- Facts that cite a git-annex document whose content is in other storage are kept. The wiki uses the document's git history to confirm that it is the same original; if it cannot, the merge gate fails ([#614](https://github.com/ko-itbuddy/gungye-wiki/issues/614), [Large files](docs/guide/en/large-files.md)).
- Say "move these files to S3" and the new skill `move-originals` walks you through moving originals without losing citations or content. It was not tried with real AWS, NCP or Google Drive accounts ([#615](https://github.com/ko-itbuddy/gungye-wiki/issues/615)).

Known limits:

- For a changed git-annex document, `gye ingest` ends with exit code 0; `gye check` finds the change.
- For a Windows folder whose path has a drive letter, you get an explanation instead of the command that fetches the content.
- On Windows, a git-annex document that is not read because of its name is not collected when its placeholder file is missing.

## 0.10.2

[English](#0102-in-english)

- Codex 플러그인이 전용 훅 네 개를 불러오도록 설치 번들을 고쳤습니다. 궁예위키 플러그인을 업데이트한 뒤 새 Codex 세션에서 `/hooks`를 열어 해당 훅을 검토하세요.
- 직접 편집한 Git 푸시 훅이 있으면 `gye check`와 `gye doctor`가 검사 연결 방법을 안내합니다. 연결 줄이 이미 있는 새 복제본에서는 `gye push_check --on`으로 빠진 로컬 보조 파일을 설치하세요. 기존 훅은 그대로 둡니다 ([#583](https://github.com/ko-itbuddy/gungye-wiki/issues/583)).
- 0.9.5에서 공유 위키를 올릴 때는 그 위키를 읽는 사람과 자동화가 모두 0.10.0 이상을 사용하게 된 뒤 `gye update`를 실행하세요. 예전 작업 일지가 하위 폴더에 있으면 그중 `kb.toml`이 있는 실제 위키 폴더를 `--kb`에 지정하세요. [업데이트 안내](docs/guide/update.md) · [설치 안내](docs/guide/install.md)

### 0.10.2 in English

- The Codex plugin bundle now loads four dedicated Codex hooks. After updating the Gungye Wiki plugin, open `/hooks` in a new Codex session to review them.
- If you edited your Git pre-push hook, `gye check` and `gye doctor` explain how to connect the check. On a fresh clone with the connection line already present, run `gye push_check --on` to install the missing local companion file. The existing hook stays intact ([#583](https://github.com/ko-itbuddy/gungye-wiki/issues/583)).
- When upgrading a shared wiki from 0.9.5, wait until everyone and every automation that reads it uses 0.10.0 or later before running `gye update`. If the old work log is in a subfolder, pass the actual wiki folder containing `kb.toml` to `--kb`. [Update guide](docs/guide/en/update.md) · [Installation guide](docs/guide/en/install.md)

## 0.10.1

[English](#0101-in-english)

### 0.9.5에서 업데이트

- 필요한 설정을 새 폴더에 복사하세요. 공유 위키는 아래 업그레이드 순서를 지킨 뒤 각 위키에서 `gye update --kb <이름 또는 경로>`를 실행하고 `gye push_check --status --kb <이름 또는 경로>`로 확인하세요. 0.9.5가 쓴 푸시 검사 훅은 원본 그대로인 경우 업데이트할 때 교체합니다. 직접 편집한 훅을 쓰고 있다면 새 검사 명령을 직접 연결하세요. 새 검사가 동작하는 것을 확인한 뒤 기존 프로그램을 정리하세요.
- 이전 작업 일지를 먼저 연결하세요. 예전 일지가 하위 폴더에 있다면 그중 기존 `kb.toml`이 있는 실제 위키 폴더를 `--kb`에 지정하세요. 0.10.1은 하위 폴더의 일지를 찾지 못하고 새 일지를 만들 수 있으므로 첫 기록 전에 연결을 확인하세요. 기본 일지가 등록되지 않았고 예전 기본 폴더 자체에 일지가 있으면 `gye log add`와 `gye log learn`은 종료 코드 4로 멈추고 기존 일지를 연결할 명령을 표시합니다.
- `gye map`에 필요한 언어 서버는 `gye install NAME --yes`로 다시 설치하세요. 회사 프록시의 인증서를 운영체제에 등록한 환경에서 파서 다운로드가 TLS 오류로 막히면 `gye install parsers --yes --system-certificates`를 실행하세요.
- 공유 위키를 읽는 사람과 자동화가 모두 0.10.0 이상으로 올라간 뒤에만 새 버전으로 `gye update`를 실행하세요. 0.10.1이 SQL 저장 프로시저 같은 새 종류의 데이터를 기록하면 0.9.5에서 빌드·검사·답변·업데이트가 종료 코드 1로 실패할 수 있습니다. `[dumps] store_doc_passages = false`를 쓰려면 모두 0.10.0 이상으로 올린 뒤 한 사람이 설정을 바꾸고 `gye update` 결과와 같은 커밋에 넣으세요. 0.9.5는 이 모드에서 문서 사실을 찾지 못합니다.

[업데이트 안내](docs/guide/update.md) · [설치 안내](docs/guide/install.md)

### 배포

- 설치 스크립트는 계정 홈 안에만 프로그램과 명령을 설치합니다. 경로에 심볼릭 링크나 Windows 정션이 있으면 일반 폴더를 지정하세요. 다운로드와 압축 해제에 상한을 두고, 같은 계정의 설치는 한 번에 하나씩 실행합니다. 첫 실행 확인에 실패하면 기존 관리 명령을 복구합니다. 설치가 중단되어 파일이 일부만 놓였거나 배포 목록에 있는 파일이 빠졌으면 설치를 다시 실행하세요. 남아 있는 사용자 파일을 보존하면서 프로그램 파일을 채웁니다.
- Windows x64 릴리스에 WinGet용 `gye.exe`와 배포 ZIP을 추가합니다. WinGet 설치 명령은 커뮤니티 카탈로그 등록 뒤 설치 안내에 공개합니다 ([#575](https://github.com/ko-itbuddy/gungye-wiki/issues/575)).

### 0.10.1 in English

#### Upgrading from 0.9.5

- Copy the needed settings to the new directory. For shared wikis, follow the upgrade order below first. Then run `gye update --kb <name or path>` and verify with `gye push_check --status --kb <name or path>` in each wiki. An update replaces unmodified push checks installed by 0.9.5. Connect the new check manually if you edited your hook. Verify that the new check works before removing your old program.
- Connect your existing work log before adding entries. If the old log is in a subfolder, pass the actual wiki folder containing its existing `kb.toml` to `--kb`. Version 0.10.1 can miss a log in a subfolder and create a new one. Check the connection before adding the first entry. If no default log is registered and the old default directory itself contains a log, `gye log add` and `gye log learn` exit with code 4 and show how to connect it.
- Reinstall each language server needed by `gye map` with `gye install NAME --yes`. If a corporate proxy causes a TLS error and its certificate is in the system trust store, use `gye install parsers --yes --system-certificates`.
- Upgrade everyone and every automation that reads a shared wiki to 0.10.0 or later before running `gye update` with the new version. If 0.10.1 writes a new kind of data, such as a SQL stored procedure, build, check, answer, and update can fail with exit code 1 in 0.9.5. Before setting `[dumps] store_doc_passages = false`, upgrade everyone to 0.10.0 or later. One person should then commit the setting and the result of `gye update` together. Version 0.9.5 cannot find document facts in that mode.

[Update guide](docs/guide/en/update.md) · [Installation guide](docs/guide/en/install.md)

#### Distribution

- The installers keep the program and command inside your account’s home directory. Use a regular directory if your installation path crosses a symbolic link or Windows junction. Download and extraction are bounded, and each account can run one installer at a time. A failed first launch check restores the previous managed command. Run the installer again to complete an interrupted installation or restore files listed in its release file index. It preserves files left by the user.
- The Windows x64 release adds `gye.exe` and a ZIP for WinGet. The installation guide will show the WinGet command after the package is listed in the community catalog ([#575](https://github.com/ko-itbuddy/gungye-wiki/issues/575)).

## 0.10.0

[English](#0100-in-english)

이 통합 릴리스에서 CLI를 `gye`로 바꿨습니다. `anc` 호환 shim은 제공하지 않습니다. `gye setup`과 `gye self uninstall`은 설치기가 관리하는 표시가 있는 기존 `anc` shim만 제거합니다. 다른 `anc` 프로그램은 보존합니다. 기존 지식 베이스 파일 형식은 그대로 사용할 수 있습니다.

### 업데이트 안내

> [!IMPORTANT]
> `anc` 호환 shim은 제공하지 않습니다. `gye`로 전환하세요. 설정은 자동 이동하지 않습니다. `gye setup` 안내에 따라 필요한 설정 파일을 직접 새 폴더로 복사하세요.

- `anc` 대신 `gye`를 사용하세요. 환경 변수 접두사는 `ANCHORWIKI_*` 및 `KAG_*`에서 `GUNGYE_WIKI_*`로 바뀌었습니다. 새 설정 폴더는 `~/.config/gungye-wiki`입니다. `~/.config/anchorwiki`의 설정은 자동 이동하지 않으므로 필요한 파일을 직접 복사하세요. 저장소 주소는 [ko-itbuddy/gungye-wiki](https://github.com/ko-itbuddy/gungye-wiki)입니다 ([#571](https://github.com/ko-itbuddy/gungye-wiki/issues/571)).
- `kb.toml`, `kag.yaml`, `sqldump-6` 형식은 바뀌지 않았습니다.
- 0.9.5에서 업그레이드할 때는 `install -d -m 700 ~/.config/gungye-wiki`로 새 폴더를 만들고, `~/.config/anchorwiki/`에서 `knowledge-bases.toml`과 `trusted-folders.txt` 중 존재하는 파일만 복사하세요. 복사한 파일 권한은 600으로 두세요. 각 KB에 `gye build --kb <이름 또는 경로>`를 한 번 실행한 뒤 처음 `gye check`를 실행하세요. 로컬 검색 DB가 다시 만들어지며 KB 파일은 바뀌지 않습니다. 0.9.5 프로그램(`~/.local/share/anchorwiki/program/...`)과 이전 설정 폴더 `~/.config/anchorwiki`는 `gye self uninstall` 실행 뒤에도 남습니다.
- 예전 푸시 검사를 갱신해 작동을 확인할 때까지 기존 프로그램을 보관하세요. 첫 기록 전에 예전 작업 일지가 연결됐는지 확인하고, `gye map` 전에 필요한 언어 서버를 다시 설치하세요. 회사 프록시의 TLS 오류와 공유 위키의 버전 전환 순서는 [업그레이드 안내](docs/guide/update.md#095에서-0100으로-올리기)를 참고하세요.
- `install.sh`(0.10.0 이상; 이전 버전은 해당 태그의 스크립트), `install.ps1`, Homebrew 또는 Scoop으로 설치할 수 있습니다. PyPI와 npm의 `gungye-wiki` 설치 명령은 각 배포처에 0.10.0이 게시된 뒤 사용할 수 있습니다. npm은 `uv`의 `uvx` 또는 PATH에 있는 기존 `gye`가 필요합니다. WinGet은 0.10.0에 포함되지 않으며 후속 이슈 [#575](https://github.com/ko-itbuddy/gungye-wiki/issues/575)에서 진행합니다.

### 더한 것

- **Wave 1 · 코드와 자료 읽기:** 여러 위치를 묻는 질문에서 후보 파일 코드를 읽어 답을 고릅니다. Lua/Luau 언어 서버와 Roblox 지도 어댑터, `.hwp`·`.apkg` 문서, macOS 직접 Git 호출을 더했습니다. Java Lombok 오버로드, 반박된 인용 보기, 클론에서 보이지 않던 코드 연결 줄도 고쳤습니다 ([#540](https://github.com/ko-itbuddy/gungye-wiki/issues/540), [#545](https://github.com/ko-itbuddy/gungye-wiki/issues/545), [#548](https://github.com/ko-itbuddy/gungye-wiki/issues/548), [#549](https://github.com/ko-itbuddy/gungye-wiki/issues/549), [#524](https://github.com/ko-itbuddy/gungye-wiki/issues/524), [#532](https://github.com/ko-itbuddy/gungye-wiki/issues/532), [#544](https://github.com/ko-itbuddy/gungye-wiki/issues/544), [#547](https://github.com/ko-itbuddy/gungye-wiki/issues/547), [#409](https://github.com/ko-itbuddy/gungye-wiki/issues/409), [#251](https://github.com/ko-itbuddy/gungye-wiki/issues/251)).
- **Wave 2 · 속도, 저장, 검색, 지도:** 선택형 Rust 가속과 표준 라이브러리 기반 파서 전환을 진행했습니다. `init --ci` 경량 검사, 압축·Git 병합형 `sqldump-6`, 문서 조각을 덤프에서 분리, 수동·오프라인 동기화, `cache stats`·`cache prune`, 읽기 전용 `words --export`, 로컬 전용 커밋 경고를 더했습니다. Roblox 전체 프로젝트와 Unity 6 지도, 서버 템플릿 경로, 대체된 결정·안내서 우선 검색, 받아들일 수 있는 주석 줄, 원본 폴더 없는 클론의 캐시와 문장 질문 검색도 개선했습니다 ([#278](https://github.com/ko-itbuddy/gungye-wiki/issues/278), [#79](https://github.com/ko-itbuddy/gungye-wiki/issues/79), [#237](https://github.com/ko-itbuddy/gungye-wiki/issues/237), [#266](https://github.com/ko-itbuddy/gungye-wiki/issues/266), [#492](https://github.com/ko-itbuddy/gungye-wiki/issues/492), [#550](https://github.com/ko-itbuddy/gungye-wiki/issues/550), [#551](https://github.com/ko-itbuddy/gungye-wiki/issues/551), [#554](https://github.com/ko-itbuddy/gungye-wiki/issues/554), [#555](https://github.com/ko-itbuddy/gungye-wiki/issues/555), [#556](https://github.com/ko-itbuddy/gungye-wiki/issues/556), [#557](https://github.com/ko-itbuddy/gungye-wiki/issues/557), [#558](https://github.com/ko-itbuddy/gungye-wiki/issues/558), [#559](https://github.com/ko-itbuddy/gungye-wiki/issues/559), [#561](https://github.com/ko-itbuddy/gungye-wiki/issues/561), [#562](https://github.com/ko-itbuddy/gungye-wiki/issues/562), [#553](https://github.com/ko-itbuddy/gungye-wiki/issues/553), [#471](https://github.com/ko-itbuddy/gungye-wiki/issues/471), [#453](https://github.com/ko-itbuddy/gungye-wiki/issues/453), [#452](https://github.com/ko-itbuddy/gungye-wiki/issues/452), [#310](https://github.com/ko-itbuddy/gungye-wiki/issues/310), [#480](https://github.com/ko-itbuddy/gungye-wiki/issues/480), [#462](https://github.com/ko-itbuddy/gungye-wiki/issues/462)).
- **Batch 3.1 · 읽기와 계층 경계:** 원본 캐시를 줄이고 헥사고날 포트·어댑터 경계를 보강했습니다. 접근할 수 없는 원본은 표시하고, 확인 가능한 근거로 답합니다 ([#567](https://github.com/ko-itbuddy/gungye-wiki/issues/567)).
- **Batch 3.2 · 코드 관계와 연결 자료:** `job`·`topic`, 브로커·미들웨어·SQL 루틴·ORM DDL 관계를 읽고 운영·마케팅 팩을 더했습니다. 미디어·Amplitude·Braze 자료와 읽기 전용 Jira·Confluence MCP 연결도 지원합니다 ([#568](https://github.com/ko-itbuddy/gungye-wiki/issues/568), [#539](https://github.com/ko-itbuddy/gungye-wiki/issues/539), [#305](https://github.com/ko-itbuddy/gungye-wiki/issues/305), [#306](https://github.com/ko-itbuddy/gungye-wiki/issues/306), [#296](https://github.com/ko-itbuddy/gungye-wiki/issues/296), [#135](https://github.com/ko-itbuddy/gungye-wiki/issues/135), [#125](https://github.com/ko-itbuddy/gungye-wiki/issues/125), [#126](https://github.com/ko-itbuddy/gungye-wiki/issues/126), [#127](https://github.com/ko-itbuddy/gungye-wiki/issues/127), [#182](https://github.com/ko-itbuddy/gungye-wiki/issues/182), [#183](https://github.com/ko-itbuddy/gungye-wiki/issues/183), [#184](https://github.com/ko-itbuddy/gungye-wiki/issues/184)).
- **Batch 3.3 · 검색, 협업, 배포:** 묶음 검색어, 스킬·교훈 충돌 확인, 워크플로 노드, 작업 맥락 인계, 표준 JSON 페이지 나누기와 `former_name`을 해석하는 `--after` 커서를 더했습니다. 공개 스킬은 5개를 추가해 총 20개입니다. 동반 도구 버전 진단, 설치·제거 수정, Rust 기반 사람 검토 창도 포함합니다 ([#51](https://github.com/ko-itbuddy/gungye-wiki/issues/51), [#107](https://github.com/ko-itbuddy/gungye-wiki/issues/107), [#570](https://github.com/ko-itbuddy/gungye-wiki/issues/570), [#294](https://github.com/ko-itbuddy/gungye-wiki/issues/294), [#342](https://github.com/ko-itbuddy/gungye-wiki/issues/342), [#105](https://github.com/ko-itbuddy/gungye-wiki/issues/105), [#138](https://github.com/ko-itbuddy/gungye-wiki/issues/138), [#130](https://github.com/ko-itbuddy/gungye-wiki/issues/130), [#96](https://github.com/ko-itbuddy/gungye-wiki/issues/96), [#220](https://github.com/ko-itbuddy/gungye-wiki/issues/220), [#275](https://github.com/ko-itbuddy/gungye-wiki/issues/275)).
- **이름과 배포:** 패키지·CLI·환경 변수·설정 위치와 여섯 언어 문서를 새 이름으로 맞추고, PyPI·npm 배포와 설치기 전환을 준비했습니다. 실패 시 관리 shim의 권한·속성 복원도 보강했습니다 ([#571](https://github.com/ko-itbuddy/gungye-wiki/issues/571)).

### 고친 것

- Windows `gye.cmd`가 제거된 파일을 가리키던 문제, 모든 도구 호출에서 안전 가드 훅이 다시 실행되도록 한 수정, 일치하는 릴리스 태그에서만 registry를 게시하도록 한 수정, Atlassian 도구 목록 페이지 나누기와 handoff 입력 크기 제한을 반영했습니다.
- 설치 실패 때 관리 shim을 원래 상태로 복구하고, 외부 `anc` 실행 파일은 설치에 방해되지 않게 했습니다. 설치된 패키지에서 `gye setup` 전환과 파서 extra 판별도 고쳤습니다 ([#571](https://github.com/ko-itbuddy/gungye-wiki/issues/571)).
- Wave 1·2에서 확인한 Java 오버로드, 반박 구절, 클론 연결 줄, Git 원격 접근, 덤프 병합, 캐시 정리와 검색 정확성 문제를 함께 수정했습니다 ([#545](https://github.com/ko-itbuddy/gungye-wiki/issues/545), [#550](https://github.com/ko-itbuddy/gungye-wiki/issues/550), [#551](https://github.com/ko-itbuddy/gungye-wiki/issues/551), [#555](https://github.com/ko-itbuddy/gungye-wiki/issues/555), [#557](https://github.com/ko-itbuddy/gungye-wiki/issues/557), [#558](https://github.com/ko-itbuddy/gungye-wiki/issues/558), [#559](https://github.com/ko-itbuddy/gungye-wiki/issues/559), [#562](https://github.com/ko-itbuddy/gungye-wiki/issues/562)).

### 0.10.0 in English

This consolidated release renames the project to Gungye Wiki and changes the CLI to `gye`. No `anc` compatibility shim is provided. `gye setup` and `gye self uninstall` remove old `anc` shims marked as managed by the installer and leave other `anc` programs in place. Existing knowledge base formats remain unchanged.

#### Upgrading

> [!IMPORTANT]
> No `anc` compatibility shim is provided. Switch to `gye`. Settings are not moved automatically; copy the needed files to the new folder when prompted by `gye setup`.

- Use `gye` instead of `anc`. The environment prefix changes from `ANCHORWIKI_*` and `KAG_*` to `GUNGYE_WIKI_*`. The new settings folder is `~/.config/gungye-wiki`. Settings in `~/.config/anchorwiki` are not moved automatically; copy needed files yourself. The repository is [ko-itbuddy/gungye-wiki](https://github.com/ko-itbuddy/gungye-wiki) ([#571](https://github.com/ko-itbuddy/gungye-wiki/issues/571)).
- `kb.toml`, `kag.yaml`, and `sqldump-6` remain unchanged.
- When upgrading from 0.9.5, create the new folder with `install -d -m 700 ~/.config/gungye-wiki`. Copy whichever of `knowledge-bases.toml` and `trusted-folders.txt` exist in `~/.config/anchorwiki/`; keep copied files at mode 600. Run `gye build --kb <name or path>` once for each KB before its first `gye check`. This rebuilds the local search DB; KB files are unchanged. The 0.9.5 program (`~/.local/share/anchorwiki/program/...`) and the old configuration folder `~/.config/anchorwiki` remain after running `gye self uninstall`.
- Keep the old program until you update and verify each existing push check. Reconnect the previous work log before the first entry and reinstall the language servers you need before running `gye map`. See the [upgrade guide](docs/guide/en/update.md#from-095-to-0100) for corporate proxy TLS errors and the upgrade order for shared wikis.
- Install with `install.sh` (0.10.0 and later; use the matching tag's script for older versions), `install.ps1`, Homebrew, or Scoop. Use the PyPI and npm `gungye-wiki` commands once 0.10.0 is available on each registry. npm requires `uvx` (from `uv`) or an existing `gye` on PATH. WinGet is not included in 0.10.0; support will follow in [#575](https://github.com/ko-itbuddy/gungye-wiki/issues/575).

```sh
uv tool install gungye-wiki
pipx install gungye-wiki
npm i -g gungye-wiki  # requires uvx (from uv) or an existing gye on PATH
npx gungye-wiki       # requires uvx (from uv) or an existing gye on PATH
brew install ko-itbuddy/tap/gungye-wiki
scoop bucket add gungye-wiki https://github.com/ko-itbuddy/scoop-bucket && scoop install gungye-wiki
```

```sh
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh
```

main의 이 스크립트는 0.10.0 이상을 설치합니다. 이전 버전은 해당 버전 태그의 스크립트를 사용하세요. 예: https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/v0.9.5/install.sh.

```powershell
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex
```

#### Added

- **Wave 1 · Source and code reading:** Select candidate files by reading their code for questions across multiple locations. Add Lua/Luau language server and Roblox map adapters, `.hwp` and `.apkg` documents, and direct Git on macOS. Fix Java Lombok overloads, refuted quotation views, and missing code edges in clones ([#540](https://github.com/ko-itbuddy/gungye-wiki/issues/540), [#545](https://github.com/ko-itbuddy/gungye-wiki/issues/545), [#548](https://github.com/ko-itbuddy/gungye-wiki/issues/548), [#549](https://github.com/ko-itbuddy/gungye-wiki/issues/549), [#524](https://github.com/ko-itbuddy/gungye-wiki/issues/524), [#532](https://github.com/ko-itbuddy/gungye-wiki/issues/532), [#544](https://github.com/ko-itbuddy/gungye-wiki/issues/544), [#547](https://github.com/ko-itbuddy/gungye-wiki/issues/547), [#409](https://github.com/ko-itbuddy/gungye-wiki/issues/409), [#251](https://github.com/ko-itbuddy/gungye-wiki/issues/251)).
- **Wave 2 · Speed, storage, search, and maps:** Add optional Rust acceleration and standard-library parser migration, lightweight `init --ci`, compressed Git-mergeable `sqldump-6`, separate document excerpts from dumps, manual/offline sync, `cache stats` and `cache prune`, read-only `words --export`, and local-only commit warnings. Improve Roblox full-project and Unity 6 maps, server template routes, superseded-decision and guide-first search, accepted comment lines, clone caches, and sentence-query search ([#278](https://github.com/ko-itbuddy/gungye-wiki/issues/278), [#79](https://github.com/ko-itbuddy/gungye-wiki/issues/79), [#237](https://github.com/ko-itbuddy/gungye-wiki/issues/237), [#266](https://github.com/ko-itbuddy/gungye-wiki/issues/266), [#492](https://github.com/ko-itbuddy/gungye-wiki/issues/492), [#550](https://github.com/ko-itbuddy/gungye-wiki/issues/550), [#551](https://github.com/ko-itbuddy/gungye-wiki/issues/551), [#554](https://github.com/ko-itbuddy/gungye-wiki/issues/554), [#555](https://github.com/ko-itbuddy/gungye-wiki/issues/555), [#556](https://github.com/ko-itbuddy/gungye-wiki/issues/556), [#557](https://github.com/ko-itbuddy/gungye-wiki/issues/557), [#558](https://github.com/ko-itbuddy/gungye-wiki/issues/558), [#559](https://github.com/ko-itbuddy/gungye-wiki/issues/559), [#561](https://github.com/ko-itbuddy/gungye-wiki/issues/561), [#562](https://github.com/ko-itbuddy/gungye-wiki/issues/562), [#553](https://github.com/ko-itbuddy/gungye-wiki/issues/553), [#471](https://github.com/ko-itbuddy/gungye-wiki/issues/471), [#453](https://github.com/ko-itbuddy/gungye-wiki/issues/453), [#452](https://github.com/ko-itbuddy/gungye-wiki/issues/452), [#310](https://github.com/ko-itbuddy/gungye-wiki/issues/310), [#480](https://github.com/ko-itbuddy/gungye-wiki/issues/480), [#462](https://github.com/ko-itbuddy/gungye-wiki/issues/462)).
- **Batch 3.1 · Reading and layer boundaries:** Reduce source caching and strengthen hexagonal port and adapter boundaries. Flag unreachable sources and answer from available evidence ([#567](https://github.com/ko-itbuddy/gungye-wiki/issues/567)).
- **Batch 3.2 · Code relations and connected sources:** Read `job`, `topic`, broker, middleware, SQL routine, and ORM DDL relations; add operations and marketing packs. Add media, Amplitude, and Braze sources plus read-only Jira and Confluence MCP ([#568](https://github.com/ko-itbuddy/gungye-wiki/issues/568), [#539](https://github.com/ko-itbuddy/gungye-wiki/issues/539), [#305](https://github.com/ko-itbuddy/gungye-wiki/issues/305), [#306](https://github.com/ko-itbuddy/gungye-wiki/issues/306), [#296](https://github.com/ko-itbuddy/gungye-wiki/issues/296), [#135](https://github.com/ko-itbuddy/gungye-wiki/issues/135), [#125](https://github.com/ko-itbuddy/gungye-wiki/issues/125), [#126](https://github.com/ko-itbuddy/gungye-wiki/issues/126), [#127](https://github.com/ko-itbuddy/gungye-wiki/issues/127), [#182](https://github.com/ko-itbuddy/gungye-wiki/issues/182), [#183](https://github.com/ko-itbuddy/gungye-wiki/issues/183), [#184](https://github.com/ko-itbuddy/gungye-wiki/issues/184)).
- **Batch 3.3 · Search, collaboration, and distribution:** Add grouped search words, skill and lesson conflict checks, workflow nodes, context handoff, canonical JSON pagination, and a `--after` cursor that resolves `former_name`. Add five public skills, bringing the total to 20. Add companion version diagnostics, install and uninstall fixes, and the Rust human review window ([#51](https://github.com/ko-itbuddy/gungye-wiki/issues/51), [#107](https://github.com/ko-itbuddy/gungye-wiki/issues/107), [#570](https://github.com/ko-itbuddy/gungye-wiki/issues/570), [#294](https://github.com/ko-itbuddy/gungye-wiki/issues/294), [#342](https://github.com/ko-itbuddy/gungye-wiki/issues/342), [#105](https://github.com/ko-itbuddy/gungye-wiki/issues/105), [#138](https://github.com/ko-itbuddy/gungye-wiki/issues/138), [#130](https://github.com/ko-itbuddy/gungye-wiki/issues/130), [#96](https://github.com/ko-itbuddy/gungye-wiki/issues/96), [#220](https://github.com/ko-itbuddy/gungye-wiki/issues/220), [#275](https://github.com/ko-itbuddy/gungye-wiki/issues/275)).
- **Rename and distribution:** Update package, CLI, environment names, settings location, and six language docs. Prepare PyPI and npm publishing and installer transition. Restore managed shim permissions and attributes on failed installs ([#571](https://github.com/ko-itbuddy/gungye-wiki/issues/571)).

#### Fixed

- Fix the Windows `gye.cmd` launcher path after its target file was removed, restore the safety guard hook on every tool call, limit registry publishing to the matching release tag, and cap Atlassian tool-list pagination and handoff input size.
- Restore the previous managed shim on installer failure and keep foreign `anc` executables from blocking installation. Fix `gye setup` transition and parser-extra detection in installed packages ([#571](https://github.com/ko-itbuddy/gungye-wiki/issues/571)).
- Fix the Java overload, refuted phrase, clone-edge, remote access, dump merge, cache cleanup, and search accuracy issues found in Waves 1 and 2 ([#545](https://github.com/ko-itbuddy/gungye-wiki/issues/545), [#550](https://github.com/ko-itbuddy/gungye-wiki/issues/550), [#551](https://github.com/ko-itbuddy/gungye-wiki/issues/551), [#555](https://github.com/ko-itbuddy/gungye-wiki/issues/555), [#557](https://github.com/ko-itbuddy/gungye-wiki/issues/557), [#558](https://github.com/ko-itbuddy/gungye-wiki/issues/558), [#559](https://github.com/ko-itbuddy/gungye-wiki/issues/559), [#562](https://github.com/ko-itbuddy/gungye-wiki/issues/562)).

## 0.9.5

[English](#095-in-english)

남아 있던 일반 기능·개선·버그 이슈 32건을 한 번의 통합 검증으로 묶어 해결한 마이너 버전입니다. 4개 CLI 교훈 재노출 훅, 영향 조사 보고서(`impact-report`) 스킬과 HTML/SVG 렌더러, Jev 전수 질의 게이트, 스킬 출처·모델·커밋 추적, 영역별 성능 태그 검증 분리, 코드·라우트·DB 지도 추출과 검색/일지/운영 도구의 정확도를 함께 보강했습니다.

### 업데이트 안내

- 기존 `0.9.x`(`sqldump-6`) 및 `0.8.x`(`sqldump-5`) 위키는 마이그레이션 없이 그대로 호환됩니다.
- 공개 스킬이 14개에서 15개(`impact-report` 추가)로 늘었습니다. 저장소 clone에서는 `uv run scripts/project.py`(관리자 스킬 포함 시 `--maintainer`)로 로컬 사본을 갱신하고, 플러그인 사용자는 `anc self update`로 새 버전을 받습니다.
- 설치 스크립트가 CLI만 설치하고 플러그인 설치·동기화를 건너뛰게 하려면 `ANCHORWIKI_SKIP_PLUGINS=1`을 지정하세요 ([#507](https://github.com/ko-itbuddy/anchorwiki/issues/507)).
- 사내 TLS 검사 환경에서 Jev 호출이 인증서 오류로 실패하면 사용자 설정 폴더의 `keyword-chooser.toml`에 `ca_file`을 지정하거나 `SSL_CERT_FILE`을 설정한 뒤 `anc doctor`로 핸드셰이크를 확인할 수 있습니다 ([#508](https://github.com/ko-itbuddy/anchorwiki/issues/508)).

### 더한 것

- **4개 CLI 교훈 재노출 훅과 범위·상한 확대:** `SessionStart`(compact/clear 복구 및 세션별 `shown.tsv` 초기화), `UserPromptSubmit`, `PreToolUse`/`BeforeTool` 훅에서 프로젝트별·전역 교훈을 재노출하며, `ApartLog` 격리·신뢰 철회/공개 위키 차단·`lesson-places.json` 타입 검증·`shown.tsv` 심볼릭 링크 차단을 적용했습니다. 페이지 상한(`MOST_SHOWN=50`, `MOST_LETTERS=24000`) 확대와 현재 clone 자동 범위 지정을 포함합니다. Windows에서 기본 Python(`sys._base_executable`)으로 훅 자식을 재실행할 때도 서드파티 의존성 없이 동작하도록 지연 임포트와 UTF-8 바이트 출력을 적용했습니다 ([#482](https://github.com/ko-itbuddy/anchorwiki/issues/482)).
- **영향 조사 보고서 스킬 및 렌더러:** 공개 스킬 `impact-report`(고칠 곳 · 영향받는 곳 · 들어가는 길)와 트리거(`triggers.toml`), 단일 JSON 데이터 계약(명시적 `kind`, `way_in`, PNG 크기 검증), 마스킹(`mask_output`)을 적용한 `scripts/mark_diagram.py`·`scripts/mark_screen.py`를 추가했습니다 ([#527](https://github.com/ko-itbuddy/anchorwiki/issues/527), [#528](https://github.com/ko-itbuddy/anchorwiki/issues/528)).
- **스킬 출처·모델·커밋 추적:** `uv run scripts/skill_share.py provenance [--check] [--plugins] [--stamp] [--history] [--json]`으로 저장소 origin·브랜치·커밋·버전·모델 설정 해시와 투영 스킬 드리프트를 추적합니다. 기본 `--check`는 현재 체크아웃만 검사하고 외부 사용자 플러그인 비교는 `--plugins`로 켭니다 ([#531](https://github.com/ko-itbuddy/anchorwiki/issues/531)).
- **영역별 성능 태그 검증 분리:** `tests/perf_areas.py`, `verify.py --perf`, `bench.py --area`/`--list-areas`, `check_release.py` 라벨 연동으로 성능 전용(`perf:*`) 릴리스와 일반 기능·버그 릴리스 검증을 분리해 기여자 토큰과 실행 시간을 줄였습니다 ([#530](https://github.com/ko-itbuddy/anchorwiki/issues/530)).
- **Jev 전수 질의 게이트와 배치 메모이제이션:** Jev가 켜진 상태에서 미질의 단어가 남아 있으면 모델 분류(`--ask`/`--answers`/`--auto`)로 넘어가지 못하게 막고, 200단어 슬라이싱·`SAYS_NOTHING`·키워드 목록 해시 기준 메모이제이션을 적용했습니다 ([#502](https://github.com/ko-itbuddy/anchorwiki/issues/502)).
- **문서 추가·`anc record` 후 동기화 및 Windows 주기 동기화:** `anc update --auto-commit`으로 명시적 로컬 문서 커밋을 선행할 수 있고, `scripts/sync.py schedule`에 Windows 작업 스케줄러(`schtasks`, 261자 `/TR` 제한 검사) 레시피를 추가했으며 macOS `launchd` 로그 경로를 POSIX 형식으로 맞췄습니다 ([#493](https://github.com/ko-itbuddy/anchorwiki/issues/493)).
- **답변 1차 직접 관계 + 들어오는 진입점, 가져온 관계 체 거르기:** `answer.py`가 직접 관계 전부(1차)와 들어오는 API·화면·작업을 함께 보여 주며(`--json` 포함, 키 가림 검증), `check`/`review`가 가져온 관계를 읽기 전용 체(`same_as_tool`, `different_caller`, `different_db`, `mismatch`, `named_on_line`, `not_visible`)로 분류합니다 ([#515](https://github.com/ko-itbuddy/anchorwiki/issues/515), [#517](https://github.com/ko-itbuddy/anchorwiki/issues/517)).
- **공유 DB `group`·빈 곳 새 이름 수용·일괄 확정 UX:** 다중 소스 공유 데이터베이스 `group` 설정과 다른 DB 후보 차단·재할당 미리보기, 빈 곳 답으로 새 테이블·경로 이름을 받는 일괄 dry-run, `promote.py` 다중 키/`--all-passed`/`--dry-run` 일괄 확정을 지원합니다 ([#507](https://github.com/ko-itbuddy/anchorwiki/issues/507), [#518](https://github.com/ko-itbuddy/anchorwiki/issues/518), [#519](https://github.com/ko-itbuddy/anchorwiki/issues/519)).

### 고친 것

- **코드·라우트·호출 그래프 정확도:** `.tsx` 객체 타입 인자 뒤 템플릿 문자열(`MISSING !`) 허용 및 문법 오류가 있는 파일의 깨진 문장 단위 복구, `spring.profiles.group`·`include` 상속 체인 읽기, TypeScript `export namespace` Express 처리 함수 연결, 환경 변수 `baseURL` 요청 경로 보존 및 서버 소스 바인딩, 전역 복사 함수 묶음 호출 연결, Laravel 파사드(`getFacadeAccessor`) 호출 연결, Python 부모 `@property`·DI 객체 호출 연결, Java 메서드 참조(`Class::method`)·다중 오버로드 확정 차단·Lombok 생성 멤버 체인 및 외부 람다 내부 호출 연결을 고쳤습니다 ([#509](https://github.com/ko-itbuddy/anchorwiki/issues/509), [#510](https://github.com/ko-itbuddy/anchorwiki/issues/510), [#513](https://github.com/ko-itbuddy/anchorwiki/issues/513), [#514](https://github.com/ko-itbuddy/anchorwiki/issues/514), [#520](https://github.com/ko-itbuddy/anchorwiki/issues/520), [#521](https://github.com/ko-itbuddy/anchorwiki/issues/521), [#522](https://github.com/ko-itbuddy/anchorwiki/issues/522), [#523](https://github.com/ko-itbuddy/anchorwiki/issues/523), [#524](https://github.com/ko-itbuddy/anchorwiki/issues/524), [#525](https://github.com/ko-itbuddy/anchorwiki/issues/525), [#529](https://github.com/ko-itbuddy/anchorwiki/issues/529)).
- **DB·엔티티·MyBatis 정확도:** 인터페이스 없는 MyBatis XML 문장과 `SqlSession` 호출 연결, 커스텀 `NamingStrategy` 환경에서의 명시적 엔티티명·해석 가능 전략·후보명 유지, JPA `cascade`·`orphanRemoval` 전이 쓰기·삭제 연결, 다중 소스 DDL 중복 및 클래스 전용 열 무음 누락 방지를 고쳤습니다 ([#511](https://github.com/ko-itbuddy/anchorwiki/issues/511), [#512](https://github.com/ko-itbuddy/anchorwiki/issues/512), [#516](https://github.com/ko-itbuddy/anchorwiki/issues/516), [#526](https://github.com/ko-itbuddy/anchorwiki/issues/526)).
- **검색·일지·미저장 문서·TLS·운영 안정성:** 반박된 단어가 키워드 `phrase`·`key`와 같을 때(대소문자 구분 조회 포함) 검색을 넓히던 문제, 미저장 문서 안내(가려진 파일명·닫힌 이름 건수 충돌 수정 포함) 및 옛 DB 복사본 1개부터 경고, 외부 ID 없는 일지 줄에 안내 없이 `^id`를 적던 문제, 필터 일치+낱말 불일치 안내·일반 질문 관계 우선 정렬·`--limit` 안내, Jev TLS 진단·`~` 경로 확장·실패 시 비0 종료 및 저장소 재빌드, `promote.py` 사전 검사에서 사람 반박(`_refused`) 사유 보존, 함수 시그니처 추가 후 기존 검토 유지, 리더별 `[fallback_ok]`·서버 상태 요약, 지도 3단계 소요 시간 및 설치·업그레이드 안내를 보강했습니다 ([#504](https://github.com/ko-itbuddy/anchorwiki/issues/504), [#505](https://github.com/ko-itbuddy/anchorwiki/issues/505), [#506](https://github.com/ko-itbuddy/anchorwiki/issues/506), [#507](https://github.com/ko-itbuddy/anchorwiki/issues/507), [#508](https://github.com/ko-itbuddy/anchorwiki/issues/508), [#532](https://github.com/ko-itbuddy/anchorwiki/issues/532)).
- **문서·기여 규칙 정리:** `CONTRIBUTING.md`(한/영), `docs/releasing.md`, 유지관리자 스킬에서 작은 릴리스 분할·이월 지시문을 통합 릴리스 및 병합 직후 이슈 정리 규칙으로 개편했습니다.

### 0.9.5 in English

Minor consolidated release resolving 32 open feature, improvement, and bug issues in a single verification pass. Adds 4-CLI lesson-retrieval hooks, the `impact-report` skill and HTML/SVG renderers, a Jev-first model gate, skill provenance tracking, area-scoped performance verification gates, and wide fixes across code/route/DB mapping, search, work logs, and operational tooling.

#### Upgrading

- Existing `0.9.x` (`sqldump-6`) and `0.8.x` (`sqldump-5`) wikis work as-is with no migration required.
- Public skills grew from 14 to 15 (`impact-report` added). In a repository clone run `uv run scripts/project.py` (or `--maintainer` to include maintainer skills); plugin users update via `anc self update`.
- Set `ANCHORWIKI_SKIP_PLUGINS=1` to install only the CLI and skip automatic plugin setup ([#507](https://github.com/ko-itbuddy/anchorwiki/issues/507)).
- Behind corporate TLS inspection, set `ca_file` in user-owned `keyword-chooser.toml` or `SSL_CERT_FILE`, then verify the handshake with `anc doctor` ([#508](https://github.com/ko-itbuddy/anchorwiki/issues/508)).

#### Added

- **4-CLI lesson-retrieval hooks with expanded limits and auto-scope:** `SessionStart` (compact/clear recovery and per-session `shown.tsv` reset), `UserPromptSubmit`, and `PreToolUse`/`BeforeTool` hooks surface project and global lessons with `ApartLog` isolation, revoked-trust/public-KB blocking, `lesson-places.json` scalar validation, and `shown.tsv` symlink rejection. Expands page bounds (`MOST_SHOWN=50`, `MOST_LETTERS=24000`), adds clone-based auto-scope, keeps hook lazy imports strictly stdlib-only for Windows `sys._base_executable`, moves advisory work outside Windows fail-closed child checks, and writes UTF-8 bytes in `guard.py` ([#482](https://github.com/ko-itbuddy/anchorwiki/issues/482)).
- **Impact report skill and renderers:** adds public skill `impact-report` with `triggers.toml` entries, unified JSON contract (explicit `kind`, `way_in`, PNG size checks), and `mask_output`-protected `scripts/mark_diagram.py` and `scripts/mark_screen.py` ([#527](https://github.com/ko-itbuddy/anchorwiki/issues/527), [#528](https://github.com/ko-itbuddy/anchorwiki/issues/528)).
- **Skill provenance tracking:** `uv run scripts/skill_share.py provenance [--check] [--plugins] [--stamp] [--history] [--json]` tracks repository origin, branch, commit, version, model config hash, and projection drift. Default `--check` stays checkout-hermetic; external user plugin checks are gated behind `--plugins` ([#531](https://github.com/ko-itbuddy/anchorwiki/issues/531)).
- **Area-scoped performance verification gates:** separates `perf:*` releases from ordinary feature/bug releases via `tests/perf_areas.py`, `verify.py --perf`, `bench.py --area`/`--list-areas`, and `check_release.py` label enforcement ([#530](https://github.com/ko-itbuddy/anchorwiki/issues/530)).
- **Jev-first model gate and batch memoization:** blocks model classification (`--ask`/`--answers`/`--auto`) until all eligible words have been asked of Jev, with 200-word slicing, `SAYS_NOTHING`, and keyword-list hash memoization ([#502](https://github.com/ko-itbuddy/anchorwiki/issues/502)).
- **Opt-in doc commit and Windows schedule support:** adds `anc update --auto-commit`, Windows Task Scheduler (`schtasks`, 261-char `/TR` guard) recipes in `scripts/sync.py schedule`, and POSIX `launchd` log paths ([#493](https://github.com/ko-itbuddy/anchorwiki/issues/493)).
- **Direct relations plus entry points, and imported-relation sieve:** `answer.py` reports all first-hop direct relations plus incoming APIs, screens, and jobs (with `--json` key-masking coverage); `check`/`review` classify imported relations read-only (`same_as_tool`, `different_caller`, `different_db`, `mismatch`, `named_on_line`, `not_visible`) ([#515](https://github.com/ko-itbuddy/anchorwiki/issues/515), [#517](https://github.com/ko-itbuddy/anchorwiki/issues/517)).
- **Shared DB `group`, gap-introduced names, and batch promotion UX:** documents shared database groups, blocks cross-DB candidates, previews reassignments, accepts new source-local table/path names from gap answers with dry-run previews, and adds multi-key/`--all-passed`/`--dry-run` batch promotion in `promote.py` ([#507](https://github.com/ko-itbuddy/anchorwiki/issues/507), [#518](https://github.com/ko-itbuddy/anchorwiki/issues/518), [#519](https://github.com/ko-itbuddy/anchorwiki/issues/519)).

#### Fixed

- **Code, route, and call-graph accuracy:** allows `.tsx` template literals after object-type args (`MISSING !`) and recovers intact statements around syntax errors, resolves `spring.profiles.group`/`include` inheritance, links TypeScript `export namespace` Express handlers, preserves env-based `baseURL` request paths and server bindings, resolves copied global JS bundles, follows Laravel `getFacadeAccessor` facades and Python base `@property`/DI providers, and fixes Java method references (`Class::method`), ambiguous multi-overload demotion, Lombok member chains, and external-lambda bodies ([#509](https://github.com/ko-itbuddy/anchorwiki/issues/509), [#510](https://github.com/ko-itbuddy/anchorwiki/issues/510), [#513](https://github.com/ko-itbuddy/anchorwiki/issues/513), [#514](https://github.com/ko-itbuddy/anchorwiki/issues/514), [#520](https://github.com/ko-itbuddy/anchorwiki/issues/520), [#521](https://github.com/ko-itbuddy/anchorwiki/issues/521), [#522](https://github.com/ko-itbuddy/anchorwiki/issues/522), [#523](https://github.com/ko-itbuddy/anchorwiki/issues/523), [#524](https://github.com/ko-itbuddy/anchorwiki/issues/524), [#525](https://github.com/ko-itbuddy/anchorwiki/issues/525), [#529](https://github.com/ko-itbuddy/anchorwiki/issues/529)).
- **DB, entity, and MyBatis accuracy:** links interface-less MyBatis XML statements to `SqlSession` calls, preserves explicit entity names, readable strategies, and candidates alongside custom `NamingStrategy`, links transitive JPA `cascade`/`orphanRemoval` writes/deletes, and prevents silent loss of duplicate DDL or entity-only columns across sources ([#511](https://github.com/ko-itbuddy/anchorwiki/issues/511), [#512](https://github.com/ko-itbuddy/anchorwiki/issues/512), [#516](https://github.com/ko-itbuddy/anchorwiki/issues/516), [#526](https://github.com/ko-itbuddy/anchorwiki/issues/526)).
- **Search, work-log, unstored-doc, TLS, and operational reliability:** stops refuted terms matching concept `phrase`/`key` (including mixed-case lookup) from expanding search, surfaces unstored-doc notices without masked/closed count collisions and warns from the first legacy DB copy, stops `log learn` from adding `^id` to unnumbered external lines unasked, improves filter/word-mismatch notices and `seed_rank` ordering and `--limit` guidance, adds Jev TLS diagnostics/`~` `ca_file` expansion/exit-1/store rebuild on failure, preserves person-refutation reasons in `promote.py` preflight, keeps reviews across added parameter signatures, scopes `[fallback_ok]` and server summaries per reader, logs 3-phase map timings, and updates install/upgrade hints ([#504](https://github.com/ko-itbuddy/anchorwiki/issues/504), [#505](https://github.com/ko-itbuddy/anchorwiki/issues/505), [#506](https://github.com/ko-itbuddy/anchorwiki/issues/506), [#507](https://github.com/ko-itbuddy/anchorwiki/issues/507), [#508](https://github.com/ko-itbuddy/anchorwiki/issues/508), [#532](https://github.com/ko-itbuddy/anchorwiki/issues/532)).
- **Release and contributor guidance:** updated `CONTRIBUTING.md` (ko/en), `docs/releasing.md`, and maintainer skills for consolidated releases and post-merge issue sweeps.

## 0.9.4

[English](#094-in-english)

기록한 뒤 바뀐 문서 원본에 새로 들어간 개인정보가 출력·캐시·교체 인용으로 새지 않도록 차단하고, 코드 추출·지도 빈 곳 집계, 검색·작업 일지, 무결성·병합 오류와 공개 스킬 표준화(관리자 스킬 선택 설치 분리)를 함께 고친 패치 버전입니다.

### 업데이트 안내

- 기존 `0.9.x`(`sqldump-6`) 및 `0.8.x`(`sqldump-5`) 위키는 마이그레이션 없이 그대로 호환됩니다.
- 저장소 clone에서는 `uv run scripts/project.py`를 실행하면 공용 스킬 14개와 `contribute`가 로컬에 설치됩니다. 관리자 스킬 6개도 함께 쓰려면 `uv run scripts/project.py --maintainer`를 실행하세요. 로컬 스킬 사본은 Git이 추적하지 않습니다 ([#491](https://github.com/ko-itbuddy/anchorwiki/issues/491)).
- 플러그인 사용자는 `anc self update`로 새 버전을 받습니다.

### 보안

- **바뀐 비코드 원본 및 웹 스냅샷의 새 개인정보 노출 차단 (`GHSA-mhhr-mjg9-3vr9`):** `answer.py`(`4b. 바뀐 원본`, `--place`), `query.py`(`--include-stale`, `Source`, `Drift`), `review.py changed`, `refresh.py`, `update.py`, `record.py`/`promote.py` 근거 검사, `check.py`, `SourceCache`에서 허용되지 않은 새 개인정보가 들어간 원본·교체 판(`SUPERSEDED`)·웹 스냅샷(링크·메타데이터·닫힌 폴더 경계 포함)의 현재 본문과 새 판 인용을 비우고 `drift.detail`·예외 메시지를 가린 뒤 파일·줄 번호·종류만 표시합니다. `doc`/`paper`/`design`/`law`/웹 스냅샷의 내부 심볼릭 링크 별칭(`leak.py -> private.md`, `public.* -> private.*`, `p.md -> raw.html` 등)과 단일 파일 `doc_id` 불일치로 인한 권한 우회도 함께 차단하며, 가려진 구판의 교체 상태는 유지합니다.

### 고친 것

- **공개 스킬 영문 표준화 및 관리자 스킬 선택 설치 분리:** 공용 스킬 14개만 추적하고 `project.py [--maintainer]`로 로컬 CLI 스킬 사본(`15`/`21`개)을 설치하며, `skill_hint.py`가 실제로 설치된 스킬만 안내하도록 고쳤습니다. `build-terms`·`refresh`·`ask` 스킬이 요청 없는 모델 분류를 시작하지 않고 남은 단어와 다음 명령만 알리고 멈추게 했습니다 ([#491](https://github.com/ko-itbuddy/anchorwiki/issues/491), [#502](https://github.com/ko-itbuddy/anchorwiki/issues/502), [#500](https://github.com/ko-itbuddy/anchorwiki/issues/500)).
- **코드 추출 및 지도(`map`) 빈 곳 집계:** 패키지 루트로 등록된 Python 소스의 절대 `import`를 풀고 미해석 건수를 호출자 옆에 표시하며, 병합된 빈 곳의 모든 대기 위치를 보존하고 JSX 폼의 동적 제출과 의도한 제외를 구분했습니다. 마크업 전용 소스를 언어 서버 검사에서 제외하고 소스별 빈 곳·제외 위치와 같은 줄 호출 범위를 빠짐없이 남깁니다 ([#483](https://github.com/ko-itbuddy/anchorwiki/issues/483), [#484](https://github.com/ko-itbuddy/anchorwiki/issues/484), [#485](https://github.com/ko-itbuddy/anchorwiki/issues/485), [#486](https://github.com/ko-itbuddy/anchorwiki/issues/486), [#487](https://github.com/ko-itbuddy/anchorwiki/issues/487), [#494](https://github.com/ko-itbuddy/anchorwiki/issues/494), [#497](https://github.com/ko-itbuddy/anchorwiki/issues/497)).
- **답변·검색·작업 일지:** 빈 곳 근거 조회를 일괄 처리하고 체크아웃·리다이렉트 별칭 조회 중복을 제거했으며, 점이 포함된 전체 라우트 경로·HTTP 메서드를 우선 일치시키고 같은 일치도에서는 `documents`/`describes` 대상을 설명 행보다 먼저 보여 줍니다. 관계 목록에 `0/N`과 생략 사유를 표시하고, 작업 일지 비교 생략 사유·읽기 전용 저장소 fallback·허용 키 안내를 고쳤습니다 ([#477](https://github.com/ko-itbuddy/anchorwiki/issues/477), [#488](https://github.com/ko-itbuddy/anchorwiki/issues/488), [#489](https://github.com/ko-itbuddy/anchorwiki/issues/489), [#490](https://github.com/ko-itbuddy/anchorwiki/issues/490), [#495](https://github.com/ko-itbuddy/anchorwiki/issues/495), [#499](https://github.com/ko-itbuddy/anchorwiki/issues/499)).
- **무결성·삭제/병합·가림·캐시 갱신:** 일반 문장에 대한 비밀값 가림 오탐을 줄이고, 추출 행·개념어 검토와 단어 삭제/복구를 바로잡았습니다. `git_merge --take`가 `id-migration` 이름 변경을 넘어 삭제 사유·가림 상태·현재 복구 키와 동반 `evidence`/`review`를 정확히 검사하도록 고치고, `record.py`/`migrate.py` 오류 문구를 가리며 후속 안내가 실패해도 로컬 SQLite 캐시 지문을 갱신합니다. 또한 `record.py`가 배치 안에서 `StoredPieces`를 재사용하고 깨끗한 본문의 `chunk` 전체 스캔을 건너뛰게 했으며, `tests/verify.py`가 일반 릴리스에서 단일 머신 샤딩 없이 `--base` 변경 범위의 기능 테스트만(자체 버전 변경 무시, 부하 시험 소량 기본 모드) 돌리고 `--all --load` 대량 검증은 성능·의존성·메이저 릴리스에서만 쓰도록 분리했습니다 ([#465](https://github.com/ko-itbuddy/anchorwiki/issues/465), [#478](https://github.com/ko-itbuddy/anchorwiki/issues/478), [#496](https://github.com/ko-itbuddy/anchorwiki/issues/496), [#498](https://github.com/ko-itbuddy/anchorwiki/issues/498)).

### 0.9.4 in English

Patch release fixing new personal-data exposure from changed non-code originals, code extraction and map gap accounting, search and work-log bugs, integrity/merge handling, and public skill standardization with opt-in local maintainer skill projection.

#### Upgrading

- Existing `0.9.x` (`sqldump-6`) and `0.8.x` (`sqldump-5`) wikis work as-is with no migration required.
- In a repository clone, run `uv run scripts/project.py` to install the 14 public skills plus `contribute` locally, or `uv run scripts/project.py --maintainer` to include the 6 maintainer skills. Local skill copies are gitignored ([#491](https://github.com/ko-itbuddy/anchorwiki/issues/491)).
- Plugin users update via `anc self update`.

#### Security

- **Withhold new personal data in changed non-code originals and web snapshots (`GHSA-mhhr-mjg9-3vr9`):** across `answer.py` (`4b`, `--place`), `query.py` (`--include-stale`, `Source`, `Drift`), `review.py changed`, `refresh.py`, `update.py`, `record.py`/`promote.py` evidence gates, `check.py`, and `SourceCache`, changed originals, superseding versions (`SUPERSEDED`), and web snapshots (including symlink, metadata sidecar, and closed-folder boundaries) containing new unallowed personal data withhold current text and superseding citations, sanitize `drift.detail` and exception messages, and report only file, line, and kind. Blocks intra-source symlink alias bypasses (`leak.py -> private.md`, `public.* -> private.*`, `p.md -> raw.html`) and single-file `doc_id` mismatches while preserving inactive `superseded` standing.

#### Fixed

- **English public skills and opt-in maintainer projection:** tracks only the 14 public skills, installs local CLI copies (`15` default / `21` `--maintainer`) via `project.py [--maintainer]`, limits `skill_hint.py` to installed skills, and stops `build-terms`, `refresh`, and `ask` with open-word status and next commands instead of starting unrequested model classification ([#491](https://github.com/ko-itbuddy/anchorwiki/issues/491), [#502](https://github.com/ko-itbuddy/anchorwiki/issues/502), [#500](https://github.com/ko-itbuddy/anchorwiki/issues/500)).
- **Code extraction and map gap accounting:** resolves absolute Python imports from package-root sources and prints unresolved counts beside callers, preserves all pending locations on merged gaps, separates dynamic JSX form submissions from intentional exclusions, excludes markup-only sources from LSP checks, and preserves per-source gaps, exclusions, and same-line call spans ([#483](https://github.com/ko-itbuddy/anchorwiki/issues/483), [#484](https://github.com/ko-itbuddy/anchorwiki/issues/484), [#485](https://github.com/ko-itbuddy/anchorwiki/issues/485), [#486](https://github.com/ko-itbuddy/anchorwiki/issues/486), [#487](https://github.com/ko-itbuddy/anchorwiki/issues/487), [#494](https://github.com/ko-itbuddy/anchorwiki/issues/494), [#497](https://github.com/ko-itbuddy/anchorwiki/issues/497)).
- **Answer, search, and work-log fixes:** batches gap evidence and deduplicates source checkout/redirect lookups, prioritizes dotted/full route paths and HTTP methods, ranks items targeted by `documents`/`describes` ahead of description rows at equal match strength, prints `0/N` and omission reasons on relations, and fixes skipped-comparison notices, read-only repo fallback, and allowed keys in `log` ([#477](https://github.com/ko-itbuddy/anchorwiki/issues/477), [#488](https://github.com/ko-itbuddy/anchorwiki/issues/488), [#489](https://github.com/ko-itbuddy/anchorwiki/issues/489), [#490](https://github.com/ko-itbuddy/anchorwiki/issues/490), [#495](https://github.com/ko-itbuddy/anchorwiki/issues/495), [#499](https://github.com/ko-itbuddy/anchorwiki/issues/499)).
- **Integrity, deletion/merge, redaction, and cache freshness:** reduces prose false positives in secret redaction, fixes review/promotion of extracted rows and term delete/restore, screens `git_merge --take` across `id-migration` renames (including deletion reasons, post-take `still hides` notes with current restore keys, and renamed `evidence`/`review` companions), masks `record.py`/`migrate.py` errors, and refreshes SQLite cache fingerprints even when post-write notes fail. Also reuses `StoredPieces` across `record.py` batches while skipping full `chunk` walks on clean text, and updates `tests/verify.py` to run changed-scope functional tests without single-machine sharding on ordinary releases (ignoring version-only `pyproject.toml`/`uv.lock` bumps, keeping load tests in small-data mode) while reserving `--all --load` for full, dependency, and performance releases ([#465](https://github.com/ko-itbuddy/anchorwiki/issues/465), [#478](https://github.com/ko-itbuddy/anchorwiki/issues/478), [#496](https://github.com/ko-itbuddy/anchorwiki/issues/496), [#498](https://github.com/ko-itbuddy/anchorwiki/issues/498)).

## 0.9.3

[English](#093-in-english)

`HtmlFormReader`가 Thymeleaf(`th:action`, `data-th-action`), Angular(`[action]`), `action`이 없거나 빈 `<form>`을 침묵 속에 버리거나 소스 전체를 `"none was read"`로 실패시키던 문제를 고쳤습니다.

### 업데이트 안내

- 기존 `0.9.x`(`sqldump-6`) 및 `0.8.x`(`sqldump-5`) 위키는 마이그레이션 없이 그대로 호환됩니다.
- `HtmlFormReader` 버전이 `2+`로 올라가므로 다음 `anc map` / `anc update` 실행 시 캐시된 HTML/Vue/Blade 폼 결과를 자동으로 다시 읽습니다.

### 고친 것

- **Thymeleaf `th:action`·`action` 누락 `<form>` 빈 곳 기록 및 비요청 폼 소스 실패 방지:** 단일 `O(N)` AST 순회로 중첩 `<form>`과 외부 `form="<id>"` 버튼/입력 덮어쓰기까지 처리합니다. `th:action`, `data-th-action`, `[action]`, 프로토콜 상대 `action="//..."`, 자손 또는 외부 `form="<id>"` 제출 컨트롤에 `formaction`/`formmethod` 덮어쓰기가 있는 폼은 `url-dynamic`(`dynamic_url`), `th:method`·`data-th-method`·`[method]`(`method="dialog"`와 함께 선언된 경우 포함)는 `url-dynamic`(`dynamic_method`), `action`이 없거나 빈(`action=""`), `action="#..."`, 인라인 `onsubmit` 폼, `.prevent` 없는 `@submit` 폼은 `url-dynamic`(`relative_url`) 빈 곳으로 `file:line`과 함께 기록합니다. 임의의 인라인 JS 문자열을 추측하지 않고 문법으로 비제출이 보장되는 `.vue`의 `@submit.prevent`/`v-on:submit.prevent` 폼(`action` 유무와 무관), 동적 메서드와 버튼 덮어쓰기가 없는 `method="dialog"`, 동적 액션과 버튼 덮어쓰기가 없는 `action="javascript:..."`, 주석·`<script>` 문자열·`<form-group>` 태그만 `count_sites`에서 제외해 해당 폼만 있는 소스가 `"text search finds 1 call sites, none was read"`로 실패하지 않도록 고쳤습니다 ([#479](https://github.com/ko-itbuddy/anchorwiki/issues/479)).

### 0.9.3 in English

Fixes `HtmlFormReader` dropping Thymeleaf (`th:action`, `data-th-action`), Angular (`[action]`), and actionless/empty `<form>` tags or failing an entire source with `"none was read"`.

#### Upgrading

- Existing `0.9.x` (`sqldump-6`) and `0.8.x` (`sqldump-5`) wikis work as-is with no migration required.
- `HtmlFormReader.version` bumped to `2+`, so the next `anc map` / `anc update` automatically refreshes cached HTML/Vue/Blade form results.

#### Fixed

- **Record `th:action` and actionless `<form>` tags as gaps and stop non-HTTP forms from failing sources:** uses a single `O(N)` AST scan that handles nested `<form>` tags and external `form="<id>"` submit-control overrides without quadratic re-walking. Records `th:action`, `data-th-action`, `[action]`, protocol-relative `action="//..."`, and forms with descendant or external `form="<id>"` `formaction`/`formmethod` overrides as `url-dynamic` (`dynamic_url`) gaps, `th:method`/`data-th-method`/`[method]` (including alongside `method="dialog"`) as `url-dynamic` (`dynamic_method`) gaps, and actionless/`action=""`, `action="#..."`, inline `onsubmit`, and unprevented `@submit` forms as `url-dynamic` (`relative_url`) gaps with exact `file:line`. Drops inline JS string heuristics and excludes only syntax-guaranteed non-HTTP forms (`.vue` `@submit.prevent`/`v-on:submit.prevent` regardless of `action`, `method="dialog"` without dynamic method or submit-control override, and `action="javascript:..."` without dynamic action or submit-control override), plus comments, `<script>` strings, and non-form tags such as `<form-group>`, from `count_sites` so single-form sources no longer fail with `"text search finds 1 call sites, none was read"` ([#479](https://github.com/ko-itbuddy/anchorwiki/issues/479)).

## 0.9.2

[English](#092-in-english)

읽기 전용 AI CLI(`codex`, `agy`)로 키워드 고르기와 독립 검토를 자동화했고, 비대화형 업데이트 시 플러그인 자동 동기화와 Codex·Gemini CLI 업데이트 안정성을 보강했습니다. 멀티 CLI 1줄 설치·업데이트·완전 삭제 명령과 AI 복붙 프롬프트를 안내 문서에 정리했습니다.

### 업데이트 안내

- `anc self update` 실행 시 TTY가 없는 환경에서도 설치된 AI 도구의 플러그인·훅을 자동으로 동기화합니다.
- 기존 `0.9.x`(`sqldump-6`) 및 `0.8.x`(`sqldump-5`) 위키는 별도 마이그레이션 없이 그대로 호환됩니다. `0.8.x`에서 `0.9.x`로 바로 올린 뒤 옮기지 않은(`sqldump-5`) 위키는 질문(`anc query`/`anc answer`)은 바로 되지만, `anc check` 전에는 `anc build --kb <dir>`를 한 번 실행해 로컬 SQLite 스키마를 맞춰야 합니다 ([#476](https://github.com/ko-itbuddy/anchorwiki/issues/476)).

### 더한 것

- **키워드 자동화 (`anc words --auto`, `anc update` 연결):** `keyword-chooser.toml`에 `auto_cli`(`codex` 또는 `agy`)와 선택적 `auto_model`을 설정하면 `anc words --auto [--cli codex|agy] [--model M]` 및 `anc update`가 대기 중인 낱말의 키워드 분류·새 키워드 제안·독립 검토를 자동으로 이어 갑니다. 기본값은 공개 위키만 허용하며, 명시적 `--cli`를 포함한 모든 호출에서 개인 비공개 위키는 `allow_private = true` 또는 `allow_kbs`로 명시적으로 켜야 하고 `deny_kbs`가 최우선으로 차단합니다. 자식 AI CLI에는 최소 환경변수 허용목록만 전달해 비밀 환경변수를 차단하며, 쓰기 권한을 여는 `--add-dir` 없이 읽기 전용 격리 실행(`codex`: `--sandbox read-only --skip-git-repo-check --ephemeral`, `agy`: `--sandbox`)만 사용합니다 ([#420](https://github.com/ko-itbuddy/anchorwiki/issues/420)).
- **전체 문서·다국어·랜딩·스킬 동기화 및 복붙 프롬프트:** [README.md](README.md), 다국어 README 5종([en](docs/i18n/README.en.md), [ja](docs/i18n/README.ja.md), [zh-CN](docs/i18n/README.zh-CN.md), [es](docs/i18n/README.es.md), [de](docs/i18n/README.de.md)), GitHub Pages 6개 언어 랜딩, [레퍼런스](docs/reference.md), [설계 문서](docs/design.md), [설치 가이드](docs/guide/install.md), [스킬·훅·프롬프트 가이드](docs/guide/hooks-and-prompts.md), [업데이트 가이드](docs/guide/update.md)(#476), [작업 일지 가이드](docs/work-log.md)(#472) 및 영문 가이드, `build-terms`·`refresh` 스킬 본문을 `0.9.2` 기능(`install.ps1`, `anc self update`/`uninstall`, `anc words --auto`, 분야·제외 필터, `0.8.x → 0.9.x` `anc build` 선행 안내)에 맞춰 전수 동기화했습니다 ([#476](https://github.com/ko-itbuddy/anchorwiki/issues/476)).

### 고친 것

- **비대화형 `anc self update` 및 Codex·Gemini CLI 플러그인 동기화:** TTY가 없는 `anc self update`에서도 플러그인 동기화를 실행합니다. Codex 로컬 마켓플레이스 번들은 `marketplace remove`/`add` + `plugin add --enable hooks`로 갱신합니다. Gemini CLI는 `~/.gemini/extensions` 폴더가 없을 때 `settings.json`만으로 설치된 것으로 오판해 60초 타임아웃이 나던 문제를 막았고, 로컬 확장은 디렉터리 원자적 교체로 갱신하며, 비대화형 첫 설치는 `manual` 안내로 돌려줍니다 ([#474](https://github.com/ko-itbuddy/anchorwiki/issues/474)).
- **기본 일지가 없을 때 `anc log add` 안내 보강:** 원격 저장소가 있는 일지에 기본 일지가 없을 때 기본 일지로 지정된다는 경고와 프로젝트별 등록 명령(`apart add '<folder>' --name <name>`)을 함께 보여 줍니다 ([#472](https://github.com/ko-itbuddy/anchorwiki/issues/472)).
- **`kb.toml` 표 오타 경고 및 비슷한 이름 제안:** 알 수 없는 표 이름을 적었을 때 가장 가까운 표 이름을 함께 제안합니다([newer] 예외 유지) ([#468](https://github.com/ko-itbuddy/anchorwiki/issues/468)).
- **`tests/folders.py:remove_tree` 경쟁 조건 처리:** 백그라운드 `git maintenance` 잠금 파일이 삭제 도중 먼저 사라져 발생하는 하위 경로 `FileNotFoundError`를 무시합니다(최상위 대상이 없는 오류는 그대로 유지) ([#473](https://github.com/ko-itbuddy/anchorwiki/issues/473)).

### 0.9.2 in English

Automates keyword choosing and independent review via read-only AI CLIs (`codex`, `agy`), hardens non-TTY plugin syncing plus Codex and Gemini CLI updates, and adds 1-line multi-CLI lifecycle commands with copy-paste AI prompts to the guides.

#### Upgrading

- `anc self update` now syncs installed AI tool plugins and hooks even without a TTY.
- Existing `0.9.x` (`sqldump-6`) and `0.8.x` (`sqldump-5`) wikis remain compatible with no migration required. After upgrading directly from `0.8.x` to `0.9.x` on an unmigrated (`sqldump-5`) wiki, `anc query`/`anc answer` work right away, while `anc check` requires running `anc build --kb <dir>` once to refresh the local SQLite schema ([#476](https://github.com/ko-itbuddy/anchorwiki/issues/476)).

#### Added

- **Automated keyword mapping (`anc words --auto` & `anc update`):** when `auto_cli` (`codex` or `agy`) and optional `auto_model` are configured in `keyword-chooser.toml`, `anc words --auto [--cli codex|agy] [--model M]` and `anc update` classify waiting words, propose new keywords, and run a separate independent review call. Public wikis only by default—including explicit `--cli` calls; personal private wikis require `allow_private = true` or `allow_kbs`, with `deny_kbs` always blocking first. Child AI CLIs receive only a minimal environment allowlist so unrelated secret variables are never forwarded, and run strictly read-only with zero `--add-dir` (`codex`: `--sandbox read-only --skip-git-repo-check --ephemeral`; `agy`: `--sandbox`) ([#420](https://github.com/ko-itbuddy/anchorwiki/issues/420)).
- **Full docs, i18n, landing & skill synchronization:** synced [README.md](README.md), all 5 translated READMEs ([en](docs/i18n/README.en.md), [ja](docs/i18n/README.ja.md), [zh-CN](docs/i18n/README.zh-CN.md), [es](docs/i18n/README.es.md), [de](docs/i18n/README.de.md)), 6-language GitHub Pages landings, [reference.md](docs/reference.md), [design.md](docs/design.md), [install.md](docs/guide/en/install.md), [hooks-and-prompts.md](docs/guide/en/hooks-and-prompts.md), [update.md](docs/guide/en/update.md) (#476), [work-log.md](docs/guide/en/work-log.md) (#472) and their Korean counterparts, plus `build-terms`/`refresh` skill bodies with `0.9.2` (`install.ps1`, `anc self update`/`uninstall`, `anc words --auto`, category/exclusion filters, and `0.8.x → 0.9.x` `anc build` before `anc check`) ([#476](https://github.com/ko-itbuddy/anchorwiki/issues/476)).

#### Fixed

- **Non-TTY `anc self update` and Codex/Gemini CLI plugin sync:** runs plugin sync on manual `anc self update` regardless of TTY; updates local Codex marketplace bundles via `marketplace remove`/`add` + `plugin add --enable hooks`; prevents 60s Gemini CLI timeouts when `~/.gemini/extensions` is missing; updates local Gemini extension directories atomically; and returns `manual` guidance for non-TTY first-time Gemini installs ([#474](https://github.com/ko-itbuddy/anchorwiki/issues/474)).
- **`anc log add` hint without a default log:** warns that accepting turns the wiki into the default log for every folder and prints `apart add '<folder>' --name <name>` for project-scoped registration ([#472](https://github.com/ko-itbuddy/anchorwiki/issues/472)).
- **`kb.toml` unknown table warning:** suggests the closest known table name while leaving `[newer]` unchanged ([#468](https://github.com/ko-itbuddy/anchorwiki/issues/468)).
- **`tests/folders.py:remove_tree` race condition:** ignores transient sub-path `FileNotFoundError` from background `git maintenance` lock cleanup while still raising when the top-level target does not exist ([#473](https://github.com/ko-itbuddy/anchorwiki/issues/473)).

## 0.9.1

[English](#091-in-english)

검색과 점검, 일괄 판정의 주요 병목을 줄였고, 분야·제외 검색 필터와 위키를 지우지 않는 깔끔한 제거 명령을 더했습니다. 플러그인 훅·스킬 동작과 실전 프롬프트 가이드, 선택형 Jev 분류기 안내를 정리했습니다.

### 업데이트 안내

- `anc self update` 뒤 터미널에서 `anc self plugins`를 실행해 AI 도구의 플러그인·훅을 `0.9.1`로 맞춥니다.
- `0.9.0`(`sqldump-6`) 및 `0.8.x`(`sqldump-5`) 위키는 별도 마이그레이션 없이 그대로 호환됩니다.

### 더한 것

- **분야·제외 검색 필터:** `anc query`와 `anc answer`에 `--category` / `--only`(`code`, `doc`, `db`, `design`, `ticket`, `decision`, `log`), `--exclude-category`, `--exclude-source`를 더했습니다. `--quick`·`--global`·다중 KB 검색에서도 동작하며, 해당 분류가 없는 KB는 오류 대신 0건으로 건너뜁니다 ([#354](https://github.com/ko-itbuddy/anchorwiki/issues/354)).
- **깔끔한 제거 (`anc self uninstall`):** `--dry-run`, `--all`, `--cache`, `--lsp`, `--config`, `--no-plugins`, `--yes` 옵션을 더했습니다. AI 도구의 플러그인·훅을 지우되 공용 설정 파일의 다른 도구 항목은 유지하며, 사용자 위키·작업 일지·GitHub 자료는 어떤 옵션으로도 절대 지우지 않습니다 ([#469](https://github.com/ko-itbuddy/anchorwiki/issues/469)).
- **플러그인 연결 배너·실행 상태·소요 시간 표시:** `SessionStart`에서 버전·위키 수·기본 위키·Jev 상태를 한 줄로 표시하고, `PostToolUse`/`PreInvocation` 훅(`activity.py`)과 로컬 `current.json` 기록(`kagkit/adapters/activity_log.py`)으로 Claude Code·Codex CLI·Antigravity에서 `anc` 명령 및 `kb-*` 에이전트의 작업 상태와 소요 시간(`0.4s`, `1m23s`)을 보여 줍니다.
- **멀티 CLI 플러그인 자동 설치·동기화·완전 제거:** `install.sh`·`install.ps1`·`anc self update`·`anc self plugins`가 감지된 `agy`·`claude`·`codex`·`gemini`에 플러그인과 훅을 자동으로 설치·갱신합니다(`--only-installed`, `--yes` 옵션 지원). `anc self uninstall`은 Codex `marketplaces`·`hooks.state`·`hooks.json`과 로컬 스테이징 번들까지 함께 정리합니다.
- **소스 저장소 전용 유지보수·기여자 훅:** AnchorWiki 소스 클론 안에서만 동작하는 `SessionStart`·`skill_hint`·`activity` 알림을 더해 `main`/`next` 직접 커밋 경고, 헥사곤 계층·죽은 코드 점검, GitHub 이슈·Project #7 동기화, `scripts/project.py` 갱신 안내를 자동으로 띄웁니다.
- **선택형 Jev 비공개 위키 opt-in 및 제외 규칙:** `keyword-chooser.toml`에 `allow_private = true`, `allow_kbs = ["<이름>"]`, 최우선 차단 `deny_kbs = ["<패턴>"]`을 지원합니다. 기본 `use = "jev"`는 기존처럼 공개 위키만 허용하며, AI 에이전트가 `keyword-chooser.toml`을 직접 수정하지 못하도록 양쪽 가드(`guard.py`, `plugin_guard.py`)에 보호 파일로 추가했습니다.
- **문서·가이드:** 설치 뒤 자동으로 동작하는 4개 훅·14개 스킬의 흐름과 프롬프트 예시를 모은 [스킬·훅 동작과 실전 프롬프트 가이드](docs/guide/hooks-and-prompts.md), [선택형 키워드 분류기 (Jev)](docs/reference.md#선택형-키워드-분류기-jev) 안내를 더했습니다.

### 고친 것

- **고정 버전 `pre-push` 훅 갱신:** `anc self update` 뒤 지워진 옛 버전 경로를 가리키던 기존 위키 `pre-push` 훅을 안정적인 `anc` 경로로 갱신합니다.
- **문단-항목 연결 반박 판정 일괄 조회:** 답변 조립 시 문단과 항목 연결마다 반박 여부를 한 건씩 묻던 조회를 한 번에 묶어 읽습니다. [@ysu7120-lab](https://github.com/ysu7120-lab) 님이 만들었습니다 ([#428](https://github.com/ko-itbuddy/anchorwiki/pull/428)).
- **Linux `0002` umask 캐시 폴더 권한:** `umask 0002` 환경에서 캐시 상위 폴더가 `0775`로 만들어져 뷰 캐시와 상주 DB 재사용이 꺼지던 문제를 `0700` 생성으로 고쳤습니다.
- **`anc query` 텍스트 출력 절단:** `--limit 100`처럼 더 큰 값을 줘도 20줄만 나오던 텍스트 출력 절단을 고쳤습니다.
- **일괄 판정·승격 단일 트랜잭션화:** `anc words --judge`, `anc review batch`, `anc log confirm`이 항목마다 덤프 전체를 두 번씩 다시 읽고 쓰던 병목을 고쳐 한 번의 트랜잭션으로 검증·기록·승격합니다(`words --judge` 오류 시 전체 롤백, `review batch` 결합 스크리닝 거부 시 건별 폴백) ([#466](https://github.com/ko-itbuddy/anchorwiki/issues/466)).
- **`anc self uninstall` 설정 파싱·안전 가드 보강:** 인라인 `#` 주석이 붙은 Codex `config.toml` 섹션 보존, 공용 설정 파일 원자적 교체 쓰기, AnchorWiki 훅 스크립트 정밀 식별, KB 폴더 삭제 차단 가드를 보강했습니다 ([#469](https://github.com/ko-itbuddy/anchorwiki/issues/469)).
- **Windows 전체 검증 CPU 점유 상한 통일:** `tests/verify.py`의 Windows 기본 병렬 수를 macOS·Linux와 같은 `default_jobs()`(`min(6, 코어 수 // 2)`)로 낮춰 다른 작업을 방해하지 않도록 했습니다.
- **Windows SQLite 핸들 정리:** 임시 테스트·파일 교체 시 열려 있던 SQLite 핸들을 닫도록 정리했습니다.

### 성능 (0.9.0 대비 동일 명령 재측정)

`v0.9.0`(`2b583408`)과 `0.9.1`을 같은 Mac, 격리된 `HOME`·캐시·설정 폴더, 같은 `sqldump-6` 데이터셋에서 동일 명령으로 나란히 측정했습니다(커버링 인덱스 `edge_by_dst`·`concept_rel_by_dst`, 52곳 배치 페칭, `cached_rows_in`, `C13_layers` 문장 블록 순회·`layers-v1.json` 캐시, `sqldump-6` 헤더 캐시, `FollowingStore.verified_for`, 일괄 판정 단일 트랜잭션화, [@ysu7120-lab](https://github.com/ysu7120-lab) 님의 PR [#428](https://github.com/ko-itbuddy/anchorwiki/pull/428) 통합 반영).

| 워크로드 (`sqldump-6`) | `v0.9.0` | `0.9.1` | 변화 |
|---|---:|---:|---|
| `examples/shop` `check --offline` (콜드) | `6.973s` · `SELECT 74` · `CREATE 239` · `INSERT 37` | **`1.380s`** · `SELECT 52` · **`CREATE 0` · `INSERT 0`** | **5.1x**, `SELECT` -30%, `CREATE` 제거 |
| `examples/shop` `check --offline` (웜) | `2.390s` · `SELECT 74` · `CREATE 239` · `INSERT 37` | **`0.132s`** · `SELECT 52` · **`CREATE 0` · `INSERT 0`** | **18.1x**, `SELECT` -30%, `CREATE` 제거 |
| 합성 `code-repo` (`N=40`) `check --offline` (웜) | `1.752s` · `SELECT 50` · `CREATE 239` · `INSERT 35` | **`0.165s`** · `SELECT 32` · **`CREATE 0` · `INSERT 0`** | **10.6x**, `SELECT` -36%, `CREATE` 제거 |
| `examples/shop` `query "환불 가능 기간"` (웜) | `0.333s` · `SELECT 269` · `CREATE 255` | `0.346s` · **`SELECT 251`** · `CREATE 257` | `SELECT` -7% (소규모 위키 벽시계 동일) |
| `examples/shop` `answer "환불 가능 기간은 어디서 검사해?"` (웜) | `0.348s` · `SELECT 254` · `CREATE 255` | `0.387s` · **`SELECT 244`** · `CREATE 257` | `SELECT` -4% (소규모 위키 벽시계 동일) |
| `sqldump6.parse_insert` 10만 행 (3회 중앙값) | `0.973s` | **`0.441s`** | **2.2x** |
| `words --judge` 50건 (`code-repo`, `N=50`) | `10.475s` · `codec.change 100회` | **`0.111s` · `codec.change 1회`** | **94.4x**, 트랜잭션 -99% |

> `query`/`answer`의 `CREATE 255 -> 257` 증가는 역방향 커버링 인덱스 2개 추가 때문이며, 소규모 예제 위키에서는 조회 시간보다 뷰 DB 준비 비용이 대부분입니다.

### 0.9.1 in English

Cuts major bottlenecks in checking, batch judging, and `sqldump-6` parsing, adds category/exclude search filters, expands safe uninstallation without touching wikis, and documents hooks, skills, practical prompts, and the optional Jev classifier.

#### Upgrading

- After `anc self update`, run `anc self plugins` in a terminal to bring AI tool plugins and hooks to `0.9.1`.
- Existing `0.9.0` (`sqldump-6`) and `0.8.x` (`sqldump-5`) wikis work as-is with no migration required.

#### Added

- **Category & exclusion filters:** `--category` / `--only` (`code`, `doc`, `db`, `design`, `ticket`, `decision`, `log`), `--exclude-category`, and `--exclude-source` across `anc query` and `anc answer`, including `--quick`, `--global`, and multi-KB runs ([#354](https://github.com/ko-itbuddy/anchorwiki/issues/354)).
- **Clean uninstall (`anc self uninstall`):** `--dry-run`, `--all`, `--cache`, `--lsp`, `--config`, `--no-plugins`, and `--yes`. Removes AI tool plugins/hooks while preserving other tools' entries in shared settings, and never deletes KBs, work logs, or GitHub repositories ([#469](https://github.com/ko-itbuddy/anchorwiki/issues/469)).
- **Plugin banner, live activity & elapsed time:** `SessionStart` shows a concise attachment line (version, wiki count, default KB, Jev status), and the new `activity.py` `PostToolUse`/`PreInvocation` hook plus local `current.json` tracking (`kagkit/adapters/activity_log.py`) display action status and elapsed time (`0.4s`, `1m23s`) for `anc` commands and `kb-*` subagents across Claude Code, Codex CLI, and Antigravity.
- **Automatic multi-CLI plugin setup, sync & full cleanup:** `install.sh`, `install.ps1`, `anc self update`, and `anc self plugins` automatically install and sync detected `agy`, `claude`, `codex`, and `gemini` plugins and hooks (with `--only-installed` and `--yes`). `anc self uninstall` also cleans Codex `marketplaces`, `hooks.state`, `hooks.json`, and the staged `plugin-bundle`.
- **Clone-only contributor & maintainer hooks:** inside an AnchorWiki source clone, `session_start`, `skill_hint`, and `activity` automatically warn against committing on `main`/`next` and remind agents to verify hexagonal layers, dead code, `scripts/project.py`, and GitHub issues / Project #7.
- **Optional Jev private-wiki opt-in & exclusions:** adds `allow_private = true`, `allow_kbs = ["<name>"]`, and overriding `deny_kbs = ["<pattern>"]` in `keyword-chooser.toml`. Plain `use = "jev"` still allows public wikis only, and `keyword-chooser.toml` is now protected from AI edits by both guards (`guard.py`, `plugin_guard.py`).
- **Guides & docs:** added [Hooks, skills & prompt guide](docs/guide/en/hooks-and-prompts.md) and documented the optional [Jev keyword classifier](docs/reference.md#선택형-키워드-분류기-jev) (KO).

#### Fixed

- **Pinned `pre-push` hook paths:** refreshes existing wiki `pre-push` hooks that pointed to removed version folders after `anc self update`.
- **Batched refuted-link reads in answers:** reads refuted verdicts for passage-to-row links in one lookup instead of one query per link. Made by [@ysu7120-lab](https://github.com/ysu7120-lab) ([#428](https://github.com/ko-itbuddy/anchorwiki/pull/428)).
- **Cache directory permissions under `0002` umask:** creates the cache root explicitly with `0700` so `umask 0002` Linux systems do not create a `0775` folder and disable view-cache reuse.
- **`anc query` text output truncation:** fixes text output capping at 20 lines even when `--limit` is higher.
- **Single-transaction batch verdicts & promotions:** `anc words --judge`, `anc review batch`, and `anc log confirm` now validate, record, and promote in one dump transaction instead of reloading and rewriting the full dump twice per item (atomic rollback on `words --judge` errors, per-item fallback only if combined screening rejects `review batch`) ([#466](https://github.com/ko-itbuddy/anchorwiki/issues/466)).
- **Hardened `anc self uninstall` parsing & safety guards:** preserves Codex `config.toml` sections with inline `#` comments, writes shared configs atomically, narrows hook matching to AnchorWiki hook scripts, and refuses to delete KB directories ([#469](https://github.com/ko-itbuddy/anchorwiki/issues/469)).
- **Aligned Windows `verify.py` CPU cap:** lowered Windows default parallelism from `cores - 1` to `default_jobs()` (`min(6, cores // 2)`), matching macOS and Linux so whole-suite verification leaves headroom for other work.
- **Windows SQLite handle cleanup:** ensures SQLite handles are closed before replacing/removing files.

#### Performance (re-measured against 0.9.0)

Measured side by side on the same Mac with isolated `HOME`, cache, and config directories on identical `sqldump-6` datasets (`v0.9.0` `2b583408` vs `0.9.1`; covering indexes, 52-site batched fetches, `cached_rows_in`, statement-block AST walk + `layers-v1.json` cache, `sqldump-6` header cache, `FollowingStore.verified_for`, single-transaction batch verdicts, and PR [#428](https://github.com/ko-itbuddy/anchorwiki/pull/428) by [@ysu7120-lab](https://github.com/ysu7120-lab)).

| Workload (`sqldump-6`) | `v0.9.0` | `0.9.1` | Change |
|---|---:|---:|---|
| `examples/shop` `check --offline` (cold) | `6.973s` · `SELECT 74` · `CREATE 239` · `INSERT 37` | **`1.380s`** · `SELECT 52` · **`CREATE 0` · `INSERT 0`** | **5.1x**, `SELECT` -30%, no rebuild |
| `examples/shop` `check --offline` (warm) | `2.390s` · `SELECT 74` · `CREATE 239` · `INSERT 37` | **`0.132s`** · `SELECT 52` · **`CREATE 0` · `INSERT 0`** | **18.1x**, `SELECT` -30%, no rebuild |
| Synthetic `code-repo` (`N=40`) `check --offline` (warm) | `1.752s` · `SELECT 50` · `CREATE 239` · `INSERT 35` | **`0.165s`** · `SELECT 32` · **`CREATE 0` · `INSERT 0`** | **10.6x**, `SELECT` -36%, no rebuild |
| `examples/shop` `query` (warm) | `0.333s` · `SELECT 269` · `CREATE 255` | `0.346s` · **`SELECT 251`** · `CREATE 257` | `SELECT` -7% (tiny KB wall time flat) |
| `examples/shop` `answer` (warm) | `0.348s` · `SELECT 254` · `CREATE 255` | `0.387s` · **`SELECT 244`** · `CREATE 257` | `SELECT` -4% (tiny KB wall time flat) |
| `sqldump6.parse_insert` 100k lines (median of 3) | `0.973s` | **`0.441s`** | **2.2x** |
| `words --judge` 50 verdicts (`code-repo`, `N=50`) | `10.475s` · `100 codec.change` | **`0.111s` · `1 codec.change`** | **94.4x**, -99% transactions |

## 0.9.0

[English](#090-in-english)

저장 형식을 새로 정리했고, 새로 적는 항목은 이웃과 일상어와 질문이 함께 있어야 받습니다. 켜 두면 낡은 근거를 AI가 스스로 고칩니다. 작업 일지의 교훈을 원본 그대로 꺼내 쓰고, 팀 위키를 합치기 전에 서버에서 검사합니다. Windows 설치 스크립트를 더했고 Unity 프로젝트, GitHub 이슈, 오피스 문서를 읽습니다.

### 업데이트하기 전에

차례대로 하세요.

1. **함께 쓰는 모든 컴퓨터를 먼저 0.9.0으로 올립니다.** 0.9.0에서 새로 만든 위키와 새 형식으로 옮긴 위키는 0.8.3 이하에서 열리지 않습니다. 0.8.3은 `unknown codec adapter: 'sqldump-6'`라고 알리고 멈춥니다. 따라서 그 위키를 쓰는 모든 컴퓨터를 0.9.0으로 먼저 올린 뒤에 새 형식으로 옮깁니다.
2. **내 스크립트를 고칩니다.** 데이터베이스(`kb.db`)를 직접 여는 스크립트와 `--global-sql`의 `SELECT`가 `settings_json`, `attrs_json`, `locator_json`, `anchor_json`을 읽으면 실패합니다. 옮기지 않은 위키에서도 같습니다. `anc log init --kb <폴더>`는 기본 일지를 더는 바꾸지 않으므로, 바꾸던 스크립트에는 `--as-default`를 붙입니다. `anc`를 부르는 스크립트가 있으면 「달라진 것」의 새 항목 거절, 종료 코드, 옛 일지 항목을 확인합니다.
3. **프로그램을 올립니다.** `anc self update`로 올린 뒤 터미널에서 `anc self plugins`를 한 번 실행합니다. 0.8.3의 업데이트는 AI 도구의 플러그인을 함께 올리지 않습니다 ([#410](https://github.com/ko-itbuddy/anchorwiki/issues/410)). `anc install parsers`로 파서 꾸러미를 받아 둔 설치는 `anc install parsers --yes`를 다시 실행합니다. 한 컴퓨터의 AnchorWiki(clone, 플러그인)는 함께 올립니다. 내 목록에 새 형식의 비공개 위키가 있으면 0.8.3은 공개 위키의 등록, 갱신, 점검을 멈춥니다.
4. **위키는 옮기지 않아도 됩니다.** 0.8.x의 위키는 0.9.0이 그대로 읽고 쓰며 0.8.3도 계속 읽습니다. 새 버전이 데이터베이스를 처음 새로 만들 때 이 컴퓨터에 있던 문단 글을 이어받고, 원본에서 다시 읽어야 하는 것은 `anc build`가 읽습니다. 옮기지 않은 위키를 한 컴퓨터에서 0.8.3과 새 버전으로 번갈아 쓰면, 버전을 바꾼 뒤 `anc build`를 한 번 돌려야 `anc check`가 통과합니다. 질문은 그대로 됩니다.
5. **새 형식으로 옮기려면** 모두 올린 뒤 한 사람이 `anc migrate --format --kb <위키 폴더>`를 실행하고, `kb.toml`과 `dumps/`를 커밋해 올립니다. 이 명령 하나가 `sqldump-2`부터 `sqldump-5`까지의 위키를 옮기고 검색용 데이터베이스까지 만듭니다. 0.2.0부터 0.5.0까지의 위키는 옮겨야만 열리며, 옮긴 뒤 `anc update`를 한 번 실행합니다. 옛 파일은 위키의 `.state/backup/`에 남으니 이상이 없으면 그 폴더를 지웁니다 ([#369](https://github.com/ko-itbuddy/anchorwiki/issues/369)). 목록의 위키를 한꺼번에 옮기려면 `anc migrate --format --all`로 먼저 보고 `--apply`를 붙입니다. 위키마다 백업, 옮기기, 검색 데이터베이스 새로 만들기, 점검을 차례로 하고, 실패한 위키는 원래대로 둡니다. 커밋하지 않은 변경이 있는 위키는 옮기지 않습니다. 다른 사람이 함께 쓸 수 있는 위키(원격 저장소가 있거나, `kb.toml`에 `team`이라고 적혔거나, git으로 관리하지 않는 위키)는 `--also <이름>`으로 이름을 적어야 옮깁니다. 커밋과 push는 하지 않습니다. 되돌릴 때는 `anc migrate --back --kb <위키 폴더>`로 먼저 보고 `--apply`를 붙입니다. 옮긴 뒤에 적은 것은 백업에 없으므로, 그런 것이 있으면 멈추고 알려 줍니다.

`policy-docs` 위키는 등록한 문서 폴더에 `.docx`, `.xlsx` 같은 파일이 있으면 다음 `anc update`부터 함께 읽습니다. 0.5.0 이전 버전에서 올린다면 [안내](docs/guide/update.md#050에서-080으로)를 먼저 읽으세요.

### 달라진 것

- **저장 형식 `sqldump-6`:** 새 위키는 이 형식으로 만듭니다. 항목, 근거, 문단, 삭제 기록의 모든 부가 값을 JSON 한 칸에 담지 않고 이름 있는 칸과 표로 나눠 적어, `dumps/`의 파일이 종류별로 늘어납니다. 큰 표는 파일로 나눠 담고, 한 행의 세부 값을 요약한 값이 함께 적혀 서로 다른 행이 섞이는 합치기는 git이 멈춥니다 ([#369](https://github.com/ko-itbuddy/anchorwiki/issues/369)). 세부 표와 행별 요약 값이 따로 적히므로 `dumps/` 폴더는 이전 형식보다 커집니다. 점검은 git 이력에 있는 행 파일을 모두 살펴봅니다.
- **옛 데이터베이스의 사본:** 새 버전이 옛 데이터베이스를 바꿀 때, 그 안에만 있는 것이 없으면 사본을 남기지 않습니다. 사본이 세 개를 넘으면 `anc check`가 수와 크기를 알려 줍니다.
- **이어지지 않는 새 항목은 받지 않습니다:** `anc record node`로 새 항목을 적을 때 이웃(`--to`, `--from`, 없으면 그 까닭을 `--alone`), 사람들이 쓰는 말(`--say`), 이 항목이 먼저 나와야 할 질문(`--ask`)을 함께 줍니다. 빠지면 더할 것을 알려 주고 종료 코드 2로, 그 질문에 다른 항목이 먼저 나오면 6으로 끝나며 아무것도 저장하지 않습니다. 7은 저장했지만 일상어가 검토를 통과해야 그 항목이 먼저 나온다는 뜻입니다. 이미 있는 항목, 지도의 빈 곳 채우기, 문서에서 읽은 줄, `anc import_items`로 가져온 항목은 전처럼 저장하고 `anc check`가 이어지지 않은 것을 셉니다. id나 조건으로만 찾는 기록의 종류는 팩에 `looked_up_by_fields = true`를 적으면 요구하지 않고 세지도 않습니다 ([#422](https://github.com/ko-itbuddy/anchorwiki/issues/422)).
- **꾸러미가 없을 때의 종료 코드:** 4에서 3으로 바뀌었습니다. 4는 사람이 먼저 할 일이 있다는 뜻으로만 씁니다 ([#343](https://github.com/ko-itbuddy/anchorwiki/issues/343)). `--help`는 꾸러미가 없어도 나옵니다 ([#344](https://github.com/ko-itbuddy/anchorwiki/issues/344)).
- **교훈을 보여 주는 방식:** `anc log lessons`는 맞는 교훈을 요약하지 않고 원본에서 읽어 파일, 줄, 번호와 함께 보여 줍니다. 기본으로 12개, 합쳐 6,000자까지이며 첫 줄에 맞는 수와 보여 준 수를 적습니다. 나머지는 `--all`, 하나는 `--id`, 90일 동안 안 보인 것은 `--never-shown`으로 봅니다 ([#401](https://github.com/ko-itbuddy/anchorwiki/issues/401)).
- **등록한 프로젝트의 교훈은 그 파일에만 둡니다:** 새 교훈은 등록한 파일에 적습니다. 등록할 때 `y` 한 번이면 일지의 사본이 빠지고, 일지에만 있던 교훈은 파일로 옮겨집니다. 300자가 넘는 한 일과 결정에는 안내가 나옵니다 ([#401](https://github.com/ko-itbuddy/anchorwiki/issues/401)).
- **일지마다 따로 받는 허락:** 업무 일지의 원격 저장소 허락은 일지마다 따로 남습니다. 기본 일지는 `anc log init`에 `--as-default`를 붙일 때만 바뀌며, 묻는 말이 옛 일지와 새 일지의 이름을 보여 줍니다 ([#464](https://github.com/ko-itbuddy/anchorwiki/issues/464)).
- **사용자의 교훈은 사용자의 말로만 거둡니다:** 등록한 교훈 파일에 있는 사용자의 교훈을 AI가 `anc log learn --corrects`로 틀렸다고 적으면, 사용자가 한 말을 `--said`로 함께 적기 전까지 그 교훈은 그대로이고 새 줄은 제안으로 옆에 보입니다.
- **같은 교훈은 하나로:** 하루 일지의 줄과 등록한 파일의 교훈이 같은 말이면, 사람의 `y`로 똑같은 것은 일지에서 빠지고 일지에만 있던 교훈은 파일로 옮겨집니다. 더 적힌 것이 있는 줄은 나란히 보여 주며, 합치기 전까지는 둘 다 보이고 셉니다.
- **교훈 찾기가 불러오는 것:** `anc log lessons`는 교훈을 찾는 데 필요한 것만 불러옵니다. 다른 일지 명령이 쓰는 것과 웹 클라이언트는 쓸 때 불러옵니다 ([#443](https://github.com/ko-itbuddy/anchorwiki/issues/443)).
- **번호 없는 옛 일지를 처음 읽을 때:** 파일이 둘 이상이거나 줄이 다섯 이상이면 `anc log index`가 바로 고치지 않고 바뀔 파일과 줄 수를 알려 준 뒤 종료 코드 4로 멈춥니다. `anc log index --write-ids`를 실행해야 줄 끝에 번호를 적습니다 ([#383](https://github.com/ko-itbuddy/anchorwiki/issues/383)).
- **소스로 받지 않는 폴더:** 임시 폴더와, Claude Code·Codex·Gemini CLI·Antigravity가 대화나 작업 사본을 두는 폴더는 `anc add_source`, `anc log files add`, `anc log repos add`가 받지 않고 대신 쓸 폴더를 알려 줍니다. 이미 그런 곳에 있는 소스는 `anc check`가 옮기는 명령과 함께 알려 주며 바꾸지는 않습니다 ([#445](https://github.com/ko-itbuddy/anchorwiki/issues/445)).
- **같은 파일은 한 소스만 읽습니다:** `anc add_source`가 같은 위키의 다른 소스가 이미 읽는 파일을 읽는 등록을 거절하고 그 소스의 이름을 알려 줍니다. 이미 겹쳐 있는 위키는 `anc check`가 경고하며 저절로 지우지 않습니다. `anc add_source <이름> --remove --kb <위키>`로 빠질 것을 먼저 보고 `--apply`를 붙여 뺍니다 ([#457](https://github.com/ko-itbuddy/anchorwiki/issues/457)).
- **옮긴 위키의 옛 폴더:** `anc move_wiki --apply` 뒤 옛 폴더에 표시가 남습니다. 옛 폴더를 고치는 명령은 새 위치를 알려 주고 멈추고, 읽는 명령은 새 위치를 먼저 알려 줍니다. 다시 쓰려면 `anc move_wiki --kb <옛 폴더> --use-again`을 실행합니다 ([#448](https://github.com/ko-itbuddy/anchorwiki/issues/448)).
- **GitHub 소스의 변경 확인:** 브랜치를 정해 등록한 GitHub 소스는 새 커밋을 GitHub API로 먼저 확인합니다. `gh`에 로그인돼 있으면 그 토큰을 `api.github.com`에 보냅니다. 답을 받지 못하면 전처럼 `git ls-remote`를 씁니다 ([#385](https://github.com/ko-itbuddy/anchorwiki/issues/385)).
- **메모리:** 큰 위키를 열고 물을 때 메모리를 덜 씁니다 ([#332](https://github.com/ko-itbuddy/anchorwiki/issues/332)).
- **프로그램 업데이트 뒤:** 앞으로는 AnchorWiki의 버전만 바뀌고 꾸러미 목록이 같으면 파서 꾸러미를 다시 받지 않습니다 ([#330](https://github.com/ko-itbuddy/anchorwiki/issues/330)).
- **배포 묶음 크기:** 설치할 때 받아 가는 묶음에서 개발자만 읽는 문서를 빼 크기를 줄였습니다.

### 더한 것

- **낡은 근거를 AI가 스스로 고치기(기본 꺼짐):** 켜 둔 위키는 `anc update` 뒤에 원본이 바뀌어 낡은 근거, 채울 수 있는 지도의 빈 곳, 일상어를 기다리는 낱말이 남아 있으면 Claude Code를 한 번 띄워 고치게 합니다. 사람이 터미널에서 `anc update --repair-auto on --repair claude --kb <위키>`로 켜고 `off`로 끕니다. 한 번만 하려면 `anc update --repair claude --kb <위키>`입니다. 띄운 Claude는 위키와 이 컴퓨터에 등록한 원본 폴더를 읽고, 사용량은 내 계정에서 나갑니다. 항목을 삭제하지 말고, 자기가 고친 것을 자기가 확인하지 말라고 지시합니다. Codex는 아직 안 됩니다 ([#447](https://github.com/ko-itbuddy/anchorwiki/issues/447)).
- **「없다」고 말하기 전에 끝까지 찾기:** `anc search_originals --kb <위키> "<이름이나 값>"`이 등록한 원본 전체를 찾아, 어디에 있는지(위키의 항목이 가리키는 곳과 아닌 곳), 무엇을 읽었고 무엇을 못 읽었는지 알려 줍니다. 원본을 모두 읽었고, 있다고 아는 낱말이 함께 찾아진 때에만 없다고 말합니다. 못 읽은 것이 있으면 종료 코드 3입니다. AI에게 「하나도 없어?」라고 물으면 이 명령을 먼저 씁니다 ([#303](https://github.com/ko-itbuddy/anchorwiki/issues/303)).
- **디자인 화면에서 표까지:** `anc ddl --kb <위키> --touched-by <화면>`이 그 화면을 그리는 코드에서 API와 표까지 한 길로 보여 줍니다. `anc map`은 앱이 화면을 등록한 주소를 `:id`, `{id}` 같은 칸까지 맞춰 비교하고, 요청이 없는 버튼의 글자도 비교해 화면과 코드를 잇습니다. 화면을 열기만 하는 파일은 그 화면의 코드로 보지 않습니다 ([#113](https://github.com/ko-itbuddy/anchorwiki/issues/113)).
- **기다리는 허락을 한자리에서:** `anc trust`만 실행하면 허락을 기다리는 폴더를 하나씩 읽고 하나씩 묻습니다. 여기에는 모두 허락하는 답이 없습니다. 여러 폴더를 번호로 보여 주는 화면(`anc trust --kb <폴더> --also <폴더>`)에서는 번호 대신 `all`로 화면에 보인 것을 모두 허락할 수 있습니다. 한글 입력 상태에서 친 답처럼 읽을 수 없는 답은 다시 묻습니다. AI 도구의 세션에서는 보기만 하며, `anc doctor`가 무엇이 기다리는지 알려 줍니다 ([#451](https://github.com/ko-itbuddy/anchorwiki/issues/451)).
- **원본에서 지운 글 지우기:** `anc clear_old_text --source <소스> --kb <위키>`는 원본에 더는 없는 글이 이 컴퓨터에 AnchorWiki가 둔 것 어디에 남았는지 보여 주고, `--apply`를 붙이면 지운 뒤 다시 읽어 확인합니다. 남으면 종료 코드 1입니다. git 이력과 다른 컴퓨터의 사본은 지우지 않습니다. `anc update`보다 먼저 실행하세요. 먼저 갱신하면 옛 구절이 빠져서 파일에서 찾을 낱말을 알 수 없습니다. 옮기기 전의 백업과 데이터베이스 복구본은 `--backups-too`를 붙일 때만, 터미널에 있는 사람에게 묻고 지웁니다. `anc delete --purge`는 글이 남아 있을 수 있는 백업의 위치와 날짜, 크기를 알려 주되 지우지 않고, `anc cache purge`는 0.8.3의 캐시 파일도 비웁니다 ([#455](https://github.com/ko-itbuddy/anchorwiki/issues/455)).
- **교훈 파일 등록:** 이미 적어 둔 `lessons.md`나 `2026-12.md`를 옮겨 적지 않고 업무 일지에 등록합니다. 터미널에서 `anc log files add <파일이나 폴더> --project <이름>`을 실행하고 `y`라고 답합니다. 비공개 일지에서만 됩니다. `anc log lessons --clusters`는 교훈이 셋 이상 모인 파일과 프로젝트를 보여 줍니다 ([#401](https://github.com/ko-itbuddy/anchorwiki/issues/401), [#392](https://github.com/ko-itbuddy/anchorwiki/issues/392)). 등록한 파일은 언제든 손으로 고쳐도 됩니다. `anc check`와 `anc log files list`가 바뀌었다고 알려 주고 `anc log index`가 다시 읽습니다. 지웠거나 새로 쓴 교훈의 옛 행은 `index`가 빼는 명령을 알려 주며, 뺄 때까지 `check`는 1로 끝납니다.
- **폴더를 따로 떼어 둔 일지:** `anc log apart add`로 정한 폴더 아래의 일은 그 폴더만의 일지에 남습니다. 다른 일지는 거기서 아무것도 가져가지 않고, 그 내용은 다른 곳에서 보이지 않습니다. 다시 풀 때는 터미널에 있는 사람에게 묻습니다.
- **AnchorWiki 폴더에서 바로 열기:** `anc claude`, `anc codex`, `anc agy`가 `~/anchorwiki`에서 도구를 엽니다. 위키 이름을 주면 세션에 어느 위키를 말하는지 알려 주며, 위키 폴더의 지시 파일과 설정은 세션의 지침이 되지 않습니다. Claude Code는 그 세션에 AnchorWiki의 스킬과 보호 장치를 함께 읽고, Codex와 Antigravity는 플러그인을 설치해야 합니다. `anc clone <주소>`는 팀 위키를 받아 내 위키 목록에 올립니다. 저장소를 믿을지는 전처럼 사람이 정합니다 ([#281](https://github.com/ko-itbuddy/anchorwiki/issues/281)).
- **팀 위키를 합치기 전 검사:** `anc init --ci github --kb <폴더>`(GitLab은 `--ci gitlab`)가 서버 검사 파일을 만듭니다. `anc check --as-merged`는 어긋난 파일과 줄을 알려 줍니다. 합친 뒤 SQL 파일의 줄 순서가 어긋나면 `anc update`가 바로잡습니다 ([#287](https://github.com/ko-itbuddy/anchorwiki/issues/287)).
- **자동으로 받기와 커밋(기본 꺼짐):** `anc fetch --auto-pull on --kb <폴더>`를 켜면, 합칠 것이 없고 바뀐 것이 `dumps/`의 SQL 파일과 적어 둔 질문뿐일 때 팀 위키의 새 커밋을 읽기 전에 스스로 받습니다. 새로 받은 행에 허락이 더 필요하면 종료 코드 4로 알려 줍니다 ([#288](https://github.com/ko-itbuddy/anchorwiki/issues/288)). `anc auto_commit on --repo <저장소> --folder <폴더>`는 고른 폴더의 문서를 `anc update` 때 로컬에 커밋합니다 ([#276](https://github.com/ko-itbuddy/anchorwiki/issues/276)). 둘 다 사람이 터미널에서 켭니다.
- **GitHub 이슈와 프로젝트:** 새 팩 `github-projects`와 `anc connect github`로 이슈, PR, 마일스톤, Discussion, Projects 항목을 가져옵니다. `gh` 로그인이나 `GITHUB_TOKEN`이 필요합니다. `github.com`과 `GH_HOST`에 적은 서버에만 묻습니다 ([#361](https://github.com/ko-itbuddy/anchorwiki/issues/361)).
- **Unity 프로젝트:** `anc map`이 C# 코드의 호출과 상속, 장면과 프리팹에 연결한 스크립트와 자산을 읽습니다. C# 언어 서버는 `anc install csharp`로 받으며 .NET 10이 필요합니다 ([#353](https://github.com/ko-itbuddy/anchorwiki/issues/353)).
- **HTML 폼:** `anc map`이 HTML, Vue 템플릿, Blade의 `<form action>` 요청을 읽습니다. 실행해야 알 수 있는 주소는 추측하지 않고 빈 곳으로 남깁니다 ([#305](https://github.com/ko-itbuddy/anchorwiki/issues/305)).
- **오피스 문서와 자막:** `policy-docs` 팩이 `.hwpx`, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.tsv`, `.srt`, `.vtt`를 읽습니다. 깨진 파일은 이름을 알려 주고 나머지를 읽습니다. `.pdf`는 파이썬 꾸러미 `pypdf`가 있어야 하며 함께 설치되지 않습니다. 옛 `.hwp`는 `.hwpx`나 `.pdf`로 저장해야 합니다 ([#409](https://github.com/ko-itbuddy/anchorwiki/issues/409)).
- **검토와 점검:** `anc review batch --file <파일>`로 여러 판정을 한 번에 넣고, `anc review siblings --row-key <키>`로 같은 방식으로 만든 항목을 찾습니다. `anc review next --count`와 `--with-evidence`를 더했습니다 ([#304](https://github.com/ko-itbuddy/anchorwiki/issues/304), [#349](https://github.com/ko-itbuddy/anchorwiki/issues/349)). `anc check --save-baseline <파일>` 뒤 `--baseline <파일>`은 새로 생긴 실패만 알리고, `--hygiene`은 외딴 항목과 겹친 근거를 보여 줍니다 ([#304](https://github.com/ko-itbuddy/anchorwiki/issues/304)).
- **갱신 끝에 확인할 것:** 원본이 바뀌거나 없어진 사실이 있으면 `anc update`가 마지막에 3개까지 옛 글, 새 글, 확인하는 명령과 함께 보여 줍니다. 더 있으면 모두 보는 명령을 알려 줍니다 ([#461](https://github.com/ko-itbuddy/anchorwiki/issues/461)).
- **답의 관계:** `anc query --json`에 `--relations`를 붙이면 답의 항목마다 관계의 종류, 방향, 상대 항목, 근거의 자리를 함께 줍니다. 빠진 파일은 커밋하지 않은 것과 push하지 않은 것을 나누어 알려 주고, 그 소스가 읽는 파일만 셉니다 ([#458](https://github.com/ko-itbuddy/anchorwiki/issues/458)).
- **Windows 설치:** PowerShell에서 `irm https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.ps1 | iex`로 설치하고 `anc self update`로 올립니다 ([#338](https://github.com/ko-itbuddy/anchorwiki/issues/338), [#410](https://github.com/ko-itbuddy/anchorwiki/issues/410)).
- **플러그인 맞추기와 알림:** `anc self plugins`가 설치한 AI 도구의 플러그인을 지금 버전으로 맞춥니다. Codex나 Antigravity에 새 플러그인을 넣지 못하면 전 것을 되돌려 놓습니다. 세션을 시작할 때 버전이 어긋났거나 새 소식이 있으면 알려 주며, 이 알림은 네트워크를 쓰지 않습니다 ([#410](https://github.com/ko-itbuddy/anchorwiki/issues/410), [#415](https://github.com/ko-itbuddy/anchorwiki/issues/415)).
- **그 밖의 명령:** `anc check --offline`, `anc eval --offline`은 git 소스를 읽지 않고 점검합니다 ([#368](https://github.com/ko-itbuddy/anchorwiki/issues/368)). `anc doctor --no-lsp`는 언어 서버 확인을 건너뜁니다 ([#350](https://github.com/ko-itbuddy/anchorwiki/issues/350)). `anc own_reader add|list|remove`로 직접 만든 프로그램이 읽는 소스를 적습니다 ([#351](https://github.com/ko-itbuddy/anchorwiki/issues/351)). `anc move_wiki --with-pack`은 직접 만든 팩도 함께 옮깁니다 ([#345](https://github.com/ko-itbuddy/anchorwiki/issues/345)).

### 고친 것

- **위키를 처음 만들 때:** 허락이 필요하면 `anc init`이 바로 알려 주고, 어느 명령이든 종료 코드 4와 `anc trust --kb <전체 경로>` 한 줄로 끝납니다. 빈 위키의 `anc check`는 아직 아무것도 없다는 한 줄과 다음 명령을 알려 줍니다. 받아 온 위키에 이 컴퓨터의 데이터베이스가 아직 없는 것은 실패가 아니라 `NOT YET`과 만드는 명령으로 알려 줍니다 ([#450](https://github.com/ko-itbuddy/anchorwiki/issues/450)).
- **다른 도구와 함께 쓰는 설정 파일:** 위키 폴더의 `.claude/settings.json`에 다른 도구가 설정을 더해도 `anc check`가 실패하지 않습니다. `anc add_source`와 `anc update`는 읽지 않은 파일을 끝 이름별 개수로, 답은 질문의 낱말 가운데 위키 어디에도 없는 것을 알려 줍니다. 보호 장치를 끄는 설정(`disableAllHooks`, `allowManagedHooksOnly`)이 있으면 `anc check`가 그 이름을 알려 줍니다 ([#454](https://github.com/ko-itbuddy/anchorwiki/issues/454)). `anc add_source`는 아무것도 읽지 않는 파일과 지도만 읽는 파일을 나눠 알려 줍니다.
- **첫 실행:** `anc --version`은 환경을 만들지 않고 바로 답합니다. 환경을 만들어야 하는 명령은 준비 중이라고 먼저 알려 주고, `anc doctor`의 마지막 줄이 맞지 않는 항목의 이름을 적습니다 ([#456](https://github.com/ko-itbuddy/anchorwiki/issues/456)).
- **가져오기의 검토 결과:** `anc import_items`가 파일의 검토 가운데 몇 건을 쓸 수 있고 몇 건이 왜 빠지는지 알려 줍니다. 사람이 `--with-reviews`로 검토까지 가져오면 확인 전인 기존 행에도 붙습니다 ([#446](https://github.com/ko-itbuddy/anchorwiki/issues/446)).
- **위키 목록:** 기본 위키를 `anc peers remove`로 빼면 기본 설정도 지워지고, 목록의 위키는 어느 폴더에서 물어도 같은 이름으로 나옵니다 ([#460](https://github.com/ko-itbuddy/anchorwiki/issues/460)).
- **세 운영체제에서 한 위키 쓰기:** Windows, macOS, Linux에서 함께 쓰는 위키가 파일 이름 때문에 문서를 빠뜨리거나 갱신을 멈추지 않습니다. 이 컴퓨터에 둘 수 없는 이름은 까닭을 알려 줍니다 ([#398](https://github.com/ko-itbuddy/anchorwiki/issues/398), [#400](https://github.com/ko-itbuddy/anchorwiki/issues/400)).
- **Windows:** `anc` 명령 여러 개를 함께 실행해도 서로 기다리지 않습니다 ([#402](https://github.com/ko-itbuddy/anchorwiki/issues/402)). `uv`가 받아 둔 Python만 있어도 `anc`가 찾고, `uv`와 `py` 없이 `python`만 있어도 플러그인의 보호 장치가 실행됩니다.
- **작업 일지:** 번호 없는 줄이 섞여 있어도 `anc log add`와 `anc log learn`이 `^ is taken`으로 멈추지 않습니다 ([#382](https://github.com/ko-itbuddy/anchorwiki/issues/382)).
- **교훈 찾기:** 한 글자 낱말이 섞여도 맞는 교훈을 찾습니다. 교훈이 들어 있다고 적힌 스킬을 AI 도구가 읽는 곳에서 찾지 못하면 `anc check`가 알려 줍니다 ([#401](https://github.com/ko-itbuddy/anchorwiki/issues/401)).
- **비교하지 못한 교훈 파일:** 교훈 파일이 있는 clone이 등록돼 있지 않거나 없어져 비교하지 못하면, 맞는 교훈이 없을 때도 알려 주고 등록하는 명령을 보여 줍니다 ([#444](https://github.com/ko-itbuddy/anchorwiki/issues/444)).
- **일지 팩을 위키에 더하려 할 때:** 업무 일지는 따로 있는 위키라고 알려 주고, 일지에 적는 명령을 보여 줍니다 ([#463](https://github.com/ko-itbuddy/anchorwiki/issues/463)).
- **표와 API 가져오기:** `anc import_items`가 지도와 같은 ID를 써서 같은 표나 API가 둘로 생기지 않습니다 ([#384](https://github.com/ko-itbuddy/anchorwiki/issues/384)). 큰 파일의 정의도 읽고, 못 읽으면 실제 까닭을 알려 줍니다 ([#389](https://github.com/ko-itbuddy/anchorwiki/issues/389)).
- **값이 비는 경우:** 더 많은 ORM, 직접 조립한 SQL, REST 주소, dbt 모델, 이름을 바꾼 표에서 찾고, 되돌리기 폴더와 `V<버전>__` 파일의 순서를 바로 읽습니다 ([#307](https://github.com/ko-itbuddy/anchorwiki/issues/307)).
- **답:** 색인에 없는 이름을 바꾸기 전에 물으면 관계없는 결과 대신 없다고 말합니다 ([#347](https://github.com/ko-itbuddy/anchorwiki/issues/347)). 빠진 낱말 목록과 개수 안내의 어색한 문구를 고쳤고 ([#352](https://github.com/ko-itbuddy/anchorwiki/issues/352)), `--every-kb`의 허락 안내는 한 줄로 나옵니다 ([#346](https://github.com/ko-itbuddy/anchorwiki/issues/346)). Python docstring 요약은 다른 언어처럼 코드 주석으로 표시합니다 ([#247](https://github.com/ko-itbuddy/anchorwiki/issues/247)).
- **큰 파일과 원격 저장소:** `git-annex`가 남긴 자리표시 파일을 알아보고 `git annex get`을 안내합니다 ([#364](https://github.com/ko-itbuddy/anchorwiki/issues/364)). 사내 인증서나 사내 git 서버 때문에 `anc push_check`가 멈추면 할 일을 알려 줍니다 ([#363](https://github.com/ko-itbuddy/anchorwiki/issues/363)). 위키를 옮길 때 옛 소스의 시각이 없어 멈추던 것을 고쳤습니다 ([#366](https://github.com/ko-itbuddy/anchorwiki/issues/366)).
- **저장할 때의 값 가리기:** 요약, 주석, 제목, 삭제 기록에 들어간 값은 쓰기 전에 가린 뒤 저장하고, 이미 저장된 행은 다시 쓰지 않습니다.

### 문서

- [적을 때 바로 잇기](docs/guide/link-when-writing.md), [AI 도구 바로 열기](docs/guide/open-ai.md) 안내를 더했습니다.
- [저장소 연결 안내](docs/guide/connect-repositories.md#6-github-이슈와-pr-가져오기)에 GitHub 이슈와 PR을 가져오는 절을 더했습니다.
- [대용량 파일 가이드](docs/guide/large-files.md)에 Unity와 `git-annex`를 함께 쓸 때의 주의점을 더하고 ([#364](https://github.com/ko-itbuddy/anchorwiki/issues/364)), README의 용어와 교훈 설명을 고쳤습니다.
- 기여자에게: PR에서는 바꾼 것과 관련된 시험만 여덟 대에 나눠 돌리고, 실패하면 직접 돌릴 명령을 알려 줍니다. 시험은 주제별로 나눴고, 운영체제마다 다른 코드는 한 폴더에만 둘 수 있습니다 ([#398](https://github.com/ko-itbuddy/anchorwiki/issues/398), [#402](https://github.com/ko-itbuddy/anchorwiki/issues/402)).

### 0.9.0 in English

The storage format was tidied up, and a new item is taken only with a neighbour, everyday words and a question. When you turn it on, an AI repairs stale evidence by itself. Lessons of the work log are shown whole from their original, and a server can check a team wiki before a merge. There is a Windows installer, and AnchorWiki now reads Unity projects, GitHub issues and office documents.

#### Before you update

Do these in order.

1. **Update every computer that uses a wiki to 0.9.0 first.** A wiki made new by 0.9.0, or moved to the new format, does not open in 0.8.3 or earlier. 0.8.3 says `unknown codec adapter: 'sqldump-6'` and stops. Update every computer that uses the wiki to 0.9.0 before anyone moves it to `sqldump-6`.
2. **Fix your own scripts.** A script that opens the database (`kb.db`) and a `SELECT` of `--global-sql` that read `settings_json`, `attrs_json`, `locator_json` or `anchor_json` fail, in wikis that were not moved as well. `anc log init --kb <folder>` no longer changes the default log, so a script that relied on that adds `--as-default`. For a script that calls `anc`, read the entries on refused new items, the exit code and old logs under "Changed".
3. **Update the program.** After `anc self update`, run `anc self plugins` once in a terminal. The update of 0.8.3 does not bring the plugins of your AI tools along ([#410](https://github.com/ko-itbuddy/anchorwiki/issues/410)). If you fetched parser packages with `anc install parsers`, run `anc install parsers --yes` again. Update every copy of AnchorWiki on a computer (clone, plugin) together: with a private wiki of the new format on your list, 0.8.3 stops registering, updating and checking in a public wiki.
4. **Your wikis do not have to be moved.** 0.9.0 reads and writes a wiki of 0.8.x as it is, and 0.8.3 still reads it. The first time the new version builds a database again it keeps the passage texts this computer already had, and `anc build` reads what is still missing from the originals. A computer that runs 0.8.3 and the new version in turn on a wiki that was not moved has to run `anc build` once after each switch before `anc check` passes; questions work either way.
5. **To move to the new format,** let everyone update, then one person runs `anc migrate --format --kb <wiki folder>`, commits `kb.toml` and `dumps/`, and pushes. This one command moves a wiki of `sqldump-2` up to `sqldump-5` and ends with the search database built. A wiki of 0.2.0 to 0.5.0 opens only after the move; run `anc update` once after it. The old files stay in `.state/backup/` of the wiki; delete that folder when all is well ([#369](https://github.com/ko-itbuddy/anchorwiki/issues/369)). To move the wikis on your list in one go, look first with `anc migrate --format --all` and add `--apply`. Each wiki gets a backup, the move, a new search database and a check, in this order, and one that fails is put back as it was. A wiki with changes that are not committed does not move. A wiki that others may share (it has a remote, its `kb.toml` says `team`, or git does not keep it) moves only when you name it with `--also <name>`. Nothing is committed or pushed. To go back, look first with `anc migrate --back --kb <wiki folder>` and add `--apply`. What was written after the move is not in the backup, so when there is such a thing the command stops and says so.

A `policy-docs` wiki reads files such as `.docx` or `.xlsx` in a registered folder from the next `anc update`. From 0.5.0 or earlier, read the [update guide](docs/guide/en/update.md#from-050-to-080) first.

#### Changed

- **Storage format `sqldump-6`:** a new wiki is made in it. Every further value of items, evidence, passages and deletions stands in a named column or table of its own instead of a JSON column, so `dumps/` holds more files, by type. Large tables are split into parts, and each row carries a digest of its details so that git stops a merge that would mix two rows ([#369](https://github.com/ko-itbuddy/anchorwiki/issues/369)). Because detail tables and per-row digests are written separately, `dumps/` is larger than in earlier formats. The check looks through every file of rows in the git history.
- **Copies of an older database:** when the new version replaces an older database, it keeps a copy only if something stands in that database alone. `anc check` names number and size when there are more than three copies.
- **A new item that would not be linked is not taken:** when you write a new item with `anc record node`, give a neighbour (`--to`, `--from`, or why there is none with `--alone`), the words people use (`--say`) and a question that must find it (`--ask`). If one is missing you are told what to add and it ends with 2; if another item answers the question first it ends with 6; nothing is stored. 7 means it was stored, but the words have to pass a review before the item comes first. Items that exist, gap fills of the map, lines read from documents and items taken by `anc import_items` are stored as before, and `anc check` counts what is not linked. A pack says `looked_up_by_fields = true` for a type of records that are only looked up by id or condition; it is then not asked for and not counted ([#422](https://github.com/ko-itbuddy/anchorwiki/issues/422)).
- **Exit code for missing packages:** 3 instead of 4. 4 now means only that a person has to do something first ([#343](https://github.com/ko-itbuddy/anchorwiki/issues/343)). `--help` works without the packages ([#344](https://github.com/ko-itbuddy/anchorwiki/issues/344)).
- **How lessons are shown:** `anc log lessons` no longer summarises. It reads each lesson that fits from its original and shows it with file, line and id: by default 12, up to 6,000 characters together. The first line counts what fits and what is shown. `--all` shows the rest, `--id` one, `--never-shown` those not shown for 90 days ([#401](https://github.com/ko-itbuddy/anchorwiki/issues/401)).
- **A lesson of a registered project stands in its file alone:** a new lesson is written into the registered file. At registration, one yes takes the copies out of the log and moves what stood only there into the file. A done or decision over 300 letters gets a note ([#401](https://github.com/ko-itbuddy/anchorwiki/issues/401)).
- **A yes for each log:** the yes to the remotes around a work log is kept for each log. Only `--as-default` of `anc log init` moves the default log, and its question names the old and the new one ([#464](https://github.com/ko-itbuddy/anchorwiki/issues/464)).
- **A lesson of the user is given up only in the user's words:** when an AI says with `anc log learn --corrects` that a lesson of the user in a registered file is wrong, the lesson holds until the line is written with what the user said (`--said`), and the new line stands beside it as a proposal.
- **One lesson for one thing:** when a line of a day and a lesson of a registered file say the same, the yes of a person takes exact copies out of the log and moves what stood only there into the file. A line that says more is shown beside the other; until then both are shown and counted.
- **What a look-up of lessons loads:** `anc log lessons` loads only what it needs. What only the other verbs of the log use, and the web client, are loaded where they are used ([#443](https://github.com/ko-itbuddy/anchorwiki/issues/443)).
- **First reading of an old log without ids:** with two files or more, or five lines or more, `anc log index` changes nothing, says how many files and lines would change and ends with 4. `anc log index --write-ids` writes the ids at the end of the lines ([#383](https://github.com/ko-itbuddy/anchorwiki/issues/383)).
- **Folders that are not taken as a source:** `anc add_source`, `anc log files add` and `anc log repos add` refuse a folder for temporary files, and one where Claude Code, Codex, Gemini CLI or Antigravity keeps conversations or a working copy, and name the folder to use instead. `anc check` names sources that lie in such a place already, with the command that moves them, and changes nothing ([#445](https://github.com/ko-itbuddy/anchorwiki/issues/445)).
- **The same files are read by one source only:** `anc add_source` refuses a source that reads files which another source of the wiki reads already, and names that source. A wiki that has such doubles is warned by `anc check`; nothing is removed by itself. `anc add_source <name> --remove --kb <wiki>` shows what would go, and with `--apply` takes it out ([#457](https://github.com/ko-itbuddy/anchorwiki/issues/457)).
- **The old folder of a moved wiki:** `anc move_wiki --apply` leaves a mark in it. A command that would change the old folder names the new place and stops; one that reads names it first. `anc move_wiki --kb <old folder> --use-again` takes the mark away ([#448](https://github.com/ko-itbuddy/anchorwiki/issues/448)).
- **Looking for changes on GitHub:** a GitHub source registered with a branch is asked through the GitHub API first. If `gh` is logged in, its token is sent to `api.github.com`. Without an answer `git ls-remote` is used as before ([#385](https://github.com/ko-itbuddy/anchorwiki/issues/385)).
- **Memory:** opening and asking a large wiki needs less of it ([#332](https://github.com/ko-itbuddy/anchorwiki/issues/332)).
- **After updates of the program:** from now on parser packages are not fetched again when only the version of AnchorWiki changed ([#330](https://github.com/ko-itbuddy/anchorwiki/issues/330)).
- **Release archive:** documents that only maintainers read are left out of the installed archive.

#### Added

- **An AI repairs stale evidence by itself (off by default):** for a wiki where it is on, after `anc update`, when evidence is stale because an original changed, gaps of the map can be filled or words wait for everyday words, Claude Code is started once to repair them. A person turns it on in a terminal with `anc update --repair-auto on --repair claude --kb <wiki>`, and off with `off`. For one time only: `anc update --repair claude --kb <wiki>`. That Claude reads the wiki and the source folders registered on this computer, and uses your account. It is told not to delete items and not to confirm its own repairs. Codex cannot do this yet ([#447](https://github.com/ko-itbuddy/anchorwiki/issues/447)).
- **Searching to the end before saying "none":** `anc search_originals --kb <wiki> "<name or value>"` searches all registered originals and says where it stands (where an item of the wiki points and where none does), what was read and what could not be read. It says there is none only when every original was read and words known to be there were found too. When something could not be read it ends with 3. Ask your AI "is there none at all?" and it runs this command first ([#303](https://github.com/ko-itbuddy/anchorwiki/issues/303)).
- **From a design screen to tables:** `anc ddl --kb <wiki> --touched-by <screen>` shows one path from the code that draws the screen to the APIs and tables. `anc map` compares the address under which the app registers a screen part by part, including parts such as `:id` or `{id}`, and compares the words on buttons that send nothing. A file that only opens a screen is not taken as its code ([#113](https://github.com/ko-itbuddy/anchorwiki/issues/113)).
- **All waiting approvals in one place:** `anc trust` alone reads each folder that waits for your yes and asks one at a time. No answer there accepts all. On the numbered screen for several folders (`anc trust --kb <folder> --also <folder>`) `all` accepts everything that is shown, instead of the numbers. An answer that cannot be read, for example one typed with a Korean input method on, is asked again. In a session of an AI tool it only shows; `anc doctor` says what waits ([#451](https://github.com/ko-itbuddy/anchorwiki/issues/451)).
- **Removing text that left its original:** `anc clear_old_text --source <source> --kb <wiki>` shows where text that its original no longer holds is still kept by AnchorWiki on this computer; with `--apply` it removes it and reads every place again. It ends with 1 when something is left. Git history and copies on other computers are not removed. Run it before `anc update`: an update takes the old passages out, and then the words to look for in files are not known any more. Backups from before a move and recovery copies of the database are deleted only with `--backups-too`, after a person at a terminal is asked. `anc delete --purge` names the backups that may still hold the text, with date and size, and deletes none; `anc cache purge` empties the cache files of 0.8.3 too ([#455](https://github.com/ko-itbuddy/anchorwiki/issues/455)).
- **Registering files of lessons:** a `lessons.md` or `2026-12.md` you already keep is registered with the work log and read where it lies. Run `anc log files add <file or folder> --project <name>` in a terminal and answer `y`. Only a private log takes one. `anc log lessons --clusters` shows files and projects with three lessons or more ([#401](https://github.com/ko-itbuddy/anchorwiki/issues/401), [#392](https://github.com/ko-itbuddy/anchorwiki/issues/392)). You may edit a registered file by hand at any time: `anc check` and `anc log files list` say that it has changed, and `anc log index` reads it again. When you removed a lesson or worded it anew, `index` prints the command that takes its old row out, and `check` ends with 1 until then.
- **A log apart for a folder:** what is done below a folder set with `anc log apart add` stays in a log of its own. No other log takes anything from there, and nothing of it is seen elsewhere. Taking it back asks a person at a terminal.
- **Open a tool in the folder of AnchorWiki:** `anc claude`, `anc codex` and `anc agy` open the tool in `~/anchorwiki`. Name a wiki and the session is told which one is meant; instructions and settings in the folder of that wiki are not those of the session. Claude Code also loads the skills and guards of AnchorWiki; Codex and Antigravity need the plugin. `anc clone <address>` gets a team wiki and puts it on your list. Whether to trust it is still yours to decide ([#281](https://github.com/ko-itbuddy/anchorwiki/issues/281)).
- **Checking a team wiki before a merge:** `anc init --ci github --kb <folder>` (or `--ci gitlab`) writes the file for the server. `anc check --as-merged` names the file and line of what does not fit. After a merge `anc update` puts the lines of the SQL files back in order ([#287](https://github.com/ko-itbuddy/anchorwiki/issues/287)).
- **Pull and commit by itself (off by default):** `anc fetch --auto-pull on --kb <folder>` takes new commits of a team wiki before reading it, when that needs no merge and only the SQL files of `dumps/` and the kept questions changed. When new rows need a further approval it says so and ends with 4 ([#288](https://github.com/ko-itbuddy/anchorwiki/issues/288)). `anc auto_commit on --repo <repository> --folder <folder>` commits the documents of a chosen folder locally during `anc update` ([#276](https://github.com/ko-itbuddy/anchorwiki/issues/276)). A person turns both on in a terminal.
- **GitHub issues and projects:** a new pack `github-projects` and `anc connect github` bring in issues, pull requests, milestones, discussions and Projects items. It needs a `gh` login or `GITHUB_TOKEN`. Only `github.com` and the server named in `GH_HOST` are asked ([#361](https://github.com/ko-itbuddy/anchorwiki/issues/361)).
- **Unity projects:** `anc map` reads calls and inheritance in C#, and the scripts and assets wired into scenes and prefabs. `anc install csharp` gets the C# language server, which needs .NET 10 ([#353](https://github.com/ko-itbuddy/anchorwiki/issues/353)).
- **HTML forms:** `anc map` reads `<form action>` requests of HTML, Vue templates and Blade. An address known only when the code runs is left as a gap ([#305](https://github.com/ko-itbuddy/anchorwiki/issues/305)).
- **Office documents and subtitles:** the `policy-docs` pack reads `.hwpx`, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.tsv`, `.srt` and `.vtt`. A damaged file is named and the rest is read. `.pdf` needs the Python package `pypdf`, which is not installed with AnchorWiki. An old `.hwp` has to be saved as `.hwpx` or `.pdf` ([#409](https://github.com/ko-itbuddy/anchorwiki/issues/409)).
- **Review and check:** `anc review batch --file <file>` records many verdicts at once, `anc review siblings --row-key <key>` lists rows made the same way, and `anc review next` takes `--count` and `--with-evidence` ([#304](https://github.com/ko-itbuddy/anchorwiki/issues/304), [#349](https://github.com/ko-itbuddy/anchorwiki/issues/349)). After `anc check --save-baseline <file>`, `--baseline <file>` fails only on new problems; `--hygiene` lists orphan items and doubled evidence places ([#304](https://github.com/ko-itbuddy/anchorwiki/issues/304)).
- **What to look at after an update:** when the original of a fact changed or is gone, `anc update` ends with up to 3 of them, each with the old text, the new text and the command to look at it, and names the command that shows all when there are more ([#461](https://github.com/ko-itbuddy/anchorwiki/issues/461)).
- **Relations in an answer:** with `--json`, `anc query --relations` gives the kind, direction, other item and evidence place of the relations of every item. Files left out are told apart as not committed and not pushed, and only those the source reads are counted ([#458](https://github.com/ko-itbuddy/anchorwiki/issues/458)).
- **Windows installer:** install in PowerShell with `irm https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.ps1 | iex`, update with `anc self update` ([#338](https://github.com/ko-itbuddy/anchorwiki/issues/338), [#410](https://github.com/ko-itbuddy/anchorwiki/issues/410)).
- **Plugins in step:** `anc self plugins` brings the plugins of your AI tools to this version. When a new plugin cannot be added to Codex or Antigravity, the old one is put back. At the start of a session you are told of a version that differs or of news; this notice uses no network ([#410](https://github.com/ko-itbuddy/anchorwiki/issues/410), [#415](https://github.com/ko-itbuddy/anchorwiki/issues/415)).
- **Further commands:** `anc check --offline` and `anc eval --offline` work without reading git sources ([#368](https://github.com/ko-itbuddy/anchorwiki/issues/368)). `anc doctor --no-lsp` skips the language servers ([#350](https://github.com/ko-itbuddy/anchorwiki/issues/350)). `anc own_reader add|list|remove` names sources that your own program reads ([#351](https://github.com/ko-itbuddy/anchorwiki/issues/351)). `anc move_wiki --with-pack` takes your own pack along ([#345](https://github.com/ko-itbuddy/anchorwiki/issues/345)).

#### Repaired

- **Making a first wiki:** when an approval is needed, `anc init` says so at once, and every command ends with 4 and one line, `anc trust --kb <full path>`. On an empty wiki `anc check` says in one line that there is nothing yet and what comes next. A wiki you have just fetched, whose database this computer has not built yet, is `NOT YET` with the command that builds it, not a failure ([#450](https://github.com/ko-itbuddy/anchorwiki/issues/450)).
- **A settings file shared with other tools:** `anc check` no longer fails when another tool adds settings to `.claude/settings.json` in the folder of a wiki. `anc add_source` and `anc update` count the files they did not read by ending, and an answer names the words of your question that stand nowhere in the wiki. A setting that turns the guard off (`disableAllHooks`, `allowManagedHooksOnly`) is named by `anc check` ([#454](https://github.com/ko-itbuddy/anchorwiki/issues/454)). `anc add_source` says apart which files nothing reads and which only the map reads.
- **First run:** `anc --version` answers at once without building an environment. A command that has to build one says so first, and the last line of `anc doctor` names what does not fit ([#456](https://github.com/ko-itbuddy/anchorwiki/issues/456)).
- **Reviews in an import:** `anc import_items` says how many reviews of the file can be taken and why the others cannot. When a person takes the reviews too with `--with-reviews`, an existing row that is not confirmed yet takes its review ([#446](https://github.com/ko-itbuddy/anchorwiki/issues/446)).
- **List of wikis:** `anc peers remove` of the default wiki also takes the default back, and a listed wiki is called by the same name from every folder ([#460](https://github.com/ko-itbuddy/anchorwiki/issues/460)).
- **One wiki on three systems:** a wiki shared between Windows, macOS and Linux no longer loses documents or stops updating because of a file name. A name that this computer cannot hold is told with the reason ([#398](https://github.com/ko-itbuddy/anchorwiki/issues/398), [#400](https://github.com/ko-itbuddy/anchorwiki/issues/400)).
- **Windows:** several `anc` commands no longer wait for each other ([#402](https://github.com/ko-itbuddy/anchorwiki/issues/402)). `anc` finds a Python fetched by `uv`, and the guards of a plugin run with `python` alone, without `uv` or `py`.
- **Work log:** lines without an id no longer stop `anc log add` and `anc log learn` with `^ is taken` ([#382](https://github.com/ko-itbuddy/anchorwiki/issues/382)).
- **Finding lessons:** a word of one letter no longer hides a lesson that fits. `anc check` names skills that are said to hold a lesson and were not found where an AI tool loads them ([#401](https://github.com/ko-itbuddy/anchorwiki/issues/401)).
- **Lesson files that could not be compared:** when the clone of a lesson file is not registered or is gone, you are told, also when no lesson fits, with the command that registers it ([#444](https://github.com/ko-itbuddy/anchorwiki/issues/444)).
- **Adding the work log pack to a wiki:** the message says that the log is a wiki of its own and gives the command that writes into it ([#463](https://github.com/ko-itbuddy/anchorwiki/issues/463)).
- **Importing tables and APIs:** `anc import_items` uses the same ids as the map, so a table or API is not stored twice ([#384](https://github.com/ko-itbuddy/anchorwiki/issues/384)). Definitions in large files are read, and a failure names the real reason ([#389](https://github.com/ko-itbuddy/anchorwiki/issues/389)).
- **Empty values:** found in more places (more ORMs, SQL built from variables, REST addresses, dbt models, renamed tables), and undo folders and `V<version>__` files are read in the right order ([#307](https://github.com/ko-itbuddy/anchorwiki/issues/307)).
- **Answers:** asked before a change about a name that is not indexed, the answer says so instead of showing unrelated results ([#347](https://github.com/ko-itbuddy/anchorwiki/issues/347)). Odd words in the list of missing words and in the count note are gone ([#352](https://github.com/ko-itbuddy/anchorwiki/issues/352)), the approval notice of `--every-kb` is one line ([#346](https://github.com/ko-itbuddy/anchorwiki/issues/346)), and Python docstring summaries are marked as code comments like those of other languages ([#247](https://github.com/ko-itbuddy/anchorwiki/issues/247)).
- **Large files and remotes:** a placeholder file of `git-annex` is recognised and `git annex get` is suggested ([#364](https://github.com/ko-itbuddy/anchorwiki/issues/364)). When `anc push_check` stops because of a company certificate or git server, it says what to do ([#363](https://github.com/ko-itbuddy/anchorwiki/issues/363)). Moving a wiki no longer stops over an old source without a time ([#366](https://github.com/ko-itbuddy/anchorwiki/issues/366)).
- **Masking values before writing:** values in summaries, comments, titles and deletion records are masked before a row is written, while rows stored already are left alone.

#### Docs

- New guides: [link while writing](docs/guide/en/link-when-writing.md), [open an AI tool](docs/guide/en/open-ai.md).
- The [connect repositories guide](docs/guide/en/connect-repositories.md#6-bring-in-github-issues-and-pull-requests) adds a section on bringing in GitHub issues and pull requests.
- The [large files guide](docs/guide/en/large-files.md) names what to watch with Unity and `git-annex` ([#364](https://github.com/ko-itbuddy/anchorwiki/issues/364)); wording about terms and lessons in the README was corrected.
- For contributors: a pull request runs only the tests that belong to the change, on eight computers, and names the command to run a red one. Tests are sorted by subject, and code that differs between systems has one folder ([#398](https://github.com/ko-itbuddy/anchorwiki/issues/398), [#402](https://github.com/ko-itbuddy/anchorwiki/issues/402)).

## 0.8.3

[English](#083-in-english)

0.8.2를 쓰면서 찾은 플러그인·설치 점검·작업 일지·`git-annex` 연동 고장을 고치고, 문서와 소개 페이지를 새로 정리했습니다. 위키의 형식은 그대로라서 옮기지 않아도 됩니다. macOS에서만 전체 검사(`tests/verify.py` 및 Apple Git)를 실행했습니다 (Linux·Windows 전체 검사는 이번 패치 버전에서 생략).

### 고친 것

- **플러그인 설치 점검과 업데이트 안내:** `examples/`가 없는 플러그인/배포판에서도 `anc doctor` 가드 점검이 정상 동작하고, 다른 AI 도구에 설치된 플러그인의 버전 불일치를 알립니다. `anc self`는 설치 폴더 경로와 플러그인 업데이트 방법을 출력하며, 비-클론 shim은 `UV_PROJECT_ENVIRONMENT`를 캐시 폴더로 격리합니다([#358](https://github.com/ko-itbuddy/anchorwiki/issues/358)).
- **상대 팩 경로 및 `anc doctor --kb`:** `anc doctor`가 KB 폴더 기준 상대 팩 경로를 찾고, `--kb <dir>` 옵션으로 특정 KB만 점검할 수 있습니다([#359](https://github.com/ko-itbuddy/anchorwiki/issues/359)).
- **파서 목록, 옵션 오류, 미초기화 일지 안내:** `anc list`가 캐시된 파서(`parsers-<hash>`)를 인식하고 플러그인 모드에서 `anc install parsers --yes`를 안내합니다. `anc answer --max-bytes`의 오류 문구를 하한(3,000바이트)과 `--format json` 조합으로 분리했고, 미초기화 `anc log` 읽기 명령이 불필요한 AI 터미널 차단 문구를 띄우지 않게 고쳤습니다([#360](https://github.com/ko-itbuddy/anchorwiki/issues/360)).
- **플러그인 명령 안내 통일:** 플러그인/복사본 모드에서 `uv run scripts/...`·`answer.py --place` 대신 `anc ...` 명령을 안내합니다([#339](https://github.com/ko-itbuddy/anchorwiki/issues/339)).
- **비로그인 셸 `uv` 탐색:** `scripts/anc`, shim, `install.sh`에서 `$HOME/.local/bin`과 `$HOME/.cargo/bin`의 `uv`를 찾도록 폴백을 추가했습니다([#340](https://github.com/ko-itbuddy/anchorwiki/issues/340)).
- **작업 일지 `repos`·`lessons` 개선:** `anc log repos`를 인자 없이 실행하면 목록을 보여 주고, 미등록 저장소 안내에 등록 명령을 함께 표시합니다. `--files`로 일치하는 교훈이 없으면 파일명 기준 폴백을 시도하고, 교훈 요약에서 중복되는 `when` 문구를 빼도록 고쳤습니다([#341](https://github.com/ko-itbuddy/anchorwiki/issues/341)).
- **작업 일지 `ask` 출력 정리:** 질문 없는 `anc log ask` 제목의 끝 `: `와 하단 버전 줄을 없앴습니다. 결과가 0건일 때 없는 `--project`를 물었으면 기록된 프로젝트 목록을, `--type`을 생략했으면 일치하는 `--type lesson` 건수를 알립니다([#348](https://github.com/ko-itbuddy/anchorwiki/issues/348)).
- **작업 일지 저장소 자동 동기화:** `anc log index`·`learn`·`confirm`·`collect --write` 직후 `kb.db`를 자동으로 맞춰 `anc check`의 `C4_store_fresh`가 바로 통과합니다([#365](https://github.com/ko-itbuddy/anchorwiki/issues/365)).
- **`git-annex` 임시 worktree 신뢰 해시 변동:** 임시 worktree 생성 시 `filter.annex.*`를 비활성화해 `.git` 포인터가 심볼릭 링크로 바뀌거나 `trusted-folders.txt` SHA-256이 매 실행마다 달라지던 문제를 고쳤습니다([#367](https://github.com/ko-itbuddy/anchorwiki/issues/367)).

### 문서

- 6개 언어 README와 GitHub Pages 소개 페이지를 플러그인 우선 설치와 `anc log` 자가 발전 루프 중심으로 개편하고, 모바일 화면을 정리했습니다.
- [회사 보안 가이드](docs/guide/company-security.md), [대용량 파일 가이드](docs/guide/large-files.md), [영문 작업 일지 가이드](docs/guide/en/work-log.md)를 추가했습니다.

### 0.8.3 in English

This version repairs plugin, doctor, work log, and `git-annex` issues found while 0.8.2 was used, and refreshes the READMEs and docs site. The format of a wiki is unchanged, so nothing has to be moved. Full verification (`tests/verify.py` and Apple Git) was run on macOS only (Linux and Windows full runs were skipped for this patch release).

#### Repaired

- **Plugin doctor and update guidance:** `anc doctor`'s guard probe works without `examples/` and reports installed AI plugin version drift. `anc self` prints its installation folder and plugin update guidance, and non-clone shims isolate `UV_PROJECT_ENVIRONMENT` in the cache folder ([#358](https://github.com/ko-itbuddy/anchorwiki/issues/358)).
- **Relative pack paths and `anc doctor --kb`:** `anc doctor` resolves relative pack paths against the KB folder and supports checking a single KB with `--kb <dir>` ([#359](https://github.com/ko-itbuddy/anchorwiki/issues/359)).
- **Parser list, option errors, and uninitialized log reads:** `anc list` detects cached parser packages (`parsers-<hash>`) and points plugin users to `anc install parsers --yes`. `anc answer --max-bytes` now separates the 3,000-byte minimum error from the `--format json` error, and reading an uninitialized `anc log` no longer prints the AI-terminal blocking notice ([#360](https://github.com/ko-itbuddy/anchorwiki/issues/360)).
- **Plugin command hints:** plugin and copy installs rewrite `uv run scripts/...` and `answer.py --place` hints to `anc ...` ([#339](https://github.com/ko-itbuddy/anchorwiki/issues/339)).
- **Non-login shell `uv` lookup:** `scripts/anc`, the `anc` shim, and `install.sh` now fall back to `$HOME/.local/bin` and `$HOME/.cargo/bin` ([#340](https://github.com/ko-itbuddy/anchorwiki/issues/340)).
- **Work log `repos` and `lessons`:** `anc log repos` defaults to `list`, unregistered-repo hints include the registration command, `--files` falls back to filename stems when no exact path matches, and lesson summaries omit redundant `when` text already inside the summary ([#341](https://github.com/ko-itbuddy/anchorwiki/issues/341)).
- **Work log `ask` output:** omits the trailing `: ` when no question text is given and drops the trailing version line. Empty results list recorded projects for an unknown `--project` and report matching `--type lesson` counts when `--type` is omitted ([#348](https://github.com/ko-itbuddy/anchorwiki/issues/348)).
- **Work log store sync:** `anc log index`, `learn`, `confirm`, and `collect --write` keep `kb.db` synced so `C4_store_fresh` passes immediately ([#365](https://github.com/ko-itbuddy/anchorwiki/issues/365)).
- **`git-annex` snapshot worktree trust hash:** disables `filter.annex.*` in git commands so snapshot worktrees do not turn `.git` into a symlink and change the `trusted-folders.txt` SHA-256 on every run ([#367](https://github.com/ko-itbuddy/anchorwiki/issues/367)).

#### Docs

- Redesigned all six READMEs and the GitHub Pages showcase around plugin-first setup and the self-improving `anc log` loop, with mobile layout fixes.
- Added [company security guide](docs/guide/en/company-security.md), [large files guide](docs/guide/en/large-files.md), and [English work log guide](docs/guide/en/work-log.md).

## 0.8.2

[English](#082-in-english)

0.8.1을 쓰면서 찾은 고장을 고쳤습니다. 위키의 형식은 그대로라서 옮기지 않아도 됩니다. 0.5.0에서 올린다면 [0.8.0의 안내](docs/guide/update.md#050에서-080으로)를 따르세요.

### 고친 것

- **설치 점검(`anc doctor`):** 위키 폴더 안에 둔 상대 팩 경로(`pack = "pack"`)를 `anc doctor`가 찾지 못하던 문제를 고쳤습니다([#331](https://github.com/ko-itbuddy/anchorwiki/issues/331)).
- **플러그인 `anc doctor`:** 플러그인에서 `anc doctor`를 실행할 때 설치된 패키지 환경을 쓰도록 고쳐, 패키지가 있는데도 누락 오류(종료코드 4)로 멈추던 문제를 없앴습니다. 플러그인 모드에서 패키지가 없을 때도 `anc install parsers --yes`를 안내합니다([#333](https://github.com/ko-itbuddy/anchorwiki/issues/333)).
- **작업 일지 기간 조회:** `anc log ask --when 7d`(또는 `2w`, `3m`, `1y`)가 정확히 그 하루만 찾던 문제를 고쳐, 그날부터 오늘까지의 범위로 찾습니다([#334](https://github.com/ko-itbuddy/anchorwiki/issues/334)).
- **짧은 답 옵션 검사:** `anc answer --max-bytes`에 허용 범위(3,000바이트) 미만의 값이나 `--format json` 조합을 넣으면 위키를 열기 전에 바로 종료코드 2로 멈춥니다([#335](https://github.com/ko-itbuddy/anchorwiki/issues/335)).
- **문서:** `README.md`에 회사 네트워크용 `anc install parsers --yes --system-certificates` 안내와 [작업 일지 안내](docs/work-log.md) 링크를 더하고, 6개 언어 README의 「개발 중인 0.8.0」 표현을 정리했습니다([#336](https://github.com/ko-itbuddy/anchorwiki/issues/336)).

### 0.8.2 in English

This version repairs what was found while 0.8.1 was used. The format of a wiki is the same, so nothing has to be moved. If you come from 0.5.0, follow [the guide for 0.8.0](docs/guide/en/update.md#from-050-to-080).

#### Repaired

- **Checking the installation (`anc doctor`):** repaired `anc doctor` not finding a relative pack path (`pack = "pack"`) placed inside the wiki folder ([#331](https://github.com/ko-itbuddy/anchorwiki/issues/331)).
- **Plugin `anc doctor`:** `anc doctor` in a plugin now uses the installed package environment instead of stopping with exit code 4 when packages are missing in bare system Python. In plugin mode the missing-packages message now points to `anc install parsers --yes` ([#333](https://github.com/ko-itbuddy/anchorwiki/issues/333)).
- **Work log date ranges:** `anc log ask --when 7d` (or `2w`, `3m`, `1y`) now filters from that day through today instead of matching only that single past day ([#334](https://github.com/ko-itbuddy/anchorwiki/issues/334)).
- **Short answer option checks:** `anc answer --max-bytes` below 3,000 bytes or combined with `--format json` now exits with code 2 before loading the wiki ([#335](https://github.com/ko-itbuddy/anchorwiki/issues/335)).
- **Docs:** added `anc install parsers --yes --system-certificates` guidance and the [work log guide](docs/work-log.md) link to `README.md`, and updated "0.8.0, still in development" wording across all six README files ([#336](https://github.com/ko-itbuddy/anchorwiki/issues/336)).

## 0.8.1

[English](#081-in-english)

0.8.0을 쓰면서 찾은 고장을 고쳤습니다. 위키의 형식은 그대로라서 옮기지 않아도 됩니다. 0.5.0에서 올린다면 [0.8.0의 안내](docs/guide/update.md#050에서-080으로)를 따르세요.

플러그인으로 쓴다면 업데이트한 뒤 `anc install parsers --yes`를 한 번 실행하세요. 문서와 코드를 읽는 패키지를 버전마다 따로 받습니다.

### 고친 것

- **회사 네트워크:** 보안 프로그램이 인터넷 통신을 검사하는 곳에서 패키지를 받지 못하면, 무엇을 실행해야 하는지 알려 줍니다. `anc install parsers --yes --system-certificates`를 한 번 실행하면 이 컴퓨터가 믿는 인증서로 받습니다([#319](https://github.com/ko-itbuddy/anchorwiki/issues/319)).
- **위키 검사:** 프로그램 폴더의 파일을 고쳐 두어도 다른 폴더에 있는 위키의 `check.py`가 실패하지 않습니다([#314](https://github.com/ko-itbuddy/anchorwiki/issues/314)).
- **값에 대한 질문:** Python 저장소에 `conda-meta` 폴더가 있으면 최대 15분 기다리던 문제를 고쳤습니다. 이제 1분쯤에서 멈추고 읽지 못한 이유를 알려 줍니다([#309](https://github.com/ko-itbuddy/anchorwiki/issues/309)).
- **지도:** 파일 이름이 없는 id가 있어도 `map.py`가 멈추지 않고, 건너뛴 id를 알려 줍니다([#316](https://github.com/ko-itbuddy/anchorwiki/issues/316)).
- **설치 점검:** Java, Node, PHP가 오래됐으면 `anc doctor`가 새 버전을 설치하라고 알려 줍니다. 공개한 뒤 지워지는 브랜치에 있는 clone이면 `main`으로 옮기는 명령을 보여 줍니다([#315](https://github.com/ko-itbuddy/anchorwiki/issues/315), [#317](https://github.com/ko-itbuddy/anchorwiki/issues/317)).
- **옛 위키 옮기기:** 이름 때문에 열지 않은 파일이 있으면 `migrate.py`가 원본이 없는 글과 나누어 보여 주고, 할 일을 알려 줍니다([#323](https://github.com/ko-itbuddy/anchorwiki/issues/323)).

### 나아진 점

- **속도:** 질문 하나에 드는 시간이 0.8.0보다 3분의 1쯤 줄었습니다. 항목이 1,000개인 시험용 위키에서 Mac으로 재니 1.04초에서 0.70초가 됐습니다([#322](https://github.com/ko-itbuddy/anchorwiki/issues/322)).
- **직접 만든 프로그램으로 읽는 소스:** 팩이 읽지 못하는 언어의 코드를 직접 만든 프로그램으로 읽는다면 `kb.toml`의 `[own_reader]`에 적으세요. `check.py`가 그 소스를 실패로 치지 않습니다([#321](https://github.com/ko-itbuddy/anchorwiki/issues/321)).
- **직접 만든 스크립트:** 0.5.0의 Python 코드를 불러 쓰던 스크립트를 고치는 방법과 써도 되는 함수를 [업데이트 안내](docs/guide/update.md#직접-만든-스크립트)에 적었습니다([#320](https://github.com/ko-itbuddy/anchorwiki/issues/320)).

### 알아 둘 점

- `[own_reader]`에 적은 소스는 질문의 답에서 「아직 읽지 않은 저장소」로 알려 주지 않습니다. AnchorWiki가 읽을 수 있는 파일이 거기에 있으면 `check.py`가 경고합니다.
- `anc install parsers`는 회사 패키지 서버를 쓰도록 설정한 컴퓨터에서도 `pypi.org`와 `files.pythonhosted.org`에서 받습니다.

### 0.8.1 in English

This version repairs what was found while 0.8.0 was used. The format of a wiki is the same, so nothing has to be moved. If you come from 0.5.0, follow [the guide for 0.8.0](docs/guide/en/update.md#from-050-to-080).

If you use the plugin, run `anc install parsers --yes` once after the update. The packages that read documents and code are fetched for each version.

#### Repaired

- **Company networks:** where a security program inspects internet traffic and the packages cannot be fetched, the program says what to run. Run `anc install parsers --yes --system-certificates` once, and they are fetched with the certificates that your computer trusts ([#319](https://github.com/ko-itbuddy/anchorwiki/issues/319)).
- **Checking a wiki:** `check.py` no longer fails for a wiki in another folder when files of the program folder were changed ([#314](https://github.com/ko-itbuddy/anchorwiki/issues/314)).
- **Questions about a value:** these waited up to 15 minutes when a Python repository held a folder `conda-meta`. They now stop after about a minute and say why the repository could not be read ([#309](https://github.com/ko-itbuddy/anchorwiki/issues/309)).
- **The map:** `map.py` no longer stops at an id that names no file, and says which ids it left out ([#316](https://github.com/ko-itbuddy/anchorwiki/issues/316)).
- **Checking the installation:** `anc doctor` says to install a newer Java, Node or PHP when the one here is too old. For a clone on a branch that is deleted once its version is published, it shows the commands that lead to `main` ([#315](https://github.com/ko-itbuddy/anchorwiki/issues/315), [#317](https://github.com/ko-itbuddy/anchorwiki/issues/317)).
- **Moving an old wiki:** `migrate.py` lists files that stay closed because of their names apart from texts without an original, and says what to do ([#323](https://github.com/ko-itbuddy/anchorwiki/issues/323)).

#### Better

- **Speed:** one question takes about a third less time than in 0.8.0. In a test wiki of 1,000 items on a Mac it went from 1.04 to 0.70 seconds ([#322](https://github.com/ko-itbuddy/anchorwiki/issues/322)).
- **Sources read by a program of your own:** when your own program reads code that no pack reads, name it below `[own_reader]` in `kb.toml`. `check.py` then no longer counts that source as a failure ([#321](https://github.com/ko-itbuddy/anchorwiki/issues/321)).
- **Scripts of your own:** [the update guide](docs/guide/en/update.md#scripts-of-your-own) says how to change a script that used the Python code of 0.5.0, and which functions a script may use ([#320](https://github.com/ko-itbuddy/anchorwiki/issues/320)).

#### Good to know

- An answer does not name a source below `[own_reader]` among the repositories that were not read yet. `check.py` warns when it holds files that AnchorWiki could read.
- `anc install parsers` fetches from `pypi.org` and `files.pythonhosted.org`, also when your computer is set to a package server of your company.

## 0.8.0

[English](#080-in-english)

0.6.0과 0.7.0은 내지 않았습니다. 그 버전에 넣으려던 것은 모두 0.8.0에 있습니다.

### 업데이트하기 전에

**0.5.0까지 만든 위키는 한 번 옮겨야 열립니다.** 위키를 함께 쓰는 사람이 모두 AnchorWiki를 올린 뒤, 한 사람이 위키마다 아래를 실행하고 커밋합니다. 옮기기 전에는 다른 명령이 `older format (sqldump-3)`이라고 알리고 종료코드 1로 멈춥니다. 자세한 순서는 [0.5.0에서 0.8.0으로](docs/guide/update.md#050에서-080으로)에 있습니다([#295](https://github.com/ko-itbuddy/anchorwiki/issues/295)).

```bash
uv run scripts/migrate.py --format --kb ../team-wiki/kb
uv run scripts/build.py --kb ../team-wiki/kb
uv run --extra map --extra ddl scripts/update.py --kb ../team-wiki/kb
```

- **옮기다 멈추면:** 원본에서 똑같이 다시 읽지 못한 글이 있다는 뜻이고, 바뀐 것은 없습니다. 원본을 제자리에 두고 다시 실행하거나 `--without-text-of <소스>`를 붙이세요. 전에 커밋한 글은 git 이력에 그대로 남습니다([#295](https://github.com/ko-itbuddy/anchorwiki/issues/295)).
- **한 컴퓨터에 두 버전을 두지 마세요:** 옮긴 위키를 0.5.0으로 열면 `unknown codec adapter: 'sqldump-5'`가 나옵니다. 내 목록에 옮긴 위키가 있으면 0.5.0은 다른 위키에도 소스를 등록하지 못합니다. clone과 플러그인을 함께 올리세요([#295](https://github.com/ko-itbuddy/anchorwiki/issues/295)).
- **플러그인으로 쓰거나 uv가 없으면:** 문서와 코드를 읽는 패키지를 `anc install parsers --yes`로 한 번 받으세요([#6](https://github.com/ko-itbuddy/anchorwiki/issues/6)).
- **PHP 코드를 읽는다면:** 언어 서버가 MIT 라이선스인 Phpactor로 바뀌었습니다. `anc uninstall php`로 옛 서버를 지우고 `anc install php --yes`로 새로 받으세요. PHP 8.2 이상과 확장 `mbstring`, `posix`, `tokenizer`가 있어야 합니다([#302](https://github.com/ko-itbuddy/anchorwiki/issues/302)).
- **Confluence, Jira, Figma에서 가져온 문서:** `connect.py`의 `sync`로 한 번씩 다시 가져오세요([#149](https://github.com/ko-itbuddy/anchorwiki/issues/149)).
- **개인정보가 든 문서:** 휴대전화 번호나 주민등록번호처럼 보이는 값이 있으면 이제 저장하지 않습니다. 저장해도 되는 문서는 메시지에 나온 네 줄을 `kb.toml`에 적으세요([#26](https://github.com/ko-itbuddy/anchorwiki/issues/26)).
- **AI가 하는 검토:** 통과시키려면 읽은 내용의 해시를 `--sha256`으로 함께 적어야 합니다. `review.py next`가 명령을 그대로 보여 줍니다([#291](https://github.com/ko-itbuddy/anchorwiki/issues/291)).
- **새로 적는 항목:** 등록한 소스를 근거로 대야 저장됩니다. 아직 어디에도 없는 내용은 git 폴더의 문서에 쓰고 커밋한 뒤 인용하세요. git 폴더에서는 커밋한 내용만 읽습니다([#258](https://github.com/ko-itbuddy/anchorwiki/issues/258)).

### 새로워진 점

- **지우면 어디가 깨지나:** 「이 함수 지우면 어디가 깨져?」라고 물으면 이어진 화면과 API를 몇 단계 떨어져 있든 따라가 보여 줍니다. 곳마다 이어진 길과 파일, 줄이 붙습니다([#300](https://github.com/ko-itbuddy/anchorwiki/issues/300)).
- **바꾸기 전에 볼 곳:** 「이 테이블 바꾸면 뭐 봐야 해?」라고 물으면 바로 이어진 코드, 규칙, 티켓을 모두 보여 줍니다. 한 단계 더 이어진 곳은 종류별로 셉니다([#190](https://github.com/ko-itbuddy/anchorwiki/issues/190)).
- **누가 만들고 읽고 고치고 지우나:** 테이블 이름으로 물으면 코드마다 한 줄씩 표로 나옵니다. 관계는 화살표로 방향을 보여 줍니다([#171](https://github.com/ko-itbuddy/anchorwiki/issues/171), [#167](https://github.com/ko-itbuddy/anchorwiki/issues/167)).
- **값이 비면 어떻게 되나:** `map.py --follow <테이블.열>`로 열을 지정하고 물으면, 그 값을 정하고 쓰는 SQL과 비었을 때 생기는 일을 코드 줄과 함께 답합니다. 빌 수 있는지도 판정하며, 하나라도 확인하지 못하면 「모름」입니다. 비는 경우를 찾지 못했다고 해도 증명은 아니라서, 데이터베이스에서 직접 확인할 조회를 함께 줍니다([#17](https://github.com/ko-itbuddy/anchorwiki/issues/17), [#18](https://github.com/ko-itbuddy/anchorwiki/issues/18)).
- **여러 위키에 한 번에 묻기:** `--every-kb`를 붙이면 내 목록의 위키 모두에 묻습니다. 답은 위키마다 따로 나옵니다([#198](https://github.com/ko-itbuddy/anchorwiki/issues/198)).
- **말로 위키 만들기:** 「위키 만들어 줘」라고 하면 AI가 저장소를 등록하고 테이블을 찾아 첫 답까지 이어 갑니다. 프로젝트마다 둘지 하나로 묶을지도 말로 고르고, 나중에 `move_wiki.py`로 옮길 수 있습니다([#109](https://github.com/ko-itbuddy/anchorwiki/issues/109), [#110](https://github.com/ko-itbuddy/anchorwiki/issues/110), [#197](https://github.com/ko-itbuddy/anchorwiki/issues/197)).
- **한 줄 설치:** Mac과 Linux에서 명령 한 줄로 설치하고 `anc self update`로 올립니다. 자동 업데이트는 직접 켤 때만 합니다([#220](https://github.com/ko-itbuddy/anchorwiki/issues/220)).
- **작업 일지:** `anc log`로 한 일, 결정, 미룬 일, 교훈을 적고 날짜와 프로젝트로 찾습니다. 일지는 비공개로 만들어지고, 지금 하는 일에 맞는 교훈도 찾아 줍니다([#13](https://github.com/ko-itbuddy/anchorwiki/issues/13), [#15](https://github.com/ko-itbuddy/anchorwiki/issues/15), [#16](https://github.com/ko-itbuddy/anchorwiki/issues/16), [#254](https://github.com/ko-itbuddy/anchorwiki/issues/254)).
- **문서의 규칙과 결정:** 가벼운 AI 모델이 문서를 한 번 읽고 규칙, 의무, 결정을 근거가 달린 미확인 항목으로 적습니다. 문단이 바뀐 문서만 다시 읽습니다([#258](https://github.com/ko-itbuddy/anchorwiki/issues/258)).
- **더 많은 서버:** Express, NestJS, FastAPI의 API와 MongoDB 컬렉션, Amazon SQS 메시지를 읽습니다. OWASP Noir를 설치해 두면 Gin, Rails, Flask, Fastify의 API도 미확인으로 넣습니다([#30](https://github.com/ko-itbuddy/anchorwiki/issues/30), [#31](https://github.com/ko-itbuddy/anchorwiki/issues/31), [#32](https://github.com/ko-itbuddy/anchorwiki/issues/32), [#235](https://github.com/ko-itbuddy/anchorwiki/issues/235)).
- **화면:** 버튼 글자와 제목으로 화면 파일을 찾습니다. React Native 앱의 화면 이동과, 컴포넌트를 쓰는 곳도 지도에 나옵니다([#111](https://github.com/ko-itbuddy/anchorwiki/issues/111), [#255](https://github.com/ko-itbuddy/anchorwiki/issues/255), [#216](https://github.com/ko-itbuddy/anchorwiki/issues/216)).
- **Figma 화면과 코드:** 저장된 사실 두 가지 이상이 서로만 맞으면 저절로 잇습니다. 나머지는 후보를 보여 주고 AI가 고른 뒤 다른 AI가 검토합니다([#113](https://github.com/ko-itbuddy/anchorwiki/issues/113)).
- **티켓과 문서의 연결:** Jira 티켓, Confluence 페이지, Figma 화면 사이의 링크를 관계로 저장합니다. 「이 티켓을 뭐가 막고 있어?」라고 물을 수 있고, 한 위키에 티켓, 화면, 정책, 코드를 함께 담습니다([#176](https://github.com/ko-itbuddy/anchorwiki/issues/176), [#189](https://github.com/ko-itbuddy/anchorwiki/issues/189), [#174](https://github.com/ko-itbuddy/anchorwiki/issues/174)).
- **일부만 바꾼 결정:** 새 결정이 옛 결정의 한 부분만 고쳤다고 적을 수 있고, 양쪽에서 모두 보입니다([#40](https://github.com/ko-itbuddy/anchorwiki/issues/40)).
- **운영 중인 코드인지:** 운영 브랜치와 끝난 서비스를 적어 두면, 아직 운영에 없는 코드와 끝난 서비스를 답에 표시합니다([#23](https://github.com/ko-itbuddy/anchorwiki/issues/23)).
- **submodule:** 따로 등록하면 바깥 저장소가 가리키는 커밋을 읽고, 바깥 코드가 부르는 함수까지 잇습니다. 전에 등록한 submodule도 이제 그렇게 읽습니다([#28](https://github.com/ko-itbuddy/anchorwiki/issues/28)).
- **옮겨 오기와 나누기:** `import_items.py`는 다른 도구의 지식 베이스를 파일 하나로 받아 미확인으로 넣습니다. `split.py`는 고른 항목을 사람이 읽고 고친 파일을 거쳐 새 위키로 나누며, 원본의 위치를 적은 값은 넘기지 않습니다([#20](https://github.com/ko-itbuddy/anchorwiki/issues/20), [#129](https://github.com/ko-itbuddy/anchorwiki/issues/129)).
- **충돌을 행마다 합치기:** Git이 병합을 멈추면 `migrate.py --merge`가 합치고, 양쪽이 다르게 고친 행만 어느 쪽인지 묻습니다([#25](https://github.com/ko-itbuddy/anchorwiki/issues/25)).
- **한꺼번에 적기:** `record.py many`가 파일의 여러 줄을 한 번에 저장합니다. 틀린 줄이 있으면 아무것도 적지 않고 줄 번호와 이유를 모두 알려 줍니다([#221](https://github.com/ko-itbuddy/anchorwiki/issues/221), [#301](https://github.com/ko-itbuddy/anchorwiki/issues/301)).
- **다른 프로그램과 함께:** `query.py --json`이 목록의 값과 다음 쪽을 JSON으로 줍니다. `anc doctor`는 skillshare, JAO, Ollama가 있는지 알려 줍니다([#138](https://github.com/ko-itbuddy/anchorwiki/issues/138)).

### 더 나아진 점

- **git에 올라가는 글이 줄었습니다:** 위키의 SQL 파일에 등록한 문서와 코드의 본문을 담지 않고, 각 컴퓨터가 원본에서 읽습니다. 짧은 요약과 이름, 위치는 그대로 들어갑니다. 큰 테이블은 여러 파일로 나눕니다([#295](https://github.com/ko-itbuddy/anchorwiki/issues/295), [#282](https://github.com/ko-itbuddy/anchorwiki/issues/282)).
- **짧은 답:** 가장 잘 맞는 5행을 발췌와 함께 먼저, 모두 20행까지 보여 줍니다. 나머지는 `--all-rows`로 봅니다([#136](https://github.com/ko-itbuddy/anchorwiki/issues/136)).
- **정확한 이름과 번호:** 이름이나 번호를 그대로 물으면 그것부터 답합니다. 없는 번호를 물었을 때 다른 번호의 글을 내지 않습니다([#139](https://github.com/ko-itbuddy/anchorwiki/issues/139), [#140](https://github.com/ko-itbuddy/anchorwiki/issues/140)).
- **함수의 매개변수와 타입:** 함수마다 저장해 답에 보여 줍니다. 이름이 같은 Java 메서드는 매개변수로 나눕니다([#273](https://github.com/ko-itbuddy/anchorwiki/issues/273), [#38](https://github.com/ko-itbuddy/anchorwiki/issues/38)).
- **코드 읽기:** 언어 서버와 문법 파서로 읽어, 주석이나 문자열에 적힌 코드를 API나 테이블 사용으로 세지 않습니다. Vue 언어 서버가 있으면 화면에서 쓰는 이름도 실제 정의로 잇습니다([#285](https://github.com/ko-itbuddy/anchorwiki/issues/285), [#273](https://github.com/ko-itbuddy/anchorwiki/issues/273)).
- **Spring과 데이터베이스:** 설정 파일에 적힌 API 경로, `@Scheduled` 작업, QueryDSL, 코드에만 이름이 있는 테이블을 읽습니다. `save` 없이 저장되는 곳도 찾고, 데이터베이스가 여러 개여도 구분합니다([#33](https://github.com/ko-itbuddy/anchorwiki/issues/33), [#29](https://github.com/ko-itbuddy/anchorwiki/issues/29), [#36](https://github.com/ko-itbuddy/anchorwiki/issues/36), [#35](https://github.com/ko-itbuddy/anchorwiki/issues/35), [#168](https://github.com/ko-itbuddy/anchorwiki/issues/168), [#43](https://github.com/ko-itbuddy/anchorwiki/issues/43)).
- **읽지 못한 것을 말합니다:** 읽지 못하는 라이브러리와 파일, 읽는 데 10초 넘게 걸린 파일의 이름을 알려 줍니다. 파일 하나 때문에 나머지가 멈추지 않습니다([#272](https://github.com/ko-itbuddy/anchorwiki/issues/272), [#77](https://github.com/ko-itbuddy/anchorwiki/issues/77), [#180](https://github.com/ko-itbuddy/anchorwiki/issues/180), [#186](https://github.com/ko-itbuddy/anchorwiki/issues/186), [#188](https://github.com/ko-itbuddy/anchorwiki/issues/188), [#219](https://github.com/ko-itbuddy/anchorwiki/issues/219)).
- **날짜로 찾기:** 문서의 문단도 위키에 넣은 날로 찾습니다. 전에 넣은 문단은 그 날짜가 「모름」이며 `--include-unknown`으로 함께 봅니다([#128](https://github.com/ko-itbuddy/anchorwiki/issues/128)).
- **바뀐 사실 다시 확인하기:** `review.py changed`가 옛 글과 새 글, 할 수 있는 일을 함께 보여 줍니다. `map.py --dry-run`은 지도에서 사라질 항목을 미리 보여 줍니다([#114](https://github.com/ko-itbuddy/anchorwiki/issues/114), [#24](https://github.com/ko-itbuddy/anchorwiki/issues/24)).
- **찾는 말 붙이기:** 항목을 저장할 때 키워드를 함께 붙입니다. 확실한 것은 프로그램이 정하고 나머지만 AI가 고릅니다. 계산으로 만든 묶음에는 일상어를 붙이지 않습니다. 검색이 읽지 않는 자리이기 때문입니다([#222](https://github.com/ko-itbuddy/anchorwiki/issues/222), [#252](https://github.com/ko-itbuddy/anchorwiki/issues/252), [#51](https://github.com/ko-itbuddy/anchorwiki/issues/51)).
- **자주 묻는 질문 확인:** `eval.py`가 근거로 나와야 할 문서가 몇 번째에 나오는지도 보여 줍니다. `--quick`이나 `--global`을 붙이면 그 검색을 채점합니다([#89](https://github.com/ko-itbuddy/anchorwiki/issues/89)).
- **사람이 답할 일이 줄었습니다:** AI가 적은 일지 줄은 다른 AI 세션이 확인할 수 있습니다. 내 위키가 이미 읽는 저장소는 `log.py repos add`가, 내 비공개 위키로 보내는 교훈은 `log.py share`가 묻지 않고 처리하며, AI도 두 명령을 시작할 수 있습니다([#280](https://github.com/ko-itbuddy/anchorwiki/issues/280)).
- **막혔을 때의 안내:** 필요한 패키지가 없거나 Java, Node가 낮거나 `kag.yaml`을 잘못 썼으면 무엇을 고칠지 알려 줍니다([#6](https://github.com/ko-itbuddy/anchorwiki/issues/6), [#283](https://github.com/ko-itbuddy/anchorwiki/issues/283), [#237](https://github.com/ko-itbuddy/anchorwiki/issues/237)).
- **더 엄격한 검사:** 저장, 검토, 도우미 AI의 권한에 대한 검사를 더 엄격하게 했습니다. 도구가 읽을 수 있는 함수는 AI가 직접 적지 못하고 먼저 돌릴 명령을 안내받습니다([#22](https://github.com/ko-itbuddy/anchorwiki/issues/22), [#70](https://github.com/ko-itbuddy/anchorwiki/issues/70), [#291](https://github.com/ko-itbuddy/anchorwiki/issues/291)).
- **느린 까닭 찾기:** 명령에 `--debug`를 붙이고 `show_times.py`로 어느 단계가 느렸는지 봅니다. 질문과 원문은 적지 않습니다([#143](https://github.com/ko-itbuddy/anchorwiki/issues/143)).
- **라이브러리 없이 보내는 브라우저 요청:** `XMLHttpRequest`, `sendBeacon`, `EventSource`와 JSX의 `<form action>`도 요청으로 읽습니다.
- **두 보호 장치의 판단이 같습니다:** 저장소의 보호 장치와 플러그인의 보호 장치가 명령을 같은 규칙으로 읽습니다. 어느 폴더에서든 같은 명령에 같은 답을 합니다.
- **키 파일을 이름으로 알아봅니다:** 이름으로 보아 키나 비밀번호가 든 파일은 어느 명령에서나 똑같이 열지 않고 그 이유를 알려 줍니다. 파일의 이름만 보므로, 평범한 이름의 파일에 적은 비밀번호는 알아보지 못합니다. 프로그램 코드는 이름에 그런 단어가 있어도 전처럼 인용할 수 있습니다.

### 고친 점

- **받은 내용이 사라지던 문제:** 0.5.0에서는 명령이 도는 동안 pull이나 merge로 들어온 행이 없어질 수 있었습니다. 0.5.0을 아직 쓴다면 명령이 끝난 뒤에 받으세요([#297](https://github.com/ko-itbuddy/anchorwiki/issues/297), [#289](https://github.com/ko-itbuddy/anchorwiki/issues/289)).
- **없어진 SQL 파일:** 빈 테이블로 보고 넘어가지 않고 멈춥니다([#290](https://github.com/ko-itbuddy/anchorwiki/issues/290)).
- **고쳐 적은 내용:** 티켓, 페이지, 화면, 규정을 고쳐 적으면 다음 갱신 뒤에도 남습니다. 커밋만 바뀌고 줄이 그대로면 확인된 사실도 그대로입니다([#213](https://github.com/ko-itbuddy/anchorwiki/issues/213), [#21](https://github.com/ko-itbuddy/anchorwiki/issues/21)).
- **다른 파일의 글을 근거로 읽던 문제:** 한 소스에 웹 페이지나 논문이 여럿이어도 자기 파일에서만 읽습니다([#298](https://github.com/ko-itbuddy/anchorwiki/issues/298)).
- **함께 쓸 때:** 다른 명령이 같은 위키에 저장해도 `update.py`가 실패로 끝나지 않습니다. 다른 위키가 가리키는 항목도 고칠 수 있습니다([#299](https://github.com/ko-itbuddy/anchorwiki/issues/299), [#121](https://github.com/ko-itbuddy/anchorwiki/issues/121)).
- **빠지거나 겹친 코드:** 클래스와 함수의 글이 검색에서 빠지거나, 같은 Java 함수가 두 이름으로 저장되던 문제를 고쳤습니다([#270](https://github.com/ko-itbuddy/anchorwiki/issues/270), [#269](https://github.com/ko-itbuddy/anchorwiki/issues/269)).
- **NestJS 지도:** `children`에 모듈 이름만 적은 앱에서 멈추던 문제를 고쳤습니다([#293](https://github.com/ko-itbuddy/anchorwiki/issues/293)).
- **빠른 검색:** 문서만 있는 위키에서도 답하고, `news`처럼 복수형으로 보일 뿐인 낱말을 자르지 않습니다. 넓은 검색이 실패해도 키워드로 찾은 곳은 보여 줍니다([#257](https://github.com/ko-itbuddy/anchorwiki/issues/257), [#217](https://github.com/ko-itbuddy/anchorwiki/issues/217), [#238](https://github.com/ko-itbuddy/anchorwiki/issues/238)).
- **작은 위키의 검사:** 직접 적은 항목만 있거나, git이 아닌 폴더를 읽거나, 읽을 코드가 없는 소스가 있어도 `check.py`가 끝없이 실패하지 않습니다([#256](https://github.com/ko-itbuddy/anchorwiki/issues/256), [#260](https://github.com/ko-itbuddy/anchorwiki/issues/260), [#259](https://github.com/ko-itbuddy/anchorwiki/issues/259)).
- **놓치던 요청과 SQL:** `import * as`로 가져온 공통 함수의 요청과, `--` 주석 다음 줄에 쓴 SQL도 읽습니다([#222](https://github.com/ko-itbuddy/anchorwiki/issues/222), [#181](https://github.com/ko-itbuddy/anchorwiki/issues/181)).
- **Windows:** 안내하는 명령의 경로가 Git Bash에서 깨지지 않고, 한국어 Windows에서 도움말이 제대로 나옵니다([#292](https://github.com/ko-itbuddy/anchorwiki/issues/292), [#264](https://github.com/ko-itbuddy/anchorwiki/issues/264)).
- **설치 파일:** 버전 태그로 받아도 설치 확인이 됩니다. 설치 파일에서 예제를 빼고 [anchorwiki-examples](https://github.com/ko-itbuddy/anchorwiki-examples)로 옮겼습니다([#253](https://github.com/ko-itbuddy/anchorwiki/issues/253), [#271](https://github.com/ko-itbuddy/anchorwiki/issues/271)).
- **부르는 곳이 더 있는데 「1개 중 1개」라고 하던 문제:** 어디서 부르는지 정하지 못한 호출, 문법 오류로 읽지 못한 파일, 인터페이스를 거쳐 부르는 곳을 함께 알려 줍니다. 이름만 비슷한 함수는 다른 함수라고 말합니다.
- **이름 없는 함수:** 이름 없는 Express나 Laravel 처리 함수 안의 호출이 사라졌습니다. 이제 그 함수를 `app.get('/orders', async (req, res)`처럼 등록하는 문장으로 저장하고, API와 그 안에서 부르는 함수를 잇습니다([#300](https://github.com/ko-itbuddy/anchorwiki/issues/300)).

### 0.8.0의 알려진 한계

- **깨질 곳을 놓칠 수 있습니다:** Express에서 `app.use(check)`로 여러 주소에 한꺼번에 건 이름 있는 함수를 물으면 주소가 나오지 않습니다. 문서끼리의 연결은 따라가지 않습니다([#300](https://github.com/ko-itbuddy/anchorwiki/issues/300)).
- **값이 비는지에는 「모름」이 자주 나옵니다:** 코드에 그대로 적힌 SQL만 판정하고, 함수 안에서 값이 어떻게 흐르는지와 JPA는 따라가지 못합니다. 「비는 경우를 찾지 못함」도 비지 않는다는 증명은 아니니, 함께 나오는 조회로 확인하세요([#307](https://github.com/ko-itbuddy/anchorwiki/issues/307), [#17](https://github.com/ko-itbuddy/anchorwiki/issues/17), [#18](https://github.com/ko-itbuddy/anchorwiki/issues/18)).
- **느려진 것이 있습니다:** 문단 25,000개를 처음 읽어 넣는 데 0.5.0은 12.7초, 0.8.0은 20.6초였습니다. 문서 하나가 바뀐 뒤 맞추기는 6.2초에서 3.6초로 줄었지만, 문단 300개쯤의 작은 위키에서는 0.4초에서 0.7초로 늘었습니다. Linux에서 잰 값입니다([#233](https://github.com/ko-itbuddy/anchorwiki/issues/233)).
- **PHP와 Windows:** Windows용 PHP에는 `posix`가 없어 언어 서버를 쓰지 못하고, 파서만으로 읽어 확인하지 못한 호출이 더 남습니다. 다른 곳에서도 PHP 읽기는 느려졌습니다. 파일 153개에 2.5초 걸리던 것이 36초 걸립니다([#302](https://github.com/ko-itbuddy/anchorwiki/issues/302)).
- **Confluence, Jira, Figma:** 모든 종류의 실제 계정으로 시험하지는 못했습니다. 문서를 가져오려면 아직 토큰이 필요합니다([#149](https://github.com/ko-itbuddy/anchorwiki/issues/149), [#183](https://github.com/ko-itbuddy/anchorwiki/issues/183), [#184](https://github.com/ko-itbuddy/anchorwiki/issues/184)).
- **AI와 Noir가 읽은 것:** 가벼운 모델이 문서를 얼마나 정확히 읽는지는 재지 않았습니다. Noir는 지어낸 예제로만 시험했습니다. 그래서 둘 다 미확인으로 들어갑니다([#258](https://github.com/ko-itbuddy/anchorwiki/issues/258), [#235](https://github.com/ko-itbuddy/anchorwiki/issues/235)).
- **아직 안 되는 것:** `migrate.py --merge`는 rebase와 cherry-pick을 다루지 않습니다. 번역 키로 쓴 화면 글자와 입력칸 이름은 읽지 않습니다. Windows에는 한 줄 설치가 없습니다([#25](https://github.com/ko-itbuddy/anchorwiki/issues/25), [#111](https://github.com/ko-itbuddy/anchorwiki/issues/111), [#220](https://github.com/ko-itbuddy/anchorwiki/issues/220)).
- **부모 클래스를 거친 호출:** 추상이 아닌 메서드를 재정의했을 때, 부모 클래스를 거쳐 부르는 곳은 재정의한 메서드의 답에 나오지 않습니다([#305](https://github.com/ko-itbuddy/anchorwiki/issues/305)). `map(f)`처럼 함수를 값으로 넘긴 곳은 세지 않으며, 답에 그렇게 적습니다.

### 0.8.0 in English

0.6.0 and 0.7.0 were never published. All that was meant for them is in 0.8.0.

#### Before you update

**A wiki made with 0.5.0 or earlier has to be moved once before it opens.** When everybody who shares the wiki has updated AnchorWiki, one person runs this for each wiki and commits the result. Until then the other commands say `older format (sqldump-3)` and stop with exit code 1. All steps are in [From 0.5.0 to 0.8.0](docs/guide/en/update.md#from-050-to-080) ([#295](https://github.com/ko-itbuddy/anchorwiki/issues/295)).

```bash
uv run scripts/migrate.py --format --kb ../team-wiki/kb
uv run scripts/build.py --kb ../team-wiki/kb
uv run --extra map --extra ddl scripts/update.py --kb ../team-wiki/kb
```

- **If the move stops:** a text did not come back equal from its original, and nothing was changed. Put the original back and run it again, or add `--without-text-of <source>`. Text that you committed before stays in the git history ([#295](https://github.com/ko-itbuddy/anchorwiki/issues/295)).
- **Do not keep two versions on one computer:** 0.5.0 answers `unknown codec adapter: 'sqldump-5'` when it opens a wiki that was moved. With such a wiki on your list, 0.5.0 cannot register a source in any other wiki either. Update a clone and a plugin together ([#295](https://github.com/ko-itbuddy/anchorwiki/issues/295)).
- **With the plugin, or without uv:** get the packages that read documents and code once with `anc install parsers --yes` ([#6](https://github.com/ko-itbuddy/anchorwiki/issues/6)).
- **If you read PHP code:** the language server is now Phpactor, under the MIT licence. Take out the old one with `anc uninstall php` and get the new one with `anc install php --yes`. It needs PHP 8.2 or later with the extensions `mbstring`, `posix` and `tokenizer` ([#302](https://github.com/ko-itbuddy/anchorwiki/issues/302)).
- **Documents from Confluence, Jira and Figma:** fetch each once more with `sync` of `connect.py` ([#149](https://github.com/ko-itbuddy/anchorwiki/issues/149)).
- **Documents with personal data:** a document with a value that looks like a mobile number or a resident registration number, for example, is no longer stored. If it may be stored, write the four lines from the message into `kb.toml` ([#26](https://github.com/ko-itbuddy/anchorwiki/issues/26)).
- **Reviews by an AI:** to pass a row, it now has to give the hash of what it read with `--sha256`. `review.py next` prints the whole command ([#291](https://github.com/ko-itbuddy/anchorwiki/issues/291)).
- **New items:** they are stored only with evidence in a registered source. Write what stands nowhere yet into a document in a git folder, commit it and cite it. From a git folder only committed content is read ([#258](https://github.com/ko-itbuddy/anchorwiki/issues/258)).

#### New

- **What breaks if I remove this:** ask "what breaks if I remove this function?" and the answer follows the links to screens and APIs, however many steps away. Each place comes with its chain, file and line ([#300](https://github.com/ko-itbuddy/anchorwiki/issues/300)).
- **What to look at before a change:** ask about a table you want to change, and the answer lists all code, rules and tickets linked directly to it. What is one step further is counted by kind ([#190](https://github.com/ko-itbuddy/anchorwiki/issues/190)).
- **Who creates, reads, updates and deletes:** ask for a table by name and get a table with one line for each place in the code. Arrows show which way a relation goes ([#171](https://github.com/ko-itbuddy/anchorwiki/issues/171), [#167](https://github.com/ko-itbuddy/anchorwiki/issues/167)).
- **What if this value is empty:** name a column with `map.py --follow <table.column>`, then ask. The answer shows the SQL that sets and uses the value and what happens when it is empty, with the lines of code. It also judges whether the value can be empty, and says "unknown" when one fact is not proved. When no way is found, it says that this is no proof and gives a query to check your database with ([#17](https://github.com/ko-itbuddy/anchorwiki/issues/17), [#18](https://github.com/ko-itbuddy/anchorwiki/issues/18)).
- **Ask several wikis at once:** `--every-kb` asks every wiki on your list. Each wiki answers on its own ([#198](https://github.com/ko-itbuddy/anchorwiki/issues/198)).
- **Start a wiki by talking:** say "make a wiki", and the AI registers the repository, finds its tables and goes on to a first answer. You also choose by talking between a wiki in each project and one for all, and `move_wiki.py` moves it later ([#109](https://github.com/ko-itbuddy/anchorwiki/issues/109), [#110](https://github.com/ko-itbuddy/anchorwiki/issues/110), [#197](https://github.com/ko-itbuddy/anchorwiki/issues/197)).
- **Install with one line:** on Mac and Linux one command installs AnchorWiki, and `anc self update` updates it. It updates by itself only if you turn that on ([#220](https://github.com/ko-itbuddy/anchorwiki/issues/220)).
- **Work log:** `anc log` keeps what you did, decided, put off and learned, and finds it by day and project. The log is made private, and it also finds the lessons that fit the work at hand ([#13](https://github.com/ko-itbuddy/anchorwiki/issues/13), [#15](https://github.com/ko-itbuddy/anchorwiki/issues/15), [#16](https://github.com/ko-itbuddy/anchorwiki/issues/16), [#254](https://github.com/ko-itbuddy/anchorwiki/issues/254)).
- **Rules and decisions in documents:** a light AI model reads a document once and writes its rules, duties and decisions down as unverified items with their evidence. Only documents whose passages changed are read again ([#258](https://github.com/ko-itbuddy/anchorwiki/issues/258)).
- **More servers:** the map reads the APIs of Express, NestJS and FastAPI, MongoDB collections and Amazon SQS messages. With OWASP Noir installed it also takes in the APIs of Gin, Rails, Flask and Fastify, as unverified ([#30](https://github.com/ko-itbuddy/anchorwiki/issues/30), [#31](https://github.com/ko-itbuddy/anchorwiki/issues/31), [#32](https://github.com/ko-itbuddy/anchorwiki/issues/32), [#235](https://github.com/ko-itbuddy/anchorwiki/issues/235)).
- **Screens:** the words on buttons and titles lead to the file of the screen. The map also shows how screens of React Native apps open each other, and where a component is used ([#111](https://github.com/ko-itbuddy/anchorwiki/issues/111), [#255](https://github.com/ko-itbuddy/anchorwiki/issues/255), [#216](https://github.com/ko-itbuddy/anchorwiki/issues/216)).
- **Figma screens and code:** they are joined by themselves when at least two stored facts match only each other. For the rest you see candidates; an AI chooses and another one reviews ([#113](https://github.com/ko-itbuddy/anchorwiki/issues/113)).
- **Links between tickets and pages:** links among Jira tickets, Confluence pages and Figma screens are stored as relations. You can ask what blocks a ticket, and one wiki can hold tickets, screens, policies and code together ([#176](https://github.com/ko-itbuddy/anchorwiki/issues/176), [#189](https://github.com/ko-itbuddy/anchorwiki/issues/189), [#174](https://github.com/ko-itbuddy/anchorwiki/issues/174)).
- **Decisions changed in part:** a new decision can say that it changes only a part of an older one, and both show it ([#40](https://github.com/ko-itbuddy/anchorwiki/issues/40)).
- **Is this code in use:** name the branch that runs and the services that ended, and answers mark code that is not running yet and services that are gone ([#23](https://github.com/ko-itbuddy/anchorwiki/issues/23)).
- **Submodules:** register one on its own, and it is read at the commit that the outer repository points to, with links from the outer code to its functions. Submodules that you registered before are now read this way too ([#28](https://github.com/ko-itbuddy/anchorwiki/issues/28)).
- **Bring in and split off:** `import_items.py` takes the knowledge base of another tool from one file, as unverified. `split.py` puts chosen items into a new wiki, through a file that a person reads and corrects first; values that say where the original lies do not go along ([#20](https://github.com/ko-itbuddy/anchorwiki/issues/20), [#129](https://github.com/ko-itbuddy/anchorwiki/issues/129)).
- **Conflicts joined row by row:** when Git stops a merge, `migrate.py --merge` finishes it and asks only about rows that both sides changed differently ([#25](https://github.com/ko-itbuddy/anchorwiki/issues/25)).
- **Many facts at once:** `record.py many` stores all lines of a file in one go. If a line is wrong, nothing is written, and every wrong line is named with its number and reason ([#221](https://github.com/ko-itbuddy/anchorwiki/issues/221), [#301](https://github.com/ko-itbuddy/anchorwiki/issues/301)).
- **With other programs:** `query.py --json` gives the values of a list and its next page as JSON. `anc doctor` says whether skillshare, JAO and Ollama are there ([#138](https://github.com/ko-itbuddy/anchorwiki/issues/138)).

#### Better

- **Less text goes into git:** the SQL files of a wiki no longer hold the text of the documents and code you register; each computer reads it from the originals. Short summaries, names and places still go in. A large table is divided into several files ([#295](https://github.com/ko-itbuddy/anchorwiki/issues/295), [#282](https://github.com/ko-itbuddy/anchorwiki/issues/282)).
- **Shorter answers:** the five best rows come first with their excerpts, 20 rows in all. `--all-rows` shows the rest ([#136](https://github.com/ko-itbuddy/anchorwiki/issues/136)).
- **Exact names and numbers:** what you ask for by its exact name or number is answered first. A number that does not exist no longer brings the text of another number ([#139](https://github.com/ko-itbuddy/anchorwiki/issues/139), [#140](https://github.com/ko-itbuddy/anchorwiki/issues/140)).
- **Parameters and types of functions:** they are stored with each function and shown in answers. Java methods with the same name are told apart by their parameters ([#273](https://github.com/ko-itbuddy/anchorwiki/issues/273), [#38](https://github.com/ko-itbuddy/anchorwiki/issues/38)).
- **Reading code:** language servers and parsers do it now, so code written in comments or strings no longer counts as an API or a use of a table. With the Vue language server, names used in a template lead to their real definitions ([#285](https://github.com/ko-itbuddy/anchorwiki/issues/285), [#273](https://github.com/ko-itbuddy/anchorwiki/issues/273)).
- **Spring and databases:** API paths in settings files, `@Scheduled` jobs, QueryDSL and tables that only the code names are read. Writes without `save` are found, and several databases in one app are kept apart ([#33](https://github.com/ko-itbuddy/anchorwiki/issues/33), [#29](https://github.com/ko-itbuddy/anchorwiki/issues/29), [#36](https://github.com/ko-itbuddy/anchorwiki/issues/36), [#35](https://github.com/ko-itbuddy/anchorwiki/issues/35), [#168](https://github.com/ko-itbuddy/anchorwiki/issues/168), [#43](https://github.com/ko-itbuddy/anchorwiki/issues/43)).
- **It says what it could not read:** libraries and files that it cannot read are named, and files that take more than 10 seconds. One such file no longer stops the rest ([#272](https://github.com/ko-itbuddy/anchorwiki/issues/272), [#77](https://github.com/ko-itbuddy/anchorwiki/issues/77), [#180](https://github.com/ko-itbuddy/anchorwiki/issues/180), [#186](https://github.com/ko-itbuddy/anchorwiki/issues/186), [#188](https://github.com/ko-itbuddy/anchorwiki/issues/188), [#219](https://github.com/ko-itbuddy/anchorwiki/issues/219)).
- **Search by date:** passages of documents are now found by the day they were put into the wiki too. For passages stored before, that day is "unknown"; `--include-unknown` shows them as well ([#128](https://github.com/ko-itbuddy/anchorwiki/issues/128)).
- **Checking changed facts again:** `review.py changed` shows the old text, the new one and what you can do. `map.py --dry-run` shows beforehand which items would vanish from the map ([#114](https://github.com/ko-itbuddy/anchorwiki/issues/114), [#24](https://github.com/ko-itbuddy/anchorwiki/issues/24)).
- **Words to search by:** an item gets its keywords when it is stored. The program settles the certain ones, and an AI chooses only the rest. Calculated groups take no everyday words, because no search reads them there ([#222](https://github.com/ko-itbuddy/anchorwiki/issues/222), [#252](https://github.com/ko-itbuddy/anchorwiki/issues/252), [#51](https://github.com/ko-itbuddy/anchorwiki/issues/51)).
- **Checking the usual questions:** `eval.py` also shows in which place the document appears that an answer should cite. With `--quick` or `--global` it scores that search ([#89](https://github.com/ko-itbuddy/anchorwiki/issues/89)).
- **Fewer questions to a person:** another AI session can confirm a work log line that an AI wrote. `log.py repos add` no longer asks about a repository that one of your wikis already reads, nor `log.py share` about a lesson for a private wiki of your own, and an AI may start both commands ([#280](https://github.com/ko-itbuddy/anchorwiki/issues/280)).
- **Help when you are stuck:** when a package is missing, Java or Node is too old, or a line of `kag.yaml` is wrong, the message says what to do ([#6](https://github.com/ko-itbuddy/anchorwiki/issues/6), [#283](https://github.com/ko-itbuddy/anchorwiki/issues/283), [#237](https://github.com/ko-itbuddy/anchorwiki/issues/237)).
- **Stricter checks:** the checks on storing, on reviews and on what helper AIs may do are stricter. An AI can no longer write down a function that a tool can read, and is told which command to run first ([#22](https://github.com/ko-itbuddy/anchorwiki/issues/22), [#70](https://github.com/ko-itbuddy/anchorwiki/issues/70), [#291](https://github.com/ko-itbuddy/anchorwiki/issues/291)).
- **Finding out why it is slow:** add `--debug` to a command, and `show_times.py` shows which step took long. Neither the question nor any text is written down ([#143](https://github.com/ko-itbuddy/anchorwiki/issues/143)).
- **Browser requests without a library:** `XMLHttpRequest`, `sendBeacon`, `EventSource` and `<form action>` in JSX are read as requests.
- **The two guards agree:** the guard of a clone and the guard of the plugin read a command by the same rules, so the same command gets the same answer in every folder.
- **Key files are known by their names:** a file whose name says that it holds keys or passwords is left closed by every command alike, and the reason is given. Only the name of the file is looked at: a password in a file with an ordinary name is not recognized. Program code with such a word in its name can be cited as before.

#### Fixed

- **Rows that came in were lost:** in 0.5.0, rows that a pull or merge brought in while a command was running could disappear. If you still use 0.5.0, pull only after the command has ended ([#297](https://github.com/ko-itbuddy/anchorwiki/issues/297), [#289](https://github.com/ko-itbuddy/anchorwiki/issues/289)).
- **A missing SQL file:** it is no longer taken for an empty table; the command stops ([#290](https://github.com/ko-itbuddy/anchorwiki/issues/290)).
- **Corrections stay:** what you corrected in a ticket, page, screen or regulation is still there after the next update. When only the commit changes and the lines are the same, a confirmed fact stays confirmed ([#213](https://github.com/ko-itbuddy/anchorwiki/issues/213), [#21](https://github.com/ko-itbuddy/anchorwiki/issues/21)).
- **Evidence from the wrong file:** with several web pages or papers in one source, each is now read only from its own file ([#298](https://github.com/ko-itbuddy/anchorwiki/issues/298)).
- **Working side by side:** `update.py` no longer ends as failed when another command stores something in the same wiki. An item that another wiki points to can be changed ([#299](https://github.com/ko-itbuddy/anchorwiki/issues/299), [#121](https://github.com/ko-itbuddy/anchorwiki/issues/121)).
- **Missing or doubled code:** classes and functions no longer drop out of the search, and a Java function is no longer stored under two names ([#270](https://github.com/ko-itbuddy/anchorwiki/issues/270), [#269](https://github.com/ko-itbuddy/anchorwiki/issues/269)).
- **Mapping NestJS:** it no longer stops at an app whose `children` list names a module alone ([#293](https://github.com/ko-itbuddy/anchorwiki/issues/293)).
- **Quick search:** it answers in a wiki of documents alone and no longer cuts words such as `news` that only look like a plural. When the wide search fails, the places found by keywords are still shown ([#257](https://github.com/ko-itbuddy/anchorwiki/issues/257), [#217](https://github.com/ko-itbuddy/anchorwiki/issues/217), [#238](https://github.com/ko-itbuddy/anchorwiki/issues/238)).
- **Checks of small wikis:** `check.py` no longer fails for good when a wiki holds only items written by hand, reads a folder without git, or has a source without code to read ([#256](https://github.com/ko-itbuddy/anchorwiki/issues/256), [#260](https://github.com/ko-itbuddy/anchorwiki/issues/260), [#259](https://github.com/ko-itbuddy/anchorwiki/issues/259)).
- **Requests and SQL that were missed:** requests through a common function imported with `import * as` are read, and so is SQL on the line after a `--` comment ([#222](https://github.com/ko-itbuddy/anchorwiki/issues/222), [#181](https://github.com/ko-itbuddy/anchorwiki/issues/181)).
- **Windows:** paths in the commands it prints no longer break in Git Bash, and the help is shown correctly on a Korean Windows ([#292](https://github.com/ko-itbuddy/anchorwiki/issues/292), [#264](https://github.com/ko-itbuddy/anchorwiki/issues/264)).
- **The install archive:** the check after installing works for a version tag too. The examples are no longer in the archive but in [anchorwiki-examples](https://github.com/ko-itbuddy/anchorwiki-examples) ([#253](https://github.com/ko-itbuddy/anchorwiki/issues/253), [#271](https://github.com/ko-itbuddy/anchorwiki/issues/271)).
- **"1 of 1" where there were more callers:** the answer now also tells of calls that could not be tied, files that could not be parsed and callers that go through an interface. A function whose name is merely similar is called another one.
- **Functions without a name:** calls inside a nameless Express or Laravel handler were lost. The handler is now an item named by the statement that registers it, such as `app.get('/orders', async (req, res)`, and stands between the API and what it calls ([#300](https://github.com/ko-itbuddy/anchorwiki/issues/300)).

#### Known limits of 0.8.0

- **It can miss what breaks:** asking about a named function that Express runs for many addresses at once (`app.use(check)`) does not show the addresses. Links between documents are not followed ([#300](https://github.com/ko-itbuddy/anchorwiki/issues/300)).
- **"Unknown" is a common answer about empty values:** only SQL written out in the code is judged. How a value moves inside a function, and JPA, cannot be followed. "No way found" is no proof either: check it with the query that comes with the answer ([#307](https://github.com/ko-itbuddy/anchorwiki/issues/307), [#17](https://github.com/ko-itbuddy/anchorwiki/issues/17), [#18](https://github.com/ko-itbuddy/anchorwiki/issues/18)).
- **Some things are slower:** storing 25,000 passages for the first time took 12.7 seconds with 0.5.0 and takes 20.6 seconds with 0.8.0. Updating after one changed document went from 6.2 to 3.6 seconds, but in a small wiki of about 300 passages it went from 0.4 to 0.7 seconds. This was measured on Linux ([#233](https://github.com/ko-itbuddy/anchorwiki/issues/233)).
- **PHP and Windows:** PHP for Windows has no `posix`, so the language server does not run there. The parser alone reads PHP, and more calls stay unconfirmed. Elsewhere reading PHP is slower too: 153 files took 2.5 seconds before and take 36 seconds now ([#302](https://github.com/ko-itbuddy/anchorwiki/issues/302)).
- **Confluence, Jira and Figma:** not every kind of real account has been tried. Fetching documents still needs a token ([#149](https://github.com/ko-itbuddy/anchorwiki/issues/149), [#183](https://github.com/ko-itbuddy/anchorwiki/issues/183), [#184](https://github.com/ko-itbuddy/anchorwiki/issues/184)).
- **What an AI or Noir has read:** how exactly a light model reads documents has not been measured, and Noir was tried only on made-up examples. That is why both arrive as unverified ([#258](https://github.com/ko-itbuddy/anchorwiki/issues/258), [#235](https://github.com/ko-itbuddy/anchorwiki/issues/235)).
- **Not possible yet:** `migrate.py --merge` does not handle a rebase or cherry-pick. Words of a screen behind a translation key and the names of input fields are not read. There is no one-line install for Windows ([#25](https://github.com/ko-itbuddy/anchorwiki/issues/25), [#111](https://github.com/ko-itbuddy/anchorwiki/issues/111), [#220](https://github.com/ko-itbuddy/anchorwiki/issues/220)).
- **Callers through a parent class:** when a method overrides one that is not abstract, calls made through the parent class are not listed at the overriding method ([#305](https://github.com/ko-itbuddy/anchorwiki/issues/305)). Where a function is handed over as a value, as in `map(f)`, the answer says that such uses are not counted.

## 0.5.0

[English](#050-in-english)

### 새로워진 점

- **단어 사전으로 먼저 찾기:** 「환불은 어디서 처리해?」처럼 물으면 위키의 단어 사전이 일상어를 코드의 낱말로 바꿔 먼저 찾습니다(`query.py --quick`). 첫 줄에 사전이 더한 낱말을 보여 줍니다. 여러 곳을 묻는 질문은 `--global --quick`으로 넓은 검색과 한 목록에 봅니다([#217](https://github.com/ko-itbuddy/anchorwiki/issues/217)).
- **넓은 질문:** 여러 파일에 걸친 일을 물으면 AI가 SQL과 함수 묶음으로 함께 찾아, 관련 파일을 더 많이 더 빨리 보여 줍니다([#210](https://github.com/ko-itbuddy/anchorwiki/issues/210)).

### 고친 점

- **큰 위키의 속도:** 질문할 때 저장소의 표를 통째로 읽지 않고 인덱스로 찾습니다. 25,000줄 위키에서 낱말 두 개를 물을 때 CPU 시간이 2.0초에서 0.7초로 줄었습니다. 넓은 검색(`--global`)은 아직 표를 통째로 읽습니다([#193](https://github.com/ko-itbuddy/anchorwiki/issues/193)).
- **업데이트한 뒤 첫 질문:** 저장소를 한 번 새로 만듭니다. 25,000줄이면 13초쯤 걸리고, 저장소는 15% 커집니다([#193](https://github.com/ko-itbuddy/anchorwiki/issues/193)).
- **조건만으로 물을 때:** 맞는 항목이 없으면 원문 단락의 개수 대신, 찾을 말을 함께 적으라고 안내합니다. JSON의 `texts`는 이제 개수가 아니라 `true`입니다([#193](https://github.com/ko-itbuddy/anchorwiki/issues/193)).
- 큰 위키에서 답이 빨라졌습니다. 답에 나온 함수마다 전체 항목을 다시 훑지 않고, 관계와 묶음은 필요한 것만 읽습니다.

### 0.5.0 in English

#### New

- **The word tables first:** when you ask something like "where are refunds handled?", the word tables of the wiki turn everyday words into those of the code and look there first (`query.py --quick`). The first line shows the words they added. For a question about several places, `--global --quick` puts this and the wide search into one list ([#217](https://github.com/ko-itbuddy/anchorwiki/issues/217)).
- **Wide questions:** when you ask about something spread over many files, the AI searches with SQL and with groups of functions together, and shows more of the files that matter, sooner ([#210](https://github.com/ko-itbuddy/anchorwiki/issues/210)).

#### Fixed

- **Speed of large wikis:** a question finds its rows through indexes and no longer reads whole tables of the store. In a wiki of 25,000 rows a question of two words takes 0.7 s of CPU time instead of 2.0 s. The wide search (`--global`) still reads whole tables ([#193](https://github.com/ko-itbuddy/anchorwiki/issues/193)).
- **The first question after the update:** it builds the local store anew once. This takes about 13 seconds at 25,000 rows, and the store grows by 15% ([#193](https://github.com/ko-itbuddy/anchorwiki/issues/193)).
- **Conditions without words:** when no row fits, the answer asks for words instead of counting the passages of the originals. In JSON, `texts` is now `true` and no longer a number ([#193](https://github.com/ko-itbuddy/anchorwiki/issues/193)).
- Answers from large wikis are faster. All items are no longer walked again for each function in an answer, and only the relations and group members that are needed are read.

## 0.4.3

[English](#043-in-english)

### 새로워진 점

- **내 계정으로 확인하는 명령:** `connect.py figma|confluence|jira check`에 주소를 1~3개 주면 새로 읽어 보고, 저장할 때 빠질 글의 수만 알려 줍니다. 아무것도 저장하지 않습니다. **Figma, Confluence, Jira를 읽는 기능은 지어낸 예로만 시험했고, 실제 계정으로는 아직 확인하지 않았습니다.** 중요한 화면이나 페이지는 이 명령으로 먼저 확인해 주세요([#149](https://github.com/ko-itbuddy/anchorwiki/issues/149)).
- **읽기 전용 토큰:** Jira와 Confluence Cloud를 범위(scope)를 정한 토큰으로도 읽습니다. 읽기 권한만 넣은 토큰을 쓰세요. 필요한 권한은 [작성 규격](docs/conventions.md)에 있습니다([#158](https://github.com/ko-itbuddy/anchorwiki/issues/158)).

### 고친 점

- **업데이트한 뒤에:** 이미 가져온 Figma 화면, Confluence 페이지, Jira 티켓은 `connect.py … sync`를 다시 해야 빠진 글이 채워집니다. 다시 가져올 것은 `connect.py … status`가 `stale`로 알려 줍니다. 글이 달라져서 그 글을 근거로 적은 사실이 「바뀜」으로 나올 수 있습니다. 그 밖의 지식 베이스는 `update.py`만 실행하면 됩니다.
- **Figma 글자:** 화면마다 글자를 30개까지만 가져오고 나머지를 말없이 뺐습니다. 이제 모두 가져옵니다. 숨긴 글자는 빼고 개수를 알립니다. 섹션 안에 든 화면도 목록에 나옵니다([#146](https://github.com/ko-itbuddy/anchorwiki/issues/146)).
- **Confluence 페이지:** 취소선을 그은 글이 지금 규칙처럼 저장됐습니다. 이제 `~~옛 기한~~`으로 표시합니다. 사라지던 링크, 날짜, ✅ 같은 표시, 코드 안의 `<…>`를 남기고, 공간의 페이지 목록을 끝까지 가져옵니다([#147](https://github.com/ko-itbuddy/anchorwiki/issues/147)).
- **Jira 티켓:** 사라지던 할 일, 결정, 상태, 날짜, 카드 링크를 남깁니다. 이어진 티켓은 막는 쪽인지 막힌 쪽인지까지, 상위·하위 티켓은 번호를 적습니다. 읽지 않은 댓글과 첨부는 개수를 알립니다([#148](https://github.com/ko-itbuddy/anchorwiki/issues/148)).
- **서비스가 거절할 때:** `HTTP Error 429`처럼 번호만 나오던 오류가 무엇을 하면 되는지 말합니다. 요청이 많다고 하면 서비스가 알려 준 시간만큼 기다렸다가 다시 묻습니다([#149](https://github.com/ko-itbuddy/anchorwiki/issues/149)).
- **Confluence Cloud의 새 호출:** Atlassian이 없애겠다고 알린 옛 호출 대신 새 호출(`/wiki/api/v2`)로 읽습니다. Data Center는 전과 같이 읽습니다([#153](https://github.com/ko-itbuddy/anchorwiki/issues/153)).
- **읽을 수 없는 파일:** 열 권한이 없거나 UTF-8이 아닌 파일이 하나 있어도 `ingest.py`, `extract.py`, `refresh.py`가 멈추지 않습니다. 파일 이름과 까닭을 알리고 나머지는 저장합니다. 전에는 오류로 끝나고 다른 소스도 저장하지 않았습니다([#82](https://github.com/ko-itbuddy/anchorwiki/issues/82)).
- **문서만 있는 지식 베이스:** `extract.py`가 할 일이 없다고 알리고 종료 코드 0으로 끝납니다([#63](https://github.com/ko-itbuddy/anchorwiki/issues/63)).
- **아직 읽지 않은 소스:** 읽은 기록이 없는 소스의 이름을 모두 알리고, 그대로 복사해 실행할 명령을 보여 줍니다([#44](https://github.com/ko-itbuddy/anchorwiki/issues/44)).
- **확인할 수 없는 근거:** `refresh.py`가 확인하지 못한 소스를 `WARN` 줄로 알립니다. `update.py`는 바뀐 근거와 확인하지 못한 근거의 수를 따로 적습니다([#53](https://github.com/ko-itbuddy/anchorwiki/issues/53)).
- **종료 코드 4의 까닭:** 소스를 읽지 못했으면 `exit 4: source_not_read`, 아직 믿지 않는 폴더면 `exit 4: not_trusted`가 나옵니다. 그때는 사람이 터미널에서 `uv run scripts/trust.py --kb <폴더>`를 실행합니다([#88](https://github.com/ko-itbuddy/anchorwiki/issues/88)).
- **읽지 못하는 언어의 코드:** 저장소에 Kotlin, Go, C#처럼 읽지 못하는 언어의 파일이 있으면 `map.py`와 `map.py --status`가 그 수와 이름을 보여 주고, 모두 읽었다(`full`)고 하지 않습니다([#118](https://github.com/ko-itbuddy/anchorwiki/issues/118)).
- **더 있을 수 있는 관계:** "이 테이블에 누가 써?"에 답할 때, 테이블 이름을 실행 중에 정하는 코드나 읽지 못하는 언어의 파일이 있으면 개수 아래에 그 수와 위치를 적습니다([#119](https://github.com/ko-itbuddy/anchorwiki/issues/119)).
- **토큰 안내:** 토큰이 거절되면 거절된 이유를 보여 줍니다. 전에는 그 뒤에 난 다른 오류가 이유를 가렸습니다. 토큰을 안전하게 넣는 방법은 [작성 규격](docs/conventions.md)에 있습니다([#150](https://github.com/ko-itbuddy/anchorwiki/issues/150)).
- **여러 세션이 함께 쓸 때:** 같은 지식 베이스에 동시에 적으면 가끔 하나가 `No such file or directory`로 실패했습니다. 이제 실패하지 않습니다. 읽기만 하는 명령끼리는 서로 기다리지 않습니다([#142](https://github.com/ko-itbuddy/anchorwiki/issues/142)).
- **틀렸다고 판정한 주소:** 주소는 호출이 어느 서버나 데이터베이스로 가는지 알려 주는 설정값입니다. 화면과 API, 코드와 테이블을 이은 주소를 틀렸다고 판정하면, 그 주소로 이은 연결이 `answer.py`, `query.py`, `ddl.py`, `map.py --status`에서 바로 빠집니다. 전에는 지도를 다시 그릴 때까지 확인된 연결로 남았습니다. 어느 주소로 이었는지 알 수 없는 연결은 확인되지 않은 것으로 보여 줍니다([#116](https://github.com/ko-itbuddy/anchorwiki/issues/116)).
- **AI만 확인한 주소의 표시:** `ddl.py --touched-by`도 AI만 확인한 주소로 이은 연결에 `answer.py`와 같은 표시를 붙입니다. `--json`에는 `rests_on`이 들어갑니다([#117](https://github.com/ko-itbuddy/anchorwiki/issues/117)).
- **묶음의 제목:** `answer.py --group-of`가 보여 주는 묶음에서, 제목이 된 함수의 원본이 바뀌었거나 없어졌으면 제목 뒤에 그렇게 적습니다. JSON에는 `title_status`가 들어갑니다([#73](https://github.com/ko-itbuddy/anchorwiki/issues/73)).
- **이름이 같은 함수의 수:** TypeScript에서 같은 메서드를 여러 형태로 선언해도 하나로 셉니다. 저장소에서 커밋을 읽을 수 없으면 확인하지 못한 파일의 수를 답에 적습니다([#54](https://github.com/ko-itbuddy/anchorwiki/issues/54)).
- **등급 설명:** 답에 주의할 점이 하나라도 있으면 「사람이 확인한 것은 아닙니다」 같은 등급 설명이 빠졌습니다. 이제 함께 나옵니다.
- **아주 긴 줄이 있는 Vue 파일:** 템플릿의 속성 하나가 수만 자이면 `map.py`가 몇 초에서 몇 분까지 멈춘 듯 보였습니다. 이제 바로 읽습니다.
- **git 서버에 묻는 횟수:** 한 컴퓨터의 모든 세션을 합해 git 서버에 동시에 6번까지만 묻습니다. 수는 환경 변수 `KAG_GIT_AT_ONCE`로 바꿉니다. 같은 저장소를 함께 묻는 세션들은 결과를 같이 쓰고, 서버가 거절하면 한동안 다시 묻지 않습니다. 그동안 질문하면 종료 코드 4로 끝나고, 서버 이름과 다시 물을 수 있는 시각이 나옵니다([#19](https://github.com/ko-itbuddy/anchorwiki/issues/19)).
- **임시 폴더에 남던 사본:** 답을 만들다가 강제로 끝나도, 다음 질문이나 `update.py`가 남은 사본을 지웁니다([#56](https://github.com/ko-itbuddy/anchorwiki/issues/56)).
- **시험용 지식 베이스:** 내 설정을 건드리지 않고 시험하는 방법을 [참고 문서](docs/reference.md)에 적었습니다([#66](https://github.com/ko-itbuddy/anchorwiki/issues/66)).
- **테이블을 바꾸는 코드:** `WITH` 안에서 지우거나 바꾸는 테이블, `MERGE`가 바꾸는 테이블, `SELECT … INTO`가 만드는 테이블, `@Modifying`이 붙은 메서드가 「쓰는 곳」으로 나옵니다. 읽는지 쓰는지 코드에 없는 곳은 「누가 써?」와 「누가 읽어?」 두 답에 모두 「더 있을 수 있는 곳」으로 나옵니다([#166](https://github.com/ko-itbuddy/anchorwiki/issues/166)).
- **두 사람이 적은 것 합치기:** 각자 브랜치에서 적은 것을 합치며 양쪽 줄을 모두 남기면 `UNIQUE constraint failed` 오류로 멈출 때가 있었습니다. 이제 똑같은 줄은 하나로 읽고, 다르게 적은 것은 어느 줄인지 알려 줍니다([#201](https://github.com/ko-itbuddy/anchorwiki/issues/201)).
- **안내와 다르던 곳:** 안내의 명령을 순서대로 실행하면 끝까지 됩니다. 0.1.0에서 만든 지식 베이스도 안내대로 옮길 수 있습니다([#132](https://github.com/ko-itbuddy/anchorwiki/issues/132), [#131](https://github.com/ko-itbuddy/anchorwiki/issues/131)).
- **묶기 프로그램이 없는 컴퓨터:** `update.py`가 묶음만 두고 나머지를 끝냅니다([#120](https://github.com/ko-itbuddy/anchorwiki/issues/120)).
- **설정:** 아무 일도 하지 않던 설정을 `kag.yaml`에서 뺐습니다. 자기 파일에 남아 있으면 `check.py`가 이름을 알려 줍니다([#124](https://github.com/ko-itbuddy/anchorwiki/issues/124)).
- **정해진 시간마다 실행:** `sync.py schedule`의 결과를 그대로 붙여 넣을 수 있습니다. `macos_launchd_interval_sec` 대신 파일의 내용인 `macos_launchd_text`가 나옵니다([#123](https://github.com/ko-itbuddy/anchorwiki/issues/123)).
- **스킬의 예:** 적힌 팩에서 그대로 실행됩니다. 지우기 전 미리 보기에 함께 사라지는 검토의 수가 나옵니다([#115](https://github.com/ko-itbuddy/anchorwiki/issues/115)).
- **다른 지식 베이스의 내용:** 답은 목록에 있는 비공개 지식 베이스의 이름이나 내용이 담긴 행을 빼고, 뺀 행의 수를 알려 줍니다. 비교하지 못한 지식 베이스가 있으면 그 수도 알려 줍니다.
- **검토 결과:** 검토에서 `refuted`나 `unresolved`를 받은 행은 내용이나 근거가 바뀌거나 사람이 판정할 때까지 그대로 `미확인`입니다. 답에는 지금 내용이 검토를 통과한 행만 `confirmed`로 나옵니다.
- **거절된 기록:** `record.py`, `link.py`, `words.py`의 한 번 실행은 전부 저장되거나 하나도 저장되지 않습니다.
- **완전히 지우기:** `delete.py --purge`를 하면 그 사실의 글이 다른 삭제 기록에서도 함께 지워집니다. 예전에 남은 글은 다음에 위키에 쓸 때 지워지고, `check.py`가 어디에 남았는지 알려 줍니다. git 기록에는 그대로 남습니다.
- **일반 설정만 읽는 큐 이름:** Spring 큐 이름은 일반 설정에서만 가져옵니다. 다른 설정에서 온 이름은 이어지지 않은 곳에 나옵니다.
- **키 가리기:** 명령을 살피는 두 훅이 같은 기준으로 판단하고, 출력에서 키를 가리는 범위를 넓혔습니다.
- **아주 긴 줄:** 아주 긴 줄이 든 답과 코드도 바로 읽습니다.

### 0.4.3 in English

#### New

- **A command to check with your own account:** give `connect.py figma|confluence|jira check` one to three addresses: it reads them, stores nothing and tells only how much would be missing. **Reading Figma, Confluence and Jira was tested with invented examples only, not yet with real accounts.** Check important screens and pages with this command first ([#149](https://github.com/ko-itbuddy/anchorwiki/issues/149)).
- **Read-only tokens:** Jira and Confluence Cloud can be read with a token that has scopes. Use one that may only read; [the conventions page](docs/conventions.md) names the scopes ([#158](https://github.com/ko-itbuddy/anchorwiki/issues/158)).

#### Fixed

- **After the update:** run `connect.py … sync` again for screens, pages and tickets you already have: only then the missing text is filled in. `connect.py … status` calls them `stale`. Facts that quote a changed text may be shown as changed. Any other knowledge base needs only `update.py`.
- **Figma text:** at most 30 texts of a screen were taken and the rest was dropped without a word. Now all of them are taken. Hidden text is left out and counted. Screens inside sections are listed too ([#146](https://github.com/ko-itbuddy/anchorwiki/issues/146)).
- **Confluence pages:** text that was struck through was stored like a rule that holds. Now it is marked as `~~old period~~`. Links, dates, signs such as ✅ and `<…>` inside code no longer vanish, and the list of a space is read to its end ([#147](https://github.com/ko-itbuddy/anchorwiki/issues/147)).
- **Jira tickets:** tasks, decisions, statuses, dates and link cards no longer vanish. Linked tickets come with their relation, such as blocks or is blocked by, and parent and subtasks with their keys. Comments and attachments that are not read are counted ([#148](https://github.com/ko-itbuddy/anchorwiki/issues/148)).
- **When a service refuses:** instead of a bare `HTTP Error 429` the message says what to do. After too many requests AnchorWiki waits as long as the service says and asks again ([#149](https://github.com/ko-itbuddy/anchorwiki/issues/149)).
- **New calls for Confluence Cloud:** pages are read with `/wiki/api/v2` instead of the calls Atlassian is going to remove. Data Center is read as before ([#153](https://github.com/ko-itbuddy/anchorwiki/issues/153)).
- **Files that cannot be read:** one file that you may not open, or that is not saved as UTF-8, no longer stops `ingest.py`, `extract.py` and `refresh.py`. They name the file and the reason and store the rest. Before, they ended with an error and stored no other source either ([#82](https://github.com/ko-itbuddy/anchorwiki/issues/82)).
- **A knowledge base of documents only:** `extract.py` says that there is nothing to do and ends with exit code 0 ([#63](https://github.com/ko-itbuddy/anchorwiki/issues/63)).
- **Sources that were never read:** all of them are named, with the command to copy ([#44](https://github.com/ko-itbuddy/anchorwiki/issues/44)).
- **Evidence that could not be checked:** `refresh.py` names such a source in a `WARN` line, and `update.py` counts it apart from evidence that changed ([#53](https://github.com/ko-itbuddy/anchorwiki/issues/53)).
- **The reason for exit code 4:** `exit 4: source_not_read` when a source could not be read, `exit 4: not_trusted` for a folder that is not trusted yet; then a person runs `uv run scripts/trust.py --kb <folder>` in a terminal ([#88](https://github.com/ko-itbuddy/anchorwiki/issues/88)).
- **Code in a language that is not read:** when a repository holds files in Kotlin, Go, C# or another such language, `map.py` and `map.py --status` show how many and which, and no longer call the source `full` ([#118](https://github.com/ko-itbuddy/anchorwiki/issues/118)).
- **Relations that may be missing:** the answer to "who writes this table?" names below the count the places where the table is only known at run time, and the files in a language that is not read ([#119](https://github.com/ko-itbuddy/anchorwiki/issues/119)).
- **Token advice:** when a token is refused, the reason is shown. Before, a later error hid it. [The conventions page](docs/conventions.md) tells how to enter a token safely ([#150](https://github.com/ko-itbuddy/anchorwiki/issues/150)).
- **Several sessions at once:** when sessions wrote to one knowledge base at the same time, one of them sometimes failed with `No such file or directory`. It no longer does. Commands that only read do not wait for each other ([#142](https://github.com/ko-itbuddy/anchorwiki/issues/142)).
- **An address that was judged wrong:** an address here is the setting that tells which server or database a call goes to. When the address that joins a screen to an API, or code to a table, is refuted, every relation made by it leaves `answer.py`, `query.py`, `ddl.py` and `map.py --status` at once. Before, it stayed as a checked relation until the map was drawn again. A relation of which nobody can tell which address made it is shown as not confirmed ([#116](https://github.com/ko-itbuddy/anchorwiki/issues/116)).
- **The mark for an address that only a model reviewed:** `ddl.py --touched-by` marks such relations as `answer.py` does; `--json` has `rests_on` ([#117](https://github.com/ko-itbuddy/anchorwiki/issues/117)).
- **The title of a group:** in a group that `answer.py --group-of` shows, when the original of the function in the title has changed or is gone, the title says so; the JSON has `title_status` ([#73](https://github.com/ko-itbuddy/anchorwiki/issues/73)).
- **The number of functions of one name:** a TypeScript method that is declared in several forms counts as one. When a commit cannot be read from the repository, the answer says how many files nobody could look into ([#54](https://github.com/ko-itbuddy/anchorwiki/issues/54)).
- **What the grades mean:** when an answer had any warning, the sentences on the grades, such as "not confirmed by a person", were left out. Now both are there.
- **A Vue file with a very long line:** when one attribute of a template had tens of thousands of characters, `map.py` seemed to hang for seconds or minutes. Now it is read at once.
- **Questions to git servers:** all sessions of a computer together ask git servers at most 6 questions at a time; the environment variable `KAG_GIT_AT_ONCE` changes the number. Sessions that ask for the same repository together share the result, and a server that refuses is left alone for a while. A question in that time ends with exit code 4 and names the server and when it can be asked again ([#19](https://github.com/ko-itbuddy/anchorwiki/issues/19)).
- **Copies left in the temporary folder:** when a command is killed while it makes an answer, the next question or `update.py` removes the copy it left ([#56](https://github.com/ko-itbuddy/anchorwiki/issues/56)).
- **Trial knowledge bases:** [the reference](docs/reference.md) tells how to try things without touching your own settings ([#66](https://github.com/ko-itbuddy/anchorwiki/issues/66)).
- **Code that changes a table:** a table changed inside `WITH`, the target of a `MERGE`, the table that `SELECT … INTO` makes and a method with `@Modifying` are now shown as writes. A place where the code does not say whether it reads or writes is named as possibly missing in both answers, who writes and who reads ([#166](https://github.com/ko-itbuddy/anchorwiki/issues/166)).
- **Joining what two people wrote:** a merge that kept the lines of both sides could stop with `UNIQUE constraint failed`. Equal lines are now read as one, and where the two sides differ you are told which lines ([#201](https://github.com/ko-itbuddy/anchorwiki/issues/201)).
- **Guides:** their commands now run to the end in the order given, and a knowledge base made with 0.1.0 can be moved as the guide says ([#132](https://github.com/ko-itbuddy/anchorwiki/issues/132), [#131](https://github.com/ko-itbuddy/anchorwiki/issues/131)).
- **A computer without the grouping program:** `update.py` leaves the groups as they are and finishes the rest ([#120](https://github.com/ko-itbuddy/anchorwiki/issues/120)).
- **Settings:** settings that did nothing are gone from `kag.yaml`. If your own file still has one, `check.py` names it ([#124](https://github.com/ko-itbuddy/anchorwiki/issues/124)).
- **Schedules:** what `sync.py schedule` prints can be pasted as it is. `macos_launchd_text`, the content of the file, takes the place of `macos_launchd_interval_sec` ([#123](https://github.com/ko-itbuddy/anchorwiki/issues/123)).
- **Examples in the skills:** they run in the pack they name. The preview of a deletion counts the reviews that go with it ([#115](https://github.com/ko-itbuddy/anchorwiki/issues/115)).
- **Content of other knowledge bases:** an answer leaves out rows that hold names or content of a private knowledge base on your list and says how many. It also says how many knowledge bases could not be compared.
- **Results of a review:** a row that a review found `refuted` or `unresolved` stays unconfirmed until its content or evidence changes or a person decides. An answer shows a row as confirmed only when its present content passed the review.
- **Refused records:** one run of `record.py`, `link.py` or `words.py` is stored whole or not at all.
- **Deleting for good:** `delete.py --purge` also takes the text of a fact out of the records of other deletions. Text left from before goes with the next write to the wiki, and `check.py` names where it is. The history of git keeps it.
- **Queue names from plain settings only:** Spring queue names are taken only from plain settings. Names from other settings are listed as not connected.
- **Masking keys:** the two hooks that check commands judge by the same rules, and keys are masked in more layouts of an output.
- **Very long lines:** answers and code with very long lines are read at once.

## 0.4.2

[English](#042-in-english)

### 새로워진 점

- **함께 쓰면 좋은 도구:** 요청마다 AI 모델을 골라 주는 플러그인 JAO를 README에 소개했습니다. 키를 넣으면 무엇이 외부로 나가는지도 적었습니다([#68](https://github.com/ko-itbuddy/anchorwiki/issues/68)).

### 고친 점

- **조사가 붙은 이름:** `answer.py --validate-file --against`로 답을 검사할 때, `decision.refund-days에`처럼 이름 뒤에 조사가 바로 붙으면 그 이름을 찾지 못했습니다. 그래서 아직 정하지 않은 결정을 정해진 것처럼 쓴 답이 통과했습니다. 이제 찾아냅니다([#48](https://github.com/ko-itbuddy/anchorwiki/issues/48)).
- **플러그인의 읽기 도우미:** Claude Code에 플러그인으로 설치하면 `kb-reader`가 메인 대화와 같은 모델로 읽었습니다. 이제 저장소를 clone 했을 때처럼 가벼운 모델(Haiku)로 읽습니다. 모델을 바꾸는 방법은 [자세한 설정](docs/reference.md#에이전트별-기본-모델)에 있습니다([#80](https://github.com/ko-itbuddy/anchorwiki/issues/80)).
- **아주 긴 이름:** 점이나 밑줄로 이은 조각이 1,000개가 넘는 이름을 물으면 오류로 끝났습니다. 이제 끝까지 비교하고, 없으면 없다고 답합니다. 위키에 없는 낱말을 물을 때 모든 문단의 경로를 여러 번 읽던 것도 한 번으로 줄였습니다([#55](https://github.com/ko-itbuddy/anchorwiki/issues/55)).
- **`query.py --source`:** 고른 소스의 함수 이름이 다른 소스의 코드에 나오면 그 코드도 문단 목록에 섞였습니다. 이제 고른 소스의 문단만 나옵니다([#71](https://github.com/ko-itbuddy/anchorwiki/issues/71)).
- **이름과 다른 낱말을 함께 물을 때:** 질문 전체에 맞는 문단이 없으면, 이름과 낱말 일부가 함께 든 문단이 둘째 줄로 밀렸습니다. 이제 질문에 더 많이 맞으면 첫 줄에 나옵니다. 이름이 한 파일에만 있어도 이름이 든 문단이 자리의 절반을 받습니다. 전에는 3개까지만 나왔습니다([#67](https://github.com/ko-itbuddy/anchorwiki/issues/67)).
- **중괄호가 든 API 주소:** `/v1/api/orders/{orderId}`처럼 물으면 `/v1/api/orders`의 관계가 전부인 것처럼 나왔습니다. 이제 물어본 주소의 관계가 나옵니다. `:orderId`, `<orderId>`, `[orderId]`로 적어도 같은 주소로 봅니다. 물어본 주소가 없으면 더 짧은 주소의 관계를 대신 보여 주지 않습니다([#84](https://github.com/ko-itbuddy/anchorwiki/issues/84)).
- **읽을 수 없는 폴더:** 소스 하나를 읽을 수 없어도 다른 소스로 답하고, 전에 읽은 문단은 지우지 않습니다. 윗 폴더를 열 권한이 없을 때, 폴더의 목록을 볼 수 없을 때, 디스크가 빠져 폴더가 비었을 때가 그렇습니다. `update.py`는 읽지 못한 소스의 이름을 알려 주고 종료코드 4로 끝납니다. 파일을 정말 다 지웠다면 그 폴더에 빈 파일이라도 하나 두고 `update.py`를 실행하세요. 그러면 문단도 없어집니다([#52](https://github.com/ko-itbuddy/anchorwiki/issues/52)).
- **`ingest.py`와 `update.py`의 종료 코드:** 전에 글이 있던 소스에 이제 글이 하나도 없으면 5로 끝납니다. 전에는 글 일부를 받지 않았을 때와 똑같이 1이라 스크립트가 구별할 수 없었습니다. `ingest.py`는 전의 문단을 두고, `update.py`는 빼면서 몇 개인지 알려 줍니다. 남은 글이 없어 보여도, 읽지 못한 파일이나 아직 내려받지 않은 파일이 있으면 빼지 않습니다. 코드의 뜻은 [참고 문서](docs/reference.md#ingestpy와-updatepy의-종료-코드)에 있습니다([#65](https://github.com/ko-itbuddy/anchorwiki/issues/65)).
- **보호 장치가 아는 도구 이름:** 덤프 파일과 키 파일을 지키는 보호 장치가 에이전트의 도구 이름을 더 많이 압니다.
- **키 가리기:** 지식 베이스에 GitHub 토큰처럼 모양으로 알아볼 수 있는 키가 들어 있으면 이제 모든 명령의 출력에서 가립니다. 항목의 id, 소스와 지식 베이스의 이름, 묶음에 대한 답, 연결된 지식 베이스의 항목, 오류 메시지에서도 가립니다. `caller_`나 한글 바로 뒤에 붙은 키도 찾습니다. 그런 이름은 복사해서 쓰는 명령에도 넣지 않습니다.
- **주석이 많은 `tsconfig.json`:** `tsc --init`이 만든 파일처럼 주석 처리된 옵션이 여러 줄 이어지면 `update.py`가 끝나지 않았습니다. 이제 바로 읽습니다([#86](https://github.com/ko-itbuddy/anchorwiki/issues/86)).
- **드문 모양의 값:** 숫자가 길게 되풀이되는 값을 가릴 때 멈추던 것을 고쳤습니다.

### 0.4.2 in English

#### New

- **A tool that goes well with it:** the README introduces JAO, a plugin that picks the AI model for each request. It also says what leaves your computer when you set a key ([#68](https://github.com/ko-itbuddy/anchorwiki/issues/68)).

#### Fixed

- **Names with a Korean particle:** when `answer.py --validate-file --against` checked an answer, it missed a name with a particle right behind it, as in `decision.refund-days에`. An answer that stated an open decision as settled could pass. Such names are now found ([#48](https://github.com/ko-itbuddy/anchorwiki/issues/48)).
- **The reader in the plugin:** installed as a plugin in Claude Code, `kb-reader` read with the model of the main conversation. It now reads with the light model (Haiku), as it does in a clone. How to change the model is in [Detailed settings](docs/reference.md#에이전트별-기본-모델) (Korean) ([#80](https://github.com/ko-itbuddy/anchorwiki/issues/80)).
- **Very long names:** a question with a name of more than 1,000 parts, joined by dots or underscores, ended in an error. The whole name is compared now, and the answer says so when it is not there. For a word that is not in the knowledge base, the paths of all passages were read several times; they are read once now ([#55](https://github.com/ko-itbuddy/anchorwiki/issues/55)).
- **`query.py --source`:** code of another source stood in the list of passages when it named a function of the source asked for. Only passages of the source asked for are listed now ([#71](https://github.com/ko-itbuddy/anchorwiki/issues/71)).
- **A name together with other words:** when no passage fits the whole question, a passage with the name and some of the words came second. It comes first now if it holds more of the question. Passages with the name get half of the places also when only one file has the name; before, there were at most 3 ([#67](https://github.com/ko-itbuddy/anchorwiki/issues/67)).
- **API addresses with braces:** a question about `/v1/api/orders/{orderId}` listed the relations of `/v1/api/orders` as if they were all. The relations of the address asked for are listed now, also when it is written with `:orderId`, `<orderId>` or `[orderId]`. When that address is not there, a shorter one is no longer shown in its place ([#84](https://github.com/ko-itbuddy/anchorwiki/issues/84)).
- **Folders that cannot be read:** when one source cannot be read, the others are still answered from and the passages read before stay. This is so when a folder above is closed, when the folder does not allow listing, and when it is empty because a disk is not connected. `update.py` names the source and ends with exit code 4. If all its files were deleted for good, put any file there, an empty one too, and run `update.py`: then the passages go ([#52](https://github.com/ko-itbuddy/anchorwiki/issues/52)).
- **Exit codes of `ingest.py` and `update.py`:** when a source that gave text gives none any more, they end with 5. Before it was 1, the same as for a text that was refused, and a script could not tell them apart. `ingest.py` keeps the old passages; `update.py` takes them out and says how many. Even when no text seems to be left, nothing is taken out while a file could not be read or is not downloaded yet ([#65](https://github.com/ko-itbuddy/anchorwiki/issues/65)).
- **Names of tools that the guard knows:** the guard that protects dump files and files of keys covers more tool names of the agents.
- **Masked keys:** a key that a knowledge base holds and that is known by its form, such as a GitHub token, is now masked in the output of every command, also in ids of items, names of sources and knowledge bases, answers about groups, items of linked knowledge bases and error messages. A key right behind `caller_` or a Korean word is found too. Commands that are printed for copying leave such a name out.
- **A `tsconfig.json` with many comments:** `update.py` did not end when several commented options followed each other, as in a file made by `tsc --init`. Such a file is read at once now ([#86](https://github.com/ko-itbuddy/anchorwiki/issues/86)).
- **Values of an odd form:** masking no longer hangs on a value with a long row of numbers.

## 0.4.1

[English](#041-in-english)

### 고친 점

- **`#`이 길게 이어진 줄:** 주석의 구분선처럼 `#`이 수십 개 이어진 줄이 있으면 그 파일을 읽는 명령이 끝나지 않았습니다. 이제 바로 읽습니다. 비밀번호와 키는 전과 똑같이 찾아냅니다. 0.1.0부터 0.4.0까지 모든 버전에 있던 문제입니다([#75](https://github.com/ko-itbuddy/anchorwiki/issues/75)).

### 0.4.1 in English

#### Fixed

- **Long lines of `#`:** a line with some dozens of `#`, such as a ruler in a comment, kept the command that read the file running without end. Such a file is now read at once. Passwords and keys are found exactly as before. All versions from 0.1.0 to 0.4.0 have this fault ([#75](https://github.com/ko-itbuddy/anchorwiki/issues/75)).

## 0.4.0

[English](#040-in-english)

### 새로워진 점

- **나눠 읽기:** 질문에 맞는 문단이나 적어 둔 사실이 많으면 잘라 내지 않고 조각으로 나눠 모두 읽습니다. `answer.py --in-parts`가 조각을 만들고, `ask` 스킬이 조각마다 `kb-reader`에 맡깁니다. 답에는 조각 몇 개 중 몇 개를 읽었는지 나옵니다. 질문의 낱말이 하나도 없는 것은 읽지 않습니다. 방법은 [참고 문서](docs/reference.md#많은-문단을-나눠-읽기)에 있습니다.
- **호출로 묶기:** `kb.toml`에 `grouper = "by-calls"`를 적으면 서로 많이 부르는 함수끼리 묶습니다. Java와 Python 코드에서 됩니다. 적지 않으면 지금처럼 묶지 않습니다. 방법은 [묶음 문서](docs/grouper.md)에 있습니다. [@ysu7120-lab](https://github.com/ysu7120-lab) 님이 만들었습니다([#69](https://github.com/ko-itbuddy/anchorwiki/pull/69)).

### 고친 점

- **빠짐없는 관계:** 질문에 테이블이나 함수의 정확한 이름이 있으면, 그 이름과 바로 이어진 관계를 하나도 빼지 않고 보여 줍니다. `누가 써`, `누가 읽어`, `누가 불러`처럼 물으면 그 종류만, 이름만 적으면 모든 종류를 보여 줍니다. 관계마다 이름과 위치를 한 줄에 적고 `30개 중 30개`처럼 수를 알려 줍니다. 위키에 언제 적었는지도 나오고, 모두 같은 날이면 목록 위에 한 번만 적습니다. 원본이 바뀌었거나, 확인하지 못했거나, 검토에서 틀렸다고 한 관계는 목록에 넣지 않고 몇 개인지 적습니다. 전에는 `answer.py`가 200개, `query.py`가 20개쯤에서 잘랐습니다.
- **낱말만 겹치는 행:** 정확한 이름으로 물으면, 질문의 낱말만 들어 있는 행은 아래에 따로 나옵니다. 그 행들의 관계는 적지 않아서 답이 짧아집니다.
- **같은 이름이 여럿일 때:** 이름이 같은 항목을 모두 한 줄씩 보여 줍니다. 관계 목록은 앞의 10개만 펼치고, 하나만 골라 묻는 명령을 알려 줍니다.
- **평소에 쓰는 낱말이 이름일 때:** `order 테이블에 누가 써?`처럼 이름 옆에 종류를 적으면 그 테이블부터 찾습니다.
- **JSON의 새 항목 `relations`:** 위의 목록이 모두 들어 있습니다. `facts`와 `edges`는 전과 같습니다.

### 0.4.0의 알려진 한계

- **이름이 같은 함수:** 매개변수만 다른 Java 메서드를 하나씩 나누는 일은 이 버전에 없습니다. 0.5.0으로 옮겼습니다([#38](https://github.com/ko-itbuddy/anchorwiki/issues/38)).

### 0.4.0 in English

#### New

- **Reading in parts:** when many passages or written facts fit a question, they are cut into parts and all of them are read. `answer.py --in-parts` makes the parts, and the skill `ask` gives each one to a `kb-reader`. The answer says how many of the parts were read. What holds no word of the question is not read. See the [reference](docs/reference.md#많은-문단을-나눠-읽기) (Korean).
- **Groups by calls:** `grouper = "by-calls"` in `kb.toml` puts functions that call each other much into one group. It works for Java and Python code. Without that line nothing is grouped, as before. See [groups](docs/grouper.md) (Korean). Made by [@ysu7120-lab](https://github.com/ysu7120-lab) ([#69](https://github.com/ko-itbuddy/anchorwiki/pull/69)).

#### Fixed

- **Relations without a gap:** When a question has the exact name of a table or function, every direct relation of it is shown. "Who writes", "who reads" and "who calls" show that kind only; the name alone shows every kind. Each relation is on one line with its name and place, with a count such as "30 of 30". The date of recording is given too, once above the list when it is the same for all. Relations whose original has changed or could not be checked, or that a review refuted, are not in the list, and their number is given. Before, `answer.py` stopped at 200 and `query.py` at about 20.
- **Rows that only share words:** When you ask with an exact name, rows that only have words of the question stand below in a part of their own. Their relations are not listed, so the answer is shorter.
- **Several things of one name:** All of them are named, one on a line. The lists of the first 10 are written out, with the command that asks for just one.
- **An everyday word as a name:** With the type beside it, as in "who writes the order table?", the search starts from that table.
- **New field `relations` in JSON:** It holds the whole list. `facts` and `edges` are as before.

Known limits of 0.4.0:

- **Functions of the same name:** this version does not yet tell Java methods apart that differ only in their parameters. That has moved to 0.5.0 ([#38](https://github.com/ko-itbuddy/anchorwiki/issues/38)).

## 0.3.1

[English](#031-in-english)

### 새로워진 점

- **git을 덜 실행하는 답:** 원본이 git 저장소에 있으면 질문 하나에 git을 실행하는 횟수가 대개 줄었습니다. 한 저장소의 폴더 여러 개를 읽을 때 저장소의 설정을 한 번만 확인합니다. 안전 확인은 하나도 빼지 않았고, 답은 전과 같습니다.

### 고친 점

- **조건을 붙인 검색:** `--source`나 `--updated-since` 같은 조건이 이제 문서의 원문 문단도 찾습니다. 행이 하나도 없는 지식 베이스에서도 됩니다. 조건으로 가릴 수 없는 문단이 있으면 결과는 `nothing`이 아니라 `weak`이고, 그런 문단이 몇 개인지 나옵니다.
- **정확한 이름:** `AB-12`나 `Node.js` 같은 이름, 짧은 번호, 붙여 쓴 한국어 낱말은 그 부분들이 나란히 있을 때만 찾은 것으로 칩니다. 부분들이 여기저기 흩어져 있을 뿐이면 그 이름이 없다고 알려 줍니다. 질문과 다르게 적혀 있으면 어떻게 적혀 있는지도 나옵니다. `환불/취소`처럼 빗금으로 이은 두 낱말은 두 낱말로 찾습니다.
- **이름이 똑같은 행:** 질문에 `order_daily_info`나 `shop.order_daily_info`처럼 테이블이나 함수의 정확한 이름이 있으면, 이제 그 행이 이어진 항목과 함께 맨 앞에 나옵니다. 전에는 같은 낱말이 든 다른 행이 수백 개 있으면 아무 말 없이 빠질 수 있었습니다. 그 이름이 없는 행은 아래에 나오고 약하다는 표시가 붙습니다. `order`처럼 평소에 쓰는 낱말이 이름이면, 질문이 그 이름뿐일 때만 맨 앞에 나옵니다. 이름이 같은 행이 자리보다 많거나 관계를 다 보여 주지 못하면, 몇 건이 빠졌는지 알려 줍니다. `answer.py`의 JSON에는 빠진 관계의 수를 적는 새 항목 `edges_left_out`이 생겼습니다.
- **문서의 순서:** 한 파일이 답을 다 차지하지 않습니다. 다른 파일이 자리를 얻을 때까지 한 파일은 세 자리까지만 쓰고, 그 파일에 맞는 것이 몇 개 더 있는지 알려 줍니다. 질문의 낱말이 한곳에 다 있지 않으면 어느 낱말이 어디에 있는지 나옵니다.
- **없는 폴더:** 드라이브를 빼거나 폴더를 옮겨서 한 소스의 폴더가 없어도, 다른 소스에 대한 답이 나옵니다. 전에는 답 전체가 오류로 끝날 수 있었습니다. 답은 읽지 못한 소스와 마지막으로 읽은 때를 알려 주고, 그 소스의 기록을 사라진 것으로 세지 않고 확인하지 못한 것으로 보여 줍니다.
- **확인하지 못한 원본:** 원본을 열 수 없었을 뿐인데 답이 "원본이 바뀌었습니다"라고 하던 것을 고쳤습니다. 이제 바뀐 것과 확인하지 못한 것을 따로 세고, 확인하지 못한 이유를 알려 줍니다. `answer.py`의 JSON에서 `stale`에는 바뀐 것만 들어가고, 확인하지 못한 것은 새 항목 `unchecked`에 들어갑니다. `check.py`는 폴더가 없는 소스가 있으면 비교하지 못한 근거와 문단의 수를 `WARN` 줄로 알려 주고, 종료 코드는 전과 같습니다. 코드 소스의 폴더가 없을 때 `check.py`가 파이썬 오류로 끝나던 것도 고쳤습니다. `sync.py once`는 그런 소스를 알리지 않았는데, 이제 같은 줄을 stderr에 내고 새 항목 `not_checked`에 적습니다. 파일을 읽을 수는 있지만 목록을 볼 수 없는 폴더를 `not read`라고 하던 것도 고쳤습니다.
- **열 수 없는 폴더:** git 저장소가 아닌 폴더에 읽을 권한이 전혀 없어도 다른 소스에 대한 답이 나옵니다. 답은 어느 소스에 권한이 없는지 알려 주고, `fetch.py`와 `check.py`는 실패로 끝납니다. 권한이 일부만 있으면 git 저장소인지 알 수 없어서 답을 멈추고 어느 소스인지 알려 줍니다. 이때 종료 코드는 1이 아니라 4입니다.
- **아직 할 것이 없는 검사:** 문서만 넣은 지식 베이스처럼 볼 것이 처음부터 없던 검사는 `check.py`에서 이제 `NOT YET`으로 나오고, 종료 코드는 0입니다. 전에 있던 내용이 사라졌다면 전처럼 실패합니다.
- **글이 없는 폴더:** 새로 등록한 폴더에 글이 없으면 `ingest.py`가 그 이름을 알려 주고 정상으로 끝납니다. 전에 글을 읽어 온 소스에서 이제 아무것도 나오지 않으면, 다른 소스를 저장한 뒤 실패로 알려 줍니다. 전에는 다른 소스에 글이 있으면 알리지 않고 지나갔습니다.
- **소스 안의 닫힌 폴더:** 소스 안에 열 권한이 없는 폴더가 있으면 `ingest.py`와 `update.py`가 그 안의 문서를 지워진 것으로 보고 문단을 빼던 것을 고쳤습니다. 이제 전에 읽은 문단은 그대로 두고, 나머지를 저장한 뒤 어느 폴더인지 알리고 실패로 끝납니다.
- **폴더가 없을 때의 새로고침:** 소스의 폴더가 잠시 없을 때 `refresh.py`가 확인된 사실을 미확인으로 낮춰 저장하던 것을 고쳤습니다. 이제 그대로 둡니다.
- **git이 없는 컴퓨터:** git 저장소가 아닌 폴더의 원본이 바뀌었을 때, git이 없으면 답이 오류로 멈추던 것을 고쳤습니다. 이제 바뀐 내용을 그대로 보여 줍니다. 저장소 안의 원본은 git 없이 읽지 않고, git이 없다고 알려 줍니다.
- **방금 읽은 원본:** 첫 답이 방금 읽은 원본을 `last checked never`라고 하던 것을 고쳤습니다.
- **원본에서 지운 글:** 원본에서 지운 글이 이 컴퓨터의 캐시 폴더에 다음 답을 할 때까지, 또는 더 오래 남던 것을 고쳤습니다. 이제 `ingest.py`, `build.py`, `update.py`, `sync.py`가 바뀐 것이 있으면 보관해 둔 답과 발췌를 지우고, 그 뒤의 답도 원본에 없는 글은 캐시에 두지 않습니다. 옛 버전이 남긴 것은 첫 빌드 때 지워집니다. 다만 git의 기록에는 옛 글이 그대로 있고, 옛 커밋을 근거로 적은 행이 있으면 답이 그 글을 거기서 읽어 보여 줍니다. `map.py`가 보관하는 주소와 경로는 다음 `map.py`가 바꿉니다. 비밀번호였다면 꼭 바꾸세요.

### 0.3.1의 알려진 한계

- **저장소를 많이 연결할 때:** 질문할 때마다 연결된 git 저장소마다 한 번씩 새 커밋이 있는지 묻습니다. 저장소가 N개면 질문 하나에 N번 묻고, 여러 세션이 동시에 물으면 그만큼 늘어납니다. 서버가 요청이 너무 많다고 거절해도(429) 기다렸다가 다시 묻는 기능은 아직 없으니, 저장소를 많이 연결할 때는 주의하세요. 0.3.0도 같습니다.
- **이름이 같은 함수:** 한 파일에 이름이 같은 함수나 메서드가 여럿이면 하나로 저장하고, 부르는 곳도 한데 모아 보여 줍니다. 매개변수만 다른 Java 메서드가 그렇습니다. 0.3.1부터는 정의가 몇 개이고 몇 번째 줄에 있는지 답에 함께 나옵니다. 0.3.0은 이런 말 없이 섞어서 보여 줍니다. 아주 크거나 너무 깊게 겹친 파일은 살피지 않고, 확인하지 못한 파일로 셉니다. 하나씩 나누는 일은 0.5.0에서 합니다.
- **언어 서버 없이 그린 지도:** 언어 서버를 쓰지 않으면, 부르는 대상을 적지 않은 호출(`send("x")`)을 같은 클래스의 메서드에 연결합니다. 부모 클래스에 있는 이름이 같은 메서드를 부른 것이어도 그렇게 연결할 수 있습니다. 0.3.0도 같습니다.

### 0.3.1 in English

#### New

- **Fewer git starts for an answer:** when the originals are in a git repository, a question usually starts git fewer times. When several folders of one repository are read, its settings are examined once for all of them. No safety check was left out, and the answers are the same.

#### Fixed

- **Search with a filter:** a filter such as `--source` or `--updated-since` now finds passages of documents too, also in a knowledge base without rows. While there are passages that a filter cannot judge, the result is `weak` with their number, and not `nothing`.
- **Exact names:** a name such as `AB-12` or `Node.js`, a short key or a Korean word written together counts as found only where its parts stand side by side. When they only stand here and there, the answer says that the name is not in this knowledge base. When the name is written in another way than in the question, the answer shows how. Two words joined by a slash, such as `refund/cancel`, are searched as two words.
- **The row with the very name:** when a question names a table or a function by its exact name, such as `order_daily_info` or `shop.order_daily_info`, that row now comes first, with what is linked to it. Before, it could be missing without a word when hundreds of other rows had the same words in them. Rows without the name stand below it and are marked as weak. A name that is an everyday word, such as `order`, comes first only when it is the whole question. When more rows have the name than there is room for, or not all relations are shown, the answer says how many are left out. In the JSON of `answer.py`, that number of relations is the new field `edges_left_out`.
- **Order of documents:** one file no longer fills the whole answer. It takes three places until other files had theirs, and the answer says how many more of it fit. When no place holds all words of the question, the answer says which words stand where.
- **A folder that is away:** when the folder of one source is missing, because a drive is not connected or the folder was moved, questions about the other sources are answered. Before, the whole answer could end with an error. The answer names the source that could not be read and when it was last read, and shows its facts as not checked, not as gone.
- **Not checked is not changed:** when an original could not be opened, the answer said that it had changed. Now `the original has changed` and `could not be checked` are counted apart, and the second one gives the reason. In the JSON of `answer.py`, `stale` holds only what has changed, and what could not be checked is in the new field `unchecked`. `check.py` prints a `WARN` line for a source whose folder is missing, with the number of facts and passages that were not compared. The exit code is the same as before, and a missing folder of a code source no longer ends `check.py` with a Python error. `sync.py once` prints the same line on stderr and has the new field `not_checked`; before, it said nothing of such a source. A folder whose files can be read but not listed is no longer called `not read`.
- **A folder that cannot be opened:** when this user may not read a folder at all, questions about the other sources are answered. The answer names the source and says that the permission is missing, and `fetch.py` and `check.py` fail. When only a part is allowed, nobody can say whether it is a git repository, so the answer stops and names the source. The exit code is then 4 instead of 1.
- **Checks with nothing to look at so far:** a check that never had anything to look at, as in a knowledge base of documents only, is now shown by `check.py` as `NOT YET`, and the exit code is 0. When something that was there is gone, it fails as before.
- **A folder without text:** when a newly added folder holds no text, `ingest.py` names it and ends without an error. When a source gave text before and gives none now, that is a failure, after the other sources are stored. Before, it passed without a word when other sources had text.
- **A closed folder inside a source:** when a source had a folder in it that you may not open, `ingest.py` and `update.py` took its documents for deleted and dropped their passages. Now what was read before stays, the rest is stored, and the command names the folder and ends with a failure.
- **Refresh while a folder is away:** when the folder of a source was away for a while, `refresh.py` stored its confirmed facts as unconfirmed. Now they stay as they are.
- **A computer without git:** when an original in a folder that is no git repository had changed and git was missing, an answer broke off with an error. It now shows the change. Originals in a repository are not read without git, and the message says that git is missing.
- **Originals that were just read:** the first answer no longer says `last checked never` about originals that it has just read.
- **Text that was taken out of an original:** it stayed in the cache folder of this computer until the next answer, or longer. When something has changed, `ingest.py`, `build.py`, `update.py` and `sync.py` now clear the kept answers and excerpts, and later answers keep no text there that its original does not hold any more. What older versions left goes with the first build. The history of git still holds the old text, and an answer reads it there and shows it while a row cites the old commit. Addresses and paths that `map.py` keeps are replaced by the next `map.py`. If it was a password, change it.

Known limits of 0.3.1:

- **Many repositories:** every question asks each connected git repository once for new commits, so N repositories mean N asks for one question, and several sessions at once multiply that. AnchorWiki does not yet wait when a server refuses because of too many requests (429), so take care before you connect many repositories. This holds for 0.3.0 too.
- **Functions of the same name:** when a file has several functions or methods of one name, they are stored as one item and their callers are listed together. Java methods that differ only in their parameters are such a case. From 0.3.1 on the answer says how many definitions there are and on which lines. 0.3.0 mixes them without a word. A file that is very large or too deeply nested is not looked at and is counted as not checked. Telling them apart comes in 0.5.0.
- **Maps drawn without a language server:** a call that names no object (`send("x")`) is joined to the method of its own class, even when a method of the same name in a parent class was meant. This holds for 0.3.0 too.

## 0.3.0

[English](#030-in-english)

### 새로워진 점

- **다른 KB의 항목과 잇기:** 내 KB의 항목에서 다른 KB의 항목으로 연결을 달 수 있습니다. 답에 그 항목이 지금도 그대로인지, 바뀌었는지, 없어졌는지가 함께 나옵니다. 연결은 내 KB에만 저장하고 상대 KB는 읽기만 합니다. 공개 KB에는 비공개 KB로 가는 연결을 저장하지 않습니다. 명령은 `link.py`이고, 쓰는 법은 [다른 KB의 항목과 잇기](docs/reference.md#다른-kb의-항목과-잇기)에 있습니다.
- **이어질 항목 찾기:** `link.py scan <이름>`이 다른 KB에서 같은 Jira 티켓, 위키 페이지, Figma 화면을 찾아 보여 줍니다. `--apply`를 붙이면 연결로 저장합니다. 이렇게 찾은 연결은 검토를 통과해야 쓸 수 있고, 확실하지 않은 것은 잇지 않고 물어봅니다. 맞는 짝이 없으면 `link.py none`으로 답하고, 같은 질문은 다시 나오지 않습니다.
- **소스의 저장소 주소:** 소스를 등록하면 그 저장소의 주소를 로그인 정보 없이 함께 저장합니다. `private`이라고 적지 않은 KB에는 누구나 읽을 수 있는 저장소의 주소만 저장합니다. 이미 등록한 소스는 `add_source.py <이름> --address`로 저장하세요.
- **이름으로 KB 고르기:** `--kb`에 폴더 대신 내 KB 목록의 이름을 쓸 수 있습니다. `anc default <이름>`으로 기본 KB를 정하면 어느 폴더에서든 `anc ask`로 물을 수 있고, 답의 첫 줄에 어느 KB가 왜 답했는지 나옵니다. KB에 쓰는 명령은 기본 KB를 쓰지 않습니다.
- **옮긴 KB 찾기:** 이름으로 부른 KB가 제자리에 없으면 이 컴퓨터의 어느 폴더에서 봤는지 알려 줍니다. `peers.py list --copies`로 본 KB를 모두 보고, `peers.py find <폴더>`로 찾을 수 있습니다. 알려 주기만 하고 저절로 바꾸지는 않습니다.
- **버전 확인:** `anc doctor`가 이 컴퓨터의 AnchorWiki 버전들이 서로 맞는지 알려 줍니다. 프로그램, 터미널의 `anc`, 플러그인 파일, uv와 Python, 목록에 있는 KB를 비교하고, 맞지 않는 것마다 할 일을 한 줄로 보여 줍니다. `--json`과 종료코드 0·1이 있어 사람 없이도 돌릴 수 있습니다.
- **어느 폴더에서나 시작:** `scripts/anc`로 AnchorWiki를 어느 폴더에서나 시작할 수 있습니다. uv가 없거나 실행되지 않으면 Python 3.11 이상으로 시작하고, 프로그램 폴더에는 아무것도 쓰지 않습니다. 코드 지도에 필요한 패키지는 `anc install parsers`로 한 번만 받습니다.
- **문서에 적힌 링크:** 문서의 같은 제목 아래에 `원본: https://...` 같은 줄이 있으면, 답이 그 주소를 "문서에 적힌 링크 (확인 안 함)"로 함께 보여 줍니다. 주소가 둘이거나 로그인 정보가 들어 있으면 보여 주지 않습니다.
- **문서 구절이 먼저:** 답에서 질문에 맞는 문서 구절이, 같은 낱말만 담은 확인되지 않은 함수보다 먼저 나옵니다. 함수나 코드를 묻는 질문에서는 함수가 그대로 먼저 나옵니다.
- **KB 옆에 둔 팩:** 직접 만든 팩을 지식 베이스 옆에 두면 어느 컴퓨터에서든 찾습니다. `init.py`는 이런 팩을 짧은 경로로 적습니다.
- **공개 저장소 푸시 확인:** 푸시 확인을 꺼 둔 저장소에 ID가 없는 지식 베이스가 새로 들어와도 한 번 알려 줍니다.
- **함께 묶인 것 보기:** `kb.toml`에 `grouper = "by-table"`을 적으면 테이블마다 그 테이블을 읽거나 쓰는 코드를 묶어 저장합니다. 답에 나온 항목이 묶음에 들어 있으면 답 아래에 근거와 따로 보여 주고, `--group-of <id>`로 함께 묶인 것을 모두 봅니다. 묶음은 계산 결과일 뿐 근거가 아닙니다. `update.py`가 필요할 때만 다시 계산하고, 오래됐거나 섞이면 `check.py`가 알려 줍니다. 기본값은 묶지 않는 것이고, 다른 알고리즘은 `docs/grouper.md`를 보고 더할 수 있습니다.
- **플러그인만 설치해도 동작:** 저장소를 clone 하지 않아도 됩니다. 플러그인에 프로그램이 함께 들어 있어서, 어느 폴더에서 에이전트를 열어도 스킬을 쓸 수 있습니다. [설치하는 방법](docs/reference.md#플러그인으로-설치하기)
- **플러그인에 함께 오는 보호 장치:** 플러그인으로 설치해도, 에이전트가 KB에 저장된 파일을 직접 고치거나, 사람만 할 수 있는 허락을 대신 하거나, 키와 비밀번호 파일을 읽으려 하면 막습니다. 어느 폴더에서 열든 같습니다. 무엇을 하는지 알아낼 수 없는 명령과 보호 장치가 시작되지 못한 때는 막지 않습니다. Codex에서는 사용자가 훅을 허락해야 켜지고, 업데이트로 훅이 바뀌면 다시 허락해야 합니다.
- **두 보호 장치가 함께 막는 것:** clone 한 폴더의 보호 장치와 플러그인의 보호 장치가 이제 모두, AI가 KB를 공개로 바꾸는 수정, 믿는 KB라고 대신 답하는 `peers.py add --trust`, 내 KB 목록이나 허락한 폴더 목록을 직접 고치는 일을 막습니다. 이런 일은 사람이 터미널에서 명령으로 합니다.
- **미래로 적힌 확인 시각:** 원본을 마지막으로 확인한 시각이 지금보다 5분 넘게 뒤로 적혀 있으면 확인한 적이 없는 것으로 봅니다. 전에는 확인하지 않은 원본도 방금 확인했다고 나올 수 있었습니다.
- **없어진 폴더 정리:** `trust.py --remove-missing`이 이 컴퓨터에서 허락한 폴더 가운데 지금 없는 것을 보여 줍니다. 한 번 묻고, `y`라고 답하면 목록에서 뺍니다. 뺀 폴더가 다시 생기면 허락할지 새로 묻습니다.
- **바뀐 뒤 첫 검색:** 바뀌지 않은 소스는 다시 나누지 않아, 내용이 바뀐 뒤 첫 검색이 빨라졌습니다. 지어낸 12만 9천 행짜리 KB에서 18초 걸리던 것이 14초 걸렸습니다. Mac 한 대에서 세 번 잰 중간값입니다.
- **모르는 사람이 만든 KB와 답:** 0.2.2에서 남아 있다고 적은 두 가지를 막았습니다. 답에서 KB 글에 든 그림과 주소를 숨긴 링크는 글자로만 나옵니다. JSON 출력에서는 이름, 요약, 경고에 든 글이 AnchorWiki의 확인 표시처럼 보이지 않습니다. 그래도 알아 둘 점이 있습니다.
  - 그냥 적힌 웹 주소는 보는 프로그램에 따라 링크가 될 수 있습니다. 이때는 어디로 가는지 주소가 그대로 보입니다.
  - 인용한 원문은 코드처럼 따로 친 칸 안에 한 글자도 바꾸지 않고 보여 줍니다. 그 안의 그림, 링크, HTML은 동작하지 않고, 원문이 칸을 벗어나 AnchorWiki의 말처럼 보일 수 없습니다. 칸 안의 글은 문서의 말이므로, 거기에 확인 표시처럼 적힌 글은 AnchorWiki가 붙인 것이 아닙니다. JSON에서는 원문, id, 위치가 적힌 그대로 나옵니다.
  - 달러 기호(`$`) 사이에 적힌 글은 보는 프로그램에 따라 수식으로 그려질 수 있습니다.
- **정기 동기화 명령:** `sync.py schedule`은 폴더 이름에 퍼센트 기호(`%`)가 있으면 명령을 보여 주지 않고 이름을 바꾸라고 알려 줍니다. cron이 그 기호에서 명령을 끊기 때문입니다.
- **열어 둔 폴더에 든 프로그램:** Windows에서 0.2.x의 `anc` 명령은 지금 열어 둔 폴더에 `uv`라는 이름의 프로그램 파일이 있으면 그것을 실행할 수 있었습니다. 모르는 사람에게 받은 폴더라면 위험합니다. 이제 AnchorWiki는 시작할 프로그램을 `PATH`에 전체 경로로 적힌 폴더에서만 찾습니다. Mac과 Linux에서도 `PATH`의 빈 칸이나 상대 경로는 보지 않습니다. `anc` 명령을 쓰고 있다면 [한 번 할 일](#02x에서-올릴-때)이 있습니다.
- **모르는 사람이 만든 KB와 메시지:** 소스와 항목, 팩의 이름이 터미널 메시지에 거짓 줄을 넣을 수 있던 곳을 찾아 고쳤습니다. 0.2.2에서 남아 있다고 적은 오류 메시지 문제입니다. 모든 메시지를 확인한 것은 아닙니다. 마지막 동기화 시각은 시간대까지 적힌 제대로 된 시각일 때만 믿고, 아니면 한 번도 가져오지 않은 것으로 봅니다. `check.py`는 검색용 파일(`kb.db`)이 데이터베이스가 아니거나 소스 이름에 줄바꿈이 들어 있어도 긴 오류로 끝나지 않고, 무엇이 문제인지 알려 줍니다. 파일이 데이터베이스가 아니면 다시 만드는 명령도 보여 줍니다. 따로 할 일은 없습니다.
- **근거 없는 내용은 모델이 확정하지 못함:** 출처가 하나도 없는 항목과 관계는 AI가 검토해도 확정되지 않습니다. 사람은 직접 확정할 수 있고, 그러면 답에 사람이 맞다고 했지만 출처는 없다고 나옵니다. 전에 AI의 검토만으로 이렇게 확정된 행은 `check.py`가 이름을 알려 주고, 답에는 미확인으로 나옵니다. 저장된 내용은 저절로 바뀌지 않습니다.
- **사람의 검토는 사람만:** AI나 팩을 만든 사람이 검토 결과를 사람이 확인한 것으로 저장할 수 있었습니다. 그러면 아무도 확인하지 않은 내용이 답에 `[confirmed:person]`으로 나왔습니다. 0.2.x도 해당합니다. 이제 `review.py add --by-person`에 사람이 터미널에서 답해야만 저장됩니다. 전에 저장된 것은 정말 사람이 확인했는지 `check.py`도 가려낼 수 없으니, 중요한 내용은 다시 확인하세요. 이 때문에 열리지 않는 팩이 있으면, 무엇을 바꿔야 하는지 메시지로 알려 줍니다.
- **사람이 틀렸다고 한 내용:** 사람이 틀렸다고 판정하면, 내용이나 근거가 바뀌지 않는 한 AI가 다시 맞다고 해도 통과하지 못합니다. 전에 AI가 다시 통과시킨 내용은 답에서 빠지고 `check.py`가 이름을 알려 줍니다. 저장된 내용은 바뀌지 않습니다.
- **`dumps`가 링크인 KB:** `dumps` 폴더 대신 다른 곳을 가리키는 심볼릭 링크를 둔 KB는 공개 저장소로 push 해도 멈추지 않았습니다. 이제 이런 KB도 멈추고 알려 줍니다.
- **팀 안내서의 틀린 설명:** [팀 지식 베이스 시작하기](docs/guide/start-a-team-kb.md)에 코드의 함수 본문은 KB에 들어가지 않는다고 적혀 있었습니다. Python 코드는 함수와 클래스의 본문까지 들어갑니다. 테이블과 컬럼에 달린 설명(COMMENT) 전체와 소스를 등록할 때 적은 폴더 위치도 들어가는데, 안내서에 빠져 있었습니다. 전체 경로로 적었다면 컴퓨터의 사용자 이름이 보일 수 있습니다. 모두 0.2.x에서도 그랬습니다. 안내서를 바로잡았습니다. 코드를 등록한 KB를 다른 사람과 함께 쓴다면, 누가 그 KB를 읽을 수 있는지 확인하세요.
- **받은 저장소의 `.state`:** 받은 저장소가 git에 `.state` 폴더를 넣어 두면 `dumps`에 없는 내용이나 가져온 시각을 끼워 넣을 수 있었습니다. 이제 git이 그 폴더를 추적하면 명령이 멈추고, 파일을 남긴 채 git에서만 빼는 방법을 한 줄로 알려 줍니다. git 없이 받은 KB에 끝나지 않은 쓰기가 있으면 옮기기 전에 묻습니다. `.state` 안에서 KB 밖으로 나가는 링크는 거절합니다.

### 0.2.x에서 올릴 때

- `anc` 명령을 쓰고 있다면 올린 뒤에 `anc setup`을 한 번 더 실행하세요. AnchorWiki를 받아 둔 폴더에서 실행하면 됩니다. 이미 있는 `anc` 명령은 이렇게 해야 새것으로 바뀝니다. 바꾸지 않았으면 `anc doctor`가 알려 줍니다.
- 플러그인을 설치해 두었다면 지웠다가 다시 깔 필요 없이 업데이트하면 됩니다. Claude Code에서는 `claude plugin marketplace update anchorwiki-marketplace`를 먼저, `claude plugin update anchorwiki@anchorwiki-marketplace`를 그다음에 실행하고 다시 시작하세요. 첫 명령을 빼면 옛 버전이 최신이라고 나옵니다. Codex에서는 `codex plugin marketplace upgrade anchorwiki-marketplace`를 실행하고, 새로 시작한 뒤 `/hooks`에서 보호 장치를 허락하세요.
- KB가 필요한 명령에 `--kb`를 적지 않았고 지금 폴더에서 KB를 찾지 못하면, 한 문장으로 이유를 알려 주고 종료코드 2로 끝납니다. 전에는 1로 끝나기도 했습니다.
- 연결이 하나라도 있는 KB는 0.2.x에서 열리지 않습니다. 팀이 모두 0.3.0으로 올린 다음 연결을 다세요.
- 올린 뒤 처음에는 `check.py`가 검색용 파일이 낡았다고(`stale store`) 알려 줍니다. `update.py`나 `build.py`를 한 번 실행하면 없어집니다.
- 사람이 틀렸다고 판정한 내용을 그 뒤에 AI가 다시 통과시킨 적이 있다면, 0.3.0은 그 내용을 다시 틀린 것으로 봅니다. 사람이 정할 때까지 `update.py`는 종료코드 1로 끝나고 `check.py`가 그 내용의 이름을 알려 줍니다. 맞는 내용이면 사람이 터미널에서 `review.py add --by-person`으로 통과시키고, 아직 모르면 `record.py`로 `heuristic`(미확인)이라고 다시 기록하세요.
- `kb.toml`의 `pack`을 짧은 경로로 바꾸려면 팀이 모두 0.3.0으로 올린 다음 바꾸세요. 0.2.x는 짧은 경로로 적은 팩을 찾지 못합니다.

### 0.3.0의 알려진 한계

- **보호 장치:** 무엇을 하는지 알 수 없는 명령은 막지 않습니다. KB와 관련된 명령을 제시간에 판단하지 못하면 어느 운영체제에서나 막습니다.
- **clone 하지 않고 받은 KB:** 압축 파일처럼 폴더째 받은 KB에는 보낸 사람의 컴퓨터에서 쓰던 `.state` 폴더가 들어 있을 수 있습니다. 거기에 적힌 마지막으로 가져온 시각은 미래가 아니면 그대로 믿습니다. `.git` 폴더까지 함께 들어 있으면, 끝나지 않은 쓰기를 묻지 않고 마저 실행해 `dumps`가 바뀔 수 있습니다. 되도록 clone 해서 받으세요. 폴더째 받았다면 첫 명령을 실행하기 전에 KB 폴더의 `.state`를 지우고 `fetch.py`를 실행하세요. `dumps`에 저장된 내용은 지워지지 않습니다.
- **사람에게 묻는 질문:** AI가 실수로 대신 답하지 못하게 하는 장치입니다. 사람이 답했다는 증명은 아닙니다.
- **모르는 사람에게 받은 폴더와 잇기:** git으로 받지 않은 폴더라면, 연결에 그 폴더의 주소가 아니라 다른 저장소의 주소가 저장될 수 있습니다. 저장된 주소를 확인하세요.
- **터미널에 나오는 목록:** `map.py`, `ddl.py`, `delete.py`가 보여 주는 목록, `query.py`의 `read:` 줄, `fetch.py`, `sync.py`, `check.py`의 출력은 터미널에서 읽도록 만들었습니다. 모르는 사람이 만든 KB라면 이런 출력을 위키 페이지나 문서에 붙여 넣지 마세요. KB에 든 글이 그 페이지에서 링크나 그림으로 바뀔 수 있습니다.
- **소스가 공개라는 표시:** 누군가 KB 파일에 소스가 공개라고 직접 적어 넣으면 `check.py`는 그대로 믿습니다. 남이 고친 KB를 공개하기 전에는 소스가 정말 공개인지 확인하세요.

### 0.3.0 in English

- **Link to an item of another KB:** an item of your KB can point to one of another KB. The answer says whether that item is unchanged, changed or gone. The link is stored in your KB only; the other one is read and never changed. A public KB stores no link to a private one. The command is `link.py`.
- **Find items to link:** `link.py scan <name>` looks in another KB for the same Jira ticket, wiki page or Figma frame and shows what it finds; `--apply` stores the links. Such a link counts only after a review, and what is not certain is asked and not linked. `link.py none` answers that none of them fits, and the same question does not come again.
- **The address of a source's repository:** registering a source also stores the address of its repository, without a login. A knowledge base that does not say it is `private` stores only the address of a repository that anyone can read. For a source that is registered already: `add_source.py <name> --address`.
- **Choose a KB by name:** `--kb` takes a name from your list as well as a folder. After `anc default <name>` you can ask with `anc ask` from any folder; the first line of the answer says which KB answered and why. Commands that write to a KB never use the default.
- **Find a KB that was moved:** when a named KB is not in its place, the message says in which folder of this computer it was seen. `peers.py list --copies` shows all that were seen, `peers.py find <folder>` looks for them. It only tells you and changes nothing by itself.
- **Check the versions:** `anc doctor` says whether the versions of AnchorWiki on this computer fit together: the program, `anc` in your terminal, the plugin files, uv and Python, and the KBs on your list. For each mismatch it shows one line with what to do. `--json` and the exit codes 0 and 1 let it run unattended.
- **Start from any folder:** `scripts/anc` starts AnchorWiki from any folder. Without a working uv it uses Python 3.11 or newer, and it writes nothing into the program's folder. The packages for the code map are fetched once with `anc install parsers`.
- **Links written in a document:** when a line such as `source: https://...` stands under the same heading, the answer shows the address as a link from the document that was not checked. It shows none when there are two addresses or one holds a login.
- **Passages first:** in an answer, a passage of a document that fits the question comes before unconfirmed functions that hold only the same words of it. When you ask for a function or for code, the functions still come first.
- **A pack beside the KB:** a pack of your own beside the KB is found on every computer, and `init.py` writes it as a short path.
- **Push check:** when a KB without an id comes into a repository whose push check is off, you are told once.
- **See what belongs together:** with `grouper = "by-table"` in `kb.toml`, the code that reads or writes a table is stored as one group with it. When a row of an answer is in a group, the group is shown below the answer, apart from the evidence, and `--group-of <id>` lists everything in it. A group is calculated and is no evidence. `update.py` calculates it again only when needed, and `check.py` says when it is old or mixed. By default nothing is grouped; `docs/grouper.md` says how to add another algorithm.
- **The plugin works on its own:** no clone is needed. The plugin brings the program along, so the skills work in whatever folder you open your agent. [How to install it](docs/reference.md#플러그인으로-설치하기) (Korean)
- **The plugin brings its guard along:** installed as a plugin, too, AnchorWiki stops an agent that wants to edit the stored files of a KB by hand, to give a permission that only a person gives, or to read files of keys and passwords, in whatever folder you open it. It does not stop a command whose effect it cannot tell, nor anything when the guard itself cannot start. In Codex the hooks run only after you have accepted them, and again after an update that changes them.
- **What both guards refuse:** the guard in a cloned folder and the guard of the plugin now both refuse an edit by an AI that makes a KB public, `peers.py add --trust`, which says in your place that you trust a KB, and writes by hand to your own lists, such as your KBs or the folders you accepted. A person does these things with the commands in a terminal.
- **A check that is still to come:** when the time of the last check of a source is more than five minutes in the future, it counts as never checked. Before, a source that nobody had checked could be shown as checked just now.
- **Clear out folders that are gone:** `trust.py --remove-missing` shows which folders you accepted on this computer are no longer there. It asks once and takes them out of the list if you answer `y`. If such a folder comes back, you are asked about it anew.
- **First search after a change:** a source that has not changed is not split again. On a made-up KB of 129,000 rows the first search took 14 s instead of 18 s, the median of three runs on one Mac.
- **Answers and KBs made by someone you do not know:** two things that 0.2.2 named as still open are closed. In an answer, pictures and links with a hidden address that stand in the text of a KB are shown as plain text. In JSON output, the text in names, summaries and warnings no longer looks like a mark of AnchorWiki that says "confirmed". Some things to know:
  - A bare web address may still become a link in some viewers; you then see where it leads.
  - A quoted original stands in a block of its own, like code, and not a letter of it is changed. Pictures, links and HTML in it do nothing, and it cannot leave the block and look like the words of AnchorWiki. What stands in the block is what the document says, so a mark in there was not set by AnchorWiki. In JSON, originals, ids and places are given as they are written.
  - Text between dollar signs (`$`) may be drawn as a formula in some viewers.
- **The command for a regular sync:** when the name of the folder holds a percent sign (`%`), `sync.py schedule` shows no command and asks you to rename the folder, because cron cuts a command at that sign.
- **Programs that lie in the open folder:** on Windows, the command `anc` of 0.2.x could start a program file named `uv` that lies in the folder you have open. In a folder from someone you do not know, that is dangerous. AnchorWiki now looks for the programs it starts only in the folders that `PATH` names by their full path; on Mac and Linux, too, it skips empty and relative entries of `PATH`. If you use the command `anc`, there is one thing to do once; it stands below this list.
- **Messages and KBs made by someone you do not know:** names of sources, items and packs no longer add a false line to the messages in the terminal where we found this. It is the problem with error messages that 0.2.2 named as still open; not every message was checked. The time of the last sync counts only when it is a real time with a time zone; anything else is taken as never fetched. When the file for searching (`kb.db`) is not a database, or the name of a source holds a line break, `check.py` no longer ends in a long error but says what is wrong. For such a file it also shows the command that makes it again. There is nothing for you to do.
- **No model confirms what has no source:** an item or a relation without any evidence is not confirmed by an AI review any more. A person can still confirm it, and the answer then says that a person said so and that no source is given. Rows that only an AI review confirmed this way before are named by `check.py` and shown as unconfirmed; nothing stored is changed by itself.
- **Only a person gives a person's review:** an AI, or whoever made a pack, could store a review as confirmed by a person. Content that nobody had checked then showed as `[confirmed:person]` in answers. 0.2.x is affected as well. Such a review is now stored only after a person answers in a terminal at `review.py add --by-person`. Among those stored before, not even `check.py` can tell which a person really gave, so check again what matters to you. If a pack no longer opens because of this, the message says what to change.
- **What a person found wrong:** once a person has judged something wrong, an AI review cannot pass it again unless the content or its evidence changes. Content that an AI passed again before is left out of answers, and `check.py` names it. What is stored does not change.
- **A KB whose `dumps` is a link:** a KB with a symbolic link in place of the `dumps` folder was not stopped on a push to a public repository. It is now stopped and named like any other.
- **A wrong statement in the guide for teams:** [Start a team knowledge base](docs/guide/en/start-a-team-kb.md) said that the function bodies of code do not go into a KB. Python code goes in with the bodies of its functions and classes. The full comments of tables and columns go in too, and the folder of a source as you wrote it when you registered it; the guide did not say so. A full path can show the user name on your computer. All this was so in 0.2.x too. The guide is corrected. If you share a KB with code in it, look who can read that KB.
- **The `.state` folder of a repository you were given:** when git tracked that folder, it could slip in rows that `dumps` does not show, or the time of a fetch. Commands now stop and say on one line how to take it out of git and keep the files. In a KB without git, an unfinished write is asked about before it is moved. A link in `.state` that leads out of the KB is refused.

When you upgrade from 0.2.x: a command that needs a KB, gets no `--kb` and finds none in the current folder now ends with one sentence and exit code 2; before it could be 1. 0.2.x does not open a KB that has a link, so add links only after the whole team has 0.3.0. Change `pack` in `kb.toml` to a short path only after the whole team has 0.3.0, because 0.2.x does not find such a pack.

After the upgrade, `check.py` first calls the file for searching a `stale store`. Run `update.py` or `build.py` once and that is gone.

If an AI review passed something again after a person had judged it wrong, 0.3.0 takes it as wrong again. Until a person decides, `update.py` ends with exit code 1 and `check.py` names it. If it is right after all, a person passes it in a terminal with `review.py add --by-person`; if that is not known yet, record it again as `heuristic` (unconfirmed) with `record.py`.

If you use the command `anc`, run `anc setup` once more after the upgrade, in the folder of AnchorWiki. Only that replaces the command you have. If you did not, `anc doctor` tells you.

If you have the plugin, update it; you need not remove it first. In Claude Code run `claude plugin marketplace update anchorwiki-marketplace`, then `claude plugin update anchorwiki@anchorwiki-marketplace`, and restart. Without the first command it says that the old version is the latest. In Codex run `codex plugin marketplace upgrade anchorwiki-marketplace`, start it again and accept the guard in `/hooks`.

Known limits of 0.3.0:

- **The guard:** it does not stop a command whose effect it cannot determine. A command about a KB that it cannot judge in time is refused on every system.
- **A KB that you did not clone:** a KB that came as a whole folder, such as an archive, can bring the `.state` folder that was used on the sender's computer. The time of the last fetch in it is believed unless it lies in the future. When the `.git` folder came along too, an unfinished write is carried out without a question and can change `dumps`. Clone the KB if you can. If you got a folder, delete `.state` in the folder of the KB before the first command, then run `fetch.py`. What is stored in `dumps` stays.
- **Questions for a person:** they keep an AI from answering by mistake. They do not prove that a person answered.
- **Linking to a folder from someone you do not know:** when the folder did not come through git, the link may store the address of another repository and not its own. Check the stored address.
- **Lists in the terminal:** the lists of `map.py`, `ddl.py` and `delete.py`, the line `read:` of `query.py` and the output of `fetch.py`, `sync.py` and `check.py` are made to be read in the terminal. When the KB is from someone you do not know, do not paste them into a wiki page or a document: text from the KB can turn into a link or a picture there.
- **Sources marked as public:** when someone writes into the files of a KB that a source is public, `check.py` believes it. Before you publish a KB that others have changed, check that its sources really are public.

## 0.2.2

2026-12-23 · [English](#022-in-english)

모르는 사람이 만든 KB를 열 때 생길 수 있는 보안 문제 두 가지를 더 고쳤습니다. **그런 KB를 연다면 올리세요.** 나와 우리 팀만 고치는 KB를 쓴다면 해당하지 않습니다. KB를 바꿀 일은 없습니다.

- **지운 항목의 다음 쪽 명령:** `answer.py --deleted`의 목록이 한 쪽을 넘으면 다음 쪽을 보는 명령이 나옵니다. KB를 만든 사람이 항목의 id를 꾸며 이 줄에 자기 명령을 넣을 수 있었습니다. 줄을 앞뒤 표시까지 통째로 복사해 bash나 Mac의 sh에 붙여 넣으면 그 명령이 실행됩니다. 화면에 나오는 것만으로는 실행되지 않습니다. 이제 id에 명령으로 안전하게 옮길 수 없는 글자가 있으면 명령을 보여 주지 않고 이유를 알려 줍니다. 0.2.0과 0.2.1이 해당하고, 0.1.0에는 이 목록이 없습니다.
- **답에 나오는 동기화 시각:** 이 시각은 KB 폴더에 든 파일에서 읽습니다. KB를 만든 사람이 시각 자리에 HTML이나 "사람이 확인함"처럼 보이는 표시를 넣을 수 있었습니다. 이 줄로 명령이 실행되지는 않습니다. 이제 KB에서 온 다른 값처럼 글자로만 보여 줍니다. 0.2.0과 0.2.1이 해당합니다. 0.1.0에도 같은 줄이 있지만 코드만 읽었고 실행해 보지는 않았습니다.

**할 일:** AnchorWiki 폴더에서 `git pull`을 실행하세요. 플러그인에는 프로그램이 들어 있지 않아서 플러그인만 업데이트해서는 고쳐지지 않습니다. 0.1.0에서 올린다면 아래 [올리는 순서](#010에서-올리기)를 먼저 보세요.

**아직 남은 것:** 답에는 KB 글에 든 링크와 그림이 그대로 나와서, 글이 실제와 다르게 보일 수 있습니다. JSON 출력에서도 KB의 글이 확인 표시처럼 보일 수 있습니다. 모르는 사람이 만든 KB라면 확인 표시만 믿지 말고 인용된 원본을 직접 확인하세요. 둘 다 0.3.0에서 막을 예정입니다.

### 0.2.2 in English

This release fixes two more security problems that can appear when you open a KB made by someone you do not know. **Upgrade if you open such KBs.** It does not concern you if only you and your team change the KB. No KB has to be converted.

- **The command for the next page of deleted items:** when the list of `answer.py --deleted` is longer than one page, it shows a command for the next one. Whoever made the KB could craft the id of an item so that this line held a command of their own. Copying the whole line, with the marks around it, into bash or into sh on a Mac ran that command. Showing it on the screen alone runs nothing. When the id holds a character that cannot safely stand in a command, you now get the reason instead of a command. This concerns 0.2.0 and 0.2.1; version 0.1.0 has no such list.
- **The time of the last sync in answers:** it is read from a file in the folder of the KB. Whoever made the KB could put HTML there, or text that looks like the mark for "confirmed by a person". No command runs through this line. It is now shown as plain text, like every other value from a KB. This concerns 0.2.0 and 0.2.1. Version 0.1.0 has the same line; there the code was only read, not run.

**What to do:** run `git pull` in the AnchorWiki folder. The plugin does not contain the program, so updating only the plugin does not fix it. If you come from 0.1.0, first read [how to upgrade](#upgrading-from-010).

**Still open:** answers show links and pictures that stand in the text of a KB, and these can make a text look different from what it is. In JSON output, too, text from a KB can still look like a mark that says "confirmed". With a stranger's KB, do not rely on the mark: open the cited original. Version 0.3.0 is planned to close both.

## 0.2.1

2026-12-23 · [English](#021-in-english)

모르는 사람이 만든 KB를 열 때 생길 수 있는 보안 문제를 고쳤습니다. 0.2.0은 태그만 붙이고 릴리스로 공개하지 않았으니, 0.1.0에서 올린다면 아래 [0.2.0](#020)의 내용과 [올리는 순서](#010에서-올리기)도 함께 보세요. 0.2.0에서 올린다면 KB를 바꿀 일은 없습니다.

### 보안: 남이 만든 KB가 명령과 답을 속일 수 있었습니다

**모르는 사람이 만든 KB를 열어 본다면 바로 올리세요.** 나와 우리 팀만 고치는 KB를 쓴다면 해당하지 않습니다.

- **화면에 나온 명령:** AnchorWiki는 다음에 할 일을 복사해서 쓸 수 있는 명령으로 보여 줍니다. KB를 만든 사람이 KB에 적은 이름을 꾸며, 그 줄에 자기 명령을 끼워 넣을 수 있었습니다. 줄을 터미널에 붙여 넣거나 에이전트가 대신 실행하면 끼워 넣은 명령도 내 컴퓨터에서 실행됩니다. 화면에 나오는 것만으로는 실행되지 않습니다. 이제 KB에서 온 id와 이름, 파일 경로, 폴더 이름을 따옴표로 감싸 글자로만 읽히게 합니다. 명령을 만드는 곳을 찾아 고쳤고, 새로 생기는 곳을 대부분 찾아내는 테스트를 더했습니다. PowerShell용 따옴표는 글자로만 시험했고 PowerShell에서 실행해 보지는 않았습니다.
- **스킬이 시키는 명령:** 에이전트는 이제 id와 이름을 작은따옴표로 감쌉니다. 이름 안에 작은따옴표나 줄바꿈이 들어 있으면 명령에 넣지 않고 사용자에게 보여 줍니다. 에이전트가 따르는 지침이라서, 프로그램이 막아 주는 것은 아닙니다.
- **답에 나오는 표시:** KB의 설정 파일이 "미확인" 표시를 다른 말로 바꿔, 확인되지 않은 내용을 사람이 확인한 것처럼 보이게 할 수 있었습니다. 인용에 원본 위치와 버전이 꼭 있어야 한다는 조건도 KB의 설정으로 낮출 수 있었습니다. 이제 이 세 설정은 AnchorWiki 폴더의 `kag.yaml`에서만 읽습니다. KB의 `kag.yaml`에서 표시를 일부러 바꿔 썼다면 그 설정을 옮기세요.
- **답에 나오는 근거 표:** 원본 링크를 꾸며 표에 가짜 커밋과 가짜 문장을 넣을 수 있었습니다. 이제 정상적인 웹 주소일 때만 링크로 보여 줍니다. 표와 id에서는 KB의 글이 확인됐다는 표시처럼 보이거나, 칸을 벗어나거나, HTML을 넣는 것도 막습니다. 원문 발췌와 바뀐 원본에 인용한 글은 원본 그대로 보여 주므로, 거기에 적힌 표시는 AnchorWiki가 붙인 것이 아닙니다. id에 든 백틱(`` ` ``)은 비슷하게 생긴 다른 글자로 바꿔 보여 줍니다.
- **보이지 않는 글자:** 사람 눈에는 안 보이고 AI는 읽는 글자를 `answer.py`와 `query.py`의 출력에서 바꿔 보여 줍니다. 잉글랜드, 스코틀랜드, 웨일스 깃발 이모지는 이 글자로 만들어져서 제대로 나오지 않습니다.

프로그램이 만들지 않는 줄이 KB 원본에 있으면, 이제 `check.py`, `query.py`, `answer.py`가 긴 오류 대신 한 줄로 알려 주고 종료코드 1로 끝납니다.

**할 일:** 0.2.0을 저장소에서 받았다면 AnchorWiki 폴더에서 `git pull`을 실행하세요. 플러그인에는 프로그램이 들어 있지 않아서 플러그인만 업데이트해서는 고쳐지지 않습니다.

**0.1.0도 해당합니다.** 코드를 읽어 보니 답의 표시와 근거 표, 스킬의 큰따옴표, `sync.py schedule`이 보여 주는 명령에 같은 문제가 있습니다. 0.1.0에는 [0.2.0에서 막은 더 큰 문제](#남에게-받은-kb나-폴더를-여는-사람은-바로-올리세요)도 있으니 0.2.1로 올리세요.

알려진 곳을 고친 것이고, 아무 KB나 열어도 된다는 뜻은 아닙니다. 남이 만든 KB에 적힌 "확인됨"은 그 사람의 말일 뿐이니, 인용된 원문을 직접 확인하세요.

### 0.2.1 in English

This release fixes security problems that can appear when you open a KB made by someone you do not know. Version 0.2.0 was tagged but never published as a release, so if you come from 0.1.0, also read what [0.2.0](#020-in-english) brings and [how to upgrade](#upgrading-from-010). From 0.2.0, no KB has to be converted.

**Security: a KB made by someone else could tamper with commands and answers**

**Upgrade now if you open KBs made by people you do not know.** It does not concern you if only you and your team change the KB.

- **Printed commands:** AnchorWiki shows the next step as a command to copy. Whoever made the KB could craft a name in it so that a command of their own ended up in that line. Pasting the line into a terminal, or letting an agent run it, ran that command on your computer too. Showing it on the screen alone runs nothing. Ids, names, file paths and folder names that come from a KB are now quoted, so that they are read as plain text. The places that make commands were looked for and repaired, and a new test finds most places added later. The quotes for PowerShell were tested as text only, not run in PowerShell.
- **Commands in the skills:** agents now put ids and names in single quotes. One that itself holds a single quote or a line break is shown to you instead of going into a command. This is an instruction that the agent follows, not something the program enforces.
- **The mark in an answer:** the settings file of a KB could reword the mark for unconfirmed content, so that it looked confirmed by a person. The same file could lower the rule that a citation needs a place and a version. These three settings are now read only from the `kag.yaml` in the AnchorWiki folder. If you changed the mark on purpose in the `kag.yaml` of a KB, move the setting there.
- **The table of evidence:** a crafted link to the original could put a false commit and a false sentence into the table. It is now shown as a link only when it is an ordinary web address. In the table and in ids, text from a KB can also no longer look like a mark that says "confirmed", leave its cell or put HTML into the answer. Quoted originals, in the parts with excerpts and changed originals, are shown as they are: a mark that stands there is not from AnchorWiki. A backtick in an id is shown as a similar-looking mark.
- **Invisible characters:** characters that people cannot see but an AI reads are now replaced in what `answer.py` and `query.py` print. The flag emoji of England, Scotland and Wales are made of them and no longer show properly.

When the original files of a KB hold a line that this program does not write, `check.py`, `query.py` and `answer.py` now say so in one line and end with exit code 1 instead of a long error.

**What to do:** if you took 0.2.0 from the repository, run `git pull` in the AnchorWiki folder. The plugin does not contain the program, so updating only the plugin does not fix it.

**Version 0.1.0 is affected too.** From reading its code, the mark and the table of evidence in answers, the double quotes in the skills and the commands that `sync.py schedule` shows have the same problem. Version 0.1.0 also has [the larger problems that 0.2.0 closed](#020-in-english), so upgrade to 0.2.1.

Known places were repaired; this does not make every KB safe to open. "Confirmed" in a KB from someone else is only their word, so read the cited original yourself.

## 0.2.0

2026-12-23 · [English](#020-in-english)

0.2.0은 화면에서 서버를 지나 테이블까지 이어진 길을 근거와 함께 보여 줍니다. KB를 최신으로 맞추는 일은 명령 하나로 줄었습니다. **0.1.0에서 만든 KB는 한 번 옮겨야 하고, KB를 함께 쓰는 팀은 모두 같이 올려야 합니다.**

### 남에게 받은 KB나 폴더를 여는 사람은 바로 올리세요

**남이 만든 KB나 소스 폴더를 받아서 여는 사람은 바로 올려야 합니다.** 이전 버전은 압축 파일이나 공유 폴더로 받은 폴더의 git 설정과 KB 안의 임시 파일을 그대로 믿었습니다. 그래서 폴더를 만든 사람이 여는 사람의 컴퓨터에서 프로그램을 실행하거나 KB 밖의 파일을 바꿀 수 있었습니다. 직접 `git clone` 한 저장소라도 KB를 남이 만들었다면 해당합니다. 내가 만들고 나만 고치는 KB와 소스만 쓴다면 해당하지 않습니다.

- 폴더의 git 설정에 `git clone`이 만들지 않는 항목이 있으면, 항목 이름을 알려 주고 종료코드 4로 멈춥니다. 보통의 clone은 전처럼 바로 됩니다(하위 모듈, 연결된 worktree, 얕은 clone, 일부만 받은 clone, LFS 포함). git-flow, scalar, git-gui가 적는 설정과 색·정렬·비교 방식 같은 흔한 설정도 묻지 않습니다.
- 저장소 폴더 안에 이런 설정을 직접 넣어 두었다면 한 번 묻습니다: 배포 키(`core.sshCommand`), 로그인 도구(`credential.helper`), 프록시(`http.proxy`), 암호화 필터(`filter.*`), 편집기(`core.editor`), 제외 목록 파일(`core.excludesFile`), 서명 프로그램(`gpg.program`), 다른 설정 파일 불러오기(`include.path`). 원격 주소가 내 컴퓨터의 폴더일 때도 묻습니다. `uv run scripts/trust.py --kb <dir>`를 직접 실행하면 하나씩 보여 주고 묻습니다. 사용자의 전역 git 설정은 전처럼 쓰고 묻지 않습니다.
- Mac에 들어 있는 Apple의 git을 써도 첫 질문에서 멈추지 않습니다. 그 git에 딸린 설정 파일을 받은 폴더의 설정으로 잘못 알던 것을 고쳤습니다.
- 허락 목록을 직접 만들어 줄을 붙여 넣었는데 다른 사용자도 고칠 수 있는 파일이면, 왜 인정되지 않는지와 고치는 명령을 메시지에 함께 보여 줍니다. 새로 만드는 설정 폴더와 그 안의 파일은 컴퓨터의 기본 권한과 상관없이 나만 읽고 쓸 수 있습니다.
- GitHub Actions에서 쓴다면 `actions/checkout`에 `persist-credentials: false`를 넣으세요. 넣지 않으면 checkout이 남긴 로그인 설정 때문에 종료코드 4로 멈춥니다. 비공개 저장소는 [처음 여는 폴더와 받은 KB](docs/reference.md#처음-여는-폴더와-받은-kb)를 보세요.
- KB가 자기 저장소와 KB를 담은 폴더 밖의 소스나 팩을 가리키면, 그 컴퓨터에서 한 번 허락해야 읽습니다. **이런 소스가 있는 KB는 올린 뒤 첫 실행에서 종료코드 4로 멈춥니다.** 멈추면 필요한 것을 한 번에 모두 보여 주니, 같은 `trust.py` 명령으로 허락하세요. `add_source.py`로 새로 등록하는 소스는 묻지 않습니다.
- 허락한 뒤에 KB나 소스 폴더를 옮기거나, 허락한 설정을 바꾸면 다시 묻습니다.
- 알려진 방법을 하나씩 막고 시험했습니다. 아무 폴더나 열어도 된다는 뜻은 아닙니다. 모르는 사람이 준 KB는 어디서 왔는지, 어떤 소스와 서버를 가리키는지 먼저 살펴보세요. Windows에서는 이 시험의 일부만 돌고, 실제 git-lfs로는 시험하지 않았습니다.

### 라이선스가 바뀝니다

0.2.0부터 Elastic License 2.0을 씁니다. 전처럼 회사에서도 무료로 쓰고, 고치고, 다른 사람에게 줄 수 있습니다. 달라진 점은 클라우드 서비스입니다. AnchorWiki를 다른 사람에게 호스팅 서비스나 관리형 서비스로 제공하려면 이제 유료 라이선스가 필요하고, GitHub에서 [ko-itbuddy](https://github.com/ko-itbuddy)에게 문의하면 됩니다. 다른 사람에게 줄 때는 라이선스를 함께 주고, 저작권과 라이선스 표시를 그대로 두고, 고쳤다면 고쳤다고 적어야 합니다. Anthropic, PBC와 그 계열사는 전처럼 유료 라이선스가 필요합니다. 0.1.0을 비롯해 이 변경 전에 공개한 것에는 이전 조건이 그대로 적용됩니다. 전체 내용은 [LICENSE](LICENSE)에 있습니다.

### 새로워진 점

- **코드 지도:** 화면의 요청이 어느 서버의 어느 함수로 가고 어느 테이블을 읽고 쓰는지 이어 줍니다. 저장소가 서로 달라도 됩니다. 이름이 같다는 이유만으로는 잇지 않고, 확실하지 않으면 이유와 함께 빈 곳으로 남깁니다.
- **빈 곳 채우기:** 에이전트에게 "지도 채워 줘"라고 하면 도구가 잇지 못한 곳을 코드를 읽고 채웁니다. 채운 내용은 다른 에이전트가 검토해야 확정됩니다.
- **한 번에 업데이트:** `update.py` 하나가 새 커밋 확인부터 검사까지 합니다. 바뀐 것만 다시 읽고, 저장소 하나를 읽지 못해도 나머지는 업데이트합니다.
- **누가 확인했는지 표시:** 도구가 찾은 것, AI가 검토한 것, 사람이 확인한 것을 답에서 구분합니다. 검토에서 틀렸다고 판정된 내용은 답에 나오지 않습니다.
- **검색:** 붙여 쓴 한국어 속의 낱말도 찾습니다. 사람들이 평소에 쓰는 말을 적어 두면 그 말로도 찾고, 검토를 통과한 말만 답에 씁니다. 맞는 내용이 없으면 관계없는 내용 대신 없다고 알려 줍니다. KB에 없는 것을 물어도 비슷한 내용이 나올 때가 많으니 인용된 원문이 질문에 답하는지는 읽어 봐야 합니다. 바뀐 것이 없으면 지난 검사 결과를 그대로 활용해 답이 빨리 나옵니다. 같은 질문에는 실행할 때마다 같은 발췌가 같은 순서로 나옵니다. `---` 같은 구분선은 이제 답에 나오지 않습니다. 두 낱말로 물었는데 둘을 함께 담은 내용이 없으면, 낱말마다 찾은 행을 보여 주고 어느 낱말이 있고 없는지 표시합니다. "그 회사에서 무슨 일을 했어?"처럼 문장으로 물으면 `일`, `했어` 같은 말이 아니라 이름으로 찾습니다. 질문의 일부만 담은 행에는 어느 낱말이 맞았는지 적고, 조금만 맞으면 `[weak]`를 붙입니다. 제목에만 낱말이 있는 문단은 제목마다 하나만 나옵니다.
- **문서와 코드를 함께 물을 때:** 코드를 읽힌 KB에서도 질문에 맞는 문서 구절을 최대 세 개까지 함께 보여 줍니다. 0.1.0에서는 코드를 읽히고 나면 답에 함수만 나오고 문서 구절이 사라졌습니다.
- **날짜:** 근거로 든 원본이 마지막으로 바뀐 날과 그 내용을 KB에 적은 날을 답에서 함께 보여 줍니다. 정확히 알 수 없으면 그렇다고 적습니다.
- **날짜와 조건으로 찾기:** 위키에 적은 날과 마지막으로 바뀐 날, 종류, 소스, 확정 여부로 거를 수 있습니다. 질문 없이 목록만 볼 수도 있습니다.
- **지우기와 되살리기:** 사실을 지우면 딸린 관계와 근거도 함께 빠지고, 되살리면 함께 돌아옵니다. 되살린 사실은 다시 검토해야 합니다. 지운 때와 이유는 남습니다. 지우기와 날짜로 찾기는 날짜를 저장하는 KB에서만 됩니다. 새 KB는 처음부터 저장하고, 0.1.0에서 만든 KB는 `migrate.py --times`로 옮겨야 합니다. 옮긴 뒤에는 KB를 함께 쓰는 사람이 모두 0.2.0이어야 합니다.
- **결정:** 정해진 것, 아직 정하지 않은 것, 새 결정으로 바뀐 것을 구분해 적고 답에서도 따로 보여 줍니다. 옛 결정이 검색되면 그것을 바꾼 새 결정을 함께 보여 줍니다.
- **새 KB의 검사 결과:** 갓 만든 KB를 `update.py`로 맞추면, 검사할 내용이 아직 없는 항목은 실패가 아니라 `NOT YET`으로 나옵니다. `check.py`를 직접 실행하면 전처럼 `empty input` 실패로 나옵니다. 문서만 넣은 KB와 코드만 넣은 KB도 같습니다. 등록한 소스에서 아무것도 읽지 못했으면 그 소스 이름과 함께 실패합니다.
- **명령 여러 개를 동시에:** 한 컴퓨터에서 같은 저장소를 읽는 명령을 여러 개 동시에 실행해도 서로 방해하지 않습니다. KB를 최신으로 맞추는 일은 전처럼 한 번에 한 사람만 하세요.
- **KB의 이름과 공개 여부:** KB마다 이름과 공개 여부를 적을 수 있고, 내 컴퓨터의 KB 목록에 넣은 비공개 KB의 내용이 다른 KB에 적히는 것을 막습니다. 막지 못하는 경우는 [자세한 설명](docs/reference.md#kb의-이름과-공개-여부)에 있습니다.
- **공개 저장소에 올라가지 않게 막기:** KB를 공개 저장소로 `git push` 하면 멈추고 할 일을 알려 줍니다. 공개라고 적어 둔 KB는 막지 않습니다. 공개 저장소인지 알아내지 못할 때도 멈추고, 비공개라고 터미널에서 한 번 답하면 그 주소는 다음부터 통과합니다. `init.py`와 `update.py`가 KB 저장소에 `pre-push` 훅을 넣고, 이미 쓰는 훅은 건드리지 않습니다. 기본으로 켜져 있고, `push_check.py --off`로 끌 수 있습니다. 끈 사람의 컴퓨터에서만 꺼집니다. 막지 못하는 경우도 있습니다: 훅이 없는 clone, 서비스의 웹 화면으로 올린 파일, 올린 뒤에 공개로 바꾼 저장소, 이력에만 남은 KB. 공개 여부를 `public`으로 적는 일은 이제 사람이 터미널에서 답해야 됩니다. [자세한 설명](docs/reference.md#공개-저장소에-올라가지-않게-막기)
- **KB끼리 잇는 기능을 위한 준비:** 다른 KB로 이어지는 연결은 다음 버전에 들어갑니다. 그 버전에서 연결을 하나라도 적은 KB는 0.2.0으로 열 수 없고, AnchorWiki를 올리라고 알려 준 뒤 아무것도 바꾸지 않고 멈춥니다.
- **안내:** README를 새로 쓰고 [작업별 안내](docs/guide/start-a-team-kb.md)와 연습용 서점 예제를 더했습니다.

### 0.1.0에서 올리기

명령은 모두 AnchorWiki 폴더에서 실행합니다. `<dir>`은 KB 폴더 경로입니다.

1. 모두 KB에 적어 둔 내용을 푸시합니다. 5단계가 끝날 때까지 KB에 새로 기록하지 않습니다.
2. 모두 AnchorWiki 폴더에서 `git pull`을 실행하고 에이전트를 새로 시작합니다. Codex를 쓰면 바뀐 훅을 다시 승인합니다. 이제 uv가 없는 컴퓨터에서는 가드 훅이 에이전트의 도구 호출을 모두 막으니, uv가 있는지 확인하세요.

   Claude Code에 플러그인으로 설치했다면 지우고 다시 설치합니다. 0.2.0이 나오기 전에 받은 플러그인도 번호가 0.2.0일 수 있습니다. 그러면 업데이트 명령은 이미 최신이라고 답하고 바꾸지 않습니다.

   ```bash
   claude plugin marketplace update anchorwiki-marketplace
   claude plugin uninstall anchorwiki@anchorwiki-marketplace
   claude plugin install anchorwiki@anchorwiki-marketplace
   ```

   Codex 플러그인은 `codex plugin marketplace upgrade anchorwiki-marketplace`로 새것을 받습니다.
3. 모두 터미널 창에서 `uv run scripts/trust.py --kb <dir>`를 실행합니다. **허락할 것이 있을 때만 묻습니다.** KB가 자기 저장소 밖의 폴더를 읽거나 소스 폴더에 배포 키 같은 설정이 있으면, 컴퓨터마다 한 번 허락해야 합니다. 하나씩 보여 주는 폴더가 아는 폴더인지 보고 `y`로 답하세요. 허락할 것이 없으면 묻지 않고 바로 끝나고, 다음 단계도 그대로 됩니다. 허락할 것이 있는데 이 단계를 건너뛰면 다음 명령이 종료코드 4로 멈추고 같은 명령을 알려 줍니다. 에이전트가 대신 답하려 하면 가드 훅이 막습니다. 다만 이것은 실수를 막는 문턱이지 벽은 아닙니다.
4. 한 사람이 최신 KB를 받아 옮기고 업데이트합니다. 첫 명령은 바뀔 내용만 보여 줍니다.

   ```bash
   uv run --extra map scripts/migrate.py --ids --kb <dir>
   uv run --extra map scripts/migrate.py --ids --apply --kb <dir>
   uv run scripts/update.py --kb <dir>
   ```

   - `held`로 나온 행은 옮길 곳을 하나로 정하지 못한 것입니다. 저장소 두 곳에 이름이 같은 함수가 있거나, 손으로 적은 행의 줄 번호가 함수의 위치와 다를 때 주로 생깁니다. 고를 수 있는 id가 괄호 안에 나옵니다. 고를 id가 없으면 `fn.api/src/order/OrderService.java::OrderService.place`처럼 새 id의 형식이 나오니, `<full name of ...>` 자리에 클래스 이름까지 붙인 이름을 넣으세요.
   - 고르려면 두 번째 명령에 `--resolve '<행 이름>=<새 id>'`를 함수마다 하나씩 붙이세요. 함수 사이의 호출 관계는 함수에서 고른 대로 따라가므로 따로 고르지 않습니다. 관계 줄에 `held itself, choose there`가 아니라 id가 나올 때만 그 관계에도 붙입니다.
   - 나중에 같은 명령으로 골라도 되고, 이미 고른 함수는 다시 묻지 않습니다. 고르지 않은 행은 옛 이름으로 남아 같은 함수가 답에 두 번 나올 수 있습니다. 남은 수는 `check.py`의 C2에 `held=`로 나옵니다.
   - 지도를 그리려면 언어 서버가 필요합니다. 없으면 무엇을 설치할지 알려 주고, 지도를 뺀 나머지는 업데이트합니다. 지도가 필요 없으면 `update.py`에 `--no-map`을 붙이세요.
   - 결과가 이상하면 커밋하지 말고 되돌리세요. KB 저장소에서 `git checkout -- .`을 실행하고, 새로 생긴 `id-migration-*.json` 파일을 지웁니다. 0.1.0으로 돌아가면 `build.py`를 한 번 실행합니다.
5. 같은 사람이 바뀐 KB를 커밋하고 푸시합니다. `id-migration-*.json` 파일도 함께 커밋하세요. 어떤 id가 무엇으로 바뀌었는지 적혀 있어, 다른 브랜치의 옛 행을 옮기고 나중에 `held` 행을 고를 때 씁니다. 다른 사람은 받은 뒤 바로 질문할 수 있습니다. `check.py`를 쓰려면 먼저 `build.py`를 한 번 실행합니다.
   - 다른 사람도 각자 `uv run scripts/push_check.py --on --kb <dir>`를 한 번 실행하세요. KB를 공개 저장소로 push 하지 못하게 막는 기능은 컴퓨터마다 켜야 합니다. 4단계를 한 사람은 `update.py`가 이미 켰습니다.
   - 0.1.0에서 `kb.db`나 `.state` 폴더를 커밋했다면 이때 git에서만 뺍니다. 각자의 컴퓨터에서 다시 만드는 파일입니다. KB 폴더의 `.gitignore`에 `.state/`, `kb.db`, `kb.db-*`를 한 줄씩 적고, KB 폴더에서 `git rm -r --cached --ignore-unmatch .state kb.db 'kb.db-*'`를 실행한 뒤 함께 커밋하세요. 이 명령은 터미널에서 직접 실행합니다. 에이전트가 실행하면 가드 훅이 막습니다. 다른 사람의 `git pull`이 이 파일들 때문에 멈추면, 그 사람은 KB 폴더에서 멈춘 파일마다 `git checkout -- <파일>`을 실행하고 다시 받습니다.

확정한 행과 용어는 확정된 채로 옮겨지고, 사람이 확인했다는 기록이 없으므로 `[confirmed:model]`로 표시됩니다. `held`로 나온 행은 다릅니다. 확정했던 것도 미확인이 되고, `--resolve`로 옮긴 뒤 다시 검토해야 확정됩니다. 옮긴 KB를 0.1.0으로 읽으면 `unknown codec adapter`로 멈춥니다. 이 오류가 나온 사람은 AnchorWiki를 올리세요.

`check.py`에서 C7이나 C15가 실패하면, 아래 [자세한 변경](#자세한-변경)에서 같은 이름의 폴더가 겹친 소스를 설명한 항목을 보세요.

C16이 실패하면 0.1.0에서 `record.py`로 적은 호출 관계가 남아 있는 것입니다. KB의 다른 내용은 그대로 쓸 수 있습니다. 틀린 관계는 검토에서 `refuted`로 판정하면 통과합니다. 맞는 관계는 에이전트가 적은 것이면 호출하는 줄을, 사람의 기록(`owner`)이면 그렇게 적힌 문서를 `--evidence`로 붙여 다시 적습니다. 에이전트가 적은 것은 검토를 통과시켜 확정해야 합니다.

### 알려진 한계

- **플러그인:** 플러그인만 설치하면 동작하지 않습니다. 스킬이 실행하는 프로그램이 들어 있지 않습니다. 저장소를 clone 하고 그 폴더에서 에이전트를 여세요.
- **읽지 못하는 코드:** Kotlin, Go, C# 같은 언어, 실행 중에 만들어지는 SQL과 주소는 읽지 못합니다. 답에 없다고 해서 기능이 없는 것은 아닙니다.
- **지어낸 예제로만 시험한 것:** Django, SQLAlchemy, Prisma, TypeORM의 테이블과 메시지 큐, 서버끼리의 HTTP 요청은 실제 코드로 확인하지 않았습니다. 목록은 [README](README.md#어디까지-확인했나)에 있습니다.
- **AI가 채운 내용:** 공개 예제의 빈 곳 53개에 답했고 틀린 것은 없었습니다. 표본이 작아 실제 오류율은 5.5%까지일 수 있습니다.
- **Windows:** 자동 시험은 통과했지만, 실제 Claude Code와 Gemini CLI 세션에서 훅이 도는지는 확인하지 않았습니다.
- **남에게 받은 KB와 폴더:** 알려진 공격 방법만 막았습니다. 이 시험은 Windows에서 일부만 돌고, 실제 git-lfs로는 해 보지 않았습니다.
- **KB에 없는 사실을 물을 때:** 질문에 나온 이름이나 낱말이 KB에 있으면, 물어본 사실은 적혀 있지 않아도 관련된 내용이 `[weak]` 표시 없이 나올 수 있습니다.
- **큰 저장소:** 지어낸 KB로만 쟀습니다. 내용이 바뀐 뒤 첫 검색은 4만 4천 행에서 26초, 12만 9천 행에서 79초 걸렸고, 바뀐 것이 없으면 8~9초였습니다. `check.py`는 4만 4천 행에서 23초였습니다. 다른 일도 하던 Mac에서 한 번씩만 잰 값입니다. 회사 규모의 실제 코드로는 재지 않았습니다.

### 0.2.0 in English

The full list of changes below is in Korean.

0.2.0 shows the path from a screen through the server to the table, with evidence for each step. Bringing a KB up to date now takes one command. **A KB made with 0.1.0 has to be migrated once, and everyone who shares a KB has to upgrade together.**

**Upgrade now if you open KBs or folders from someone else**

Earlier versions trusted the git settings of a folder you got as an archive or from a shared drive, and temporary files inside a KB. Whoever made the folder could run programs on your computer or change files outside the KB. This also concerns a repository you cloned yourself when someone else made the KB. It does not concern you if you only use KBs and sources that you alone make and change.

- When the git settings of a folder hold something that `git clone` does not write, the command names it and stops with exit code 4. Ordinary clones work as before, and so do common settings such as those of git-flow, scalar and git-gui.
- It asks once when you put a deploy key, a login helper, a proxy, a filter, an editor, an ignore file, a signing program or the loading of another settings file into the settings of the repository itself, or when its address is a folder on your computer. Run `uv run scripts/trust.py --kb <dir>` yourself: it shows each one and asks. Your global git settings are used as before.
- With Apple's own git on a Mac the first question no longer stops: the settings file that comes with that git was mistaken for a setting of the folder.
- If you make the list of accepted folders by hand and others can write to it, the message now says why it does not count and which command helps. The settings folder and the files that the program makes in it are for you alone, whatever the defaults of your computer are.
- In GitHub Actions, give `actions/checkout` the option `persist-credentials: false`. Without it the login that checkout leaves in the folder stops the command with exit code 4. For private repositories see [the reference](docs/reference.md#처음-여는-폴더와-받은-kb) (Korean).
- A KB that names sources or packs outside its own repository and the folder that holds the KB has to be accepted once on each computer. **Such a KB stops with exit code 4 on the first run after the upgrade.** It then shows everything it needs at once; accept it with the same `trust.py` command. Sources you add with `add_source.py` do not ask.
- If you move the KB or a source folder, or change an accepted setting, it asks again.
- Known ways were closed and tested one by one. This does not make every folder safe to open: look at where a stranger's KB comes from and which sources and servers it names. On Windows only part of these tests run, and the real git-lfs was not tried.

**The license changes**

From 0.2.0 on, AnchorWiki is under the Elastic License 2.0. As before you may use it, change it and pass it on free of charge, also in companies. New is the rule on cloud services: offering AnchorWiki to others as a hosted or managed service now needs a paid license; ask [ko-itbuddy](https://github.com/ko-itbuddy) on GitHub. Whoever passes it on gives the license along, leaves the copyright and license notices in, and says so if it was changed. Anthropic, PBC and its affiliates need a paid license, as before. Version 0.1.0 and everything else published before this change stay under the old terms. The full text is in [LICENSE](LICENSE).

**What is new**

- **Code map:** shows which server function a screen's request reaches and which tables it reads and writes, also across repositories. An equal name alone never makes a link. What is not certain stays open, with the reason.
- **Filling gaps:** tell your agent "fill the map" and it reads the code for the links the tools could not make. What it fills is confirmed only after another agent has reviewed it.
- **One command to update:** `update.py` does everything from looking for new commits to the checks. It reads only what changed, and one repository that cannot be read does not hold up the others.
- **Who checked it:** answers tell apart what a tool found, what an AI reviewed and what a person confirmed. What a review found wrong no longer appears in answers.
- **Search:** finds words inside Korean compounds written without spaces. You can record the everyday words people use, and it finds rows by them too; only words that passed a review count in an answer. When nothing fits, it says so instead of showing unrelated rows. Similar rows often appear even when the KB does not hold what you ask for, so read whether the cited original answers your question. When nothing changed, the last check is used again, so answers come faster. The same question gives the same excerpts in the same order in every run. Rules such as `---` no longer appear in answers. When you ask with two words and nothing holds both, you see rows for each word, marked with the words they hold and lack. A whole sentence such as "what did I do at that company?" is searched by the name in it, not by words like `did`. A row that holds only a part of the question says which words it holds, and is marked `[weak]` when that is a small part. Paragraphs found only by their heading give one row for each heading.
- **Documents beside code:** in a KB whose code has been read, answers also show up to three passages of documents that fit the question. In 0.1.0 the passages vanished from answers once the code was read, and only functions were shown.
- **Dates:** answers show when the cited original last changed and when the row was written into the KB. What cannot be known exactly is marked so.
- **Finding by date and other filters:** you can filter by the day a row was written into the KB or last changed, by type, by source and by whether it is confirmed. You can also list rows without asking a question.
- **Deleting and restoring:** deleting a fact takes its relations and evidence with it, and restoring brings them back. A restored fact needs a new review. When and why it was deleted stays on record. Deleting and searching by date work only in a KB that stores dates. A new KB does so from the start; one made with 0.1.0 has to be moved with `migrate.py --times`, and after that everyone who shares it needs 0.2.0.
- **Decisions:** what is decided, what is still open and what a newer decision replaced are recorded apart and shown apart. When an old decision is found, the one that replaced it is shown with it.
- **Checks on a new KB:** in `update.py` a check that has nothing to look at yet shows `NOT YET` instead of a failure. `check.py` run by itself still calls it a failure, with `empty input`. This also holds for a KB with documents only or code only. When nothing could be read from a registered source, the check fails and names that source.
- **Several commands at once:** several commands that read the same repository can run at the same time on one computer without stopping each other. Updating the KB is still for one person at a time.
- **Name and visibility of a KB:** A KB can state its name and whether it is public. What identifies a private KB on your own list is kept from being written into another KB. [The reference](docs/reference.md#kb의-이름과-공개-여부) (Korean) says what this does not find.
- **Kept out of public repositories:** a `git push` that would bring a KB into a public repository stops and says what to do, unless the KB is declared public. It also stops when nobody can find out; answer once in a terminal that the repository is not public, and that address passes from then on. `init.py` and `update.py` put a `pre-push` hook into the KB's repository and leave a hook of your own alone. It is on by default; `push_check.py --off` switches it off, for you on this computer only. It cannot stop a push from a clone without the hook, files uploaded on the web page, a repository made public later, or a KB that is only in the history. Declaring a KB `public` now needs a person's answer in a terminal. [The reference](docs/reference.md#공개-저장소에-올라가지-않게-막기) (Korean)
- **Room for links between KBs:** links from one KB to another come in the next version. A KB in which that version has stored even one link cannot be opened with 0.2.0: every command says that AnchorWiki has to be updated, and stops without changing anything.
- **Guides:** a new README, a [guide page per task](docs/guide/en/start-a-team-kb.md) and a bookshop example to practise with.

#### Upgrading from 0.1.0

Run every command in the AnchorWiki folder. `<dir>` is the path of the KB folder.

1. Everyone pushes what they recorded in the KB. Nobody records anything new until step 5 is done.
2. Everyone runs `git pull` in the AnchorWiki folder and restarts the agent. Codex users approve the changed hooks again. On a computer without uv the guard hook now blocks every tool call of the agent, so make sure uv is installed.

   If you installed the plugin in Claude Code, uninstall it and install it again. A plugin that you got before the release may also be called 0.2.0. Then the update command says it is already at the latest version and changes nothing.

   ```bash
   claude plugin marketplace update anchorwiki-marketplace
   claude plugin uninstall anchorwiki@anchorwiki-marketplace
   claude plugin install anchorwiki@anchorwiki-marketplace
   ```

   For the Codex plugin, `codex plugin marketplace upgrade anchorwiki-marketplace` gets the new one.
3. Everyone runs `uv run scripts/trust.py --kb <dir>` in a terminal window. **It asks only when there is something to accept.** When the KB reads folders outside its own repository, or a source folder has settings such as a deploy key, you accept them once on each computer. Look whether you know each folder it shows and answer `y`. If nothing needs it, the command asks nothing and ends at once, and the next step works as it is. If something needs it and you skip this step, the next command stops with exit code 4 and names the same command. The guard hook refuses the command when your agent runs it. That is a hurdle against mistakes, no wall.
4. One person gets the latest KB, migrates it and brings it up to date. The first command only shows what would change.

   ```bash
   uv run --extra map scripts/migrate.py --ids --kb <dir>
   uv run --extra map scripts/migrate.py --ids --apply --kb <dir>
   uv run scripts/update.py --kb <dir>
   ```

   - A row listed as `held` has no single new place. This mostly happens when two repositories have a function of the same name, or when the line of a hand-written row is not where the function is. The ids to choose from are shown in brackets. When there are none, the form of the new id is shown, such as `fn.api/src/order/OrderService.java::OrderService.place`: put the name with its class in the place of `<full name of ...>`.
   - To choose, add one `--resolve '<row name>=<new id>'` for each function to the second command. The calls between functions follow what you chose for the functions. A relation needs a choice of its own only when its line shows ids instead of `held itself, choose there`.
   - You can also choose later with the same command; functions you already chose are not asked about again. Left alone, a row keeps its old name, so the same function can appear twice in an answer. C2 of `check.py` shows how many are left as `held=`.
   - Drawing the map needs language servers. If one is missing, the command says what to install and updates everything except the map. Add `--no-map` to `update.py` if you do not need the map.
   - If the result looks wrong, do not commit it but go back: run `git checkout -- .` in the KB repository and delete the new `id-migration-*.json` files. If you return to 0.1.0, run `build.py` once.
5. The same person commits and pushes the changed KB, together with the `id-migration-*.json` files. They say which id became which, and are needed to move old rows from other branches and to choose for `held` rows later. The others pull it and can ask right away. Before using `check.py` they run `build.py` once.
   - The others also run `uv run scripts/push_check.py --on --kb <dir>` once each. What keeps a KB from being pushed to a public repository has to be put in on every computer. For the person of step 4, `update.py` has done it.
   - If `kb.db` or the `.state` folder was committed under 0.1.0, take it out of git now; every computer makes these files itself. Write `.state/`, `kb.db` and `kb.db-*` on a line each into `.gitignore` of the KB folder, run `git rm -r --cached --ignore-unmatch .state kb.db 'kb.db-*'` in the KB folder and commit that too. Run it yourself in a terminal: the guard hook refuses it to an agent. If someone's `git pull` stops because of these files, they run `git checkout -- <file>` in the KB folder for each file it names and pull again.

Confirmed rows and terms stay confirmed. There is no record that a person checked them, so they are shown as `[confirmed:model]`. Rows listed as `held` are different: even a confirmed one becomes unconfirmed, and after `--resolve` it needs a new review. Version 0.1.0 stops on a migrated KB with `unknown codec adapter`; whoever sees that has to upgrade AnchorWiki.

If C7 or C15 of `check.py` fails, your source may have nested folders of the same name whose content 0.1.0 stored under the wrong file. Run `uv run scripts/fetch.py`, `ingest.py`, `map.py` (with `--extra map --extra ddl`, only if the KB has a map or tables), `extract.py`, `build.py` and `check.py` in this order, each with `--kb <dir>`.

If C16 fails, calls recorded with `record.py` in 0.1.0 are still there. Everything else in the KB can be used as before. A wrong relation passes once a review gives it the verdict `refuted`. Record a right one again with `--evidence`: the line of the call when an agent wrote it, a document that says so when it is a person's row (`owner`). What an agent wrote also has to pass a review and be confirmed.

**Known limits**

- **Plugin:** it does not work on its own, since the programs that its skills run are not in it. Clone the repository and open the agent in that folder.
- **Code it cannot read:** languages such as Kotlin, Go and C#, and SQL or addresses built at run time. Something missing from an answer may still exist.
- **Tested only on made-up examples:** tables of Django, SQLAlchemy, Prisma and TypeORM, message queues, and HTTP requests between servers. The [README](docs/i18n/README.en.md#how-far-it-has-been-checked) has the list.
- **What the AI filled:** it answered 53 gaps of public examples and none was wrong. The sample is small; the true error rate could still be up to 5.5%.
- **Windows:** the automated tests pass, but the hooks have not been tried in a real Claude Code or Gemini CLI session there.
- **KBs and folders from someone else:** only the known ways of attack are closed. On Windows only part of these tests run, and the real git-lfs was not tried.
- **Asking for a fact the KB does not have:** when the KB knows a name or word of your question but not the fact you ask for, related rows can still appear without a `[weak]` mark.
- **Large repositories:** measured only on made-up KBs. The first search after a change took 26 s at 44,000 rows and 79 s at 129,000, and 8 to 9 s when nothing had changed; `check.py` took 23 s at 44,000 rows. Each was measured once, on a Mac that was busy with other work. Real code of a company-sized repository has not been measured.

### 자세한 변경

- `sync.py plan`은 소스를 「current」라고 적지 않습니다. 마지막으로 가져온 때를 기준으로 할 일이 없다고 적고, 지금 확인한 것이 아니라고 알립니다. 열지 못하는 소스가 있으면 이유를 알려 주고 종료코드 4로 끝납니다.
- `gh pr checkout`으로 받은 브랜치처럼 원격 이름 대신 주소가 적힌 KB 브랜치도 뒤처졌는지 확인합니다.
- KB를 열 때 처음 접속하는 서버의 이름을 먼저 보여 줍니다.
- 저장소의 `.lfsconfig`가 다른 서버를 가리키면 큰 파일을 받지 않고 알려 줍니다.
- 답과 메시지에서 화면을 조작하는 문자는 다른 글자로 바꿔 보여 줍니다.
- KB나 소스 폴더에 있는 링크가 폴더 밖을 가리키면 따라가지 않고 알려 줍니다. 그 폴더가 필요하면 소스로 따로 등록하세요.
- 읽을 도구가 없는 근거는 이제 「확인 못 함」으로 빠집니다. 전에는 최신인 것처럼 나왔습니다.
- 새 KB는 `.state/`와 검색 DB(`kb.db`)를 git에서 빼는 `.gitignore`를 함께 만듭니다. 전에 만든 KB라면 `kb/.gitignore`에 `.state/`, `kb.db`, `kb.db-*` 세 줄을 직접 넣으세요. `kb.db`가 이미 git에 들어 있으면 `git rm --cached kb/kb.db`로 뺍니다. 이미 있는 KB에서 `.state/`가 git에 들어 있으면 `check.py`가 경고합니다.
- 코드 노드 id가 `fn.<소스>/<경로>::<전체 이름>` 형식으로 바뀝니다. 소스를 더해도 바뀌지 않지만 파일을 옮기면 바뀝니다. `extract.py`가 `stranded`로 알려 주면 `migrate.py --ids --resolve-path <소스>:<옛 경로>=<새 경로>`로 옮깁니다.
- 이름만 같으면 잇던 호출 연결을 없앴습니다. 분석기가 대상을 확인한 연결만 남고, 저장소 간 호출 연결은 생기지 않습니다. 팩의 정규식 `call` 규칙은 연결을 만들지 않으며 `pack.py lint`가 경고합니다.
- 옮길 대상이 하나로 정해지지 않는 검토·수작업 행은 옛 id에 남고(`held`) `--resolve <row_key>=<새 id>`로 고릅니다.
- 옮길 때 여러 행이 하나로 합쳐지면, 지금 내용이 검토를 통과한 행이 남습니다. 그다음이 사람이 고친 행, 그다음이 새 커밋의 행입니다. 통과한 내용이 서로 다르면 둘 다 `held`로 남깁니다.
- 옮긴 뒤 덤프를 다시 읽어 계획과 비교합니다. 다르면 해당 키를 알려 주고 종료코드 1로 끝납니다.
- 답의 근거마다 원본 날짜를 함께 보여 줍니다. 코드와 git에 있는 문서는 인용한 줄을 마지막으로 바꾼 커밋의 날짜, 법령은 시행일, Jira는 티켓 수정일입니다. 정확히 알 수 없으면 "또는 그 이전" 또는 "알 수 없음"과 이유를 적습니다. 원본이 바뀐 근거에는 날짜 대신 그 이유를 적습니다. 작성일이 아니라 커밋 날짜이므로 rebase 하면 더 최근 날짜가 됩니다.
- 사실과 연결마다 위키에 처음 적은 때와 내용이 마지막으로 바뀐 때를 KB에 저장하고 답에 보여 줍니다(새 형식 `sqldump-3`). 확정이나 검토, 줄 번호만 바뀐 것은 내용이 바뀐 것으로 치지 않습니다. 같은 내용을 다시 저장하면 파일이 바뀌지 않습니다. 새로 만드는 KB는 처음부터 이 형식입니다. 이 프로그램 밖에서 고친 행은 마지막으로 바뀐 날을 "알 수 없음"으로 적습니다.
- 이미 있는 KB는 `migrate.py --times --kb <dir>`로 미리 보고 `--apply`로 새 형식으로 옮깁니다. 덤프를 모두 커밋한 뒤에 하세요. git 이력에서 정확히 알 수 있는 날짜만 옮기고 "커밋"이라고 표시하며, 나머지는 비워 둡니다. 중간에 멈췄으면 같은 명령을 다시 실행하세요. 남은 것을 마저 합니다. 옮긴 뒤에는 KB를 함께 쓰는 사람이 모두 이 버전이어야 합니다. 옮기지 않은 KB도 전처럼 쓸 수 있지만, 답에 이 날짜가 나오지 않고 `delete.py`를 쓸 수 없습니다. `update.py`가 컴퓨터마다 한 번 알려 줍니다.
- 두 사람이 같은 행을 따로 적어도 시각 때문에 git 충돌이 나지 않습니다. 원격 저장소의 병합 버튼이 `row_time.sql`이나 `note.sql`에서 충돌을 알리면 내 컴퓨터에서 `git merge`로 합쳐 올리세요.
- 원본이 바뀐 항목에는 언제부터 맞지 않는지도 적습니다. git에 없는 문서와 저장한 웹 페이지, 디자인은 `refresh.py`가 바뀐 것을 처음 본 날을 `first noticed`로 보여 줍니다. 원본은 그보다 먼저 바뀌었을 수 있습니다. 새 형식의 KB에서만 됩니다.
- 새 형식의 KB는 Confluence와 Figma에서 가져온 근거에 페이지나 디자인 파일의 수정일을 보여 줍니다. 전체의 수정일이라 "그날 또는 그 이전"으로 적습니다. 이미 가져온 것은 다시 가져와야 날짜가 생깁니다.
- `answer.py --format json`의 `schema_version`이 3이 되고 날짜 항목과, 어느 KB에서 온 내용인지 적는 `kb`·`kbs`가 더해집니다. 아직은 빈 값입니다.
- 저장한 웹 페이지에 받은 날짜를 지어 넣지 않습니다. 설정에 `retrieved_at`이 있을 때만 적습니다. 지어 넣은 날짜(2026-12-21)가 있는 근거를 다시 저장하면 그 날짜가 빠지고, 그 근거로 통과한 검토는 다시 해야 합니다. 해당 행은 `grep '"retrieved_at":"2026-12-21"' <KB>/dumps/evidence.sql`로 찾습니다. 각 줄의 첫 값이 다시 검토할 행입니다.
- 자세한 설정 설명을 README에서 `docs/reference.md`로 옮겼습니다.
- 소스에 새 커밋이 생겨도 바뀌지 않은 파일의 근거는 다시 쓰지 않습니다. 바뀐 파일의 근거와 소스의 색인 한 줄만 바뀝니다.
- 새 근거에는 최신 커밋이 아니라 그 파일을 마지막으로 바꾼 커밋을 적습니다. 두 사람이 서로 다른 때에 같은 변경을 읽어도 같은 줄이 적혀, 합칠 때 충돌하지 않습니다.
- 모르는 표 파일이 `dumps/`에 있으면 명령이 그 파일 이름을 알려 주고 멈춥니다. `migrate.py`는 새 형식의 KB를 옛 형식으로 되돌리지 않습니다.
- 다시 추출해도 사람이 고친 행, 확정했거나 지금 내용으로 검토한 행은 덮어쓰지 않습니다. 원문이 바뀐 확정 행은 미확인으로 내립니다.
- 검토 3회 제한을 행이 아니라 행의 내용마다 셉니다.
- 같은 코드가 여러 곳에 있는지는 기록한 범위 안에서만 셉니다. `클래스.메서드` 심볼도 찾습니다.
- Python 코드는 표준 라이브러리 `ast`로 읽고, 모듈 요약은 docstring에서 가져옵니다.
- 0.1.0에서 만든 행이 git 병합으로 노드 없이 들어오면 `check.py`가 알려 주고 `migrate.py --ids`가 옮김 표를 보고 새 id로 옮깁니다. 표에 없으면 해당 행을 알려 주고 멈춥니다.
- 현재 Python이 읽지 못하는 파일의 행은 옮기지 않고 그대로 둡니다.
- `init.py`는 이미 있는 KB를 비우지 않습니다. 비우려면 `--force`를 붙입니다. 이 버전이 읽지 못하는 KB라면 `--force`를 붙여도 아무것도 바꾸지 않고 멈춥니다.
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
- `https://api.example.org`처럼 호스트가 적힌 주소는, 서버 쪽 설정에서 그 호스트(`localhost`면 포트)를 적은 줄을 근거로 붙여야 모델의 검토로 확정됩니다. 그 줄이 없으면 사람이 확인해야 합니다.
- 모델이 호출을 채울 때는 부르는 대상이 무엇인지 정하는 줄(선언·대입·import·설정)을 `--evidence`로 함께 적어야 합니다. 없으면 `record.py`가 거절하고 무엇이 빠졌는지 알려 줍니다. 같은 파일의 함수를 대상 없이 바로 부르는 호출은 예외입니다. 이미 저장된 행은 그대로 두고 `check.py`가 C16에서 경고합니다.
- 그 줄로 주석이나 문자열은 받지 않습니다. Python은 언제나, Java·PHP·TypeScript·JavaScript·Vue는 지도용 파서가 설치되어 있을 때 파서로 가려냅니다. 그 밖에는 한눈에 주석인 줄만 거릅니다. `import`나 `require`로 불러오는 파일 경로는 문자열이어도 받습니다.
- 후보 중에 답이 없다고 적을 때(`record.py none`)도 그렇게 판단한 줄을 `--evidence`로 적어야 합니다. 전에 적은 답은 그대로 두고 `check.py`가 C16에서 경고합니다.
- `record.py --evidence`에 위치만 적으면 됩니다. 코드는 `<소스>:<경로>:<줄>`이나 `<소스>:<경로>:<첫 줄>-<끝 줄>`, 문서는 `<소스>:<문서>:<제목>`입니다. 커밋과 해시는 푸시된 상태에서 계산하고, 근거가 여럿이면 `--evidence`를 여러 번 적습니다. JSON으로 적는 방식도 그대로 됩니다.
- 같은 줄을 근거로 다시 붙여도 새 근거로 세지 않습니다. 전에는 이렇게 하면 검토에서 반박된 행을 다시 쓸 수 있었습니다.
- `anc update --kb <dir>`(또는 `uv run scripts/update.py --kb <dir>`) 하나로 KB를 최신으로 맞춥니다. 가져오기·근거 확인·문서 조각·지도·추출·DB 만들기·검사를 필요한 것만 순서대로 하고, 바뀐 소스만 다시 읽습니다. 단계마다 한 일과 걸린 시간을 알려 줍니다. 소스·파일·글 조각 하나가 실패해도 나머지는 끝까지 갱신합니다. 실패한 것은 전에 저장한 행을 그대로 두고, 마지막에 이름과 자세히 볼 명령을 알려 주며, 다음 실행 때 다시 읽습니다. `origin`에 닿지 않는 소스는 확인하지 못했다고 알립니다. KB 자체를 읽거나 쓰거나 만들 수 없을 때만 바로 멈춥니다. 확정·검토나 외부 서비스 동기화는 하지 않고, 사람이나 모델이 할 일은 마지막에 개수로 알려 줍니다.
- 서버 쪽 소스를 읽지 못했을 때 `map.py`가 그 서버로 이어진 화면의 연결을 지우지 않습니다. 그 화면의 지도는 전에 저장한 그대로 두고 이유를 알려 줍니다.
- 도구가 이은 관계라도 사람이 확인하지 않은 서버 주소를 거쳤으면 `query.py`·`answer.py`가 그 옆에 `[address reviewed by a model only: ...]`처럼 표시합니다.
- 서버 설정에 적힌 앞부분 경로(Spring `server.servlet.context-path`·`spring.mvc.servlet.path`, Laravel 라우트 `prefix`)를 읽어 `map.py --gaps --fillable`에 후보로 보여 줍니다. 그 경로로 바인딩을 적으면 설정 줄이 근거로 함께 남습니다.
- 확정된 행에 누가 확인했는지 표시합니다. 모델이 검토한 행은 `[confirmed:model]`, 사람이 확인한 행은 `[confirmed:person]`입니다. 사람의 확인은 터미널에서 `review.py add --by-person`으로 남기며, 기록이 없으면 모델이 검토한 것으로 봅니다.
- `map.py --status`가 연결을 도구·모델·사람이 각각 몇 개 이었는지, 아직 못 이은 곳이 몇 개인지 보여 줍니다.
- `map.py`가 서버끼리의 HTTP 호출도 읽습니다. Spring(`RestTemplate`·`RestClient`·`WebClient`·`@FeignClient`·`@HttpExchange`), Laravel `Http`와 Guzzle, Python `requests`·`httpx`를 읽습니다. 화면 쪽 호출과 똑같이 기준 주소의 바인딩이 있을 때만 잇고, 경로가 같다는 이유만으로는 잇지 않습니다.
- 메시지를 보내는 곳(`publishes`)과 받는 곳(`consumes`)을 저장합니다. Spring의 RabbitMQ·Kafka와 Laravel 작업 큐를 읽습니다. 큐 이름이 설정에 있으면 소스 안의 설정 파일에서 찾고, 값을 하나로 정할 수 없으면 비워 둡니다. 다른 소스와는 `mq:rabbitmq`·`mq:kafka` 바인딩이 있을 때만 이어집니다.
- React의 `onClick={save}`와 Vue 템플릿의 `@click="save"`처럼 이름만 적은 이벤트 처리 함수도 호출로 잇습니다. 직접 만든 React 컴포넌트에 넘긴 함수는 실제로 불리는지 알 수 없어 잇지 않습니다.
- 한 번 실패한 언어 서버는 같은 실행에서 같은 소스에 다시 띄우지 않습니다.
- 언어 서버를 정해진 60초가 아니라 일하는 동안 기다립니다. 컴퓨터가 바쁘거나 프로젝트가 커도 Spring 라우트가 지도에서 빠지지 않습니다. 60초 동안 아무 움직임이 없거나, 계속 일해도 15분이 지나면 그만두고, 둘 중 무엇이었는지와 할 일을 알려 줍니다. 서버가 죽으면 바로 알아챕니다. Windows에서도 서버를 띄우기만 하는 프로그램(`python.exe`, `.cmd`)이 아니라 그 아래에서 실제로 일하는 프로세스까지 셉니다.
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
- 지도를 그릴 때 라이브러리로 나가는 호출도 셉니다(`N to a library`). 전 버전은 언어 서버나 부르는 대상의 타입으로 라이브러리 호출임을 알아낸 경우, 그 호출을 어느 숫자에도 넣지 않았습니다. 이제 읽은 호출은 이은 것, 불확실한 것, 밖으로 나간 것 중 하나로 세고, 합이 맞지 않으면 파일 이름과 함께 `N calls read but not accounted for`라고 알려 줍니다. 지도는 그대로 저장하고, 맞게 다시 그릴 때까지 `check.py`의 C16이 실패합니다.
- 0.1.0에서 에이전트가 빈 곳 없이 적은 호출 관계 때문에 C16이 계속 실패하던 문제를 고쳤습니다. 틀린 관계는 `review.py add --verdict refuted`로 판정하면 통과합니다. 맞는 관계는 같은 행에 호출하는 줄을 `--evidence`로 붙여 `record.py edge`로 다시 적고, 검토를 통과시켜 `promote.py`로 확정하면 남습니다. 새 관계는 전처럼 `--gap` 없이 적을 수 없습니다.
- 코드 소스마다 어느 커밋을 읽었는지 남깁니다. 색인이 없으면 `check.py`의 C15가 실패합니다. 색인한 뒤 파일이 바뀐 것은 경고이고, `check.py --gate merge`에서만 실패합니다. 올린 뒤 `fetch.py`와 `extract.py`를 한 번 실행하세요.
- `code-repo` 팩에 DB 구조를 담을 종류(`database`·`schema`·`table`·`column`)와 관계(`has`·`references`)를 더했습니다.
- `scripts/ddl.py --kb <dir>`이 MySQL·PostgreSQL 정의 파일(`.sql`)과 Laravel 마이그레이션의 스키마·테이블·열·외래 키와, 코드의 어느 함수가 어느 테이블을 읽고 쓰는지를 저장합니다. MyBatis, JPA, Eloquent, SQLAlchemy, Django, Prisma, TypeORM, 코드 속 SQL(Java·PHP·Python·TypeScript)을 읽습니다. DB에는 접속하지 않습니다. 소스 설정에 `ddl`이 있어야 읽고, 그때는 `map.py`도 끝에 함께 실행하므로 `--extra map --extra ddl`이 필요합니다. 이름만 같다고 잇지 않습니다. 코드에 테이블 이름이 없으면 Spring Boot와 Laravel이 정한 기본 이름을 쓰되, 소스에 다른 이름 규칙이 있거나 그런 테이블이 없으면 잇지 않습니다. 어느 DB를 쓰는지 바인딩으로 알려 주기 전까지, 그리고 테이블 이름이 변수일 때는 빈 곳(`gap`)으로 남깁니다.
- PostgreSQL 정의는 스키마(`search_path`, 없으면 `public`), 파티션, 상속, `ALTER`, `COMMENT ON`, `serial`·`identity`, 외래 키를 읽습니다. 어느 DB의 SQL인지는 소스 설정 `ddl.dialect`(`mysql`·`postgres`)로 정하고, 설정이 없으면 한쪽에서만 쓰는 말이 파일에 있을 때만 정합니다. **그런 말이 없는 SQL 파일은 이제 MySQL로 보지 않고 빈 곳으로 남기니, `ddl.dialect`를 적으세요.** 함수가 실행 중에 만드는 정의는 읽지 못해 빈 곳으로 남깁니다.
- Django(`<앱>_<모델>`), Flask-SQLAlchemy, Prisma, TypeORM도 이름을 적지 않은 모델에는 프레임워크가 정한 기본 이름을 씁니다. 이 네 가지와 SQLAlchemy, TypeScript 속 SQL은 실제 코드가 아니라 지어낸 예제로만 시험했습니다. 속성을 읽을 때 뒤늦게 불러오는 행은 읽지 못합니다.
- `scripts/ddl.py --kb <dir> --touched-by <함수>`는 화면 함수에서 라우트와 서버 함수를 지나 테이블까지 가는 길을 단계마다 파일과 줄 번호를 붙여 보여 줍니다.
- 관련 있는 노드를 묶는 알고리즘을 끼울 자리를 만들었습니다(`kb.toml`의 `grouper`, 팩의 `cluster`·`groups`). 기본값은 묶지 않는 것이고, 묶은 결과를 저장하는 명령은 아직 없습니다. 더하는 방법은 `docs/grouper.md`에 있습니다.
- 한국어 검색이 붙여 쓴 말 속의 낱말도 찾습니다(`자동환불처리`에서 `환불`). 제목에 있는 말은 본문보다 앞에 나옵니다. **이미 만든 `kb.db`는 `uv run scripts/build.py --kb <dir>`을 한 번 실행해야 합니다.**
- 질문의 한 글자 낱말이 다른 낱말의 일부로만 들어 있는 줄은(`비`와 `배송비`) 약한 결과로 표시합니다. 전에는 표시 없이 답처럼 나왔습니다.
- `query.py`와 `answer.py`에 거르기 옵션이 생겼습니다: `--type`, `--source`, `--confidence`, `--reviewed`, `--state`, `--in-force`, `--where "필드 비교 값"`. 순위를 매기기 전에 거르므로 순위가 낮은 행도 찾습니다. 계획의 `Seed`도 `where`를 받습니다. 잘못 쓰면 종료코드 2로 끝나고 쓸 수 있는 값을 알려 줍니다.
- 거르기 옵션이 있으면 질문 없이도 목록을 봅니다. `--sort`·`--desc`로 정렬하고 `--limit`·`--after`로 다음 쪽을 봅니다. 값이 기록되지 않아 빠진 행은 몇 건인지 알려 주고, `--include-unknown`이면 표시를 달아 함께 보여 줍니다. JSON 답에는 `filter` 칸이 생깁니다.
- 날짜로 찾습니다. `--created-since`·`--created-until`은 위키에 적은 날, `--updated-since`·`--updated-until`은 마지막으로 바뀐 날입니다. `2026-12-01`, `7d`, `last-month`처럼 쓰고, `--where`의 날짜 필드도 같은 말을 받습니다. 질문 없는 목록은 최근에 바뀐 것부터 나옵니다. 어느 지역의 하루인지는 `--tz`나 `kb.toml`의 `[kb]` 아래 `timezone`으로 정합니다. 날짜를 저장하지 않는 KB에서는 `migrate.py --times`를 먼저 실행하라고 알려 줍니다.
- 지운 항목도 날짜로 찾습니다. `--deleted`, `--deleted-since`, `--deleted-until`을 쓰면 살아 있는 행 대신 지운 항목의 이름, 지운 시각, 이유를 보여 줍니다.
- 질문에 나온 이름이 KB 어디에도 없으면 답 위에 `이 지식 베이스에 없는 낱말: ...` 한 줄로 알려 줍니다. 행의 순서나 표시는 바뀌지 않습니다.
- `--plan`의 `Filter`·`Sort`·`Count`가 어느 행에도 없는 필드를 쓰거나 숫자와 글처럼 서로 다른 값을 비교하면 종료코드 2로 끝나고, 쓸 수 있는 필드나 이유를 알려 줍니다. 전에는 없는 필드를 써도 빈 결과가 나왔습니다. 숫자는 이제 숫자 순서로 정렬합니다.
- `build.py`와 `check.py`는 덤프와 소스 파일을 명령마다 한 번만 읽어 빨라졌습니다. `check.py`는 근거와 검토가 가리키는 줄도 표를 훑지 않고 바로 찾습니다.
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
- AnchorWiki 명령이 함께 있으면 가드 훅이 `.env`에 쓰거나 복사하는 셸 명령을 통과시키던 문제를 고쳤습니다. `>.env`처럼 붙여 쓰거나 따옴표로 감싼 이름도 알아보고, `*.pem`·`id_rsa`·`.npmrc` 같은 키와 로그인 파일을 쓰거나 복사하거나 지우는 셸 명령도 이제 막습니다. 필요하면 사람이 터미널에서 직접 실행합니다.
- 에이전트가 사람 이름으로 확정하는 명령(`review.py add --by-person`)을 실행하면 가드 훅이 막습니다. 사람은 터미널에서 직접 실행합니다.
- 검색이 여러 낱말로 된 말도 알아봅니다. 띄어쓰기나 조사가 달라도 `부분환불은`에서 `부분 환불`을 찾고, 그 말에 묶인 행을 위로 올립니다. 확정된 행이라도 질문과 덜 맞으면 더 이상 무조건 앞에 오지 않습니다.
- 행마다 사람들이 평소에 쓰는 말을 적어 둘 수 있습니다(`words.py --row <id> --add "말; 다른 말"`). 검토 전의 말은 답을 바꾸지 않습니다. 답은 그 말 없이 정하고, 그 말로만 찾은 행은 답 뒤에 단서로 세 개까지 따로 보여 줍니다(`query.py`의 `[leads]`, 표의 6번, JSON의 `leads`). 어떤 말로 찾았는지도 적습니다. `words.py --review`가 검토할 행과 말을 내주고 `--judge`가 판정을 받습니다. 통과한 말은 용어처럼 쓰고, 반박된 말은 띄어쓰기를 바꿔 적어도 더 쓰지 않습니다. 다른 행의 말이나 용어와 겹치는 말은 `--reason` 없이는 받지 않습니다. `--missing`은 아직 적지 않은 행을 보여 줍니다. 색인 형식이 바뀌어 KB마다 `build.py`를 한 번 실행해야 합니다.
- KB에 없는 내용을 물으면 관계없는 행 대신 `RESULT nothing`과 비슷한 기록어를 보여 줍니다. 질문의 일부만 맞는 행뿐이면 `RESULT weak`라고 밝히고, 그런 행마다 `[weak]`를 붙여 다섯 개까지만 보여 줍니다. 덜 맞아 뺀 행이 몇 건인지도 알려 줍니다. 가장 잘 맞는 행이 아직 정하지 않은 결정이면 `RESULT undecided`(기록은 있으나 아직 정해지지 않음)로 구분하고, 첫째가 아니어도 행마다 표시합니다. 그 행의 발췌문, 그 행이 불러온 본문, 그 행으로 이어지는 관계에도 표시합니다. 어떤 말로 넓혀 찾았는지도 보여 줍니다.
- 답이 없던 질문을 모아 둘 수 있습니다. 사람들이 물은 내용이 남으므로 기본은 꺼짐이고, `kb.toml`에 `missed = "on"`을 적어야 이 컴퓨터의 `.state/missed/questions.json`에 남습니다. 남길 때마다 어디에 남겼는지 알려 줍니다. 파일은 본인만 읽을 수 있고, git에 올라가지 않으며, 어디로도 보내지 않습니다. AWS·GitHub 키와 웹 주소 속 비밀번호는 가리지만, 평범한 낱말로 적은 비밀번호는 알아보지 못합니다.
- `eval.py`가 기대한 행의 순위(첫째, 5위 안, 20위 안)와 빈 답이 맞는 질문을 셉니다. 단서로만 찾은 행은 따로 셉니다(`leads`). 일상어가 모두 검토를 통과했을 때와 일상어가 없을 때의 점수도 나란히 보여 줍니다. 질문 묶음마다 하한선을 둘 수 있고, 밑돌면 종료코드 1입니다. 블라인드 묶음은 질문을 보여 주지 않으며, 말이나 코드를 바꿔 가며 여러 번 돌리면 경고합니다. 색인이 오래됐으면 알려 줍니다.
  - 두 예제의 점수입니다. 새로 쓴 질문(`eval.blind.json`)은 검색 코드와 일상어를 보지 않은 모델이 썼습니다. 그 뒤 검색 코드의 여러 판에 돌렸으므로 이제 처음 보는 질문은 아닙니다. 전부터 있던 질문(`eval.dev.json`)은 규칙과 가중치를 고를 때 썼으므로 성능의 근거가 되지 않습니다.

    | 새 질문: 답이 있는 45개 | 첫째 | 5위 안 | 단서로만 |
    |---|---|---|---|
    | 그대로 (예제의 일상어 171개를 검토한 뒤) | 29 | 37 | 0 |
    | 검토하기 전 | 13 | 19 | 19 |
    | 일상어를 적지 않은 KB | 13 | 19 | 0 |

  - 일상어 171개는 행마다 새로 시작한 검토 에이전트가 판정했습니다. 137개가 통과했고, 26개는 반박됐고, 8개는 판정하지 못해 검토 전으로 남았습니다. 사람이 확인한 것은 아닙니다.
  - 답이 없는 새 질문 32개 중 7개는 빈 답이 나옵니다. 10개는 "질문의 일부만 맞음"이라는 표시와 함께 행을 보여 주고, 15개는 그런 표시 없이 행을 보여 줍니다. 일상어를 검토하기 전에는 11개, 13개, 8개였습니다. 일상어가 늘면 맞는 행도, 답이 아닌 행도 더 많이 나옵니다. 대부분 기록된 내용과 비슷하지만 답은 없는 질문입니다. **행이 나왔다고 답이 있는 것은 아니므로 인용된 원문을 확인하세요.**
- 원격 저장소 확인이 빨라졌습니다. 모든 저장소에 동시에 한 번씩만 묻고, 바뀐 것만 받습니다. 확인을 건너뛰는 방법은 없습니다. 읽은 커밋과 그 나이를 함께 보여 줍니다.
- 에이전트가 다른 저장소 폴더로 옮겨 가면 가드 훅을 찾지 못해 모든 도구 호출이 막히던 문제를 고쳤습니다. 옮겨 간 저장소에 `agent-src/hooks/guard.py`가 있으면 그 파일이 대신 판단하던 문제도 함께 고쳤습니다. 이제 Claude Code와 Gemini CLI에서는 세션을 시작한 폴더의 가드가 판단합니다. Codex는 시작한 폴더를 알려 주지 않으므로 전처럼 세션의 폴더에 있는 가드가 판단합니다. Codex 세션을 다른 저장소에서 열면 그 저장소의 가드가 돕니다.
- uv가 없거나 가드가 오류로 끝나면 이제 도구 호출을 막습니다. 전에는 그대로 통과했습니다. macOS의 sh·bash·dash·zsh에서 확인했고, Windows에서는 CI가 powershell.exe와 pwsh로 확인했습니다. Windows의 실제 Claude Code·Gemini CLI 세션에서는 아직 확인하지 않았습니다. **Codex를 쓰면 바뀐 훅을 다시 신뢰하도록 승인해야 합니다.**
- `add_source.py`가 코드나 문서 소스의 위치로 웹 주소를 받지 않습니다. 전에는 등록된 뒤 `fetch.py`가 오류로 끝났습니다. 이제 바로 거절하고, 저장소를 내려받아 그 폴더를 적으라고 명령과 함께 알려 줍니다.
- 결정을 상태와 함께 적습니다(`code-repo`·`jira-tickets` 팩의 `decision`). 정하지 않은 것(`open`)에는 질문, 정할 역할, 그때까지 쓰는 것(없으면 `none`)을, 정한 것(`valid`)에는 날짜, 정한 역할, 원문 인용을 적어야 저장됩니다. 답은 정해진 것을 먼저 보여 주고, 정하지 않은 것은 「아직 정해지지 않은 것」에 따로 모읍니다.
- 새 결정을 `replaces` 관계로 옛 결정에 이으면 옛 결정은 `[replaced by ...]`로 표시되고 늘 새 결정 뒤에 나옵니다. 옛 결정만 검색돼도 새 결정을 함께 가져옵니다. 새 결정이 반박됐거나 인용한 원문이 바뀌었으면 그렇다고 알려 주고, 옛 결정을 다시 유효한 것처럼 보여 주지 않습니다.
- 같은 주제로 이은(`same_subject`) 유효한 결정 둘이 어긋나면 둘 다 보여 주고 경고합니다. 팩이 정한 근거 순위(`authority`: 회의록, 문서·티켓, 메모 순)가 높은 쪽을 먼저 보여 줍니다.
- `check.py`에 C17을 더했습니다. 빠진 항목이 있는 결정과 서로 돌아가며 대체하는 결정은 실패, 상태가 없는 예전 `decision` 행과 이메일 주소로 보이는 담당자는 경고입니다. 팩이 바뀌었으므로 KB마다 `build.py`를 한 번 실행해야 합니다.
- 행을 지우는 `delete.py`와 되살리는 `restore.py`를 더했습니다. 딸린 관계·근거·검토·일상어가 함께 빠지고 함께 돌아옵니다. 둘 다 미리 보기가 기본이고 `--apply`를 붙여야 실행됩니다. 되살린 행은 다시 검토해야 합니다. `delete.py --list`는 지운 행과 까닭을 최근 것부터 보여 줍니다. `delete.py --purge`는 지운 글을 KB 파일과 이 컴퓨터에 저장된 답에서 없애지만 git 이력에서는 없애지 못합니다. 파일을 옮겼을 때는 `migrate.py --ids --resolve-path`가 삭제도 새 자리로 옮깁니다. `check.py`에는 지운 행과 시각이 서로 맞는지 보는 C19를 더했습니다. 명령 대신 에이전트에게 "이거 지워 줘", "지운 거 되살려 줘"라고 말해도 됩니다(`delete` 스킬).
- 새 KB에서 `anc update`가 늘 종료코드 1로 끝나던 문제를 고쳤습니다. 아직 확정한 행이나 개념 관계를 한 번도 적지 않은 KB라면 해당 검사를 `NOT YET`과 다음 할 일로 보여 주고 0으로 끝납니다. 있던 것이 없어졌거나 다른 실패가 있으면 전처럼 실패합니다. `check.py`는 그대로입니다.
- `record.py show --row <행 이름>`이 저장된 행을 한 줄 JSON으로 보여 줍니다. 고쳐서 `record.py --json`에 그대로 넣을 수 있습니다. C16이 실패하면 이 명령도 함께 알려 줍니다. 비밀번호처럼 가려야 하는 값이 든 행은 출력하지 않고, 어느 항목 때문인지 이름만 알려 주며 종료코드 1로 끝납니다.
- 코드만 등록했거나 문서만 등록하고 아직 아무것도 적지 않은 KB가 C3에서 실패하던 문제를 고쳤습니다. C3은 이제 등록한 소스에서 나와야 할 것만 봅니다. 코드만 있으면 텍스트 조각이 없어도 되고, 아직 적은 것이 없으면 `anc update`가 C3, C6, C7, C8도 `NOT YET`으로 보여 줍니다. 등록한 문서 소스에서 텍스트 조각이 하나도 나오지 않으면 다른 소스가 멀쩡해도 그 소스 이름과 함께 실패합니다.
- 새 KB에서 `anc update`가 늘 종료코드 1로 끝나던 문제를 고쳤습니다. 아직 확정한 행이나 개념 관계를 한 번도 적지 않은 KB라면 해당 검사를 `NOT YET`과 다음 할 일로 보여 줍니다. 다른 실패가 없으면 0으로 끝나고, 있으면 그 실패만 `FAIL`로 나옵니다. 있던 것이 없어졌으면 전처럼 실패합니다. `check.py`는 그대로입니다.
- AnchorWiki의 함수를 불러 쓰는 다른 스크립트가 끝날 때 `RuntimeError: cannot schedule new futures after interpreter shutdown`이 나오고 임시 작업 폴더와 git worktree가 남던 문제를 고쳤습니다. AnchorWiki의 명령에는 없던 문제입니다.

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
