# RAGAS 평가 데이터셋 v1

검색 에이전트(상품·정책)의 RAG 품질을 RAGAS로 측정하기 위한 30건 데이터셋이다. 상품 15건, 정책 15건으로 구성한다.

## 출처와 한계

- 표본은 **검색 에이전트 골든셋(4차 검증 완료)에서 선별**했다.
  - 상품: `backend/agent_test/financial_product_agent/golden_set/`
  - 정책: `backend/agent_test/policy_agent/golden_set/`
- 검색기를 개선할 때 같은 골든셋을 사용했으므로 **점수가 실제보다 높게 나올 수 있다.** 독립 표본으로 만든 데이터셋은 후속 과제다.
- 범위는 상품·정책 검색뿐이다. 메모리 검색은 포함하지 않았다.
- 기준일은 `evaluation_as_of`(2026-11-30), 데이터 버전은 골든셋의 `data_version`을 따른다.

## 파일

| 파일 | 내용 |
|---|---|
| `ragas_spec_v1.json` | **사람이 검수한 원본.** 표본별 골든 사례, 근거 상품·금리 옵션·정책 ID, 정답 문장, 검수 메모 |
| `ragas_dataset_v1.jsonl` | 평가 입력. spec과 골든셋, `data/processed`를 합쳐 생성한다 |
| `ragas_review_v1.csv` | 검수표(엑셀용 UTF-8 BOM). 질문, 정답, 근거, 검수 메모 |

정답 문장이나 근거 ID는 `ragas_spec_v1.json`에서만 고친다. 수정한 뒤에는 아래 명령으로 나머지 두 파일을 다시 만든다.

```bash
python scripts/build_ragas_dataset.py          # 다시 생성
python scripts/build_ragas_dataset.py --check  # 생성 결과가 최신인지 확인(다르면 종료 코드 1)
```

## 주요 필드

| 필드 | 의미 |
|---|---|
| `user_input` | 골든셋 질문 원문 |
| `profile_view` | 골든셋에서 검색 에이전트에 넘기는 프로필 |
| `reference` | 사람이 검수한 정답 문장. 근거(`reference_contexts`)에 있는 사실만으로 썼다 |
| `reference_contexts` | 정답 근거. 우리 검색기가 반환하는 노드 속성(상품·금리 옵션·정책)을 한 줄 텍스트로 만든 것이며 청크가 아니다 |
| `reference_entity_ids` / `reference_rate_option_ids` | 근거로 쓴 상품·정책 ID와 금리 옵션 ID |
| `retrieval_path` | 사례가 검증하는 검색 경로: `product_structured`, `product_detail`, `policy_local_hybrid`, `policy_semantic`, `policy_detail_eligibility` |
| `answer_kind` | `recommend`, `needs_check_candidates`(조건 확인 필요), `ineligible`(대상 아님), `compare` |
| `multi_valid` | 골든셋 기준으로 정답이 여러 개인 사례 |
| `acceptable_entity_ids` | 정답으로 인정하는 전체 ID. `multi_valid=false`이면 `reference_entity_ids`와 같다 |
| `gold_eligibility` | 근거 ID별 골든셋 자격 판정. 값이 `null`이면 골든셋 판정 대상이 아니라 설명용 근거라는 뜻이다(P-047 광주은행: 한도 부족으로 제외된 이유를 보여 주는 근거) |

## 정답이 여러 개인 사례(`multi_valid`) 처리

P-043, P-046, P-047, Y-031, Y-032, Y-017의 6건은 골든셋이 정답 후보를 8~39건 두고 모두 같은 정답으로 본다. 정답 문장에는 그중 3건만 예시로 넣었다.

- 전세대출 3건: 공시 최저금리가 낮은 순서
- 정책 3건: 질문 조건에 가장 직접 맞는 정책

그래서 정답 문장과 비교하는 지표는 다른 정답 후보를 고른 답변에도 점수를 깎는다. 6건은 다음과 같이 집계한다.

| 지표 | 30건 전체 | `multi_valid` 6건 |
|---|---|---|
| faithfulness, answer relevancy | 사용 | 사용 |
| 검색 적중(검색된 ID가 `acceptable_entity_ids`에 있는가) | 사용 | 사용 |
| context recall, answer correctness 등 정답 문장과 비교하는 지표 | 24건으로 집계 | 따로 보고하고 전체 평균에서 뺀다 |

## 검수 기록

- 검수자: 유진(30건 모두 `approved`)
- 검수 중 바꾼 내용
  - P-023: 최고금리 6.25%는 농업계고·청년농부사관학교 졸업자 우대(2.0%p)를 포함한 값이다. 그 외 우대만 받으면 최대 4.25%라고 고쳤다. 이를 위해 근거의 우대조건 표시 길이를 120자에서 300자로 늘렸다.
  - P-043, P-046: 근거에 없는 안내 문장("실제 금리는 심사에 따라 다름")을 뺐다.
  - Y-033: 청년도전지원사업의 대상 연령(만 18~34세)을 넣었다.
  - Y-031, Y-032, Y-017: 골든셋 후보 중 질문에 직접 맞는 3건으로 바꿨다. 신혼부부 전용, 전세 전용처럼 질문 조건과 맞지 않는 정책은 뺐다.
  - 2026-12-30 P-001·P-004·P-007·P-027(RAGAS-001·002·003·009): '금리 제일 높은' 질문을 최고금리 순(같으면 기본금리 순)으로 정하기로 해 정답 상품과 문장을 바꿨다. 문장에는 최고금리 1위, 기본금리, 최고금리 조건을 함께 쓴다. P-001은 골든셋과 같이 꿈나무장학적금만 정답이다.
- 알려진 데이터 문제
  - P-043: 광주은행의 공시 평균금리(3.81%)가 최저금리(4.16%)보다 낮다. 원천 데이터의 이상값으로 보고 정답에 평균금리를 쓰지 않았다.
