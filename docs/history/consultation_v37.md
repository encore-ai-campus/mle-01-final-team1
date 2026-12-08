# FinY v37 - 후보별 독립 분석 복원 및 v36 누적 안정화

기준 저장소: `encore-ai-campus/mle-01-final-team1`. 원래 v37 변환 기준 `026eafc6ca59eeca2d606b49171f1e3ea3d7937a`; 덮어쓰기 호환 기준 최신 main `f2187f0e1ce099d55595360b4b24a72c6e6600a4` (개발 로그 기능 포함).

## 1. 적용 (직접 덮어쓰기 ZIP)

1. 최신 main의 로그 기능이 포함된 프로젝트를 준비하고 기존 로컬 수정사항을 백업한다. 실행 중인 백엔드와 프런트를 종료한다.
2. ZIP의 `backend`, `frontend`, `docs` 세 폴더를 프로젝트 루트에 복사하고 같은 이름의 폴더를 **병합**, 같은 경로의 파일만 덮어쓴다. 기존 폴더 전체를 삭제하거나 교체하지 않는다.
3. `backend`에서 `uv sync`를 실행하여 main의 개발 로그용 openpyxl 의존성을 설치한다. 서버를 재시작한다.

별도 적용 스크립트는 없다. 이 패키지는 31개 변경 파일의 완성본만 제공한다. v36은 누적 반영되어 별도로 설치할 필요가 없다. 최신 main의 로그 진입점, 로그 모듈, 검색기의 기록 함수, pyproject.toml, .gitignore, 기존 로그 문서는 덮어쓰기 대상이 아니다. 기존 .env, .git, DB 및 프로필 에이전트는 변경하지 않는다. 직접 복사는 자동 충돌 검사/백업이 없으므로 기준 이후 동일 파일에 팀원이 추가 변경한 경우 먼저 비교 병합해야 한다.

## 2. 설계 원칙

- 서로 다른 경제적 시나리오의 작업/가정/검증 결과는 기존과 같이 격리한다.
- 독립적인 상품·정책 대안은 각자 분석한다. 후보 A/B/C의 계산 결과를 하나의 Fund AgentOutput에 넣지 않는다. 후보를 경제적 시나리오로 강제 변환하지 않는다.
- 검색 원본, 같은 전략의 원금/기간 및 허용된 공통 사실은 읽기 전용으로 공유할 수 있다. 한 전략에서 실제로 함께 적용되는 상품과 정책 효과의 계산은 별도의 결합 전략 분석으로 취급한다. 대안들을 함께 가입한다고 가정하거나 합산하지 않는다.
- 최종 후보 비교/시나리오 비교는 Final Advice에서만 한다. Collector는 개별 AgentOutput 수집, Evidence 및 Reflection은 검증을 담당한다.

## 3. 실행 구조

Supervisor가 Fund 템플릿을 하나 발행하고 `candidate_source_task_id`를 지정한다. 이 필드는 실제 후보 목록이 정해지기 전의 작업 범위를 표현한다. 후보가 검색되면 Collector/plan_validator가 현재 선행 검색 원본과 기존 후보 상한을 검증하고 terminal 템플릿을 각각의 실제 Fund 작업으로 대체한다. 가령 검색 후보 3개라면 다음과 같다.

```
guided_product (원본 검색 작업 1개)
guided_principal (독립 원금/자금배분 계산)
  guided_product -> candidate__<A> (Fund A)
  guided_product -> candidate__<B> (Fund B)
  guided_product -> candidate__<C> (Fund C)
Collector -> Evidence -> Reflection -> Final Advice
```

- child task_id는 템플릿/검색 작업/후보 ID/선택 옵션 ID에 기반해 서버가 발행한다. 실행마다 Dispatcher가 별도의 run_id를 생성한다. `candidate_scope`에 원본 검색 task_id/run_id/revision/후보 ID/선택 옵션 ID/템플릿 ID를 기록한다. LLM은 candidate_scope를 만들거나 변경할 수 없다.
- 동일 revision 안의 late binding이다. 기존 실행의 ID, 검색 결과 및 원본 근거는 바꾸지 않는다. 기존 plan 검증기와 후보 한도 검증기를 확장 후 다시 적용한다. 최대 작업 수 12개 및 후보 상한을 유지한다. 확장 가능 최대 작업 수를 미리 검사한다.
- `_build_input`에서 전체 검색 원본을 우선 검증한 뒤 해당 작업 후보만 깊은 복사하여 제공한다. 같은 부모의 나머지 후보와 근거를 제거한다. 다른 직접 추천 검색은 함께 넘길 수 없으며 별도 facts 조회만 허용한다. Fund 작업은 자기 후보만 계산하고 자체 provenance와 독립 output을 반환한다. 대안 분석 템플릿은 terminal 작업으로 제한한다.
- 검색 결과가 없으면 실제 후보 작업을 만들지 않고 템플릿을 skipped로 유지한다. 원본 검색 run/revision이 바뀌면 이전 child 결과와 review를 제거하고 새 원본에 맞춰 재발행한다. 이미 같은 원본에 결합된 작업군은 재발행하지 않는다.
- 한 guided 후보의 금리 옵션이나 계산 데이터가 부족하면 그 작업만 failed이며 다른 후보의 정상 계산은 유지된다. 이전 후보의 실행 결과를 현재 실행으로 재표기하지 않는다. 재계획 시 기존 child ID를 그대로 재제출하려면 전체 가족 및 기존 명령을 보존해야 하며, 입력이나 계획이 달라지면 기존 revision 무효화 규칙을 따른다. 전면 계획 변경 시 검색·계산 재실행이 여전히 발생할 수 있다.

## 4. 적용 범위

- guided 예금/적금: 실제 선택된 각 후보에 대해 독립 Fund 실행, 각각 별도 task/run/결과/근거/검수. 단순 Python 계산으로 Fund 추가 LLM 호출 없이 기존 LangGraph Send의 병렬 실행을 사용한다(현재 concurrency 설정). 예금의 작은 원금 산술은 각 결과의 독립 재현을 위해 개별 작업 안에서도 수행한다. v36의 조건부 월복리/세율 예시와 가정 표시를 유지한다.
- 일반 Supervisor 계획: Fund 전용 모델 출력 스키마에 `candidate_source_task_id`를 추가했다. `analysis_mode=candidate_compare`이면 직접 추천 검색에 의존하는 Fund를 자동으로 독립 템플릿화한다. 그 외 복합 전략은 의미가 다른 결합 계산을 해치지 않도록 명시 템플릿 지정을 지원하고 프롬프트에 지시한다. 모든 일반 자연어 요청의 의미적 대안/결합 구분을 Python이 완벽히 판정하는 것은 아니다. 단일 추천 검색 및 필요 별도 facts 이외의 복합 의존성은 후보 템플릿에 직접 넣지 않는다.
- Evidence: 원본 검색 후보와 선택 옵션, 계산별 candidate_ref 및 provenance, metric 참조가 현재 후보 범위를 벗어나거나 배정 후보를 사용하지 않으면 해당 작업을 반려한다. Reflection은 기존의 독립 계산 재현과 task/run별 판정을 유지하며 각 검수 대상의 후보 범위를 명시한다. 고급 경로의 의미 검수 API 호출은 비용을 줄이기 위해 기존 일괄 방식(대상별 별도 판정)을 유지하므로 LLM 검수 요청 자체가 후보별 독립 호출인 것은 아니다. 종합 답변을 작성하지 않는다.
- API `execution.tasks`/접힌 개발자용 실행 정보에서 후보 작업별 scope와 상태 확인 가능. 이전 v36의 자연어 추가 질문 입력, 입력값 검증, 상담 재개, 검색 재사용 제한, Final Advice 후보 비교, 카드와 대시보드 개선은 유지한다.
- 프로필 에이전트 본체, 검색기 본체, DB, 기존 인증/승인 절차, 환경변수는 수정하지 않는다.

## 5. 테스트

```powershell
Set-Location "$repo\backend"
uv run python -m unittest discover -s tests -p "test_consultation_v3*.py" -v
uv run python -m unittest discover -s tests -p "test_candidate_fanout_v37.py" -v
Set-Location "$repo\frontend"
npm run build
```

서버 재시작 후 새 상담에서 확인한다.

1. 보유금 1,000만 원 예금 상담 -> 자연어로 “나머지 700만 원은 앞으로 1년 동안 사용할 계획이 없어요.”
2. 기대: 검색된 후보가 3개일 때 `guided_product`, `guided_principal`, 서로 다른 candidate__ 작업 3개가 보인다. 각각 독립 run_id를 갖고 같은 현재 검색 run_id에 연결된다. 후보 1개면 1개만 실행된다.
3. Langfuse/State의 각 Fund AgentInput에서 upstream_results의 추천 후보가 정확히 하나인지 확인한다. 원본 검색 결과는 전체 후보를 유지한다. Evidence/Reflection 각각의 task/run 판정과 최종 Final Advice의 비교 결과를 확인한다.
4. 한 후보의 옵션 누락/실패 시 다른 후보 계산이 표시되는지, 기존 상담 입력 기능이 유지되는지 확인한다.
5. 복합 시나리오(유지/해지/가입 등)별 입력 범위와 같은 전략의 결합 계산을 확인한다.

## 6. 검증 범위

- GitHub 기준 소스에서 이번 변경에 필요한 원본 SHA 및 문자열 수정 위치를 확인했다. 직접 덮어쓰기본 제작 시 원본 24개 파일의 Git blob SHA를 검증하고 기존 v37 변환으로 31개 변경 파일을 생성했다. 최신 main의 로그 변경 12개 파일과 경로 중복이 없음을 확인했다.
- 제한된 실행 환경에서 새 fan-out 모듈의 단위 테스트 12개(기존 Supervisor 예외 타입 및 상위 계약 validator는 테스트 fixture 사용), 기존 v36 상담 입력/재사용 fixture 테스트 9개를 실행하여 통과했다. 합계 21개이다. 독립 후보 분리·원본 불변·범위 격리·개별 실패·재조회 무효화·잘못된 옵션·빈 후보·위조 ID·한도·재계획 작업군 보존을 확인했다.
- 패키지 내 모든 Python 파일의 AST 검사 통과. 기존 v36 묶음 계산 통합 테스트를 독립 후보별 계산 및 Reflection replay 통합 테스트로 변경했다. 실제 저장소 전체 복제(컨테이너 GitHub DNS 접근 불가), LangGraph/LangChain 라이브러리 및 실제 Neo4j/OpenAI 연결이 없으므로 전체 통합 테스트/프런트 빌드/실제 Langfuse 실행 검증은 아직 하지 못했다. 본 패치를 실환경에 적용한 뒤 위 명령으로 확인해야 한다.
