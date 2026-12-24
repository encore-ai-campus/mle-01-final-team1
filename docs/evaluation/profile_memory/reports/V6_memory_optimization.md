# Profile·Memory V6 — Memory 검색 효율 검증

기준: main `83622e4` (V5 병합 후), 브랜치 `jo/profile-memory-retrieval`.

## 분석과 변경

Supervisor의 `bind_chat_context`는 필요한 경우에만 Profile의 `prepare_context`를 호출한다. `execute_supervisor_context`는 명시된 memory scope를 `retrieve_scoped_memory`에 전달한다. 이 어댑터는 `none` 및 장기기억 비허용을 이미 생략하며, 요청 내부 캐시도 있다. `retrieve_consultation_memory`는 검색 모드와 필터를 결정하고, `PostgresMemoryService.search_consultation_memories`가 메타데이터/키워드 SQL 또는 벡터 경로를 실행한다. 벡터 경로에서는 query embedding을 생성하고 소유자·유형·시점 필터와 cosine 점수로 조회한다. `select_relevant_memories`는 origin, status, score를 확인하고 memory_id 중복을 제거하며 최대 3개를 반환한다. Scoped 어댑터는 긴 content를 1200자로 제한하고 reference_only로 Supervisor에 전달한다.

실제 중복 원인은 `backend/agent/profile/scoped_memory_adapter.py`의 캐시 키에 purpose 문자열이 들어가는 점이다. 동일한 사용자와 검색 옵션(질의, 모드, 유형 및 메타데이터 필터)이어도 상담 scope마다 purpose 문구가 다르면 동일 검색을 반복했다. 검색 결과 필터에는 purpose가 사용되지 않고 query와 필터가 사용되므로, 캐시 키에서 purpose만 제거했다. 동일한 query가 아니면 그대로 별도 검색한다. 기존 request-local 수명과 사용자 격리는 유지한다.

키워드 판정, 저장 정책, pgvector 스키마 및 인덱스는 건드리지 않았다. `if_relevant`의 검색 필요성 자체를 문장 표면형으로 새로 결정하지 않았다. 필요한 과거 기억의 누락 위험을 늘리지 않기 위해서다.

## 동일 조건 Offline 비교

| 지표 | Baseline | V6 |
|---|---:|---:|
| 관련 Memory 모듈 테스트 | 123 통과 | 124 통과(신규 1) |
| 동일 query, 다른 purpose의 mock 검색 호출 | 2 | 1 |
| 동일 요청의 중복 embedding 가능 호출 | 2 | 1 |
| 동일 요청의 중복 Repository 가능 호출 | 2 | 1 |
| 기존 Memory Fixture 3문항 | 통과 2, 기존 실패 1 | 통과 2, 기존 실패 1 |

동일 요청 내 중복 호출 수는 기존 캐시 조건과 새 단위 테스트를 기반으로 한 mock 경계 값이다. 실제 SQL Query Count, embedding API 요청 수, DB latency, context token 수는 측정하지 않았다. 고정된 검색 결과를 쓰는 Fixture만으로 Memory Precision·Recall·F1 또는 Recall@K의 실사용 향상을 주장할 수 없다. 관련성 판정·정렬·결과 상한은 그대로다. 기존 실패 문항은 변경 없이 유지되며 점수를 바꾸지 않았다.

검색 실패, 다른 사용자, 서로 다른 질의와 메타데이터 필터는 기존 경로를 따른다. 현재 Profile을 과거 기억으로 덮어쓰는 코드는 변경하지 않았다. 저장 유형 consultation_summary(Upsert), recommendation(Append), user_decision(Append) 및 user_preference 미저장 정책을 유지했다.

## 파일

- `backend/agent/profile/scoped_memory_adapter.py`: 동일 검색의 캐시 키에서 결과에 영향 없는 purpose 제거
- `backend/tests/test_scoped_memory_adapter.py`: 다른 purpose·같은 query가 한 번만 검색되는지 검사

## PR 초안

제목: `profile: reuse identical scoped memory searches across purposes`

본문: 같은 사용자 요청에서 memory scope의 상담 목적 문구만 다른 동일 검색이 두 번 실행되던 문제를 수정했습니다. 요청 단위 캐시가 query와 필터가 같은 검색 결과를 공유하며, scope별 출력과 required reference 처리는 각각 수행합니다. 변경 모듈 테스트 124개 통과, 기존 Memory Fixture 3문항 상태·점수 동일입니다. 실제 DB/임베딩 API 지표는 미측정입니다.

## 적용 및 커밋 준비

ZIP을 압축 해제한 폴더에서 기준 커밋이 `83622e4`인지 확인하고 패치를 적용한다. `profile_check.txt`, `.env`, Private 검색 결과는 Git에 추가하지 않는다.

```powershell
git switch jo/profile-memory-retrieval
git rev-parse --short HEAD
git apply --check .\profile_memory_v6.patch
git apply .\profile_memory_v6.patch
git diff --check
git add backend/agent/profile/scoped_memory_adapter.py backend/tests/test_scoped_memory_adapter.py docs/evaluation/profile_memory/reports/V6_memory_optimization.md docs/evaluation/profile_memory/evidence/v6
git diff --cached --stat
git commit -m "profile: reuse identical scoped memory searches"
```

실제 DB/embedding API 평가는 로컬의 격리된 테스트 환경이 준비되었을 때 Baseline과 V6 각 한 번만 수행한다. 공용 DB를 대상으로 실행하지 않는다.
