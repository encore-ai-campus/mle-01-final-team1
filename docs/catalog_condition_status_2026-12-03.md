# 검색 조건 판정 일원화 및 상담 확인 문구 개선

## 적용 기준과 범위

- 기준 저장소: `encore-ai-campus/mle-01-final-team1`, main `579b9b2ddc32826f4eb18ee6f2572b00b17fa9e9` (PR #58, 2026-12-03 17:31 KST).
- 원격 브랜치/커밋/DB 스키마/환경변수/인증/프로필 등록/저장 기능 변경 없음.
- 기존 파일 17개를 대상으로 하는 unified diff와 신규 공통 모듈·회귀 테스트·본 문서를 제공한다. 패치 실행기는 변경 전 Git blob 해시 및 patch context를 확인하고 전체 수정 Python 파일을 컴파일한 뒤 적용한다.
- 적용 실행기는 기존 로컬 작업 파일을 무조건 덮지 않는다. 기준 파일이 다르면 멈추며, 관련 없는 편집을 보존해야 하는 경우에만 `--allow-context`를 명시적으로 사용할 수 있다.

## 설계 원칙

검색기의 **성공한 상세 조회**가 공시 조건 판단의 기준이다. `key_attributes.catalog_conditions` (`catalog_conditions.v1`)를 후보 단위로 생성하며, 기존 `conditions`, `conditions_complete`, `eligibility`, `availability`, 금리 옵션과 evidence ref 계약을 유지한다. `conditions_complete=False`를 실제 전체 요건 확인으로 강제 변경하지 않는다. 새 판정 범위 `eligibility.assessment_scope=catalog_record`는 자료 범위 내 평가이지 기관의 실제 심사 완료가 아니다.

| 검색 결과 | 내부 판정 | 상담 처리 |
|---|---|---|
| 가입 제한 없음 / 소득 제한 없음 / 연령 제한 N | `no_restriction` | 추가 조건 없음으로 진행 |
| 우대조건 없음 | `no_preferential_condition` | 별도 우대조건 없음 |
| 명시적인 예치·납입 상한 없음 | `no_limit` | 상한 검증을 새로 요구하지 않음 |
| 성공한 상세 조회에서 선택 조건 값이 null/빈 문자열/미기재/미공시 | `not_listed` | 추가 제한이 기재되지 않은 것으로 진행. 무한 한도 또는 실제 자격 보장은 하지 않음 |
| 원문에 실제 제한/조건이 기재됨 | `disclosed` | 실제 제한만 프로필·질문과 비교. 확인된 불충족 및 필수 조건 검증 유지 |
| 명시적 미확인, 잘못된 코드, 모순, 데이터 절단 | `unknown`/`ambiguous` | 실제 해당 항목만 확인 |
| 상세 조회 실패 또는 preview | 새 판정 미생성 | 기존 보수적 검사 유지, 조회 실패를 조건 없음으로 취급하지 않음 |

공시 상품 `join_restriction_code=1`은 기존 처리의 제한 없음 코드 해석을 보존하며, 코드 2/3 등 실제 제한 분류와 빈 가입 대상/명시적 제한 없음이 충돌하면 확인 대상으로 유지한다. 정확한 필드 원문과 근거만 사용하며, 복합 문장 내 `없음` 부분 문자열만으로 자동 무제한을 선언하지 않는다. 연령 N과 기본값 숫자의 구분도 기존 설계를 유지한다. 정책 `APPLIES_TO` 관계는 적용 지역이며 거주 요건의 자동 증명이 아니다.

## 전달 흐름

1. Neo4j mapper에서 상세 레코드의 선택 조건을 한 번 정규화한다. 조회 횟수·벡터 검색·후보 상한·쿼리를 변경하지 않는다.
2. Product/Policy 공통 엔진에서 정량 조건 불충족, 실제 미확인과 판매 상태를 구분한다. 판매 상태 unknown만으로 자료상 가입 조건까지 needs_check로 바꾸지 않는다. expired/upcoming 추천 제외는 유지한다. 근거 없는 일괄 review_checks를 제거하며, 명시적인 필수 검색 조건은 기존 fail-closed 검증을 유지한다. 이미 matched인 텍스트 조건에 미확인 메모를 추가하지 않는다.
3. Fund 입력 어댑터에서 미기재/명시적 없음인 한도의 일반 경고를 생략한다. 확인된 한도 초과, 필수 금리/기간/단위, 세율·복리주기 가정 및 계산 수식은 변경하지 않는다. 기본·최고금리 동일 및 별도 우대조건 없음/미기재인 경우 중복 우대조건 경고를 생략한다. 공시 후보의 자격 판정이 실제 정책 지급 확정액으로 승격되지 않도록 유지한다.
4. Evidence는 새 판정 범위 및 원본 근거를 확인한다. Reflection은 공시 선택 조건의 미기재만으로 재검증/재계획을 요구하지 않는다.
5. Final Advice (일반 LLM/공시금리 빠른 경로/안전 fallback)는 검색기의 판정과 참조를 사용한다. 후보명에 일괄 자격·모집 경고를 붙이지 않으며, 실제 미확인/질문 필수 정보만 전달한다. 기존 Output Guard의 수치/원문 토큰 검증은 유지한다.
6. 화면 생성과 프론트는 동일 `condition_assessment`를 사용한다. 가입 대상·우대·정책 소득·연령 상태와 판매 상태를 분리하고, 상세에 예치/납입 한도를 표시한다. 검증된 계산·후보별 시나리오 연결·저장 버튼은 유지한다.

## 예시

공시 예금: 가입 대상 제한 없음, 별도 우대조건 없음, 기본/최고금리 4.21%, 예치 한도 미기재, 판매 상태 unknown.

- 상품 카드: 가입 대상 제한 없음 / 별도 우대조건 없음 / 판매·모집 상태 미확인
- 상세: 예치 한도 - 별도 조건 기재 없음
- 재무 계산: 사용자 예치액과 확인된 금리·기간에 따른 예상치; 과세/복리주기 등 실제 사용된 가정은 유지
- 검색 작업: 단순히 선택 조건의 미기재나 판매 unknown만으로 partial 처리하지 않음. 요청한 필수 조건/수치/근거가 미확인인 경우의 partial은 유지.

## 적용 및 검증

패치 ZIP을 별도 폴더에 해제한 뒤 프로젝트 루트에서 다음 명령을 실행한다 (`$patch`는 실제 해제 위치).

```powershell
$patch = "$env:USERPROFILE\Downloads\condition_status_patch\apply_condition_status.py"
python $patch --repo . --check
if ($LASTEXITCODE -eq 0) { python $patch --repo . }
git status --short
git diff --stat
```

덮어쓰기 전용 ZIP을 원하는 경우 로컬 소스에서 완성 파일을 생성할 수 있다. 이 명령은 프로젝트 파일을 수정하지 않는다.

```powershell
python $patch --repo . --export "$env:USERPROFILE\Downloads\condition_status_overlay.zip"
```

생성된 ZIP은 `backend`, `frontend`, `docs` 구조로만 구성되며 프로젝트 루트에 덮어쓸 수 있다. 기존 브랜치에 관련 변경이 있다면 복사 전 diff 확인이 필요하다.

회귀 테스트(설치된 의존성으로, 실제 DB/API 키 없이):

```powershell
cd backend
uv run python -m unittest discover -s tests -p "test_catalog_condition*.py" -v
uv run python -m unittest discover -s tests -p "test_presentation_phase3.py" -v
uv run python -m unittest discover -s tests -p "test_final_stabilization.py" -v
cd ../frontend
node --test tests/consultation-view.test.cjs tests/catalog-condition-view.test.cjs
npm run build
```

실제 테스트 상담에서는 명시적 없음, 빈 선택 조건, 실제 가입 제한, 필수 사용자 정보 누락, 실제 한도 초과, 판매 종료, 정책 연령·소득 제한 각각을 확인한다. 로그의 검색 후보 `catalog_conditions`, `eligibility`, `availability`, `search_meta.outcome`과 최종 카드 `condition_assessment`가 일치하는지 비교한다.

## 제작 환경의 검증 범위 및 제한

- 기준 GitHub 소스를 커넥터로 조회하여 기존 17개 파일의 35개 패치 hunk 원본 라인 문맥 체크섬을 모두 일치 확인했다.
- 순수 Python 조건 판정 회귀 22개를 실제 실행하여 통과했다.
- 프론트 표시 헬퍼의 기준 코드와 수정 코드를 이용한 독립 테스트 5개 및 TypeScript 타입 검사를 통과했다.
- 원본 hunk 문맥을 복원한 테스트용 파일에 패치를 적용하여 17개 파일, 35개 hunk 적용을 확인했다. 전체 저장소를 대상으로 한 적용 시험과는 구분된다.
- 전체 저장소 clone과 실시간 Neo4j·OpenAI 호출은 제작 환경의 네트워크/실행 제약으로 수행하지 못했다. 기존 전체 백엔드 테스트 및 프론트 빌드는 로컬 적용 후 수행해야 한다.
- `not_listed`는 성공한 상세 레코드의 선택 조건에만 적용한다. 수집 단계에서 실제로 누락된 제한까지 없다고 보장할 수 없으며, 전체 DB의 문자열 분포 및 수집기별 공란 규칙은 실데이터로 확인하는 것이 좋다.
