# Profile·Memory Agent 평가 문서

V0~V6 개발 과정의 성능 개선 보고서와 평가 증빙을 모은 문서 영역이다. 수치는 각 버전의 기존 평가 결과를 그대로 인용하며, 서로 다른 데이터셋·측정 계층의 결과를 하나의 누적 KPI로 합산하지 않는다.

## 버전별 개발 요약

| 버전 | 개발 목적 | 주요 성과 | 상세 보고서 | 증빙 |
|---|---|---|---|---|
| V0 | 골든셋·Fixture·Live·PostgreSQL 평가 체계 정비 | 평가 기준과 회귀·통합 검증 범위 정리 | [V0 평가 체계 검토](reports/V0_evaluation_review.md) | 보고서 내 평가 결과 및 재현 절차 |
| V1 | Fallback LLM 호출 최적화 | Fixture Fallback 호출 19→17회, Critical Check 443개 동일 | [V1 Fallback 최적화](reports/V1_fallback_optimization.md) | [v1 증빙](evidence/v1/) |
| V2 | 자연어 추출·문맥·근거 검증 개선 | 개발용 Rule F1 50.00%→90.14%, Usable F1 48.28%→100% | [V2 추출 정확도](reports/V2_extraction_accuracy.md) | [v2 증빙](evidence/v2/) |
| V3 | 독립 근거 검증 아키텍처 도입 | 신규 독립 Live Usable F1 55.17%→72.73%, 근거 검증률 44.44%→63.89% | [V3 근거 검증](reports/V3_evidence_verification.md) | [v3 증빙](evidence/v3/) |
| V4 | Fallback·Classification LLM 호출 및 토큰 최적화 | 효율 진단 12문항에서 LLM 호출 19→7회, 토큰 30,459→11,229 | [V4 LLM 최적화](reports/V4_llm_optimization.md) | [v4 증빙](evidence/v4/) |
| V5 | 요청 단위 Profile DB 조회 재사용 | 대표 Mock 중복 조회 2→1회, 실패 조회 캐싱 방지 | [V5 DB 최적화](reports/V5_db_optimization.md) | [v5 증빙](evidence/v5/) |
| V6 | Memory 동일 조건 중복 검색 제거 | 동일 조건 Mock 검색 2→1회, 관련 테스트 123→124 통과 | [V6 Memory 최적화](reports/V6_memory_optimization.md) | [v6 증빙](evidence/v6/) |

## 최종 문서

- [V0~V6 최종 종합 보고서](FINAL_REPORT.md)
- [전체 평가 문서 색인](../README.md)

## 증빙 보존 원칙

- `evidence/v1`~`evidence/v6`의 원본 평가 집계, 실행 가이드, PR 초안 및 매니페스트를 보존한다.
- V4의 별도 실행 가이드(`APPLY_AND_LIVE.md`), Offline 결과(`offline_comparison.json`), 초기 보고서(`REPORT.md`)는 [v4 증빙](evidence/v4/)에 통합했다.
- 실제 Live API·DB 호출이나 추가 평가는 이 정리 작업에서 수행하지 않았다.
