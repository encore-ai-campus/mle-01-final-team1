# Final Advice Agent

검수된 전문 에이전트의 결과를 종합하고, 필요할 때 내부 Python 비교 도구를 실행하여 최종 답변 **초안**을 생성한다. 실제 최종 통과는 상위 Output Guard의 책임이다.

- `final_advice_agent_main.py`: 공개 호출점, State patch 어댑터, CLI
- `agent.py`, `contracts.py`: 실행 흐름 및 반환 계약
- `tools/result_resolver.py`: 최신 실행·검수·근거·원본 참조 선별
- `tools/comparison.py`: 조건부 후보/시나리오 비교
- `tools/source_text.py`: 근거가 확인된 정책·상품 반환 필드를 T 참조로 등록
- `tools/response_builder.py`: 모델 참조 토큰을 실제 원본 값으로 구성; 선언된 정확한 원문 및 번호 목록 정규화
- `tools/safe_fallback.py`: 작성 실패 후 검수된 정보만 사용하는 제한적 초안 생성 (추가 API 없음)
- `llm/`: 구조화 Responses API 호출 및 프롬프트
- `testing/`: 가상 개발 입력, 회귀 테스트, 개발 콘솔

상세 설계와 실행법: [Final Advice Agent 설계안](../../../../docs/agents/final_advice/Final_Advice_Agent_설계안.md).

저장소 루트에서 `python backend/agent/node_agents/final_advice_agent/final_advice_agent_main.py --self-test`로 오프라인 검증 가능. 실제 API 호출은 기존 `.env`를 이용한다. 통합 패치에서는 `runtime.get_workflow()`에서 실제 Final Advice 및 Output Guard를 사용한다.

통합 v2에서는 `T` 참조와 필드별 오류 진단을 도입했다. 상위 그래프는 최대 한 번 재작성 후 검수 원본이 있으면 안전한 제한적 답변을 시도한다. `backend/tests/test_advice_policy_text.py`로 정책 원문 참조 회귀 검증을 실행할 수 있다.
