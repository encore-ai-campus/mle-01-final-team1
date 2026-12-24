# 검증 현황과 근거 모음

Agent·엔진 검증 항목 ①~⑭에 대해, 무엇으로 검증했고 결과와 근거가 어디 있는지 모은 문서다. 결과 파일을 옮기지 않고 기존 보고서와 테스트에 링크만 건다.

- 기준 커밋: `a611c6d` (2026-12-23 main)
- 이 커밋에서 백엔드 전체 테스트 5,861개 통과, 6개 건너뜀 (`cd backend && uv run pytest`)
- 상태 표기: **완료**는 근거 있음, **일부**는 근거가 있지만 빠진 범위가 있음, **예정**은 근거 없음
- 대부분의 Agent 평가는 골든셋이 검수 대기(`review_required`) 상태에서 낸 **진단 지표**다. 공식 승인 점수가 아니라는 점을 각 보고서가 밝히고 있다.

## 1. 평가 지표 정의

| 대상 | 지표 | 통과 기준 | 정의 위치 |
|---|---|---|---|
| E2E 상담 (Q1~Q9) | 사례별 7항목 × 0~2점 = 14점, 치명 오류 여부 | 11점 이상이고 치명 오류 없음 (팀 확정 전 제안값) | [e2e_golden_v2.md](evaluation/e2e_golden_v2.md) |
| 검색 (상품·정책) | 문항 통과 수, 평균 점수. 보조로 precision@3, nDCG@3, 조건 충족률 | 필수 검사 전부 통과, 80점 이상, 치명 검사(제외 대상 포함, '확인 필요'를 '가능'으로 판정) 실패 없음 | [검색 4차 보고서 2.1절](<test_and_fix/261222_검색에이전트_성능개선보고서(4차).md>), [search_eval.py](../backend/agent_test/common/search_eval.py) |
| Supervisor | 최종 템플릿 적용 정확도, 시나리오 선택 정확도, 진단 통과율 | 진단 지표 | [Supervisor 보고서 II 2.3절](<test_and_fix/261218_Supervisor_성능개선보고서2(5~7).md>) |
| Supervisor 선택 모델 (sLLM) | Exact Match, 복수 ID 완전 일치, 계약 유효율 | 독립 평가셋 128문항 | [03_Final_Model_Comparison.md](tuning_report/03_Final_Model_Comparison.md) |
| Profile·Memory | 공식·진단 통과율, LLM 호출 수, 토큰, Latency | 진단 지표 | [profile_memory_performance_v1.md](evaluation/profile_memory_performance_v1.md) |
| Fund | 문항 통과 수 (30문항 × 3회) | 평가기 검사 전부 통과 | [Fund 보고서](test_and_fix/261218_Fund_Agent_개선평가보고서.md) |
| Final Advice | 답변 생성률, 중요 오류, 수치 정확성, 종합 품질 | 진단 지표 | [Final Advice 3차 보고서 2절](<test_and_fix/261223_Final_Advice_성능개선보고서_3(1~5).md>) |
| Reflection | 통과율, 정밀도·재현율·F1, State 안전성 위반 | 진단 지표 | [Reflection 보고서](<test_and_fix/261222_Reflection_Agent_성능개선보고서(1~4).md>) |
| RAG 품질 | RAGAS 지표 (측정 전) | 미정 | [ragas/README.md](../data/evaluation/ragas/README.md) |
| 운영 | Agent별 실행 시간, 오류 지점, LLM 비용 (분석 전) | 미정 | [langfuse_consultation_trace.md](development/langfuse_consultation_trace.md) |

## 2. 항목별 현황

### 1) Agent 및 엔진 상세 검증

| 항목 | 검증 방법 | 결과 | 근거 | 상태 |
|---|---|---|---|---|
| ① GraphRAG 통합 엔진 | Neo4j CQ 질의 검증, Vector 연계 PoC, E2E 상담 1차 실행 | CQ 질의 기대 답과 Evidence 일치. PoC 2건 Evidence 검수·Output Guard 통과. E2E는 ⑫ 참고 | [cq-evidence.md](neo4j/cq-evidence.md), [graphrag-poc.md](neo4j/graphrag-poc.md), [vector-index.md](neo4j/vector-index.md) | 일부 |
| ② Agent 입출력 검증 | 노드 간 전달 계약 문서, 계약 테스트 | 계약 테스트 58개 통과 (`test_profile_contract_validation`, `test_retrieval_contract_phase2`, `test_frontend_api_contract`, `test_dashboard_data_contract`) | [노드_권한과_전달_계약.md](architecture/노드_권한과_전달_계약.md), [backend/tests/](../backend/tests/) | 일부 |
| ③ 상태전이 검증 | LangGraph 워크플로·분기·Reflection 연결 테스트, Graph E2E 구조 검사기 | 워크플로 테스트 110개 통과 (`test_consultation_workflow`, `test_workflow_control`, `test_workflow_input`, `test_workflow_integration`, `test_prepared_template_routes`, `test_reflection_langgraph_integration`) | [State_설계안_v4.1.md](architecture/State_설계안_v4.1.md), [graph_checks.py](../backend/agent_test/e2e/graph_checks.py) | 일부 |
| ④ Supervisor | 템플릿 선택 골든셋 1~7차 | 최종 템플릿 적용 정확도 96.67% → 98.36% (4차 → 7차). 7차 시나리오 선택 정확도 100% (측정 대상 61건) | [Supervisor 보고서 I](<test_and_fix/261217_Supervisor_성능개선보고서(1~4).md>), [보고서 II](<test_and_fix/261218_Supervisor_성능개선보고서2(5~7).md>), [Supervisor·Profile 연동 개선](<test_and_fix/261223_Supervisor·Profile_연동_개선보고서.md>) | 완료 |
| ⑤ Profile·Memory | 골든셋 Fixture·Live, PostgreSQL 통합 평가, 성능 개선 V0·V1 비교 | 공식 통과율 88.89%, 진단 통과율 98.04%, PostgreSQL 통합 65/65. V1에서 LLM 호출 7.58%, 토큰 7.97% 감소 | [profile_memory_golden_review.md](evaluation/profile_memory_golden_review.md), [profile_memory_performance_v1.md](evaluation/profile_memory_performance_v1.md), [Supervisor·Profile 연동 개선](<test_and_fix/261223_Supervisor·Profile_연동_개선보고서.md>) | 일부 |
| ⑥ Product·Policy | 검색 골든셋 (상품 50, 정책 35) 차수별 3회 평균 | 3절 참고 | [검색 보고서 1차](<test_and_fix/261217_검색에이전트_성능개선보고서(1차).md>) · [2차](<test_and_fix/261218_검색에이전트_성능개선보고서(2차).md>) · [3차](<test_and_fix/261221_검색에이전트_성능개선보고서(3차).md>) · [4차](<test_and_fix/261222_검색에이전트_성능개선보고서(4차).md>) | 완료 |
| ⑦ Fund | 계산 골든셋 30문항 × 3회 | 90건 중 89건 통과 (98.9%) | [Fund 보고서](test_and_fix/261218_Fund_Agent_개선평가보고서.md) | 완료 |
| ⑧ Final Advice | 답변 골든셋 3-1~3-5차 | 3-5차 답변 생성률 100% (64/64), 중요 오류 0건, 수치 정확성 100% (39/39), 종합 품질 90.16점. 가독성 60.48점은 목표 미달 | [Final Advice 보고서 1차](<test_and_fix/261218_Final_Advice_성능개선보고서(1~8).md>) · [2차](<test_and_fix/261218_Final_Advice_성능개선보고서_2(1~5).md>) · [3차](<test_and_fix/261223_Final_Advice_성능개선보고서_3(1~5).md>) | 완료 |
| (참고) Reflection | 검수 골든셋 1~4차 Live·Fixture | 4차 Live 33/33 통과, F1 100%, State 안전성 위반 0건 | [Reflection 보고서](<test_and_fix/261222_Reflection_Agent_성능개선보고서(1~4).md>) | 완료 |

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
| ⑫ Golden Set E2E | E2E v2 9문항을 API로 실행하고 사람이 채점 | 1차 (`20261222T065048Z`): 통과 2, 실패 3, 실행 실패 4 (Q6~Q9) | [e2e_golden_v2.md](evaluation/e2e_golden_v2.md), [1차 결과](../backend/data/evaluation/results/20261222T065048Z/) | 일부 |
| ⑫ RAGAS | 검색 골든셋에서 고른 30건 (상품 15, 정책 15) 데이터셋 | 데이터셋 완성. 점수는 측정 전 | [ragas/README.md](../data/evaluation/ragas/README.md) | 일부 |
| ⑬ Langfuse 분석 | 상담 단계별 추적 연결 | 추적만 연결됨 (개발 환경, 원문 미전송). Agent별 실행 시간·오류 지점·비용 분석 문서는 없음. 일부 보고서에 단계별 Latency·토큰 수치가 있음 (Profile V1, Reflection, Supervisor 보고서 II) | [langfuse_consultation_trace.md](development/langfuse_consultation_trace.md) | 예정 |

### 4) 배포 안정성

| 항목 | 검증 방법 | 결과 | 근거 | 상태 |
|---|---|---|---|---|
| ⑭ 배포 환경 | main 병합 시 CI 후 자동 배포 (EC2, Vercel), 배포 서버 상태 확인 | 2026-12-23 수동 확인: `/api/health` 정상, 인증이 필요한 API는 401 응답, 프론트엔드 화면 동작 확인. 배포 서버에서 핵심 상담 시나리오를 돌린 기록은 없음 | [infra/aws/README.md](../infra/aws/README.md), [ci.yml](../.github/workflows/ci.yml) | 일부 |

### 5) 이번 주 제출물

| 제출물 | 위치 | 상태 |
|---|---|---|
| GraphRAG + Multi-Agent 통합 엔진 코드 | 저장소 main (제출 시 태그로 고정) | 제출 시점에 태그 |
| 가드레일 점검표 | [guardrails/checklist.md](../guardrails/checklist.md), [evaluation.md](../guardrails/evaluation.md) | 작성 중 |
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
| nDCG@3 | 0.48 (n=42) | 0.85 (n=42) |
| 조건 충족률 | 0.85 (n=31~34) | 1.00 (n=41~42) |

- 보조 지표는 정답 목록이 완전한 문항에서만 계산되므로 문항 수가 차수마다 다르다. 참고용으로만 쓴다.
- recall@3은 정답 후보가 3개를 넘는 문항이 많아 낮게 나오므로 싣지 않았다.
- 정책은 보조 지표가 계산된 문항이 1~5개뿐이라 싣지 않았다.
- 원본: [backend/agent_test/reports/](../backend/agent_test/reports/)의 `baseline_20261217`, `search_fix4_20261222` 폴더 `summary.json`

## 4. 남은 일

| 항목 | 할 일 |
|---|---|
| ⑫ E2E | 2차 실행과 채점. 채팅으로 보유 계약을 등록하는 경로의 결함 수정 후 진행 |
| ⑫ Graph E2E | 핵심 기능 16건을 `--repeat 3`으로 실제 실행. 검수 전 정답 8건(05, 10~16) 승인 |
| ⑫ RAGAS | 데이터셋 30건으로 점수 측정 |
| ⑬ Langfuse | Agent별 실행 시간, 오류 지점, LLM 호출 비용 분석 |
| ⑨⑩ | 재시도·복구 규칙 불일치 정리, 수정 후 테스트 결과 |
| ⑭ | 배포 서버에서 핵심 상담 시나리오 실행 기록 |
| ②③ | 담당 미정. 기존 테스트로 부족한 부분만 짧은 설명 추가 |
| ⑤ | 채팅으로 보유 계약 등록: 조회 오류는 수정됨(`5879383`). 보유상품(`holdings`)이 NULL이거나 재무 프로필 행이 없는 계정의 첫 등록도 코드 수정됨(`tests/test_first_contract_registration.py`). 서비스 DB에서 등록·승인·가입상품 비교 확인 필요 |
| ① | Neo4j 정책 Vector 통합 테스트 1건 실패 (기대 5건, 결과 4건) 원인 확인 |
