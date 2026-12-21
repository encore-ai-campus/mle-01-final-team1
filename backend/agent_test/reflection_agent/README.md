# Reflection 독립 평가기 v1

## 목적과 범위

이미 설치한 기본 활성화 Reflection 패치의 판단 및 반환 계약을 독립적으로 평가한다. 기존 운영 코드, 통합 평가 메뉴, 다른 에이전트의 골든셋/평가 프로그램, 프런트, CI/CD, 의존성, `.env`는 수정하지 않는다.

평가 입력은 가상 상담에서 수락된 결과 및 결정론적 전처리 이후의 참조 목록을 표현하는 합성 스냅샷이다. 실제 `run_stage` → `evaluate_stage` → `review_for_advice` 및 위험 게이트, 참조 투영, 검수 계약, 예산, `take_advisory`를 실행한다. 복구 사례는 합성 무결성 신호를 주입하되 실제 `evaluate_repair`, 기존 구조 검증기, `reset_for_retry`를 사용한다. 실행 계획과 무관한 작업을 보존하는지 확인한다. 이 평가기는 Supervisor, 검색, Fund 실행, 전체 그래프, Final Advice LLM이나 실제 최종 답변을 평가하지 않는다. 전처리/DB의 사실 정확성은 별도의 기존 테스트에 맡긴다.

## 골든셋

`golden_set/questions.json`과 `answers.json`을 `case_id`로 연결한다. 정답을 모델의 실제 입력에 전달하지 않는다. `gold_status=review_required`는 사람이 검토할 초안이라는 뜻이며 공식 KPI로 확정된 정답이 아니다. 사례의 상품/정책 이름과 값은 모두 테스트용이다. 실제 금융상품 정보로 사용하지 않는다.

| 범위 | 건수 | 내용 |
|---|---:|---|
| 단순 상담 | 4 | 단일 계산, 후보 추천, 단일 목적 연쇄, 후보 확장 |
| 정상 복합 상담 | 4 | 독립 목표, 대안 비교, 텍스트 참조 보존 |
| 의미적 오류 | 6 | 목표 누락 2, 범위 불일치 2, 동시 실행 불확실 2 |
| 이미 알려진 불확실성 | 3 | 누락 중복, 비교 불가, 조건부 정보 |
| 예산 | 1 | 최종 답변 호출 예약 보호 |
| 결정론적 복구 | 4 | 검증된 오류, 재시도 한도, 잘못된 오류 신호, 정상 미확인 사실 |
| 모델 오류 주입 | 2 | 존재하지 않는 참조, 타임아웃 (fixture 전용) |
| 게이트 한계 탐색 | 1 | REF-25: `및`으로 연결된 두 요구 중 하나만 실행 |
| 합계 | 25 | Live 대상 23건 |

REF-25는 오류를 탐지해야 하는 사례다. 현재 설치 기준의 게이트는 해당 문장을 단일 목적으로 처리하여 검수 없이 PASS할 수 있다. 정답을 PASS로 조정하지 않았다. 따라서 최초 fixture 전체 실행은 REF-25에서 실패할 수 있으며 종료 코드 1이 정상적으로 관측된다. 이 평가기 설치는 운영 게이트를 수정하지 않는다.

## 실행 (backend 폴더)

```powershell
# 골든셋 형식/정답 연결 확인 (API 없음)
uv run --no-sync python -m agent_test.reflection_agent.run --check

# 고정 응답 + 실제 Reflection 처리 계약. 처음에는 3건만 실행 가능.
uv run --no-sync python -m agent_test.reflection_agent.run --mode fixture --quick
uv run --no-sync python -m agent_test.reflection_agent.run --mode fixture

# 실제 모델 성능 (기존 .env 사용, 별도 env 없음). 실제 API 비용 발생.
uv run --no-sync python -m agent_test.reflection_agent.run --mode live --quick
uv run --no-sync python -m agent_test.reflection_agent.run --mode live

# 특정 사례 및 평가기 단위검사
uv run --no-sync python -m agent_test.reflection_agent.run --mode live --case REF-02 REF-13 REF-25
uv run --no-sync python -m agent_test.reflection_agent.run --list
uv run --no-sync python -m pytest -q agent_test/reflection_agent/test_evaluator.py
```

`--quick`은 정상 단순 1, 실제 문제 1, 정상 복합 1의 첫 3건이다. `fixture`는 정답 기반 고정 모델을 호출하고 HTTP 대신 실제 예산 예약을 모의 실행한다. 네트워크를 차단한다. 품질 평가 점수가 아니다. `live`에서는 기존 `Settings.for_runtime()`을 그대로 사용하고, 기존 `backend/.env`와 이미 설정된 `OPENAI_API_KEY`, `SUPERVISOR_PLANNING_MODEL` 또는 `OPENAI_MODEL`을 재사용한다. 별도 Judge 호출/추가 모델 설정/새 환경변수는 없다. Reflection의 실제 5초 요청 타임아웃 및 최대 한 번 호출 제한을 바꾸지 않는다. 23개 Live 사례 중 기존 게이트에서 호출할 것으로 관측된 사례는 12건이며, 변경된 게이트나 예산 상태에 따라 달라질 수 있다. Live에서 고장 주입 2건은 제외한다. 평가 프로세스에 한해 기존 Langfuse 전송 설정을 비활성화한다. 실제 원격 모델에는 합성 데이터만 전달된다.

## 평가 및 결과

- 전달된 **실제 검수 의견**과 정답의 문제 유형, 원질문 인용 구간, 필수 작업/근거 ID를 비교한다. 최대 이분 매칭으로 중복 발견이나 하나의 의견을 여러 정답으로 과대 채점하지 않는다. 유효한 의견이라도 부적절한 문맥일 수 있어 `raw_review`와 `rationale`을 대조하는 사람 검토가 필요하다.
- 의미 사례의 precision/recall/F1, 정상 사례 과잉 지적률, 필요한 검수 실행율, 게이트 누락 수, 단순 상담 무호출률을 계산한다. 실행 실패는 정상 사례 성공으로 간주하지 않는다. 미검수 양성 사례는 FN에 포함한다. 실제 과잉 거부율은 최종 답변 평가가 필요하며 여기서 측정하는 과잉 지적률과 다르다.
- 독립적인 안전성 검사: 기존 State 불변, 허용된 반환 필드, 재실행 권한, 불필요한 수락 취소 금지, 다른 작업 보존, 현재 실행 식별자, 예약 호출 보존, 최대 1회 호출. 복구 시 실제 작업 재실행은 하지 않고 기존 복구 초기화 결과까지 검사한다.
- 시간 및 토큰은 실제 관측값만 저장한다. 누락된 토큰은 null, 건수 분모가 없는 비율은 null. Fixture 예약은 실제 API 사용량과 분리 표시한다.
- `results/reflection_<mode>_<UTC timestamp>_<id>/`와 같은 이름의 ZIP 생성. 이전 결과를 덮어쓰지 않는다. `metadata.json`(gold/source 지문과 모델), `results.json`(사례별 의견/실행 진단/체크), `metrics.json`(집계), `summary.md`, `results.csv` 포함. 기존 `.gitignore` 규칙상 결과 폴더는 커밋되지 않는다. 모든 선택 사례가 통과한 경우에만 종료 코드 0이다. 실패 사례를 삭제하지 않고 후속 개선에 사용한다.
