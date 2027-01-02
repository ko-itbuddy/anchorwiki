# gungye_wiki_rs

Python 3.11 이상에서 사용할 수 있는 선택형 PyO3 확장입니다. Python이
건넨 데이터만 처리합니다. 확장이 없거나 입력이 지원 범위를 벗어나면
기존 Python 구현을 사용합니다.

이 디렉터리에서 `maturin build --locked --release`로 휠을 만들고,
검증할 Python 환경에 설치합니다. `cargo test --locked`로 크레이트를
검증할 수 있습니다.

| 크레이트 | 잠금 버전 | 라이선스 |
| --- | --- | --- |
| memchr | 2.8.4 | Unlicense OR MIT |
| pyo3 | 0.30.1 | MIT OR Apache-2.0 |
| regex | 1.13.2 | MIT OR Apache-2.0 |
| serde_json | 1.0.157 | MIT OR Apache-2.0 |
| sha2 | 0.10.9 | MIT OR Apache-2.0 |
| sqlparser | 0.56.0 | Apache-2.0 |
| tree-sitter | 0.25.10 | MIT |
| tree-sitter-bash | 0.25.1 | MIT |
| unicode-normalization | 0.1.26 | (MIT OR Apache-2.0) AND Unicode-3.0 |
| unicode-segmentation | 1.14.0 | MIT OR Apache-2.0 |

GitHub, AWS, Slack 토큰의 계열별 접두사를
[Gitleaks 규칙](https://github.com/gitleaks/gitleaks/blob/master/config/gitleaks.toml)과
비교했습니다. Gitleaks는 MIT 라이선스이며, 이 확장은 Gungye Wiki의 기존
검출 패턴과 토큰 경계를 사용합니다.
