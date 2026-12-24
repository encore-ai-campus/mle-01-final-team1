# 검증 현황과 근거 모음

Agent·엔진 검증 항목 ①~⑭에 대해, 무엇으로 검증했고 결과와 근거가 어디 있는지 모은 문서다. 결과 파일을 옮기지 않고 기존 보고서와 테스트에 링크만 건다.

- 기준 커밋: `a611c6d` (2026-12-23 main)
- 이 커밋에서 백엔드 전체 테스트 5,861개 통과, 6개 건너뜀 (`cd backend && uv run pytest`)
- E2E 상담 2차는 `70f288c`, 3차는 `78d7cfc` (Supervisor 개선 #187 반영), 4차는 `5229bc8` (#190·#191 반영), 5차는 `036900f` (검색 수정 #192 반영) 기준이다 (4절).
- 상태 표기: **완료**는 근거 있음, **일부**는 근거가 있지만 빠진 범위가 있음, **예정**은 근거 없음
- 대부분의 Agent 평가는 골든셋이 검수 대기(`review_required`) 상태에서 낸 **진단 지표**다. 공식 승인 점수가 아니라는 점을 각 보고서가 밝히고 있다.

## 1. 평가 지표 정의

| 대상 | 지표 | 통과 기준 | 정의 위치 |
|---|---|---|---|
| E2E 상담 (Q1~Q9) | 사례별 7항목 × 0~2점 = 14점, 치명 오류 여부 | 11점 이상이고 치명 오류 없음 (팀 확정 전 제안값) | [e2e_golden_v2.md](evaluation/e2e_golden_v2.md) |
| 검색 (상품·정책) | 문항 통과 수, 평균 점수. 보조로 precision@3, nDCG@3, MRR@3, 조건 충족률 | 필수 검사 전부 통과, 80점 이상, 치명 검사(제외 대상 포함, '확인 필요'를 '가능'으로 판정) 실패 없음 | [검색 4차 보고서 2.1절](<test_and_fix/261222_검색에이전트_성능개선보고서(4차).md>), [search_eval.py](../backend/agent_test/common/search_eval.py) |
| Supervisor | 최종 템플릿 적용 정확도, 시나리오 선택 정확도, 진단 통과율 | 진단 지표 | [Supervisor 보고서 II 2.3절](<test_and_fix/261218_Supervisor_성능개선보고서2(5~7).md>) |
| Supervisor 선택 모델 (sLLM) | Exact Match, 복수 ID 완전 일치, 계약 유효율 | 독립 평가셋 128문항 | [03_Final_Model_Comparison.md](tuning_report/03_Final_Model_Comparison.md) |
| Profile·Memory | 공식·진단 통과율, LLM 호출 수, 토큰, Latency. V2부터 추출 Precision·Recall·F1, 근거 검증률 | 진단 지표 | [V1 Fallback 최적화](evaluation/profile_memory/reports/V1_fallback_optimization.md), [V2 지표 정의](../backend/agent_test/profile_accuracy_v2/docs/METRICS.md) |
| Fund | 문항 통과 수 (30문항 × 3회) | 평가기 검사 전부 통과 | [Fund 보고서](test_and_fix/261218_Fund_Agent_개선평가보고서.md) |
| Final Advice | 답변 생성률, 중요 오류, 수치 정확성, 종합 품질 | 진단 지표 | [Final Advice 3차 보고서 2절](<test_and_fix/261223_Final_Advice_성능개선보고서_3(1~5).md>) |
| Reflection | 통과율, 정밀도·재현율·F1, State 안전성 위반 | 진단 지표 | [Reflection 보고서](<test_and_fix/261222_Reflection_Agent_성능개선보고서(1~4).md>) |
| RAG 품질 | RAGAS 지표 (측정 전) | 미정 | [ragas/README.md](../data/evaluation/ragas/README.md) |
| 운영 | Task Success Rate (사람 채점 통과율), p50·p95 Latency, Error Rate, 상담당 LLM 호출 수. Agent별 실행 시간과 비용 금액은 분석 전 | 미정 | 4절, [langfuse_consultation_trace.md](development/langfuse_consultation_trace.md) |

## 2. 항목별 현황

### 1) Agent 및 엔진 상세 검증

| 항목 | 검증 방법 | 결과 | 근거 | 상태 |
|---|---|---|---|---|
| ① GraphRAG 통합 엔진 | Neo4j CQ 질의 검증, Vector 연계 PoC, E2E 상담 1차 실행 | CQ 질의 기대 답과 Evidence 일치. PoC 2건 Evidence 검수·Output Guard 통과. E2E는 ⑫ 참고 | [cq-evidence.md](neo4j/cq-evidence.md), [graphrag-poc.md](neo4j/graphrag-poc.md), [vector-index.md](neo4j/vector-index.md) | 일부 |
| ② Agent 입출력 검증 | 노드 간 전달 계약 문서, 계약 테스트 | 계약 테스트 58개 통과 (`test_profile_contract_validation`, `test_retrieval_contract_phase2`, `test_frontend_api_contract`, `test_dashboard_data_contract`) | [노드_권한과_전달_계약.md](architecture/노드_권한과_전달_계약.md), [backend/tests/](../backend/tests/) | 일부 |
| ③ 상태전이 검증 | LangGraph 워크플로·분기·Reflection 연결 테스트, Graph E2E 구조 검사기 | 워크플로 테스트 110개 통과 (`test_consultation_workflow`, `test_workflow_control`, `test_workflow_input`, `test_workflow_integration`, `test_prepared_template_routes`, `test_reflection_langgraph_integration`) | [State_설계안_v4.1.md](architecture/State_설계안_v4.1.md), [graph_checks.py](../backend/agent_test/e2e/graph_checks.py) | 일부 |
| ④ Supervisor | 템플릿 선택 골든셋 1~7차 | 최종 템플릿 적용 정확도 96.67% → 98.36% (4차 → 7차). 7차 시나리오 선택 정확도 100% (측정 대상 61건) | [Supervisor 보고서 I](<test_and_fix/261217_Supervisor_성능개선보고서(1~4).md>), [보고서 II](<test_and_fix/261218_Supervisor_성능개선보고서2(5~7).md>), [Supervisor·Profile 연동 개선](<test_and_fix/261223_Supervisor·Profile_연동_개선보고서.md>) | 완료 |
| ⑤ Profile·Memory | 골든셋 Fixture·Live, PostgreSQL 통합 평가, 성능 개선 V0·V1 비교 | 공식 통과율 88.89%, 진단 통과율 98.04%, PostgreSQL 통합 65/65. V1에서 LLM 호출 7.58%, 토큰 7.97% 감소. V2~V6는 아래 표 참고 (모두 draft 진단, 공식 KPI 아님). 채팅으로 보유 계약 등록 → 승인 → 유지·해지·교체 비교를 로컬 서비스 화면에서 확인 (#174, #177) | [V0 평가 체계 검토](evaluation/profile_memory/reports/V0_evaluation_review.md), [V1 Fallback 최적화](evaluation/profile_memory/reports/V1_fallback_optimization.md), V2~V6 보고서 ([V2](evaluation/profile_memory/reports/V2_extraction_accuracy.md) · [V3](evaluation/profile_memory/reports/V3_evidence_verification.md) · [V4](evaluation/profile_memory/reports/V4_llm_optimization.md) · [V5](evaluation/profile_memory/reports/V5_db_optimization.md) · [V6](evaluation/profile_memory/reports/V6_memory_optimization.md)), [Supervisor·Profile 연동 개선](<test_and_fix/261223_Supervisor·Profile_연동_개선보고서.md>) | 일부 |
| ⑥ Product·Policy | 검색 골든셋 (상품 50, 정책 35) 차수별 3회 평균 | 3절 참고 | [검색 보고서 1차](<test_and_fix/261217_검색에이전트_성능개선보고서(1차).md>) · [2차](<test_and_fix/261218_검색에이전트_성능개선보고서(2차).md>) · [3차](<test_and_fix/261221_검색에이전트_성능개선보고서(3차).md>) · [4차](<test_and_fix/261222_검색에이전트_성능개선보고서(4차).md>) | 완료 |
| ⑦ Fund | 계산 골든셋 30문항 × 3회 | 90건 중 89건 통과 (98.9%) | [Fund 보고서](test_and_fix/261218_Fund_Agent_개선평가보고서.md) | 완료 |
| ⑧ Final Advice | 답변 골든셋 3-1~3-5차 | 3-5차 답변 생성률 100% (64/64), 중요 오류 0건, 수치 정확성 100% (39/39), 종합 품질 90.16점. 가독성 60.48점은 목표 미달 | [Final Advice 보고서 1차](<test_and_fix/261218_Final_Advice_성능개선보고서(1~8).md>) · [2차](<test_and_fix/261218_Final_Advice_성능개선보고서_2(1~5).md>) · [3차](<test_and_fix/261223_Final_Advice_성능개선보고서_3(1~5).md>) | 완료 |
| (참고) Reflection | 검수 골든셋 1~4차 Live·Fixture | 4차 Live 33/33 통과, F1 100%, State 안전성 위반 0건 | [Reflection 보고서](<test_and_fix/261222_Reflection_Agent_성능개선보고서(1~4).md>) | 완료 |

⑤ Profile·Memory V2~V6 (#179, #184, #185, #186, #188):

| 버전 | 개선 내용 | 주요 결과 |
|---|---|---|
| V2 | 추출 지원 범위 확대 (한글 수사 나이, 구직 상태, 거주지, 가구원 수 등) | 개발용 Live Usable F1 48.28% → 100%. 독립 세트(v2)는 17.39% → 25.00%로 일반화 제한적 |
| V3 | 규칙으로 증명하지 못한 LLM 후보에 독립 근거 검증 경로 추가 (상담에만 활용, 자동 저장 범위는 유지) | 새 독립 세트(v3, 40문항) Usable F1 55.17% → 72.73%, 근거 검증률 44.44% → 63.89%. 목표(F1·검증률 80%)에는 미달 |
| V4 | Fallback·분류 LLM 호출 생략 조건 최적화 | 정확도 유지 (고정 40문항 Usable F1 72.73%). 전체 LLM 호출 94 → 79회, 토큰 16.65% 감소 |
| V5 | 같은 요청 안에서 Profile DB 재조회를 요청 단위 세션으로 통합 | 관련 테스트 114개, 신규 6개 통과. 모의 저장소에서 중복 조회 제거 확인. 실제 SQL 수와 DB 지연 시간은 측정하지 않음 |
| V6 | 같은 요청 안에서 목적 문구만 다른 동일 Memory 검색을 한 번만 실행 | 관련 테스트 124개 통과. 모의 환경에서 동일 검색 2회 → 1회. 실제 SQL·임베딩 호출 수와 Memory 검색 정확도는 측정하지 않음 |

- V2와 V3의 독립 세트는 서로 다른 세트라 수치를 이어서 비교하지 않는다.
- 금지된 가짜 저장은 V2~V4 평가 범위에서 0건이다. 근사 나이를 확정값으로 활용한 기존 오류 1건(Usable FP)은 V3·V4 모두 남아 있다.

### 2) 예외 처리 및 장애 복구

| 항목 | 검증 방법 | 결과 | 근거 | 상태 |
|---|---|---|---|---|
| ⑨ 예외 처리 | 일시 오류 재시도, 실패 인계, 상담 복구, 실행 예산 테스트 | 66개 통과 (`test_transport_retry_policy`, `test_fixed_retry_handoff`, `test_consultation_recovery_phase1`, `test_guardrail_budget_hooks`) | [transport_retry.py](../backend/agent/graph/transport_retry.py), [상담_API_실행정책_v34.md](architecture/상담_API_실행정책_v34.md) | 일부 |
| ⑩ 장애 복구 | Reflection 수정 요청, 재계획 1회, 답변 수정 1회, 안전 대체 답변 테스트 | 66개 통과 (`test_reflection_repair`, `test_reflection_repair_langgraph`, `test_replan_budget`) | 같은 위치 | 일부 |

⑨⑩의 알려진 한계:
- LLM 호출 7곳은 공통 재시도(`run_transport`)를 거치지 않는다: Supervisor router, info_catalog, adaptive_decision, clarification, reflection reviewer, memory_embedding, local_selection.
- 단계마다 수정 횟수가 다르다. Supervisor는 실패하면 상담이 멈추지만 다른 단계는 대체 경로로 넘어간다.
- 이 불일치를 정리한 문서와 수정 후 테스트 결과는 아직 없다.

### 3) 파인튜닝, 평가 및 모니터링

| 항목 | 검증 방법 | 결과 | 근거 | 상태 |
|---|---|---|---|---|
| ⑪ sLLM 파인튜닝 | Qwen3-8B LoRA v1·v2와 OpenAI를 독립 평가셋 128문항으로 비교 | Exact Match: v1 80.47%, v2 93.75%, OpenAI 99.22% | [01](tuning_report/01_Model_and_Training_Method_Comparison.md) · [02](tuning_report/02_LoRA_V1_V2_Training_Process.md) · [03](tuning_report/03_Final_Model_Comparison.md) | 완료 |
| ⑫ Golden Set E2E | E2E v2 9문항을 API로 실행하고 사람이 채점 | 1차 (`20261222T065048Z`): 통과 2, 실패 3, 실행 실패 4 (Q6~Q9). 2차 (`20261224T023214Z`): 통과 1, 실패 4, 실행 실패 4. 3차 (`20261224T060304Z`): 통과 2, 실패 3, 실행 실패 4. 4차 (`20261224T070615Z`): 통과 1, 실패 4, 실행 실패 4. 5차 (`20261224T071657Z`): 통과 1, 실패 4, 실행 실패 4. 4절 참고 | [e2e_golden_v2.md](evaluation/e2e_golden_v2.md), [1차](../backend/data/evaluation/results/20261222T065048Z/) · [2차](../backend/data/evaluation/results/20261224T023214Z/) · [3차](../backend/data/evaluation/results/20261224T060304Z/) · [4차](../backend/data/evaluation/results/20261224T070615Z/) · [5차](../backend/data/evaluation/results/20261224T071657Z/) 결과 | 일부 |
| ⑫ Graph E2E | LangGraph를 직접 실행하는 핵심 기능 16문항, 자동 채점 | 1~7차: 1차 진단 통과 8/16, 수정 후 Live 재확인 5문항 15/15회. 취약점 개선(#187): 같은 기능을 다른 문장으로 묻는 변형셋 A~E를 추가해 수정 전 변형 A 6/18 → 최종 원본·변형 87문항 × 3회 중 259/261회 통과. 변형 정답은 검수 전(`review_required`) | [E2E 성능개선 보고서 1~7차](test_and_fix/261224_E2E_성능개선보고서_1-7차.md), [E2E 취약점 개선 보고서](test_and_fix/261224_E2E_취약점_개선보고서.md), [agent_test/e2e/](../backend/agent_test/e2e/) | 일부 |
| ⑫ RAGAS | 검색 골든셋에서 고른 30건 (상품 15, 정책 15) 데이터셋 | 데이터셋 완성. 점수는 측정 전 | [ragas/README.md](../data/evaluation/ragas/README.md) | 일부 |
| ⑬ Langfuse 분석 | 상담 단계별 추적 연결, E2E 실행 결과로 상담 단위 운영 지표 산출 | 상담 단위 성공률·Latency·오류율·LLM 호출 수는 4절에 있음. Agent별 실행 시간 분해와 비용 금액 분석은 없음 (토큰 사용량이 추적에 기록되지 않음). 일부 보고서에 단계별 Latency·토큰 수치가 있음 (Profile V1, Reflection, Supervisor 보고서 II) | [langfuse_consultation_trace.md](development/langfuse_consultation_trace.md) | 일부 |

### 4) 배포 안정성

| 항목 | 검증 방법 | 결과 | 근거 | 상태 |
|---|---|---|---|---|
| ⑭ 배포 환경 | main 병합 시 CI 후 자동 배포 (EC2, Vercel), 배포 서버 상태 확인 | 2026-12-23 수동 확인: `/api/health` 정상, 인증이 필요한 API는 401 응답, 프론트엔드 화면 동작 확인. 배포 서버에서 핵심 상담 시나리오를 돌린 기록은 없음 | [infra/aws/README.md](../infra/aws/README.md), [ci.yml](../.github/workflows/ci.yml) | 일부 |

### 5) 이번 주 제출물

| 제출물 | 위치 | 상태 |
|---|---|---|
| GraphRAG + Multi-Agent 통합 엔진 코드 | 저장소 main (제출 시 태그로 고정) | 제출 시점에 태그 |
| 가드레일 점검표 | [guardrails/checklist.md](../guardrails/checklist.md), [evaluation.md](../guardrails/evaluation.md) | 점검 21개 확인, 5개는 운영 적용 전. 표현 변형 미탐지 등 알려진 한계 명시 (#182) |
| RAGAS 평가 데이터셋 | [data/evaluation/ragas/](../data/evaluation/ragas/) | 완성 |

## 3. 검색 에이전트 개선 전후 (⑥)

공식 지표는 문항 통과 수와 평균 점수다. 골든셋, 채점 설정, DB 스냅샷을 고정하고 차수마다 3회 실행한 평균이다.

| 지표 | 베이스라인 (`408c97c`) | 4차 최종 (`33bc76b`) |
|---|---:|---:|
| 상품 통과 | 16.3 / 50 | 38.7 / 50 |
| 상품 평균 점수 | 71.3 | 91.8 |
| 정책 통과 | 9.0 / 35 | 26.7 / 35 |
| 정책 평균 점수 | 69.3 | 89.1 |

자격 판정은 치명 검사로 점수에 들어간다. 제외 대상을 후보에 넣거나 '확인 필요'를 '가능'으로 판정하면 그 문항은 실패한다. 문항별 개선 사례는 4차 보고서 3.2절에 있다.

보조 지표 (상품, 3회 평균, `n`은 지표가 계산된 문항 수):

| 지표 | 베이스라인 | 4차 최종 |
|---|---:|---:|
| precision@3 | 0.53 (n=47) | 0.99 (n=42) |
| MRR@3 | 0.58 (n=47) | 0.99 (n=42) |
| nDCG@3 | 0.48 (n=42) | 0.85 (n=42) |
| 조건 충족률 | 0.85 (n=31~34) | 1.00 (n=41~42) |

- 보조 지표는 정답 목록이 완전한 문항에서만 계산되므로 문항 수가 차수마다 다르다. 참고용으로만 쓴다.
- MRR@3은 평가기가 직접 내지 않아 각 문항 `results.json`의 정답 ID와 후보 순위로 다시 계산했다 (상위 3개 안에 첫 정답이 나온 순위의 역수, 없으면 0). 같은 방식으로 다시 계산한 precision@3이 평가기 값과 일치했다. 4차를 베이스라인과 같은 47문항 기준으로 계산하면 0.89다.
- recall@3은 정답 후보가 3개를 넘는 문항이 많아 낮게 나오므로 싣지 않았다.
- 정책은 보조 지표가 계산된 문항이 1~5개뿐이라 싣지 않았다. 참고로 정책 29문항 기준 MRR@3은 0.31 → 0.63이다.
- 원본: [backend/agent_test/reports/](../backend/agent_test/reports/)의 `baseline_20261217`, `search_fix4_20261222` 폴더 `summary.json`

## 4. E2E 상담 1~5차와 운영 지표 (⑫, ⑬)

로그인부터 `/api/chat`, 전체 그래프, 가드레일까지 실제 API로 9문항을 실행하고 최종 답변을 사람이 채점했다. 모든 차수에 같은 골든셋(v2)과 같은 채점 규칙을 썼다. 채점 기준과 규칙은 [e2e_golden_v2.md](evaluation/e2e_golden_v2.md)에 있다.

| 차수 | 결과 폴더 | 기준 코드 |
|---|---|---|
| 1차 | `20261222T065048Z` | 2026-12-22 main |
| 2차 | `20261224T023214Z` | `70f288c` |
| 3차 | `20261224T060304Z` | `78d7cfc` (Supervisor·상담 취약점 개선 #187 반영) |
| 4차 | `20261224T070615Z` | `5229bc8` (적금 기간 처리 #190, 계산 설명 정리 #191 반영) |
| 5차 | `20261224T071657Z` | `036900f` (복수 검색 실행·지역·적금 조건 처리 #192 반영) |

### 4.1 문항별 결과

| 문항 | 시나리오 | 1차 | 2차 | 3차 | 4차 | 5차 | 5차 상태 |
|---|---|---:|---:|---:|---:|---:|---|
| Q1 | 적금 추천 (추가 질문 후 계산) | 8 | 8 | 3 | 8 | 8 | partial |
| Q2 | 예금 추천, 비상금 분리 | **13** | **13** | **13** | **13** | **13** | completed |
| Q3 | 전세자금대출 | 4 | 3 | 2 | 3 | 2 | partial |
| Q4 | 지역 청년정책 (응시료 지원) | 4 | 4 | 1 | 1 | 4 | partial |
| Q5 | 적금 + 청년정책 함께 추천 | **11** | 10 | **11** | 6 | 9 | partial |
| Q6 | Q5 이어서, 이자·지원금 오해 정정 | 0 | 0 | 0 | 0 | 0 | failed |
| Q7 | 목표 2개 동시 저축 계획 | 0 | 0 | 0 | 0 | 0 | failed |
| Q8 | 기존 적금 유지 + 추가 가입 | 0 | 0 | 0 | 0 | 0 | 재질문 후 멈춤 |
| Q9 | 기존 적금 유지·해지 비교 | 0 | 0 | 0 | 0 | 0 | 재질문 후 멈춤 |
| **통과 / 점수 합** | | 2 / 40 | 1 / 38 | 2 / 30 | 1 / 31 | 1 / 36 | |

굵은 점수는 통과(11점 이상, 치명 오류 없음)다. 치명 오류는 모든 차수에서 0건이다.

### 4.2 운영 지표

| 지표 | 정의 | 1차 | 2차 | 3차 | 4차 | 5차 |
|---|---|---:|---:|---:|---:|---:|
| Task Success Rate | 사람 채점 통과 문항 / 9 | 22% (2/9) | 11% (1/9) | 22% (2/9) | 11% (1/9) | 11% (1/9) |
| 답변 생성률 | `completed`·`partial` 문항 / 9 | 56% (5/9) | 56% (5/9) | 56% (5/9) | 56% (5/9) | 56% (5/9) |
| Error Rate | `failed` 문항 / 9 | 22% (2/9) | 22% (2/9) | 22% (2/9) | 22% (2/9) | 22% (2/9) |
| 답변 없이 끝난 비율 | `failed`·재질문 후 멈춤 / 9 | 44% (4/9) | 44% (4/9) | 44% (4/9) | 44% (4/9) | 44% (4/9) |
| Latency p50 / p95 (답변 생성 문항) | 문항 전체 시간, 클라이언트 측정 | 51.4초 / 70.2초 | 55.5초 / 100.7초 | 43.7초 / 73.7초 | 45.9초 / 71.2초 | 56.3초 / 93.4초 |
| Latency p50 / p95 (서버 턴) | 턴별 그래프 실행 시간 (11턴) | 17.2초 / 57.5초 | 18.4초 / 84.2초 | 19.0초 / 57.4초 | 17.8초 / 54.9초 | 18.0초 / 75.8초 |
| 상담당 LLM 호출 수 | 평균 (최대) | 7.0 (13) | 6.9 (14) | 7.0 (13) | 7.1 (15) | 7.2 (13) |

- p95는 nearest-rank로 계산했다. 표본이 5~11개라 사실상 최댓값이며, 모든 차수에서 Q5(적금 + 정책)가 최댓값이다.
- 비용은 금액으로 내지 못했다. 상담 결과와 추적에 토큰 사용량이 기록되지 않아 LLM 호출 수로만 대신한다.

### 4.3 결과 분석

**1. 단일 목적 질문은 대체로 안정적이고, 복합·후속 시나리오는 Supervisor 단계에서 막힌다.** Q2는 세 차수 모두 13점이다. 실패한 4문항(Q6~Q9)은 모든 차수에서 Supervisor에서 멈췄고 검색·계산 Agent는 호출되지 않았다. 추적에서 확인한 원인은 다음과 같다.

| 문항 | 2차 원인 | 3차 원인 |
|---|---|---|
| Q6 | 의도 선택 모델이 돌려준 원문 위치(span)가 계약 검증에서 거절됨 (`STRUCTURED_SOURCE_SPAN`) | 의도 선택 결과가 불완전해 거절됨 (`DECISION_INCOMPLETE`) |
| Q7 | 템플릿은 골랐지만 질문 값을 템플릿에 연결하지 못함 (`LOCKED_SCOPED_NATIVE_BINDING_UNAVAILABLE`) | 같음 |
| Q8 | 질문에 있는 계약명·원금·기간·납입액을 추출하지 못하고 6개를 모두 다시 질문 | 현재 납입 원금 1개만 질문 (월 30만원 × 6개월로 계산 가능한 값) |
| Q9 | 같은 방식으로 6개를 모두 다시 질문 | 기납입 기간·비교 기간 2개만 질문 (질문에 "1년 동안 납입", "앞으로 1년 뒤"로 있음) |

원인 위치는 [structured_decision.py](../backend/agent/supervisor/engine/decision/structured_decision.py)(Q6), [locked_runtime.py](../backend/agent/supervisor/engine/execution/locked_runtime.py)(Q7), Supervisor 판단 단계(Q8·Q9)다. 4·5차는 3차와 같은 증상이다. Supervisor는 모델 출력 검증에 실패하면 대체 경로 없이 닫도록 설계돼 있다. 그래서 틀린 답 대신 답이 없는 결과가 나오고, 치명 오류는 0건이지만 성공률이 낮다.

**2. #187은 질문 이해를 개선했지만 후보 선택에서 새 문제가 생겼다.** 3차에서 Q5는 빠졌던 "우대조건 없음"과 원금 문장이 돌아와 통과했고, Q8·Q9는 다시 묻는 항목이 6개에서 1~2개로 줄었다. 반면 Q1·Q4는 떨어졌다.
- Q1 (8 → 3점): 상품 검색 조건이 2차의 "월 납입 한도 ≥ 50만원, 최소 가입금액 ≤ 50만원, 기간 24개월"에서 3차에는 "기간 24개월"만 남았다. 검색 범위가 넓어져 아동 전용·자유적립식 상품이 상위에 섞였고, 단비 정기적금(기본 5%)은 검색 5위에 있었지만 선정되지 않았다. 대신 기본금리 2~2.8% 상품 3개를 추천했다. 1·2차의 Q1 검색 5회는 결과 목록이 매번 같았으므로 단순 편차보다 #187에서 검색에 넘기는 입력이 달라졌을 가능성이 있다. 원인은 확인하지 않았다.
- Q4 (4 → 1점): #187에서 정책 선택 지침이 바뀌어 사용자 거주지와 다른 지역 정책을 고르지 않는다. 검색된 10건이 모두 다른 지역(화순군, 광주, 광양시) 정책이라 선정 0건이 됐다. 2차까지 제시한 광주 정책도 사실 틀린 답이었으므로 선택 기준은 맞는 방향이다. 근본 원인은 1차부터 정답인 영암군 정책이 검색 상위 10건에 들지 않는 것이다.
- Q3 (3 → 2점): 대출 금리 정보가 답변에서 빠졌다.

**2-1. 4차에서는 같은 질문의 검색 결과가 실행마다 달라지는 문제가 드러났다.**
- Q1 (3 → 8점): 상품 검색 조건에 "월 납입 한도 ≥ 50만원"이 다시 들어가 단비 정기적금이 첫 후보로 돌아왔다. 3차에서 빠졌던 조건이 4차에서 돌아온 것이라, 같은 질문에서도 검색 조건이 실행마다 달라진다.
- Q5 (11 → 6점): 3차에서 검색 3위였던 아산시 청년내일카드가 4차 정책 검색 10건에 들지 않았다. 10건은 서산시 정책, 청년 대출, 어업인 지원 등이었고, 답변은 "검증된 추천 후보를 확보하지 못했다"로 끝났다. 3·4차 사이 검색 코드 변경(#190)은 적금 기간 필터뿐이어서, 정책 검색 계획을 만드는 모델 출력이 실행마다 달라지는 것으로 보인다.
- Q4: 검색 10건에 영암군 결혼장려금은 들어왔지만 응시료 지원 정책은 없었다. 선정 0건은 3차와 같다.
- Q2: 3차에서 후보별로 같은 문장이 두 번씩 나오던 문제가 사라졌다(#191). 점수는 13점으로 같다.
- Q3 (2 → 3점): 소득·전세계약 조건·보증심사 확인 안내가 들어왔다. 금리 정보는 여전히 없다.

**2-2. 5차에서는 검색 수정(#192)으로 정책 검색이 회복됐다.**
- Q4 (1 → 4점): 3·4차의 "검증된 검색 결과가 없습니다" 대신 전국 단위 청년 국가기술자격 응시료 지원 사업을 제시했다. 이미 본 시험의 사후 환급 여부, 시험 종류·응시 시점·거주 확인을 안내한다. 정답인 영암군 11월 정책은 여전히 찾지 못한다.
- Q5 (6 → 9점): 4차에서 빠졌던 청년내일카드가 신청 링크와 함께 돌아왔다. 다만 최대 150만원 지원액과 단비 정기적금의 "우대조건 없음" 문장이 없고, 근속 8개월·월 280만원을 정책 기준과 대조하지 않아 통과(11점)에 못 미쳤다. 질문과 무관한 청년주택드림청약통장도 추가됐다.
- Q1: 단비 정기적금이 4·5차 연속 첫 후보로 유지됐다.
- Q2: 후보별 한 줄 정리로 반복 문장이 없어졌다. 점수는 다섯 차수 모두 13점이다.
- Q3 (3 → 2점): 후보가 2개로 줄고 소득·보증요건 확인 안내가 빠졌다.

**3. Graph E2E와 서비스 E2E는 보는 대상이 다르다.** Graph E2E는 호출된 Agent, 전달된 입력값, 상태 흐름, 특정 금액·키워드 포함 여부를 자동으로 검사한다. 어떤 상품을 골랐는지, 그 상품이 사용자에게 적합한지는 검사하지 않는다. 그래서 #187 이후 Graph E2E는 259/261회 통과했지만 서비스 E2E의 Q1 상품 선택 저하는 잡히지 않았다. 또 Q6·Q7 유형(이전 상담 이어받기, 목표 2개)은 Graph E2E 원본 16문항에 없다.

**4. 모든 차수에 같은 결함이 남아 있다.**
- Q3: 전세자금대출 질문에 추가 질문 없이 1턴에 끝나 보증금·자기자금을 받지 못한다 (4개 항목 0점).
- Q4: 정답인 전남 영암군 11월 정책을 검색하지 못한다.
- Q1·Q5: 질문은 "가입일 납입"인데 "월말 납입"으로 계산해, 단비 5% 기준 이자가 정답(625,000원)보다 작다(575,000원).
- Q2·Q5: 동명 상품("e-정기예금", "정기적금")을 답변 본문에서 금융회사명 없이 언급해 어떤 상품인지 특정할 수 없다.
- 가독성: 계산 설명이 후보마다 반복되고(Q1·Q2), 정책 원문 필드명이 문장에 그대로 섞인다(Q4·Q5). 채점에는 넣지 않았다.

**5. 복합 질문의 응답 시간이 길다.** Q5는 LLM을 13~14회 호출하고 70~100초가 걸렸다. 2차에서는 서버 그래프 시간(84.2초)과 클라이언트 시간 사이에 16.5초 차이가 있어 그래프 밖 처리 시간도 확인이 필요하다.

**한계:** 9문항 × 1회라 차수 간 차이 1~2점은 편차 범위일 수 있다. 3·4차의 Q1·Q5처럼 검색 결과가 실행마다 바뀌므로, 개선 여부를 판단하려면 같은 코드로 반복 실행해야 한다. 통과 기준 11점은 팀 확정 전 제안값이다. 모든 차수를 같은 검수자 1명이 같은 규칙으로 채점했고 교차 검수는 없다.

## 5. 남은 일

| 항목 | 할 일 |
|---|---|
| ⑫ E2E | 같은 코드로 반복 실행해 검색 편차 확인. Q6~Q9 Supervisor 실패, Q3 추가 질문 누락·금리 미제시, Q4 영암군 정책 검색 누락, Q5 정책 지원액·자격 대조 누락. 통과 기준 11점 팀 확정 |
| ⑫ Graph E2E | 검수 전 정답(원본 05·10~16, 변형셋 A~E) 승인. 상품 선택 적합성 검사 추가 검토. 서비스 E2E Q6·Q7 유형 문항 추가 검토 |
| ⑫ RAGAS | 데이터셋 30건으로 점수 측정 |
| ⑬ Langfuse | Agent별 실행 시간 분해. LLM 호출 지점에서 토큰 사용량을 기록해 비용 금액 산출 |
| ⑨⑩ | 재시도·복구 규칙 불일치 정리, 수정 후 테스트 결과 |
| ⑭ | 배포 서버에서 핵심 상담 시나리오 실행 기록 |
| ②③ | 담당 미정. 기존 테스트로 부족한 부분만 짧은 설명 추가 |
| ⑤ | 독립 세트 Usable F1 72.73%로 목표(80%) 미달, 근사 나이 오류 1건. V5·V6 최적화는 실제 PostgreSQL에서 SQL 수·임베딩 호출 수·지연 시간 측정 필요. 채팅 등록 경로는 V5에서 Supervisor 프로필 읽기가 바뀌어 로컬 재확인 필요. 배포 서버 확인은 ⑭와 함께 진행 |
| ① | Neo4j 정책 Vector 통합 테스트 1건 실패 (기대 5건, 결과 4건) 원인 확인 |
