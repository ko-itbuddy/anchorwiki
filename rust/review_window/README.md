# Gungye Wiki 검토 창

Rust 1.92 이상에서 빌드합니다. 저장소 루트에서 다음 명령을 실행하세요.

```sh
cargo build --locked --manifest-path rust/review_window/Cargo.toml
uv run scripts/review_window.py --kb <지식창고>
```

검토할 문장 아래에 원본에서 읽은 근거가 나옵니다. 원본이 바뀌면
왼쪽에 이전 내용, 오른쪽에 현재 내용을 줄 단위로 표시합니다.
현재 인용이 바뀌었거나 근거를 읽을 수 없으면 맞음으로 판정할 수
없습니다. 바뀐 인용을 고친 뒤 다시 검토할 수 있습니다.

맞음이나 반박을 누르기 전에 사유를 적으세요. 건너뛴 항목에는 판정을
남기지 않습니다. 저장 버튼을 누르면 선택한 판정이 검토 기록에 추가됩니다.
저장 버튼 없이 창을 닫으면 이번 창에서 선택한 판정은 취소됩니다.
판정을 기록할 때 줄과 근거가 창에 표시했던 상태와 같은지 다시 확인합니다.

창을 열려면 터미널과 화면을 사용할 수 있는 사람 세션이 필요합니다.
세션 표시가 있는 AI 도구나 CI에서 아래 명령으로 대기열을 읽을 수
있습니다. 이 명령은 판정을 받거나 저장하는 기능이 없습니다.

```sh
uv run scripts/review_window.py --kb <지식창고> --export-queue
```

macOS의 Apple SD Gothic Neo, Windows의 맑은 고딕, Linux의
Noto Sans CJK 또는 나눔고딕을 설치된 시스템 글꼴에서 찾습니다.
해당 글꼴이 없으면 기본 글꼴을 사용하고 글꼴 설치 안내를 표시합니다.
Linux 빌드는 X11 또는 Wayland에서 OpenGL로 창을 엽니다.

## 의존성

직접 사용하는 크레이트와 잠금 버전입니다. `egui`는 `eframe`에서
가져옵니다. 전체 버전은 [Cargo.lock](Cargo.lock)에 있습니다.

| 크레이트 | 잠금 버전 | 라이선스 |
| --- | --- | --- |
| ab_glyph | 0.2.33 | Apache-2.0 |
| eframe | 0.33.3 | MIT OR Apache-2.0 |
| egui | 0.33.3 | MIT OR Apache-2.0 |
| serde | 1.0.228 | MIT OR Apache-2.0 |
| serde_json | 1.0.157 | MIT OR Apache-2.0 |
| similar | 2.7.0 | Apache-2.0 |

전이 의존성에는 별도 라이선스가 적용됩니다. 예를 들어 egui 기본
글꼴에는 OFL-1.1과 Ubuntu-font-1.0, ICU에는 Unicode-3.0,
`libloading`에는 ISC, Windows 클립보드에는 BSL-1.0이 적용됩니다.

`cargo test --locked --manifest-path rust/review_window/Cargo.toml`로
화면 없이 판정 규칙과 좌우 변경 표시 데이터를 검사할 수 있습니다.
