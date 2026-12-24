# 변경 파일·함수 및 Git 범위

최초 `0fecf9f` 대비 누적 변경이다. 이번 문서화에서 이 코드들을 수정하지 않았다. 줄 번호는 현재 V2.2 파일 기준이며 원본과 SHA256을 대조했다.

| 파일 | 변경 이유 | 변경 함수/상수 |
|---|---|---|
| `backend/agent/profile/basic_profile_candidates.py` | 명시적 구직·부정 고용 문형, 한글 나이/현재 지역/명시 가구 후보 통합 | `extract_basic_profile_candidates():94` |
| `backend/agent/profile/context_classification_prompt.py` | SYSTEM_PROMPT의 subject/context/assertion 구분 지침; 호출 정책·scope 스키마 변경 없음 | `SYSTEM_PROMPT` |
| `backend/agent/profile/evidence_validation.py` | 한글 숫자·가구 숫자 경계 및 확장 규칙의 근거 검증; 반복/잘린 근거/불확실성 차단 유지 | `verify_information_evidence():84` |
| `backend/agent/profile/financial_profile_candidates.py` | 실제 월 저축 가능액의 명시 문형 추가 | `extract_financial_profile_candidates():103` |
| `backend/agent/profile/information_normalizer.py` | 정확한 한글 나이·명시적 가구 수 정규화; 임의 의미 추론 금지 | `normalize_integer():82`, `normalize_value():139` |
| `backend/agent/profile/natural_language_facts.py` | 정확한 수사 나이와 현재 거주 표현의 재사용 순수 함수 | `_number_spellings():7`, `parse_korean_age():41`, `clause():51`, `extract_korean_ages():59`, `unsafe_korean_age_boundary():72`, `extract_current_residences():97` |
| `backend/agent/profile/explicit_profile_facts.py` | 자기 포함 명시 가구 수/폐쇄적 부부 구성의 보수적 추출 | `parse_household_count():23`, `extract_explicit_households():38` |
| `backend/tests/test_evidence_validation.py` | 새로 지원하는 한글 나이를 verified 정상군으로 이동; 다른 음성 검증 유지 | `test_verified_evidence():142`, `test_unverified_evidence():276` |
| `backend/tests/test_extraction_pipeline.py` | 이제 규칙이 지원하는 문장을 기존 fallback-only fixture에서 교체; merged 후보/allowed_fields/실패 계약 유지 | `age_candidate():27`, `test_fallback_only():68`, `test_mixed_extraction():88`, `test_classifier_receives_merged_candidates():117`, `test_fallback_preserved_on_classification_failure():203`, `test_allowed_fields_forwarded():330`, `test_disallowed_fallback_candidate():350`, `test_turn_id_preserved():401`, `test_processed_fallback_information():443` |
| `backend/tests/test_fallback_extractor.py` | 미해결 소득 보존 테스트의 보충 고용 문형 교체 | `test_unresolved_income_preserved():407` |
| `backend/tests/test_natural_language_facts_v21.py` | 수사·지역·고용·근거 주입·위험 문맥·충돌·나이 미저장 안전성 | `verify():19`, `test_exact_korean_age_round_trip():31`, `test_parser_rejects_non_exact_or_non_lexical_age():43`, `test_uncertain_korean_age_never_verified():53`, `test_partial_korean_number_quote_rejected():58`, `test_repeated_korean_quote_not_attributed():66`, `test_explicit_job_search_and_bad_values():77`, `test_current_region_quotes():91`, `test_new_residence_grammar_does_not_turn_plans_into_current_facts():106`, `test_unrelated_and_repeated_non_numeric_evidence():110`, `test_downstream_labels_still_block_permanent_candidates():127`, `test_two_people_two_numbers_and_correction_values_preserved():147`, `test_age_stays_consultation_only_and_does_not_infer_birth_date():153`, `test_mixed_numeric_uncertainty_remains_conservative():162`, `test_lexical_fragment_or_absent_quote_never_verified():175`, `test_existing_conflicting_value_and_explicit_negation_block_new_write():181`, `test_inconsistent_administrative_pair_cannot_write():200`, `test_historical_request_in_separate_sentence_does_not_hide_completed_move():214`, `test_complete_quoted_predicate_without_polite_ending_is_evidence():223` |
| `backend/tests/test_explicit_profile_facts_v22.py` | 가구 정의·실제 저축액·부정·추정/범위·잘못된 근거·기존 프로필 충돌 | `evidence():21`, `run():27`, `test_explicit_household_value_and_evidence():52`, `test_no_household_inference_or_exactification():76`, `test_exact_household_normalization():81`, `test_household_normalizer_does_not_interpret_semantics():86`, `test_actual_monthly_capacity():96`, `test_new_capacity_grammar_does_not_convert_plans_or_uncertainty():115`, `test_every_field_keeps_unsafe_labels_out_of_profile():131`, `test_wrong_value_evidence_is_never_accepted():153`, `test_wrong_field_fragment_and_unrelated_span():175`, `test_repeated_evidence_stays_unverified():183`, `test_existing_profile_update_requires_actual_statement():191`, `test_denied_employment_is_a_candidate_not_a_positive_fact():200`, `test_other_fields_uncertainty_is_still_conservative():209` |
| `backend/tests/test_v22_classification_contract.py` | 3축 모델 계약과 scope 비생성/추가 scope 거부 및 기존 평가 계약 차이 | `label():11`, `test_classifier_preserves_three_axes_without_manufacturing_server_scope():16`, `test_extra_scope_in_classification_response_is_rejected():29`, `test_unchanged_evaluator_counts_missing_scope_as_context_error():41` |

신규 helper 함수/상수까지 포함한 전체 함수 해시는 `code_change_inventory.json`에 있다.

## 평가기 및 데이터

기존 미추적 평가기 중 **13파일**을 명시적으로 포함한다. 코드·정답은 변경하지 않는다. 개발40+주입24=64개 입력/정답과 해당 검수표, 지표 정의, 보관 정책, 평가기 자체 테스트가 포함된다. 전체104개 중 독립40개는 외부 보관한다. `data/manifest.json`에는 독립 데이터 버전·개수·해시 메타데이터만 남는다.

`backend/agent_test/profile_accuracy_v2/README.md`는 개인 절대경로가 있어 Git에서 제외한다. 원본은 수정하지 않았다. 평가기 기본 사용법은 이 증빙 폴더의 `APPLY_AND_COMMIT.md`에 공용 경로로 작성했다. 독립 원문·정답을 필요로 하는 기존 자체 테스트 2개는 데이터 부재 시 skip되며, 이를 통과로 집계하지 않는다.

## 반영 목록

- 운영 7파일 + 테스트 6파일 + 평가기/개발/주입 13파일 = 기존 원본에서 선택할 **26파일**.
- 이 전달 패키지의 `docs/evaluation/` 아래 문서·비식별 증빙.
- `git_include.txt`는 최종 명시적 whitelist이며 폴더 단위 `git add`를 사용하지 않는다.

## 제외 목록

- 독립 검증 data/validation, review_validation.csv, 검수자 ZIP, Private 집계/원시 후보/문항별 결과.
- 모든 기존 실행 reports 디렉터리와 로컬 격리 A/B, 환경변수, .env, API 키/DB 접속정보, venv, 개인 파일.
- `profile_check.txt`, 평가기 README의 개인 경로, 임시 출력, 이 문서화를 위한 로컬 분석 스크립트.
- 자동 commit/push/merge 및 V3 구현.

`git_exclude.txt`는 **검토용 목록**이며 Git ignore 설정을 자동으로 바꾸는 파일이 아니다. 이미 staged된 파일을 숨기거나 자동으로 unstage하지 않는다. staging 전후 whitelist 검사로 예상치 못한 포함을 중단한다.
