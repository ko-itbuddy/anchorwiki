# 서비스 아키텍처 개요
unit_id: confluence-1001-arch
unit_kind: page
version: v3
connector: confluence
origin_url: https://docs.example.com/wiki/spaces/ARCH/pages/1001
page_id: 1001
keywords: 아키텍처, 설계, 배포

## 개요
코어 계층은 도메인과 포트만 유지하고 외부 저장소와 커넥터는 어댑터로 교체한다.

## 결정 및 규칙
- 도메인/애플리케이션은 `PURE_STDLIB`만 import한다.
- 외부 바이너리 이미지는 저장소 밖 `0700`/`0600` 캐시에 보관한다.

## 연관 코드·화면
- 원본 링크: https://docs.example.com/wiki/spaces/ARCH/pages/1001
- `gungye_wiki/ports/protocols.py`
