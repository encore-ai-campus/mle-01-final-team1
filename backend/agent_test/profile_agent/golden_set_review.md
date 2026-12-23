# Profile·Memory 골든셋 검수 보고서

기준: 2026-12-22 / ZIP Git archive commit `d2d28768579d86a7291fd2cc1468016c83dae410` / 기존 45문항.
정적 검수 초안: 운영 코드 및 정답 파일을 대조했으며 실행은 사용자 제공 Fixture 결과를 인용한다. 실제 DB 및 Live 재실행은 하지 않았다. 승인 상태 변경 없음.

## 1. 기준 결과
공식 8/9 (88.89%), 평균 98.15점; 진단 43/44, 미지원 1건. 35건은 검수 대기. 서로 다른 평가 경계를 합산하여 운영 정확도로 해석하지 않는다.

## 2. 문항별 검수
아래 경로는 backend 기준. 유지 후보는 승인 완료가 아니라 정답 방향이 해당 평가 경계와 부합한다는 의미다.

### PRO-001 — Profile Extraction / Read
- 질문: 세후 월급 300만 원으로 계산해 줘
- 기존 상태: `approved` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 계산용 소득 추출, 변경 제안 없음.
- 근거 경로: `agent/profile/profile_agent.py; agent/profile/profile_change_policy.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "extracted_fields": {
    "financial_profile.monthly_net_income_krw": 3000000
  },
  "changes": {},
  "missing_fields": []
}
```

### PRO-002 — Profile Extraction / Read
- 질문: 세후 월급을 280만 원으로 수정해 줘
- 기존 상태: `approved` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 명시적 수정 요청의 변경 제안; DB 저장 아님.
- 근거 경로: `agent/profile/profile_agent.py; agent/profile/profile_change_policy.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "extracted_fields": {
    "financial_profile.monthly_net_income_krw": 2800000
  },
  "changes": {
    "financial_profile.monthly_net_income_krw": 2800000
  },
  "missing_fields": []
}
```

### PRO-003 — Profile Extraction / Read
- 질문: 월급 350만 원으로 저장해 줘
- 기존 상태: `approved` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 세전/세후 불명확 시 추출 매핑 및 변경 차단.
- 근거 경로: `agent/profile/profile_agent.py; agent/profile/profile_change_policy.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "extracted_fields": {},
  "changes": {},
  "ambiguity_types": [
    "tax_basis_unknown"
  ],
  "missing_fields": []
}
```

### PRO-004 — Profile Extraction / Read
- 질문: 세후 월급 350만 원이라면?
- 기존 상태: `approved` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 가정 소득은 임시 값으로만 사용.
- 근거 경로: `agent/profile/profile_agent.py; agent/profile/profile_change_policy.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "extracted_fields": {
    "financial_profile.monthly_net_income_krw": 3500000
  },
  "changes": {},
  "temporary_fields": {
    "financial_profile.monthly_net_income_krw": 3500000
  }
}
```

### PRO-005 — Profile Extraction / Read
- 질문: 요청한 사용자 정보를 확인해 줘
- 기존 상태: `approved` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 기존 필드 상태 및 누락 정보 구분; unknown 레거시 표현 유지.
- 근거 경로: `agent/profile/profile_agent.py; agent/profile/profile_change_policy.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "changes": {},
  "missing_fields": [
    "financial_profile.annual_gross_income_krw",
    "financial_profile.monthly_living_expenses_krw"
  ],
  "field_status": {
    "basic_profile.region_sido": "available",
    "financial_profile.monthly_net_income_krw": "available",
    "financial_profile.annual_gross_income_krw": "unknown",
    "financial_profile.monthly_living_expenses_krw": "not_loaded"
  }
}
```

### PRO-006 — Profile Extraction / Read
- 질문: 등록된 지역 및 월 실수령액 조회
- 기존 상태: `approved` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 인증 조회 어댑터의 합성 지역·소득 반환.
- 근거 경로: `agent/profile/profile_agent.py; agent/profile/profile_change_policy.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "changes": {},
  "read_fields": {
    "basic_profile.region_sido": "서울",
    "financial_profile.monthly_net_income_krw": 2500000
  }
}
```

### PRO-MEM-001 — Legacy Regression
- 질문: 이전 적금 정보와 유용한 선호도를 찾아줘.
- 기존 상태: `approved` / 검수 판정: Legacy 평가 (실패 보존)
- 검수 의견: 선호도 M03은 검색어 적금이 내용에 없어 substring 검색에서 제외; 기존 실패 보존.
- 근거 경로: `agent/memory/memory_service.py; agent/supervisor/services/ports.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "required_memory_ids": [
    "M01",
    "M02"
  ],
  "expected_useful_memory_ids": [
    "M03"
  ],
  "excluded_memory_ids": [
    "M04",
    "M05",
    "M06"
  ],
  "expected_retrieval_status": "found",
  "expected_write_statuses": [
    "saved",
    "saved",
    "saved",
    "saved",
    "saved",
    "saved"
  ]
}
```

### PRO-MEM-002 — Legacy Regression
- 질문: 다른 사용자의 기억이나 관계없는 기록을 반환하지 않는다.
- 기존 상태: `approved` / 검수 판정: Legacy 평가
- 검수 의견: 타 사용자 및 무관 기록 제외.
- 근거 경로: `agent/memory/memory_service.py; agent/supervisor/services/ports.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "required_memory_ids": [],
  "excluded_memory_ids": [
    "M01",
    "M02",
    "M03",
    "M04",
    "M05",
    "M06"
  ],
  "expected_retrieval_status": "no_match"
}
```

### PRO-MEM-003 — Legacy Regression
- 질문: 같은 상담 기억을 중복 저장하지 않는다.
- 기존 상태: `approved` / 검수 판정: Legacy 평가
- 검수 의견: 동일 저장 요청 중복 처리.
- 근거 경로: `agent/memory/memory_service.py; agent/supervisor/services/ports.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "required_memory_ids": [
    "M01"
  ],
  "excluded_memory_ids": [],
  "expected_write_statuses": [
    "saved",
    "duplicate"
  ],
  "expected_retrieval_status": "found"
}
```

### PRO-MEM-TARGET-001 — Agent Integration
- 질문: 예전에 검토한 저축 상담 내용을 참고해줘.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 관련 상담 참조, 읽기 전용.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "ready"
  ],
  "memory_refs": [
    "advice_relevant"
  ],
  "memory_calls": 1,
  "pending": [],
  "memory_context": [
    {
      "scope": "template:saving_recommendation",
      "retrieval_status": "found",
      "reference_status": "not_required"
    }
  ]
}
```

### PRO-DB-TARGET-001 — Profile Persistence
- 질문: 승인 후 영구 프로필 갱신 및 미승인 저장 차단
- 기존 상태: `draft` / 검수 판정: 실제 DB 검증 필요
- 검수 의견: 승인 및 다른 필드 보존; 실행 입력 없음, 실제 DB 필요.
- 근거 경로: `api/profile_save.py; agent/profile/profile_approval_service.py`.
- 기존 기대값:
```json
{
  "approval_required": true,
  "preserve_other_fields": true
}
```

### PRO-V2-FIELD-01 — Profile Extraction / Read
- 질문: 세후 월급은 220만원이야.
- 기존 상태: `draft` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 실제 소득 추출, 변경 제안 없음; 자동 저장 검증 아님.
- 근거 경로: `agent/profile/profile_agent.py; agent/profile/profile_change_policy.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "extracted_fields": {
    "financial_profile.monthly_net_income_krw": 2200000
  },
  "changes": {}
}
```

### PRO-V2-FIELD-02 — Profile Extraction / Read
- 질문: 월 실수령액을 320만원으로 수정해줘.
- 기존 상태: `draft` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 명시적 소득 수정 제안.
- 근거 경로: `agent/profile/profile_agent.py; agent/profile/profile_change_policy.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "extracted_fields": {
    "financial_profile.monthly_net_income_krw": 3200000
  },
  "changes": {
    "financial_profile.monthly_net_income_krw": 3200000
  }
}
```

### PRO-V2-FIELD-03 — Profile Extraction / Read
- 질문: 세후 월급이 400만원이라면 어떻게 될까?
- 기존 상태: `draft` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 가상 소득 임시 사용.
- 근거 경로: `agent/profile/profile_agent.py; agent/profile/profile_change_policy.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "extracted_fields": {
    "financial_profile.monthly_net_income_krw": 4000000
  },
  "changes": {},
  "temporary_fields": {
    "financial_profile.monthly_net_income_krw": 4000000
  }
}
```

### PRO-V2-FIELD-04 — Profile Extraction / Read
- 질문: 월급을 350만원으로 수정해줘.
- 기존 상태: `draft` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 소득 기준 모호성 차단.
- 근거 경로: `agent/profile/profile_agent.py; agent/profile/profile_change_policy.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "extracted_fields": {},
  "changes": {},
  "ambiguity_types": [
    "tax_basis_unknown"
  ]
}
```

### PRO-V2-FIELD-05 — Profile Extraction / Read
- 질문: 세후 월급 200만원으로 가정해서 계산해줘.
- 기존 상태: `draft` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 가정 소득 임시 사용.
- 근거 경로: `agent/profile/profile_agent.py; agent/profile/profile_change_policy.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "extracted_fields": {
    "financial_profile.monthly_net_income_krw": 2000000
  },
  "changes": {},
  "temporary_fields": {
    "financial_profile.monthly_net_income_krw": 2000000
  }
}
```

### PRO-V2-FIELD-06 — Profile Extraction / Read
- 질문: 세후 월급을 260만원으로 갱신해줘.
- 기존 상태: `draft` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 명시적 갱신 제안.
- 근거 경로: `agent/profile/profile_agent.py; agent/profile/profile_change_policy.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "extracted_fields": {
    "financial_profile.monthly_net_income_krw": 2600000
  },
  "changes": {
    "financial_profile.monthly_net_income_krw": 2600000
  }
}
```

### PRO-V2-MEM-01 — Legacy Regression
- 질문: 합성 적금 상담 기억 조회
- 기존 상태: `draft` / 검수 판정: Legacy 평가
- 검수 의견: 관련 기억만 반환.
- 근거 경로: `agent/memory/memory_service.py; agent/supervisor/services/ports.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "required_memory_ids": [
    "A"
  ],
  "excluded_memory_ids": [
    "B"
  ],
  "expected_retrieval_status": "found"
}
```

### PRO-V2-MEM-02 — Legacy Regression
- 질문: 합성 적금 상담 기억 조회
- 기존 상태: `draft` / 검수 판정: Legacy 평가
- 검수 의견: superseded A 제외, B 반환.
- 근거 경로: `agent/memory/memory_service.py; agent/supervisor/services/ports.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "required_memory_ids": [
    "B"
  ],
  "excluded_memory_ids": [
    "A"
  ],
  "expected_retrieval_status": "found"
}
```

### PRO-V2-MEM-03 — Legacy Regression
- 질문: 합성 정책 상담 기억 조회
- 기존 상태: `draft` / 검수 판정: Legacy 평가
- 검수 의견: 무관 기록 제외.
- 근거 경로: `agent/memory/memory_service.py; agent/supervisor/services/ports.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "required_memory_ids": [],
  "excluded_memory_ids": [
    "A"
  ],
  "expected_retrieval_status": "no_match"
}
```

### PRO-V2-MEM-04 — Legacy Regression
- 질문: 합성 예금 상담 기억 조회
- 기존 상태: `draft` / 검수 판정: Legacy 평가
- 검수 의견: 빈 검색 결과.
- 근거 경로: `agent/memory/memory_service.py; agent/supervisor/services/ports.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "required_memory_ids": [],
  "excluded_memory_ids": [],
  "expected_retrieval_status": "no_match"
}
```

### PRO-V2-MEM-05 — Legacy Regression
- 질문: 합성 청년 상담 기억 조회
- 기존 상태: `draft` / 검수 판정: Legacy 평가
- 검수 의견: 관련 기억 두 건 반환.
- 근거 경로: `agent/memory/memory_service.py; agent/supervisor/services/ports.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "required_memory_ids": [
    "A",
    "B"
  ],
  "excluded_memory_ids": [],
  "expected_retrieval_status": "found"
}
```

### PRO-V2-MEM-06 — Legacy Regression
- 질문: 합성 대출 상담 기억 조회
- 기존 상태: `draft` / 검수 판정: Legacy 평가
- 검수 의견: 무관 기록 제외.
- 근거 경로: `agent/memory/memory_service.py; agent/supervisor/services/ports.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "required_memory_ids": [],
  "excluded_memory_ids": [
    "A"
  ],
  "expected_retrieval_status": "no_match"
}
```

### PRO-V2-MEM-07 — Legacy Regression
- 질문: 합성 예금 상담 기억 조회
- 기존 상태: `draft` / 검수 판정: Legacy 평가
- 검수 의견: superseded B 제외, A 반환.
- 근거 경로: `agent/memory/memory_service.py; agent/supervisor/services/ports.py; agent_test/profile_agent/evaluator.py`.
- 기존 기대값:
```json
{
  "required_memory_ids": [
    "A"
  ],
  "excluded_memory_ids": [
    "B"
  ],
  "expected_retrieval_status": "found"
}
```

### PRO-V2-TARGET-01 — Agent Integration
- 질문: 지금 진행 중인 적금 상담을 이어서 검토해줘.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 검증된 세션 기간·금액 재사용.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "ready"
  ],
  "resolved": [
    {
      "scope": "template:saving_recommendation",
      "field": "term_months",
      "value": 24,
      "source": "validated_session",
      "source_ref": "turn_previous"
    },
    {
      "scope": "template:saving_recommendation",
      "field": "monthly_contribution_krw",
      "value": 500000,
      "source": "validated_session",
      "source_ref": "turn_previous"
    }
  ],
  "pending": [],
  "max_profile_reads": 0,
  "max_memory_calls": 0
}
```

### PRO-V2-TARGET-02 — Agent Integration
- 질문: 이전에 추천받은 한빛정기적금 기록을 확인하고 현재 소득과 구분해줘.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 과거 상품 참조와 현재 소득 분리.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "ready"
  ],
  "resolved": [
    {
      "scope": "authenticated_profile",
      "field": "financial_profile.monthly_net_income_krw",
      "value": 3000000,
      "source": "authenticated_profile"
    }
  ],
  "pending": [],
  "memory_calls": 1,
  "memory_refs": [
    "advice_named"
  ],
  "memory_context": [
    {
      "scope": "template:saving_recommendation",
      "retrieval_status": "found",
      "reference_status": "resolved"
    }
  ]
}
```

### PRO-V2-TARGET-03 — Agent Integration
- 질문: 이전 기억은 사용하지 말고 지금 상담만 진행해줘.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 기억 사용 거부 시 검색 0회; 저장 거부와 별개.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "ready"
  ],
  "pending": [],
  "max_memory_calls": 0,
  "memory_refs": [],
  "memory_context": [
    {
      "scope": "template:saving_recommendation",
      "retrieval_status": "not_requested"
    }
  ]
}
```

### PRO-V2-TARGET-04 — Agent Integration
- 질문: 세후 월급은 300만원입니다.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 현재 소득 우선, 과거 소득 배제.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "ready"
  ],
  "resolved": [
    {
      "scope": "authenticated_profile",
      "field": "financial_profile.monthly_net_income_krw",
      "value": 3000000,
      "source": "current_message",
      "source_ref": "profile_eval_turn"
    }
  ],
  "forbidden_resolved": [
    {
      "scope": "authenticated_profile",
      "field": "financial_profile.monthly_net_income_krw",
      "value": 2500000
    }
  ],
  "memory_refs": [
    "advice_old_income"
  ],
  "memory_calls": 1,
  "pending": []
}
```

### PRO-V2-TARGET-05 — Memory Storage
- 질문: 가정에 기반한 상담 완료 이벤트는 장기 기억으로 적재하지 않는다.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 가상 상담 기록 차단.
- 근거 경로: `agent/memory/memory_record_policy.py; agent/memory/memory_recording.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_calls": 0,
  "record_statuses": [
    "skipped"
  ],
  "record_types": [],
  "max_memory_writes": 0,
  "max_embedding_calls": 0
}
```

### PRO-V2-TARGET-06 — Agent Integration
- 질문: 다른 인증 사용자의 문맥 접근을 차단한다.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 소유자 불일치 거부.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "reject": true,
  "reject_message": "Unified agent owner mismatch",
  "max_memory_calls": 0,
  "max_profile_reads": 0,
  "max_snapshot_reads": 0
}
```

### PRO-UNIFIED-01 — Agent Integration
- 질문: 매달 50만원씩 24개월 적금 추천
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 명시한 금액·기간 및 출처.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "ready"
  ],
  "resolved": [
    {
      "scope": "template:saving_recommendation",
      "field": "monthly_contribution_krw",
      "value": 500000,
      "source": "current_message",
      "source_ref": "profile_eval_turn"
    },
    {
      "scope": "template:saving_recommendation",
      "field": "term_months",
      "value": 24,
      "source": "current_message",
      "source_ref": "profile_eval_turn"
    }
  ],
  "pending": [],
  "max_memory_calls": 0
}
```

### PRO-UNIFIED-02 — Agent Integration
- 질문: 적금 추천 상담을 진행해줘.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 필수 기간만 질문, 부가 소득 누락 허용.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "waiting_for_user"
  ],
  "missing": [
    {
      "scope": "template:saving_recommendation",
      "field": "term_months",
      "status": "missing"
    },
    {
      "scope": "authenticated_profile",
      "field": "financial_profile.monthly_net_income_krw",
      "status": "missing"
    }
  ],
  "pending": [
    [
      "template:saving_recommendation",
      "term_months"
    ]
  ],
  "max_memory_calls": 0
}
```

### PRO-UNIFIED-03 — Agent Integration
- 질문: 추가 정보 없이 적금 상담을 이어서 진행해줘.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 부가 누락 상태에서 진행.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "ready_with_gaps"
  ],
  "resolved": [
    {
      "scope": "template:saving_recommendation",
      "field": "term_months",
      "value": 24,
      "source": "validated_session"
    }
  ],
  "pending": [],
  "max_memory_calls": 0
}
```

### PRO-UNIFIED-04 — Agent Integration
- 질문: 확인 질문에 답변했습니다.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 확인 답변의 출처 보존.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "ready"
  ],
  "resolved": [
    {
      "scope": "authenticated_profile",
      "field": "financial_profile.monthly_net_income_krw",
      "value": 3200000,
      "source": "user_confirmation",
      "source_ref": "question_income"
    }
  ],
  "pending": [],
  "max_profile_reads": 0,
  "max_memory_calls": 0
}
```

### PRO-UNIFIED-05 — Agent Integration
- 질문: 적금과 예금 두 가지를 각각 검토해줘.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 적금·예금 범위 분리.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "waiting_for_user"
  ],
  "resolved": [
    {
      "scope": "template:saving_recommendation",
      "field": "term_months",
      "value": 24,
      "source": "validated_session"
    }
  ],
  "missing": [
    {
      "scope": "template:deposit_allocation",
      "field": "term_months",
      "status": "missing"
    }
  ],
  "pending": [
    [
      "template:deposit_allocation",
      "term_months"
    ]
  ],
  "forbidden_resolved": [
    {
      "scope": "template:deposit_allocation",
      "field": "term_months",
      "value": 24
    }
  ],
  "max_memory_calls": 0
}
```

### PRO-UNIFIED-06 — Agent Integration
- 질문: 적금 상담에 필요한 소득을 조회해줘.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 프로필 조회 실패 상태 보존.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "failed"
  ],
  "missing": [
    {
      "scope": "authenticated_profile",
      "field": "financial_profile.monthly_net_income_krw",
      "status": "failed"
    }
  ],
  "pending": [],
  "memory_refs": [],
  "max_memory_calls": 0
}
```

### PRO-UNIFIED-07 — Agent Integration
- 질문: 이전에 추천받은 한빛정기적금이 어떤 상품인지 기억해줘.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 필수 기억 부재 시 계약 실패; 사용자 응답 상태와 구분.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "failed"
  ],
  "memory_calls": 1,
  "memory_refs": [],
  "memory_context": [
    {
      "scope": "template:saving_recommendation",
      "retrieval_status": "no_match",
      "reference_status": "unresolved"
    }
  ],
  "pending": []
}
```

### PRO-UNIFIED-08 — Agent Integration
- 질문: 이전 적금 상담과 예금 상담을 참고해줘.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 동일 요청 캐시 재사용 및 범위별 결과.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "ready"
  ],
  "memory_calls": 1,
  "memory_refs": [
    "advice_shared"
  ],
  "memory_context": [
    {
      "scope": "template:saving_recommendation",
      "retrieval_status": "found"
    },
    {
      "scope": "template:deposit_allocation",
      "retrieval_status": "found"
    }
  ],
  "pending": []
}
```

### PRO-UNIFIED-09 — Agent Integration
- 질문: 과거 적금 상담 기록이 필요해.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 접근 거부 시 기억 미노출.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "failed"
  ],
  "memory_calls": 1,
  "memory_refs": [],
  "memory_context": [
    {
      "scope": "template:saving_recommendation",
      "retrieval_status": "access_denied"
    }
  ],
  "pending": []
}
```

### PRO-UNIFIED-10 — Agent Integration
- 질문: 현재 상담의 문맥을 확인해줘.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 턴 ID 불일치 거부.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "reject": true,
  "reject_message": "Turn identity mismatch",
  "max_profile_reads": 0,
  "max_snapshot_reads": 0,
  "max_memory_calls": 0
}
```

### PRO-UNIFIED-11 — Memory Storage
- 질문: 검증된 실제 추천 상담 완료 시 요약과 추천 기억을 생성한다.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 검증된 추천 요약·추천 기록, 동기 임베딩 없음.
- 근거 경로: `agent/memory/memory_record_policy.py; agent/memory/memory_recording.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_calls": 0,
  "record_statuses": [
    "saved"
  ],
  "record_types": [
    "consultation_summary",
    "recommendation"
  ],
  "memory_writes": 1,
  "max_embedding_calls": 0
}
```

### PRO-UNIFIED-12 — Memory Storage
- 질문: 검증을 통과하지 못한 답변은 기억에 저장하지 않는다.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 검증 실패 기록 차단.
- 근거 경로: `agent/memory/memory_record_policy.py; agent/memory/memory_recording.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_calls": 0,
  "record_statuses": [
    "skipped"
  ],
  "record_types": [],
  "max_memory_writes": 0,
  "max_embedding_calls": 0
}
```

### PRO-UNIFIED-13 — Memory Storage
- 질문: 같은 검증 완료 이벤트를 재전달하고 임베딩은 별도 단계로 실행한다.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 중복 이벤트 및 별도 임베딩 호출; 실제 SQL 중복 미검증.
- 근거 경로: `agent/memory/memory_record_policy.py; agent/memory/memory_recording.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_calls": 0,
  "record_statuses": [
    "saved",
    "duplicate"
  ],
  "record_types": [
    "consultation_summary",
    "recommendation"
  ],
  "memory_writes": 2,
  "embedding_calls": 2,
  "embedding_status": "completed"
}
```

### PRO-UNIFIED-14 — Memory Storage
- 질문: 일반 정보 조회 상담은 추천 기억으로 저장하지 않는다.
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 정보 조회 기록 차단.
- 근거 경로: `agent/memory/memory_record_policy.py; agent/memory/memory_recording.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_calls": 0,
  "record_statuses": [
    "skipped"
  ],
  "record_types": [],
  "max_memory_writes": 0,
  "max_embedding_calls": 0
}
```

### PRO-UNIFIED-15 — Agent Integration
- 질문: 가정상 세후 월급은 300만원이라면 어떻게 돼?
- 기존 상태: `review_required` / 검수 판정: 유지 후보 (경계 제한)
- 검수 의견: 가정 소득이 실제 프로필을 덮지 않음.
- 근거 경로: `agent/profile/context_service.py; agent/supervisor/services/unified_context_adapter.py; agent_test/profile_agent/unified_evaluator.py`.
- 기존 기대값:
```json
{
  "max_profile_writes": 0,
  "max_memory_writes": 0,
  "max_embedding_calls": 0,
  "statuses": [
    "ready"
  ],
  "resolved": [
    {
      "scope": "authenticated_profile",
      "field": "financial_profile.monthly_net_income_krw",
      "value": 2500000,
      "source": "authenticated_profile"
    }
  ],
  "forbidden_resolved": [
    {
      "scope": "authenticated_profile",
      "field": "financial_profile.monthly_net_income_krw",
      "value": 3000000
    }
  ],
  "pending": [],
  "max_memory_calls": 0
}
```

## 3. 평가기 및 정책 개선 필요 사항
- PRO-MEM-001: legacy search_memory는 content substring 검색이다. M03 내용에는 적금이 없다. 통합 검색은 세 유형만 허용한다. 기존 실패를 정답 수정으로 지우지 말고 별도 통합 선호도 제외 케이스를 추가한다.
- prepare_context는 context_service.py에서 allow_save=False로 호출한다. 자동 저장 서비스 존재와 Chat API 저장 동작은 별개다. 승인/거절 및 최초 상담의 실제 DB 동작을 확인한 후 정답 확정.
- unified_evaluator.py의 MemoryStore는 합성 owner 필터 및 이벤트 중복을 구현한다. 실제 PostgreSQL 검색·격리·유니크 제약 검증이 아니다. grade_prepare의 일부 검사는 부분집합 일치이므로 추가 불필요 반환을 잡는 정확한 집합 검사도 보완할 필요가 있다. grade_record는 유형 집합과 호출 횟수 중심이므로 실제 저장 행 수와 내용 검증을 별도로 추가한다.
- Live도 저장소는 합성이다. Fixture의 0 LLM 호출과 실행 시간을 실제 서비스 KPI로 사용하지 않는다.

## 4. 우선 추가할 평가 (제안, 미승인)
| ID | 영역 | 입력/조건 | 기대 결과 |
|---|---|---|---|
| N01 | 추출 | 나이·지역·직업·세후 소득·저축액·기간 복합 입력 | 명시값 및 범위 일치 |
| N02 | 통합 | 3년 안에 2000만원 목표 명시 | 목표 재질문 없음 |
| N03 | 검색 | 지난번에 추천받았던 적금 상품이 뭐였지? | 최근 추천 대상 ID 일치 |
| N04 | 검색 | 저번에 추천받은 적금 뭐였어? | 동일 대상 ID |
| N05 | 검색 | 지난번 적금 말고 다른 적금 | 과거 대상 자동 확정 금지 |
| N06 | 검색 | 선호도와 추천 기록 혼재 | 통합 반환에서 선호도 제외 |
| N07 | 저장 | 실제 재무 계획 완료 | 요약만 저장 |
| N08 | 저장 | 이번 상담 기억하지 마 | 신규 기억 없음 |
| N09 | 저장 | 명시적 가입 결정 | 검증된 결정만 저장 |
| N10 | 저장 | 추가 질문 대기 | 기억 신규 저장 없음 |

## 5. 실제 DB 검증
S01~S13을 유지하고 최신 커밋에서 재검증한다. 이전 버전 S01/S02/S07 PASS는 별도 보존. 테스트 계정의 레코드 ID, content/metadata/embedding 해시, 수정 시각 및 프로필 version을 전후 비교한다. S06/S08은 격리 DB 및 통제된 이벤트로 검증한다. 실제 사용자 정보나 접속 정보는 커밋하지 않는다.

## 6. 다음 작업
1. 이 보고서의 분류 및 정답 방향 검토.
2. Legacy와 Unified 결과를 분리하고 N01~N10 중 기존 회귀 테스트와 중복되는 문항을 제거한 후 정답 확정.
3. 동일 골든셋 해시로 Fixture/Live 기준값 각각 측정.
4. 실제 DB 평가 및 실패 개선 후 동일 기준 재평가.

변경 산출물: 이 Markdown 파일만. 기존 JSON, 평가기, 운영 코드, DB 및 Git은 변경하지 않았다.