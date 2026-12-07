# Vector DB 연계 및 GraphRAG PoC 실행 결과

2026년 12월 4일, 팀 저장소 `6affa4d`의 백엔드 상담 진입점 [`invoke_consultation`](../../backend/agent/graph/runtime.py)을 합성 질문 두 건으로 실행했습니다. 실제 팀 Neo4j AuraDB와 OpenAI를 사용해 검색부터 최종 답변 렌더링까지 확인했습니다. [실행 기록 JSON](graphrag-poc-2026-12-04.json)

## 실행 결과

| 질문 | 실제 검색 경로와 근거 | 답변 및 판정 |
| --- | --- | --- |
| 청년 월세 부담을 줄여주는 지원사업을 찾아서, 지원 내용과 출처를 알려줘. | `semantic` 경로, 임베딩 1회, Neo4j 조회 3회. 정책 10건을 검색하고 최종 후보 카드 3건을 표시했습니다. 본문이 인용한 검단구 청년월세 지원사업은 검색 3위였으며 점수는 0.850817이었습니다. | 월 최대 20만 원, 최대 24개월이라는 지원 내용을 근거에서 가져왔습니다. 앱 판정은 `partial`이었고, 답변 본문에 공식 신청 URL이 표시되지 않았습니다. |
| WON플러스예금의 12개월 단리 기본금리와 출처를 알려줘. | `exact` 경로, Neo4j 조회 3회, 임베딩 0회. 상품 → 공시 → 금리 옵션 → 근거를 추적했습니다. | 2026년 10월 공시의 12개월 단리 기본금리 **연 3.60%**를 표시했습니다. 앱 판정은 `partial`이었습니다. 자동 답변 작성이 `UNREFERENCED_NUMBER_LINK_OR_TOKEN`으로 실패해 검수된 사실을 대체 답변에 표시했습니다. |

두 실행 모두 Evidence 검수와 Output Guard를 통과했습니다. 앱에서 기록한 전체 상태는 두 건 모두 `partial`입니다. 이번 실행은 백엔드 상담 워크플로우 범위이며 실제 로그인과 브라우저 화면은 별도 검증 대상입니다.

## 답변에 사용된 근거 대조

| 답변에 사용된 정보 | Neo4j 경로 | 정제 데이터 위치 | 대조 |
| --- | --- | --- | --- |
| 검단구 월세 지원 금액·기간 | `YouthPolicy → HAS_BENEFIT → Benefit → SUPPORTED_BY → Evidence` | [youth_policy.json](../../data/processed/youth_policy.json)의 `/records/1350/support_content` | 답변 참조값, DB 값, 원본 일치 |
| WON플러스예금 기본금리 | `FinancialProduct → HAS_DISCLOSURE → ProductDisclosure → HAS_RATE_OPTION → RateOption → SUPPORTED_BY → Evidence` | [deposit_rates.json](../../data/processed/deposit_rates.json)의 `/records/3/base_rate` | 답변 참조값, DB 값, 원본 일치 |

검단구 정책의 신청 URL은 Neo4j에서 다시 조회했을 때 존재했고 정제 데이터와도 일치했습니다. 이번 답변에서 URL을 표시하지 못한 사례로 기록합니다.

## 재현

팀 개발 환경의 `backend/.env`에 OpenAI와 Neo4j 연결을 설정하고 `backend`에서 실행합니다. 합성 질문 두 건을 실제 상담 진입점에 각각 전달하고 앱 판정, 답변, 검색 경로를 확인합니다.

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:APP_ENV = 'development'
$env:LANGFUSE_ENABLED = 'false'
@'
from dotenv import load_dotenv
load_dotenv()

from agent.graph.execution_policy import ExecutionBudget
from agent.nodes.context import prepare_input
from agent.graph.runtime import invoke_consultation

questions = [
    "청년 월세 부담을 줄여주는 지원사업을 찾아서, 지원 내용과 출처를 알려줘.",
    "WON플러스예금의 12개월 단리 기본금리와 출처를 알려줘.",
]
for question in questions:
    budget = ExecutionBudget.from_env()
    result = invoke_consultation(prepare_input(None, question), budget=budget)
    report = result["workflow_report"]
    print(report["status"], (report.get("response") or {}).get("answer"))
    print([n for n in budget.report()["diagnostics"] if n["code"] == "SEARCH_ROUTE"])
'@ | uv run --locked python -X utf8 -
```

벡터 인덱스 상태와 검색 실측은 [벡터 인덱스 검증](vector-index.md), 그래프 질의와 근거 추적은 [Cypher 검증](cq-evidence.md)에 있습니다.
