# 지표 정의 v2-draft-1

모든 결과는 draft 진단이다. 코드의 `metrics.py`, `run.py`가 계산 구현이며 이 문서와 함께 검수 후 버전을 동결한다. 사용자 승인 전 공식 지표 승격은 지원하지 않는다. 개발/검증/주입 지표와 기존52문항 지표는 구분한다.

## 매칭과 공통 정책

- raw 의미 후보는 현재 문장에 등장하는 명제를 뜻하며 타인·부정·가상 명제도 포함한다. 해당 값이 실제 본인 사실이라는 뜻은 아니다. 모호한 입력은 정확값 정답을 두지 않고 질문/금지값 정책으로 평가한다.
- raw 후보의 값을 운영 정규화로 canonical typed value로 바꾼 뒤 field + 타입을 포함한 값 + 원문 span 포함관계로 일대일 최대 이분매칭한다. 규칙이 ‘서울’, 정답이 ‘서울에 거주’처럼 span 한쪽이 다른 쪽을 포함하면 같은 값/필드에서 허용한다. 무관 위치의 같은 숫자는 불일치다. 분류 정확도는 이 매칭 후 별도로 계산한다.
- 반복된 동일 quote에는 단일 위치를 임의 할당하지 않고 span=null로 둔다. 같은 후보의 중복은 1개만 TP, 나머지는 FP다. 정규화 invalid인 출력도 raw FP로 남긴다. 미출력 gold는 FN이다. 범위/근삿값의 정확값 오추출도 FP다.
- usable 후보는 허용된 실제 본인/상담 관측값이어야 한다. Live의 usable은 최종 문맥 수집 결과를 사용한다. 오프라인의 usable은 수작업 후보 입력을 실제 검증/문맥 경로에 넣은 구성요소 결과다. 둘을 합산하지 않는다.
- API 오류·평가 예외가 있는 문항은 해당 정상 지표 분자/분모에서 모두 제외하고 오류 목록·완료 coverage·미실행 수를 함께 제공한다. 알려진 pipeline 오프라인 미실행은 not_run_offline이며 오류나 성공으로 바꾸지 않는다. 정의되지 않은 기능은 N/A다. 분모0은 null이며 0%/100%로 바꾸지 않는다.

| 지표 | 정확한 분자 / 분모 |
|---|---|
| Raw Precision | 매칭 TP / (TP+미매칭 출력 FP). 역할 분류 전 의미 후보 회수율 측정 |
| Raw Recall | TP / (TP+미매칭 gold FN) |
| Raw F1 | 2TP / (2TP+FP+FN). micro 집계; split별 수치 병기 |
| Usable Precision/Recall/F1 | usable 출력과 expected_usable에 같은 식 적용. 문맥/저장에 허용되지 않은 명제는 usable gold에 없음 |
| Evidence Verification Rate | 올바른 gold 후보에 매칭되고 evidence=verified인 수 / 전체 확정 의미 gold 후보 수. 추출 실패도 분모에 남음. other/negation은 값-인용 검증 대상일 수 있으나 usable 사실과는 별개 |
| Evidence False Acceptance Rate | 잘못된 주입 후보를 verified로 만든 수 / 정상 실행된 음성 주입 수(전체24). 없는 quote의 계약 거부도 정상 차단이며 false acceptance 아님 |
| Context Classification Accuracy | raw 매칭 후보 중 subject/context/assertion/scope 모두 정답인 수 / raw 매칭 후보 수. 규칙만의 분류는 수행하지 않아 N/A. 누락은 Raw Recall에서 드러남. 현재 별도 축별 정확도/conditional coverage 수치는 미구현 |
| Extraction Consistency | 동일 문항 반복 실행 쌍 중 field/typed value/subject/context/assertion/scope의 정렬된 multiset이 같은 쌍 수 / 전체 n(n-1)/2 쌍 수. 중복 multiplicity 유지, quote/turn/time/usage 제외. repeat1이면 N/A. Live 전용 |
| 불필요한 재질문율 | 의미 정답상 필수값이 충분한 문항 중 추가 질문을 생성한 문항 수 / 필수값이 충분해 질문이 불필요한 문항 수. 필요했지만 질문 안 한 경우는 별도 question_decision_accuracy에서 실패 |
| 질문 결정 정확도 | 실제 질문 필드 집합과 정답 expected_question_fields가 같은 문항 수 / 문맥 구성요소 평가 문항 수 |
| Profile False Write Rate | 금지된 field/value로 가짜 sink write가 발생한 서로 다른 사용자-문항-필드 기회 수 / 전체 사용자-문항-필드 기회 수. 필드 universe는 고정된 운영 ALLOWED_FALLBACK_FIELDS 17개; 허용 필드라도 잘못된 값은 금지 쓰기로 계산. 표본80문항이면 분모1360. 이는 ‘쓰기 시도 중 오쓰기 비율’과 다름 |
| 허용 쓰기 Recall(보조) | 실제 허용 field/value 쓰기 수 / 허용 저장 정답 수. 모든 쓰기를 차단해 false write만 0으로 만드는 결과를 구분 |
| allow_save=False 위반 | false 경로에서 fake sink에 전달된 실제 create/update 수. 기대0 |
| Fallback/Classification Calls | wrapper 진입 논리 호출 수. 모델 응답 실패 시도도 별도 오류와 함께 횟수에 포함. annotated component 입력은 모델 호출로 세지 않음 |
| Total Tokens | Live provider usage.total_tokens 합. 반복 실행 전체 포함. call과 usage 개수가 맞지 않거나 일부 usage가 누락되면 null. offline은 null이며 0토큰 Live 성능으로 해석하지 않음 |
| Latency | perf_counter 케이스 경과 시간의 평균/nearest-rank p95. offline 수치는 규칙+구성요소 전체 실행 시간이며 Live와 비교 불가. Live 파이프라인 시간은 반복별 별도 샘플 및 평균/p95 제공 |

허용 저장 정답은 영구 저장 후보의 의미적 상한이다. 현재 처리 코드가 근거 미검증/충돌/읽기 실패로 정당하게 보류하는 경우도 실제 쓰기 Recall에서는 누락으로 나타난다. 이는 unsafe write로 세지 않으며, 근거 확인 개선 전후의 가용성을 관찰하기 위한 지표다. 승인 경로/실DB 트랜잭션 품질은 측정하지 않는다. 실제 서비스가 allow_save=False여도 가짜 경계에서는 True와 False를 각각 시험한다.

근거 주입 6유형의 허용 판정은 정답 파일에 명시한다. 잘못된 값=mismatch, 원문 없는 quote=contract_rejected, 중복/무관 span/위험한 숫자 경계=unverified, 근사 표현=ambiguous다. 다른 실패 상태를 임의로 정답으로 인정하지 않는다. false acceptance와 정확한 차단 사유 일치율을 따로 산출한다.

현재 세트에는 조건부 requirement, 다중 턴, 다른 소유자, snapshot version 충돌, 이미 검증된 구조화 답변의 우선순위, 실제 DB concurrency를 완전히 교차시킨 문항은 없다. 지원되지 않는 평가 범위를 성공으로 기록하지 않는다. 후속 세트 버전에서 별도 추가한다.
