# Gungye Wiki 예제

[English](README.en.md)

[Gungye Wiki](https://github.com/ko-itbuddy/gungye-wiki)를 바로 써 볼 수 있는 지어낸 예제입니다. 상점, 도서관, 서점은 모두 실제가 아닙니다.

| 폴더 | 내용 | 위키 |
|---|---|---|
| `shop/` | 환불·쿠폰 코드(Python)와 정책 문서 | `shop/kb` |
| `town-library/` | 마을 도서관 이용 규칙 | `town-library/kb` |
| `bookshop/` | 화면(TypeScript)과 서버(Java) 코드. 지도 그리기를 해 볼 때 씁니다 | 없음 |

## 해 보기

1. Gungye Wiki를 설치합니다. 방법은 [Gungye Wiki README](https://github.com/ko-itbuddy/gungye-wiki#readme)에 있습니다. 설치하면 `gye` 명령이 생깁니다. 예제 위키는 0.8.0부터 읽을 수 있으니 `gye --version`으로 버전을 확인합니다.

2. 이 저장소를 받아 그 안으로 들어갑니다. `--depth`는 붙이지 않습니다. 위키의 근거가 지난 커밋을 가리킵니다.

   ```sh
   git clone https://github.com/ko-itbuddy/anchorwiki-examples
   cd anchorwiki-examples
   ```

3. 묻습니다.

   ```sh
   gye answer --kb shop/kb "환불 가능 기간은 어디서 검사해?"
   gye answer --kb town-library/kb "책은 며칠 동안 빌릴 수 있어?"
   ```

답의 「근거 명세표」에 파일과 줄(`refunds.py:12-14`), 그 파일을 읽은 커밋이 나옵니다. `[heuristic:미확인]`은 아직 사람이 확인하지 않은 사실입니다.

`gye` 없이 Gungye Wiki를 git으로 받았다면 그 폴더에서 `uv run scripts/answer.py --kb <이 저장소의 shop/kb 전체 경로> "질문"`으로 묻습니다.

## 라이선스

Gungye Wiki와 같은 [Elastic License 2.0](LICENSE)입니다. 공개된 코드를 볼 수 있는(source available) 라이선스이며 오픈 소스 라이선스는 아닙니다.

이 저장소는 Gungye Wiki의 `examples/`에서 프로그램이 만듭니다. 여기서 고치지 말고 Gungye Wiki에 이슈나 PR을 올려 주세요.
