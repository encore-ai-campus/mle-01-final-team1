# 문서 안내

기능별로 정리했다. 현재 동작은 **아키텍처 → 노드 권한과 전달 계약**을 먼저 보고, 세부는 각 기능 문서를 본다. 문서와 코드가 다르면 코드와 테스트가 기준이다.

## 아키텍처

| 문서 | 내용 |
|---|---|
| [노드 권한과 전달 계약 (현행)](architecture/노드_권한과_전달_계약.md) | 그래프 흐름, 노드별 권한, 검색·검수·예산·응답 상태 계약 |
| [멀티에이전트 설계안](architecture/멀티에이전트_설계안.md) | 전체 구성과 설계 배경 |
| [State 설계안](architecture/State_설계안.md) · [v4.1](architecture/State_설계안_v4.1.md) | MainState 키와 실행 계획 구조 |
| [LangGraph 노드 개발 안내](architecture/LangGraph_노드_개발안내.md) | Evidence·Reflection·Final Advice 노드 계약 |
| [LangGraph · Langfuse 개발 안내](architecture/LangGraph_Langfuse_개발안내.md) | 실행 진입점, 관측, 환경변수 |

## 에이전트

| 기능 | 문서 |
|---|---|
| Supervisor | [개발 및 연동 가이드](agents/supervisor/Supervisor_Developer_Guide.md) |
| 검색 (상품·정책) | [검색 Agent 설계안](agents/search/Search_Agents_설계안.md) · [금융상품](agents/search/Financial_Product_Agent_설계안.md) · [정책](agents/search/Policy_Agent_설계안.md) · [검색 안정화](agents/search/search_agent_stability.md) |
| Fund (계산) | [Fund Agent 설계안](agents/fund/Fund_Agent_설계안.md) |
| 최종 답변 | [Final Advice Agent 설계안](agents/final_advice/Final_Advice_Agent_설계안.md) · [대시보드 데이터 계약](agents/final_advice/dashboard_data_contract.md) |
| Profile | [Profile Agent 설계안](agents/profile/Profile_Agent_설계안.md) · [Profile State](agents/profile/Profile_State_설계안.md) · [변경 요청서](agents/profile/Profile_Agent_변경요청서.md) |
| Memory | [Memory 설계안](agents/memory/Memory_설계안.md) |

검수(Evidence·Reflection)는 [LangGraph 노드 개발 안내](architecture/LangGraph_노드_개발안내.md)의 3·4절과 [전달 계약](architecture/노드_권한과_전달_계약.md)의 3.3절에 있다.

## API · 화면

| 문서 | 내용 |
|---|---|
| [상담 API 실행 정책](api/상담_API_실행정책_v34.md) | 상담 API와 그래프 연동, 예산 |
| [상담 결과 UI · 관심 상품](api/consultation_ui_saved_items_2026-12-03.md) | 결과 카드, 저장 항목 |

## 데이터

| 문서 | 내용 |
|---|---|
| [Neo4j 적재 및 검증](neo4j/ingestion-and-validation.md) | 스키마·적재·임베딩 순서와 검증 결과(`neo4j/` 폴더) |
| [공용 DB 운영 가이드](data/Supabase%20공용%20DB%20운영%20가이드.md) | PostgreSQL 연결과 운영 |
| [검색 조건 판정 현황](data/catalog_condition_status_2026-12-03.md) · [Neo4j 추가 검증 요청](data/neo4j_expansion_request.md) | 카탈로그 조건 판정 |
| [골든셋 후보 계약](data/golden_candidate_contract.md) · [판정 기준](data/golden_candidate_rules.md) · [시험 보고서](data/golden_candidate_trial_report.md) · [v2](data/golden_candidate_trial_v2_report.md) | GraphRAG 평가 데이터 |
| [Chunk ID 안정성](data/chunk_id_stability_report.md) | 청크 ID 점검 |

## 개발

| 문서 | 내용 |
|---|---|
| [테스트와 CI](development/테스트_및_CI.md) | 테스트 위치, 외부 서비스 테스트 처리, 정적 분석, CI |
| [개발 평가](development/development_evaluation.md) | 실제 모델 호출 상담 검증과 골드셋 |

## 변경 이력

`history/`에는 버전별 변경 기록(Supervisor v30~v34, 상담 v35~v37, 안정화 Phase 1~3, Final-A~C, 구현 계획)이 있다. 현재 계약은 위 문서에 반영되어 있으며, 이력 문서는 결정 배경을 확인할 때 본다. 응답의 `partial` 판정 규칙(`objective_coverage`)은 [Phase 3](history/consultation_stabilization_phase3.md)에서 정의했다.
