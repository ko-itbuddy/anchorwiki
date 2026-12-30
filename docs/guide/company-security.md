# 회사 환경·Git 서비스별 보안 설정

AnchorWiki 프로그램 자체는 코드나 지식을 외부 서버로 보내지 않습니다. 하지만 **지식 베이스를 올리는 Git 서비스의 공개 범위 설정**과 **AI 에이전트를 통해 묻는 경로**는 각 조직이 직접 챙겨야 합니다.

이 문서는 AnchorWiki가 스스로 막아 주는 것과 Git 서비스에서 따로 잠가야 하는 것을 구분해 정리합니다.

## 1. AnchorWiki 기본 보호 vs 직접 챙겨야 하는 것

| 구분 | AnchorWiki가 스스로 하는 일 | 조직·사용자가 직접 설정할 것 |
|---|---|---|
| **공개 저장소 push 차단** | `pre-push` 훅(`anc push_check`)이 비공개 KB를 익명 조회 가능한(`public`) 저장소에 push하려 하면 중단합니다. 응답이 불분명하거나 SSL·네트워크 오류가 나도 `unknown`으로 멈춥니다. | **GitLab `Internal`, 회사 전역 읽기 허용, 사내 공유 그룹**처럼 로그인만 하면 사내 누구나 읽을 수 있는 저장소는 익명 조회가 막혀 있어 `push_check`가 통과시킵니다. 민감한 KB는 반드시 **개인/팀 `Private`**로 지정하세요. |
| **로컬 기밀 파일 보호** | 사전 도구 훅과 규칙이 `.env*`, 인증서·키(`*.pem`, `*.key`, `id_rsa*`, `id_ed25519*`), `*secret*`, `*credential*` 읽기를 막고, `dumps/`·`kb.db*` 직접 편집을 차단합니다. | 위키 저장소에 등록하는 소스 코드나 문서 자체에 비밀번호·API 키가 이미 커밋되어 있지 않은지 호스트의 Secret Scanning으로 함께 점검하세요. |
| **개인정보·사내 용어 점검** | `kb.toml`의 개인정보 점검 규칙과 `anc check`로 이메일·허용 목록을 검사합니다. | 팀 KB를 외부나 전사로 공유하기 전 공개 허용 범위(`visibility`)와 허용 예외 목록(`[[personal_data.allowed]]`)을 정기 검토하세요. |
| **위키 간 참조 (`anc link`)** | 다른 위키를 연결할 때 원문이나 비공개 내용을 내 위키에 복사하지 않고, 대상의 고유 ID(`kb.id`)와 상태 해시만 저장합니다. | 연결 대상 위키가 더 민감한 저장소라면, 조회 권한이 있는 팀원만 해당 peer를 등록하도록 안내하세요. |
| **AI 에이전트 전송 범위** | `anc answer`, `anc query`, `anc map`, `anc check`는 AI를 호출하지 않습니다. | Claude Code, Codex, Antigravity, Gemini CLI 등 **AI 에이전트로 질문하거나 빈 곳을 채우면**, 질문·근거·열어 본 코드가 해당 AI 제공사(또는 사내 프록시)로 전송됩니다. |

## 2. Git 서비스·AI 엔드포인트별 보안 설정 체크표

| 서비스 | 필수 공개 범위 설정 | 인증서 · 네트워크 · SSH 유의점 | 추가 권장 설정 |
|---|---|---|---|
| **GitHub** (Cloud / Enterprise) | 저장소 **Visibility = `Private`** (조직에서 `Public` 생성 제한 권장). `Internal`은 조직 구성원 전체가 읽을 수 있으므로 팀 제한 KB에는 부적합합니다. | 기본 HTTPS는 `push_check`가 익명 조회로 즉시 판별합니다. GitHub Enterprise Server 자가서명 인증서를 쓰면 `SSL_CERT_FILE` 설정이 필요할 수 있습니다. | **Secret Scanning + Push Protection** 켜기, 기본 브랜치 보호 규칙(PR 리뷰·강제 push 금지), 배포 키·Fine-grained PAT 최소 권한 발급 |
| **GitLab** (SaaS / Self-Managed) | 프로젝트 **Visibility = `Private`**. `Internal`은 로그인한 사내 모든 사용자가 읽을 수 있어 **익명 기준 `push_check`를 통과**합니다. 그룹 수준에서 `Private` 기본값을 지정하세요. | 사내 Self-Managed 서버가 자가서명 인증서를 쓰면 `push_check`가 `no secure connection`(`unknown`)으로 멈출 수 있습니다. 신뢰하는 사내 CA PEM을 `SSL_CERT_FILE`로 지정하고, 확인된 사내 비공개 주소만 `anc push_check --not-public <주소>`로 등록하세요. | **Secret Detection** 파이프라인 또는 push rule 활성화, `main` 보호 브랜치 설정, Project Access Token 만료일 지정 |
| **Bitbucket** (Cloud / Data Center) | 저장소·프로젝트의 **Private / Access level**을 팀으로 제한하고, 프로젝트 전역 기본 읽기 권한을 끄세요. | SSH 원격 주소(`git@host:path`)를 쓰면 `push_check`가 `https://host/path`로 추정 조회합니다. **Bitbucket Data Center**처럼 HTTP 복제 경로에 `/scm/`이 들어가거나 비표준 SSH 포트를 쓰면 `404`/리다이렉트가 나 `unknown`으로 멈출 수 있습니다. 실제 비공개임을 확인한 뒤 터미널에서 `anc push_check --not-public <주소>`로 등록하세요. | Secret scanning 앱/훅 병행, Branch permissions(강제 push 금지·리뷰 필수), HTTP Access Token 최소 권한 |
| **AI 에이전트 엔드포인트** (Claude · Codex · Gemini 등) | 사내 코드·비공개 KB를 다루는 세션은 **학습 미사용(Zero Data Retention / Enterprise)** 약관이 적용된 계정·엔드포인트만 사용하세요. | 보안 프록시/SSL 검사가 있는 사내망에서는 `UV_SYSTEM_CERTS=1`(uv용), `SSL_CERT_FILE`(직접 다운로드용), `NODE_EXTRA_CA_CERTS`(npm 언어 서버용)을 환경 변수로 지정합니다. | 개인 계정·무료 티어·허가되지 않은 외부 도구에 회사 저장소 KB를 붙이지 않도록 팀 규칙에 명시하세요. |

> **참고**: `anc push_check --not-public <주소>`는 터미널에서 사람이 직접 실행해야 하며, AI 에이전트가 대신 실행할 수 없습니다. 사내 주소라도 실제로 익명 열람이 차단된 것을 브라우저 시크릿 창이나 비인증 요청으로 확인한 뒤에만 등록하세요.

사내 TLS 검사 때문에 Jev 인증서 검증에 실패하면 회사에서 제공한 CA 인증서 묶음의 경로를 `SSL_CERT_FILE`에 지정하세요. Jev에만 적용하려면 사용자 설정 폴더의 `keyword-chooser.toml`에 `ca_file = "/path/to/company-ca.crt"`를 추가하세요. 상대 경로는 이 설정 폴더를 기준으로 찾습니다. `UV_SYSTEM_CERTS=1`은 uv에만 적용됩니다. `anc doctor`는 Jev를 켠 경우 API 키나 질문을 보내지 않고 TLS 연결을 확인합니다.

## 3. 팀 도입 시 4단계 점검 순서

1. **저장소부터 잠그기**: 팀 KB 저장소를 `Private`으로 만들고(GitLab `Internal`·Bitbucket 전역 읽기 제외), 기본 브랜치 보호와 Secret Scanning을 켭니다.
2. **작업 일지 분리 확인**: 개인 작업 일지·교훈(`@work`)은 팀 KB와 분리된 개인 `Private` 저장소에 두고, 팀으로 공유할 내용만 골라 옮깁니다.
3. **사내 인증서·프록시 환경 맞추기**: 보안 검사 프록시나 자가서명 Git 서버가 있다면 `UV_SYSTEM_CERTS=1`, `SSL_CERT_FILE`, `NODE_EXTRA_CA_CERTS` 중 필요한 값을 팀 온보딩 안내에 적고 `anc push_check --status --kb <경로>`로 훅이 살아 있는지 확인합니다.
4. **AI 계정·전송 정책 확정**: 에이전트별로 허용된 회사 엔드포인트·계정과 금지 저장소 목록을 팀 지침에 적고, AI 호출이 필요 없는 검색·검증은 `anc answer` / `anc query` / `anc check`로 먼저 실행하도록 안내합니다.

github.com 저장소는 새 커밋이 있는지 `api.github.com`에도 묻고, 이때 `gh`의 토큰을 씁니다. 언제 어떤 토큰을 보내는지는 [SECURITY.md](../../SECURITY.md#githubcom에-직접-묻는-요청)에 있습니다.

## 4. 문제가 생겼을 때 확인 위치

- `anc push_check --status --kb <경로>`가 꺼져 있거나 다른 `pre-push` 훅과 겹친다고 나오면, 기존 훅을 지우지 말고 출력된 한 줄을 기존 훅 상단에 덧붙이세요.
- 자가서명 인증서 또는 Bitbucket Data Center `/scm/` 경로처럼 서버 특성 때문에 `unknown`이 반복되면, 먼저 비인증 상태에서 실제로 접근이 차단되는지 확인한 뒤 사람 터미널에서 `--not-public`으로 등록하세요.
- `kb.toml`의 `visibility`나 `trusted-folders.txt`는 AI가 대신 바꾸지 않고, 반드시 사람이 직접 확인해 결정합니다.
