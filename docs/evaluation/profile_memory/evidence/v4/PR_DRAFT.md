# PR draft

## Title

profile: reduce redundant fallback and classification calls

## Description

Profile Agent가 이미 규칙 기반으로 완전히 확인한 단순 명시 진술을 다시 LLM에 보내던 경로를 줄이고, 요청 단위 후보 중복 분류와 payload 반복을 제거했다.

- 안전한 단일 진술만 Fallback/Classification 생략
- 복합·부정·정정·가상·미해결 후보는 기존 LLM 경로 유지
- field/raw type/value/quote/scope 차이 보존
- allowed_fields, evidence validation, allow_save 계약 유지
- 집중 테스트 355개 통과
- 기존 Fixture critical check 443개 동일
- 근거 주입 false acceptance 0/24, 금지 저장 0건
- 효율 진단 Live 전체 호출 19→7, 토큰 30,459→11,229
- 고정 40문항 Usable F1 72.73% 유지

고정 40문항의 Usable FP 1건은 기존 근사 나이 오류와 동일하며 V4 신규 경로의 중대한 안전성 오류로 확인되지 않았다. 효율 진단 p95 latency는 증가했으므로 전체 트래픽의 30% 절감이나 latency 20% 개선은 주장하지 않는다.

