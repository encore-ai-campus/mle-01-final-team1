# 문서 안내

기능별로 정리했다. 폴더는 `architecture/`(그래프·API), `agents/`(에이전트별 문서를 한 폴더에), `data/`, `neo4j/`, `development/`, `history/` 한 단계만 둔다. 현재 동작은 **아키텍처 → 노드 권한과 전달 계약**을 먼저 보고, 세부는 각 기능 문서를 본다. 문서와 코드가 다르면 코드와 테스트가 기준이다.

## 코드 구조 (`backend/agent/`)

| 폴더 | 역할 |
|---|---|
| `graph/` | 최상위 LangGraph 조립(`workflow`), 작업 DAG 제어·라우팅(`control`), MainState(`state`), 실행 진입점(`runtime`), 실행 예산(`execution_policy`), 관측(`observability`), 개발용 실행기(`cli`: `python -m agent.graph.cli`) |
| `contracts/` | 노드 간 데이터 계약: 전문 Agent 입출력(`agent_io`), 검색 명령(`search_spec`), 검색기 v2(`retrieval`) |
| `consultation/` | 요청 단위 상담 입력: 금액·기간 해석(`amounts`), 상담 입력(`context`), 독립 작업 범위(`scope`), 업무별 분리 입력(`template_inputs`), 추가 질문(`clarification`), 항목 이름·선택지(`field_labels`), 분기별 답변 연결(`branch_answers`), 입력 충족(`requirements`), 복구(`recovery`), 진술 계약(`reported_contracts`), 검색 재사용(`resume_search`) |
| `candidates/` | 후보별 분석 작업 생성(`fanout`), 말단 Fund 결과 보존·추가 질문(`partial_fund`), 검증 후보 전달 진단(`delivery`) |
| `supervisor/` | 계획 수립과 Profile·Memory 도구 |
| `node_agents/` | 전문 Agent: `search/`(공용 검색 엔진), `financial_product_agent/`, `policy_agent/`, `fund_agent/`, `reflection_agent/`, `final_advice_agent/` |
| `nodes/` | 그래프 일반 노드: 입력·출력 가드, Evidence, 컨텍스트 로더, 렌더러·대시보드·화면 표현 |
| `profile/`, `memory/` | 프로필 조회·변경 승인, 상담 기억 |
| `dev_evaluation/` | 개발용 상담 평가 기록(`APP_ENV=development`일 때만 기록, API·검색 엔진이 사용) |

## 아키텍처

| 문서 | 내용 |
|---|---|
| [노드 권한과 전달 계약 (현행)](architecture/노드_권한과_전달_계약.md) | 그래프 흐름, 노드별 권한, 검색·검수·예산·응답 상태 계약, 프런트엔드 연동 |
| [멀티에이전트 설계안](architecture/멀티에이전트_설계안.md) | 전체 구성과 설계 배경 |
| [State 설계안](architecture/State_설계안.md) · [v4.1](architecture/State_설계안_v4.1.md) | MainState 키와 실행 계획 구조 |
| [LangGraph 노드 개발 안내](architecture/LangGraph_노드_개발안내.md) | Evidence·Reflection·Final Advice 노드 계약 |
| [LangGraph · Langfuse 개발 안내](architecture/LangGraph_Langfuse_개발안내.md) | 실행 진입점, 관측, 환경변수 |
| [상담 API 실행 정책](architecture/상담_API_실행정책_v34.md) | 상담 API와 그래프 연동, 예산 (프런트엔드 연동 현행은 전달 계약 5절) |
| [상담 결과 UI · 관심 상품](architecture/consultation_ui_saved_items_2026-12-03.md) | 결과 카드, 저장 항목 |

## 에이전트

| 기능 | 문서 |
|---|---|
| Supervisor | [설계 및 실행 명세](agents/SUPERVISOR.md) |
| 검색 (상품·정책) | [검색 Agent 설계안](agents/Search_Agents_설계안.md) · [금융상품](agents/Financial_Product_Agent_설계안.md) · [정책](agents/Policy_Agent_설계안.md) · [검색 안정화](agents/search_agent_stability.md) |
| Fund (계산) | [Fund Agent 설계 및 개발 명세](agents/Fund_Agent.md) |
| 최종 답변 | [Final Advice Agent 설계 및 개발 명세](agents/Final_Advice_Agent.md) · [대시보드 데이터 계약](agents/dashboard_data_contract.md) |
| Profile · Memory | [통합 설계 및 개발 계획서](agents/Profile-Memory%20통합%20설계%20및%20개발%20계획서.md) |

검수(Evidence·Reflection)는 [LangGraph 노드 개발 안내](architecture/LangGraph_노드_개발안내.md)의 3·4절과 [전달 계약](architecture/노드_권한과_전달_계약.md)의 3.3절에 있다.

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
| [통합 성능 검증 보고서](통합_성능검증_보고서.md) | 통합 시스템 성공률·지연·비용·오류율, 검색·RAG 품질, Agent별 성과, 안전·모델, 한계와 남은 일. 이전 판의 검증 항목 ①~⑭는 부록 |
| [Supervisor·Profile 연동 개선 보고서](test_and_fix/261223_Supervisor·Profile_연동_개선보고서.md) | 계약 등록 오류, 상담 값 추출 누락, 적금·예금 입력 분리의 원인과 검증. 차수별 성능 개선 보고서는 `test_and_fix/`에 있다 |
| [시나리오 병렬 실행 전달 개선 보고서](test_and_fix/261228_시나리오_병렬실행_전달_개선보고서.md) | 추가 질문 후 재개, 분기별 입력 전달, 결과의 전략·상품 귀속 문제의 원인과 검증 |

## 변경 이력

`history/`에는 버전별 변경 기록(Supervisor v30~v34, 상담 v35~v37, 안정화 Phase 1~3, Final-A~C, 구현 계획)이 있다. 현재 계약은 위 문서에 반영되어 있으며, 이력 문서는 결정 배경을 확인할 때 본다. 응답의 `partial` 판정 규칙(`objective_coverage`)은 [Phase 3](history/consultation_stabilization_phase3.md)에서 정의했다.
