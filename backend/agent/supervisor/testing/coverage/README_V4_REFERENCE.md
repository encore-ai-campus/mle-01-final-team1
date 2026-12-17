# Supervisor v4 — Staged Decision / Locked Template Runtime

## 기준 및 교체 범위

기준은 제공된 `supervisor_adaptive_replacement.zip`과 `supervisor_coverage_design_v3.zip`이다.
기존 전체 폴더를 보존하고 필요한 모듈을 추가·수정한다. 공개 진입점, `.compat`,
기존 외부 State/Graph/Agent I/O 및 `context.resolve.v1` 계약의 필드 구조를 유지한다.
다른 팀의 파일, 저장소의 기존 `backend/agent_test` 골든셋, 환경변수 및 CI는 변경하지 않는다.

## 운영 처리 원칙

1. 검증된 정확한 단일 조회/계산은 native fast path(0회). 나머지는 Decision 1차에서
   일반 템플릿(PASS) 또는 전략 시나리오 하나를 선택한다.
2. 전략의 고정 분기는 기존 registry/recipe가 정한다. 명시적 추가 요청이 있는 경우에만
   Decision 2차를 호출하며, 서버의 분기별 허용표에서 일반 업무를 선택한다.
   추가 요청과 선택의 인용문을 검증하고 상위 전략 변경을 거부한다. 실제 지원 대상은
   공시/공개 정보의 보조 조회이며, 개인화·금융 연계 확장은 외부 계약 검증 전 허용하지 않는다.
3. 확정 이후 `composer`가 필수/부가 정보 요구를 만들고, 기존 통합 Profile 포트로 전달한다.
   확인된 scope/field/value만 사용한다. 정보가 없으면 기존의 확인 질문 또는 안전한 오류로 처리한다.
4. `locked_runtime` 및 `adaptive`가 조건 충족에 따라 레시피·업무 DAG·전달문을 구성한다.
   확정 ID, 분기, 의존 관계를 LLM으로 다시 작성하거나 임의 변경하지 않는다.
5. 기존 Reason/Plan/Finalize, 상위 Validator/Dispatcher 및 Final Advice를 유지한다.
   Reason 노드는 기존 그래프 인터페이스를 위한 확정 결정 소비 노드이며 Planner 호출이 아니다.
6. `Supervisor.from_env()`는 strict 실행 경로를 사용한다. Decision 모델은 해당 selector 실행에
   HTTP 시도 최대 2회(실패 포함), 재시도용 Planner 호출 0회. 보호·오류 경로도 Planner 대신
   검증된 기존 계획 처리 또는 차단. 이전 단위 테스트/개발 호환을 위해 명시적으로 주입된
   `decide` callable을 쓰는 legacy 생성자 경로는 남아 있다. 생산에서 사용하지 않는다.
   외부 Profile/Fund/Product/Policy/Final Advice의 자체 모델 호출은 이 상한에 포함되지 않는다.
   서로 다른 Supervisor 인스턴스에서의 전체 turn 예산은 상위 Graph 실행 정책도 함께 확인해야 한다.

## 실제 등록 및 지원 상태

- 기존 47 ID 보존 + 일반 계산 4개 + 전략 후보 3개 = 54개 고유 ID.
- 전략 시나리오 15개 + 기존 roadmap/complementary 4개 = 19개 시나리오 정의.
- 이 가운데 기존 전략 2개와 신규 전략 3개는 `guidance_only`로 등록하여 선택/명세는 가능하지만
  실제 DAG 발행은 금지한다. 다른 기존 전략도 기존 인증·계약 검증 조건을 통과해야 한다.
- 새 일반 계산은 제한된 Fund 레시피를 연결한다. 새 외부 반환·전달 계약은 추가하지 않는다.

| ID | 이 버전에서 추가한 제한 경로 |
| --- | --- |
| existing_contract_projection | 단일 계약의 확인된 비용 차감 전 해지 정산금, 원금, 비용/환수금으로 정산. 유지 만기 전망은 아직 미지원 |
| loan_prepayment_calculation | 단일 대출의 확인된 금리, 상환 방식, 잔여 기간, 즉시 상환액, 수수료, 변경 기간 기반 요청 |
| loan_capacity_calculation | 월 상환 예산, 명시 상한, 지정 금리·기간·상환 방식의 원금 역산. 은행 승인/DSR 아님 |
| asset_projection | 단일 현금흐름, 명시된 가격 일정 가정, 부채 없음, 신규 이벤트 없는 경우의 전망 요청 |
| savings_plan_comparison | guidance_only: 분기별 납입액·기간 전달 검증 필요 |
| housing_cost_comparison | guidance_only: 월세/전세의 보증금·자금·비용·선행 결과 바인딩 필요 |
| multi_contract_reallocation | guidance_only: 다중 계약 식별자·금액 및 공통 예산 검증 필요 |
| goal_debt_allocation / goal_funding_comparison | 기존 guidance_only 유지 |

신규 일반 계산의 레시피 생성/검증은 테스트했지만 실제 Profile과 Fund의 입력 바인딩 및
Final Advice의 신규 ID 전략 매핑까지 검증한 것은 아니다. 통합 Profile 어댑터의 scalar alias와
외부 Fund 입력 스키마가 아직 호환되지 않는 경우 발행/계산이 보류될 수 있다.

### 기존 레시피 세분화 및 연속 상담

- 금융 목표: 필요 월 납입액, 이자 미반영 기간 역산(명시 검토 상한 필요), 월 납입액을
  기준으로 목표 달성 여부 및 부족액. 명시적인 이자 포함 역산은 근거 전달 계약 검증 전 차단.
- 예금: 사용자가 확정한 예치 원금과 기간을 명시한 경우, 전체자금/비상금을 임의 추정하지 않는다.
- 부가 프로필을 이용한 기존 업무 강화 및 기존 대환 조건부 조회 레시피 유지.
- 같은 상담의 확인된 scalar 조건 승계에 금융 목표를 추가. 저장된 검증 route를 재개하고
  기존 plan retry는 기존 DAG만 대상으로 처리. `new` 상담의 이전 수치 자동 승계 금지.
- 분기 선택·이전 전략 변경·다중 목표 간 수치 공유 및 동일 템플릿의 서로 다른 금액을 가진
  반복 인스턴스, 분기 간 Fund 결과의 자동 연계는 아직 완전한 지원이 아니다. 명시적 결과
  재사용을 보장하는 일반 Plan Diff 엔진도 아직 구현하지 않았다.
- 모호성 확인 답변은 기존 서버 검증 응답 및 새 주제의 안전한 조건에서만 재분류한다.
  기존 승인·과거 상담 보호 경로를 전부 재현하지 못했으므로 실제 백엔드 회귀 확인이 필요하다.
- 기존 Product catalog의 전세자금대출 외 상품 검색은 추정하지 않는다. 대출 검색의 유형이
  불명확하거나 미지원 유형인 경우 안전한 오류가 발생할 수 있다. 사용자 지정 독립 대출 계산은 구분.

## 구성

```text
supervisor/
  supervisor_main.py          # 기존 공개 진입점
  .compat/                    # 기존 import 호환
  engine/
    controller.py             # strict 운영 기본값, 기존 인터페이스
    decision/staged.py         # 1차/2차 선정 계약
    decision/selector.py       # Decision 모델 호출 상한
    execution/strict_runtime.py # 운영 entry/recovery의 Planner 차단
    execution/native_runtime.py # Profile, compile, native publish 연결
    execution/locked_runtime.py # 확정 선택에 대한 deterministic DAG
  planning/
    tasks/registry.py          # ID 및 요구사항 원본
    tasks/compiler.py          # 레시피 컴파일
    tasks/coverage.py          # 신규 단일 계산 레시피/안전 경계
    tasks/recipes/             # 업무 정의
    scenarios/                # 시나리오와 분기 고정·선택·조건부 업무
    semantic/                 # 선택 카탈로그, 요구사항 조립
    adaptive.py               # 부가 조건 적용과 DAG 조립
  context/                    # 통합 Profile / 연속성
  services/                   # 기존 포트 및 모델 설정
  testing/
    regression/               # 기존/신규 회귀 검사
    coverage/design_v3/       # 설계 명세 및 검수 질문 스냅샷(실행 원본 아님)
    coverage/check_isolated.py # 폴더 단독 순수 테스트용
```

기존 `planning/tasks/flows.py`의 legacy preview metadata 및 fixture 경로는 호환용으로
남겨 둔다. 운영 실행의 권한과 지원 상태는 strict_runtime / locked_runtime 및 registry가 결정한다.

## 적용 (PowerShell, 저장소 루트)

```powershell
$repo = git rev-parse --show-toplevel
if ($LASTEXITCODE -ne 0) { throw 'Not in repository' }
$target = Join-Path $repo 'backend\agent\supervisor'
$stage = Join-Path $env:TEMP ('supervisor_stage_' + [guid]::NewGuid().ToString('N'))
$backup = Join-Path $env:TEMP ('supervisor_backup_' + [guid]::NewGuid().ToString('N'))
Expand-Archive -LiteralPath "$env:USERPROFILE\Downloads\supervisor_v4_replacement.zip" -DestinationPath $stage -ErrorAction Stop
if (!(Test-Path "$stage\supervisor\supervisor_main.py") -or !(Test-Path "$stage\supervisor\engine\decision\staged.py") -or !(Test-Path "$stage\supervisor\.compat") -or !(Test-Path $target)) { throw 'Invalid source or target' }
Move-Item -LiteralPath $target -Destination $backup -ErrorAction Stop
try { Move-Item -LiteralPath "$stage\supervisor" -Destination $target -ErrorAction Stop }
catch { if (!(Test-Path $target)) { Move-Item -LiteralPath $backup -Destination $target }; throw }
Write-Host "Backup: $backup"
```

백엔드가 실행 중이면 먼저 종료한다. 기존 로컬 작업까지 백업되는 전체 폴더 교체 방식이며
GitHub 브랜치·커밋·푸시 작업은 하지 않는다.

```powershell
Set-Location "$repo\backend"
uv run python -m pytest agent/supervisor/testing/regression/test_locked_adaptive.py agent/supervisor/testing/regression/test_profile_prepare_contract.py agent/supervisor/testing/regression/test_staged_decision.py agent/supervisor/testing/regression/test_coverage_runtime.py -q
uv run python -m pytest agent/supervisor/testing/regression -q
Set-Location $repo
uvx ruff check backend/agent/supervisor
git diff --check
git status --short
```

로컬 통합 회귀와 기존 live 골든셋 평가 전에는 main 병합하지 않는 것을 권장한다.
기존 회귀 기대값 중 Planner fallback을 전제한 경우는 설계 변경으로 실패할 수 있다.
실패 시 수정된 폴더를 프로젝트 외부로 이동한 다음 `$backup` 원본을 `$target`에 복원한다.

## 검증 수준

`testing/coverage/VERIFICATION.md`에 실제 실행 및 미실행 항목을 구분하여 기록한다.
이 ZIP은 전체 폴더 교체가 가능한 개발본이지 전체 상담 운영 인증 완료본이 아니다.
