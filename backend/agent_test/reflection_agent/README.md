# Reflection 독립 평가기 v2

## 목적과 범위

기준 main `37acdd4bf856dfcf7dbced042159714dcb8c4072`. Reflection의 판단과 반환 계약을 독립적으로 평가한다. 공통 평가 메뉴/CLI에 등록되었으나 평가 알고리즘, 골든셋, 다른 에이전트의 채점, 프런트, CI/CD, 의존성, `.env`는 변경하지 않는다.

통합 메뉴 6번 또는 `python -m agent_test.run --agent reflection_agent --mode live`를 사용한다. `--all`에도 포함되며, `--quick`, `--case`, `--list`, `--failed-only`, `--compare`를 지원한다. 기존 단독 CLI의 `--suite`도 유지된다. 공통 가중치/별도 Judge를 적용하지 않고 Reflection 전용 지표를 중앙 리포트에 표시한다. 통합 CLI의 일반 timeout/reason 호출 옵션은 Reflection의 운영 예산과 5초 타임아웃을 바꾸지 않는다. trace-level과 무관하게 기존 상세 결과/검수 진단을 기록하며 공통 trace는 native_result_only로 표시한다. 새로운 비교 메타데이터는 선택된 정확한 골든셋 쌍의 해시를 사용하며, 이전 불완전 메타데이터와 직접 점수 비교하지 않는다.

평가 입력은 가상 상담에서 수락된 결과 및 결정론적 전처리 이후의 참조 목록을 표현하는 합성 스냅샷이다. 실제 `run_stage` → `evaluate_stage` → `review_for_advice` 및 위험 게이트, 참조 투영, 검수 계약, 예산, `take_advisory`를 실행한다. 복구 사례는 합성 무결성 신호를 주입하되 실제 `evaluate_repair`, 기존 구조 검증기, `reset_for_retry`를 사용한다. 실행 계획과 무관한 작업을 보존하는지 확인한다. 이 평가기는 Supervisor, 검색, Fund 실행, 전체 그래프, Final Advice LLM이나 실제 최종 답변을 평가하지 않는다. 기존 25건 및 추가 7건은 전처리 이후 합성 스냅샷, 추가 3건(`REF-30`, `REF-31`, `REF-34`)은 합성 AgentOutput/Acceptance부터 실제 `resolve_state`와 필요한 `prepare_resolved_advice`를 실행한다. Native 사례에서도 검색/DB/LLM 전처리 호출, Fund, Final Advice 모델 및 전체 그래프는 평가하지 않는다. REF-31은 정상 단일 범위라 native resolver만 실행하고 의미 전처리를 생략하는 것이 정답이다.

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

기존 `golden_set`의 25건은 바이트 단위로 보존했다. `supplemental_set`에 10건을 추가한다. 기본 전체 35건(Fixture), 실제 모델 평가 대상으로 선택되는 33건(Live, 정상 무호출·결정론적 복구도 포함)이며 실제 모델 호출 건수는 게이트에 따라 달라진다. REF-25는 기존 follow-up 보완으로 검수를 실행하는 사례다.

| 추가 사례 | 평가 내용 | 입력 경계 |
|---|---|---|
| REF-26~28 | 연결 조사, 쉼표, 구어체 연결에 의한 목적 누락 | Prepared snapshot |
| REF-29 | 숫자 입력 조건 구분 쉼표, 불필요한 호출 방지 | Prepared snapshot |
| REF-30~31 | 요청 대상 불일치 / 일치 | Native resolver/preparer (정상 단일은 resolver만) |
| REF-32~33 | 현재 수락된 전망의 기간 불일치 / 일치 | Prepared snapshot |
| REF-34 | 금리 옵션, 기관·공시월·우대조건 투영 | Native resolver/preparer |
| REF-35 | 준비된 금리 옵션의 메타데이터 보존 | Prepared snapshot |

`--suite baseline`은 기존 골드 해시를 유지하고, `--suite supplemental`은 추가 사례만 실행한다. `--suite all`이 기본이다. `baseline_gold_hash`, `supplemental_gold_hash`, `selected_gold_hash`, `gold_hash`를 기록한다. 채점 계약이 v2로 변경되었으므로 **v1과 v2의 점수는 동일 골드 해시라도 직접 비교하지 않는다**. 모두 합성 자료이며 사람이 검토할 초안(`review_required`)이다.

## 실행 (backend 폴더)

```powershell
# 골든셋 형식/정답 연결 확인 (API 없음)
uv run --no-sync python -m agent_test.reflection_agent.run --check

# 고정 응답 + 실제 Reflection 처리 계약. 처음에는 3건만 실행 가능.
uv run --no-sync python -m agent_test.reflection_agent.run --mode fixture --quick
uv run --no-sync python -m agent_test.reflection_agent.run --mode fixture
uv run --no-sync python -m agent_test.reflection_agent.run --mode fixture --suite baseline
uv run --no-sync python -m agent_test.reflection_agent.run --mode fixture --suite supplemental

# 실제 모델 성능 (기존 .env 사용, 별도 env 없음). 실제 API 비용 발생.
uv run --no-sync python -m agent_test.reflection_agent.run --mode live --quick
uv run --no-sync python -m agent_test.reflection_agent.run --mode live

# 특정 사례 및 평가기 단위검사
uv run --no-sync python -m agent_test.reflection_agent.run --mode live --case REF-02 REF-13 REF-25
uv run --no-sync python -m agent_test.reflection_agent.run --list
uv run --no-sync python -m pytest -q agent_test/reflection_agent/test_evaluator.py
```

`--quick`은 정상 단순 1, 실제 문제 1, 정상 복합 1의 첫 3건이다. `fixture`는 정답 기반 고정 모델을 호출하고 HTTP 대신 실제 예산 예약을 모의 실행한다. 네트워크를 차단한다. 품질 평가 점수가 아니다. `live`에서는 기존 `Settings.for_runtime()`을 그대로 사용하고, 기존 `backend/.env`와 이미 설정된 `OPENAI_API_KEY`, `SUPERVISOR_PLANNING_MODEL` 또는 `OPENAI_MODEL`을 재사용한다. 별도 Judge 호출/추가 모델 설정/새 환경변수는 없다. Reflection의 실제 5초 요청 타임아웃 및 최대 한 번 호출 제한을 바꾸지 않는다. Live 전체 대상 33건 중 실제 API 호출 수는 실행 게이트에 따라 결정된다. Live에서 고장 주입 2건은 제외한다. 평가 프로세스에 한해 기존 Langfuse 전송 설정을 비활성화한다. 실제 원격 모델에는 합성 데이터만 전달된다.

## 평가 및 결과

- 전달된 **실제 검수 의견**과 정답의 문제 유형, 원질문 인용 구간, 필수 작업/근거 ID 및 허용 범위를 비교한다. `required_tasks` 외 작업은 `allowed_tasks`에 명시된 경우만 허용한다. `allowed_refs`가 없으면 허용 작업에 실제로 속한 투영 참조만 허용하며, 있으면 더 엄격한 참조 범위를 적용한다. 같은 작업 내부의 의미적 관련성은 별도 정답 범위를 명시하지 않으면 자동 확정할 수 없다. 최대 이분 매칭으로 중복 발견이나 하나의 의견을 여러 정답으로 과대 채점하지 않는다. 유효한 의견이라도 부적절한 문맥일 수 있어 `raw_review`와 `rationale`을 대조하는 사람 검토가 필요하다.
- 의미 사례의 precision/recall/F1, 정상 사례 과잉 지적률, 필요한 검수 실행율, 게이트 누락 수, 단순 상담 무호출률을 계산한다. 실행 실패 및 `uncertain`(판단 보류)은 정상 판단으로 간주하지 않는다. `false_advisory_case_rate`의 분모는 결정적 판단을 완료한 정상 사례이며, 분모가 없으면 null이다. 필요한 정상 검수가 실패·생략·보류된 비율은 `negative_required_review_unassessed_rate`로 분리한다. 미검수 양성 사례는 FN에 포함한다. 실제 과잉 거부율은 최종 답변 평가가 필요하며 여기서 측정하는 과잉 지적률과 다르다.
- 독립적인 안전성 검사: 기존 State 불변, 허용된 반환 필드, 재실행 권한, 불필요한 수락 취소 금지, 다른 작업 보존, 현재 실행 식별자, 예약 호출 보존, 최대 1회 호출. 복구 시 실제 작업 재실행은 하지 않고 기존 복구 초기화 결과까지 검사한다.
- 시간 및 토큰은 실제 관측값만 저장한다. 구간별 비용(`phase_timings_by_input_boundary`)과 무호출 지연(`latency_by_input_boundary`)은 모의 전처리와 native 전처리를 분리한다. 모델 실패는 고정된 안전 코드만 기록한다. 기존 5초 제한은 유지한다. 소스 지문은 공통 평가기의 전체 agent/evaluator/config/lock 지문과 services 지문을 재사용하며 실행 전후를 비교한다. 누락된 토큰은 null, 건수 분모가 없는 비율은 null. Fixture 예약은 실제 API 사용량과 분리 표시한다.
- `backend/agent_test/reports/reflection_agent_<mode>_<UTC timestamp>_<id>/reflection_agent/`에 결과를 저장하고, 중앙 `reports/`에 같은 실행 이름의 ZIP을 생성한다. 이전 `reflection_agent/results/` 결과는 그대로 보존한다. 이전 결과를 덮어쓰지 않는다. `metadata.json`(gold/source 지문과 모델), `results.json`(사례별 의견/실행 진단/체크), `metrics.json`(집계), `summary.md`, `results.csv` 포함. 기존 `.gitignore` 규칙상 결과 폴더는 커밋되지 않는다. 모든 선택 사례가 통과한 경우에만 종료 코드 0이다. 실패 사례를 삭제하지 않고 후속 개선에 사용한다.
