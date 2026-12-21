# 데이터 스키마

train.json/dev.json/test.json은 JSON 배열. 행의 `input`만 모델에 전달하고 `output`을 정답으로 사용한다. 카탈로그는 프로그램이 `input`에 더한다. ID, group_id, kind, 정답은 사용자 프롬프트에 넣지 않는다.

```json
{
  "id": "example-only",
  "group_id": "family:example",
  "kind": "strategy",
  "input": {
    "question": "현재 적금을 유지할지 중도해지해서 다른 적금으로 바꿀지 비교해줘.",
    "recent": []
  },
  "output": {
    "route": "template",
    "selections": [{"template_id": "contract_switch"}]
  }
}
```

상담 문맥이 있는 경우 input에 `active_consultation` (template_ids, objective, scenarios), `recent` (role, content) 등을 사용한다. 활성 ID는 실제 primary input과 동일한 제한된 문맥이다. 새 분기 ID나 세부 지시문은 학습 정답에 없으며 제어 Route는 빈 selections를 가진다.

공식 KPI 골든셋 원본 및 정답은 포함하지 않았다. `protected_fingerprints.json`에는 71문항의 정규화 정확 중복 방지용 FNV-1a 32bit 지문만 저장한다. 실제 사용자 정보나 API 키는 포함하지 않는다. 분할은 원본 패턴 단위, 슬롯 값도 분리한다. 독립 시험은 모델 선정에 사용하지 않는다. 데이터 출처는 합성 패턴 + 값 변형 및 별도 직접 구성 질문이며 자동/표본 검토는 외부 전문가 독립 라벨링을 대체하지 않는다.
