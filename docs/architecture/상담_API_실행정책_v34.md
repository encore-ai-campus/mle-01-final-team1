# 상담 API / LangGraph 연동 변경 v34

기존 LangGraph 개발 안내와 API 명세에서 상담의 실제 실행 및 반환 계약을 보완한다.

## 1. POST /api/chat

기존 인증 방식을 그대로 이용한다. 최초 요청은 `consultation_id` 없이 전송한다. 이후에는 서버가 반환한 ID를 동일 대화에서 재사용한다.

```json
{"message":"금리 높은 적금 3개 추천해줘","consultation_id":null}
```

응답의 중심은 `response.answer`이다. 이것은 검증된 Final Advice의 Renderer 결과이며, 기존 호환성을 위해 `post_response.answer`에도 같은 문자열을 제공한다. 과거처럼 프론트가 final_advice의 임의 속성에서 텍스트를 찾을 필요가 없다.

| 필드 | 의미 |
|---|---|
| consultation_id | 서버 생성 상담 식별자 |
| status | completed, partial, waiting_for_user, failed |
| error_code | 실패 시 안전한 오류 코드, 정상일 때 null |
| response | consultation.v1, answer, candidate_cards, comparisons, dashboard, questions 등 Renderer 계약 |
| final_advice | 검증된 원본 Advice(실패 및 질문 대기 시 null) |
| post_response | 이전 클라이언트 호환용 answer |
| pending_input | 사용자에게 확인할 입력 |
| basic_profile_changes / financial_profile_changes | 승인 대기 상태의 변경 후보만 노출; 저장 자체가 아님 |
| execution | route, route_reason, llm_calls, max_llm_calls, elapsed_ms, budget_error, events |

정상 답변/부분 답변에는 검증이 통과한 Advice와 비어 있지 않은 Renderer answer가 필요하다. 필수 정보가 부족하면 질문을 반환하고, 검증된 답변을 구성하지 못하면 status=failed 및 명확한 안내를 반환한다. 내부 DB 예외나 원시 프롬프트는 반환하지 않는다. 인증 및 잘못된 상담 세션은 HTTP 오류를 사용한다.

## 2. 대화 연속성

MVP에서는 서버 프로세스 내부의 사용자별 제한 세션을 사용한다. 최근 최대 8개 메시지, 직전 검증된 상담 시나리오 참조를 기억하며 최대 256개 세션, 유휴 30분 TTL을 적용한다. 다른 사용자의 상담 ID를 사용하거나 만료된 세션을 호출하면 사용할 수 없는 동일 오류를 반환한다. 동일 상담에 대한 동시 요청은 차단한다.

이 구현은 영속 상담 DB나 분산 checkpointer가 아니다. 서버 재시작/다른 워커에서는 세션이 유지되지 않을 수 있다. 프로필 전체 상태, 승인 워크플로 상태 및 전문 에이전트의 원본 결과 전체를 저장하지 않는다. 완전한 후속 상품 참조와 다중 턴 승인 재개에는 기존 DB와 별도의 정식 상담 저장 계약이 필요하다. 프론트의 요청 중단은 HTTP 클라이언트 중단 및 새 세션으로의 분리이며 이미 실행 중인 서버 작업의 강제 중단을 보장하지 않는다.

## 3. 프론트 연동

`frontend/src/api/chat.ts`의 응답 타입과 `frontend/src/pages/Chat.tsx`를 함께 수정한다. Renderer의 답변을 표시하고, 실패/추가 질문/부분 결과 상태를 구분한다. 최종 응답에 포함된 실제 실행 정보로 운영 로그를 표시한다. 기존 UI 구성은 가능한 한 유지한다. candidate_cards/dashboard 등은 API로 전달되지만 본 패치는 기존 카드·대시보드 컴포넌트에 대한 전체 신규 렌더링까지 구현하지 않는다. SSE 또는 중간 단계 실시간 이벤트 전송도 이번 패치 범위가 아니다.

## 4. 운영 경로

```python
from agent.supervisor.runtime import make_input
from agent.graph.runtime import invoke_consultation

state = make_input(None, "금리 높은 적금 3개 추천해줘")
result = invoke_consultation(state)
report = result["workflow_report"]
print(report.get("status"))
print(report.get("execution"))
print((report.get("response") or {}).get("answer"))
```

위 예제는 기존 프로젝트의 backend 디렉터리에서 활성화한 가상환경과 설정을 사용한다. 실제 인증 프로필이 필요한 검증은 로그인한 `/api/chat`을 통한다. 역할별 모델, 예산, 시간 제한은 `.env.supervisor.example`을 참고한다. Langfuse 사용 환경은 기존 설정을 유지한다.

## 5. 적용 후 테스트 매트릭스

| 질문/장애 | 확인 |
|---|---|
| 금리 높은 적금 3개 추천해줘 | public_rate, 상품 수 3개 이하, 공시 기준 및 조건 안내, response.answer 존재 |
| 예금과 적금의 차이가 뭐야? | direct, 불필요한 검색 없음 |
| 내 상황에 맞는 적금과 청년 정책 추천 | advanced, 사용자 조건 및 검색 근거 유지 |
| 기존 적금을 해지할지 비교 | advanced, 시나리오와 계약 사실/계산 검증 유지 |
| 앞서 추천한 상품을 참조 | 같은 사용자 세션 및 대화 맥락, 미확인 원본을 확정하지 않음 |
| Neo4j/API 오류 또는 한도 초과 | 무한 재시도 없음, 검증된 결과 또는 명시적 실패 |
| 다른 계정의 상담 ID | 세션 접근 거절 |

실측 시 같은 질문 및 같은 데이터/모델로 기존 경로와 v34 경로의 지연 시간(p50/p95), 호출 횟수, 결과 정합성, 실패율을 비교한다. 기존 전체 프로젝트 통합 테스트와 `npm run build`는 배포 전 필수 확인 항목이다.
