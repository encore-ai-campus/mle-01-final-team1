# Profile V1 반복 측정 도구

운영 코드를 변경하지 않는 독립 실행 스크립트다. Python 3.12 이상과 프로젝트의 기존 가상환경/python-dotenv를 사용한다. 이 도구 작성 환경에서는 네트워크를 호출하지 않았다.

- `repeat.py`: 새 격리 복제본 두 개를 만들고 V0 → V1 순서로 3회씩 실행한다.
- `safety.py`: 이전 보고서의 자연어 9개를 각각 V0 → V1에서 실제 모델로 실행한다.
- `aggregate.py`: 반복 측정 결과를 오프라인 집계한다.

## 격리와 설정

원본 브랜치가 `jo/profile-memory-improvement`이고 HEAD가 `2addb81`인지 검사한다. V0는 해당 커밋, V1은 현재 추적 파일과 Git에서 제외되지 않은 미추적 파일을 별도 복제본에 복사해 만든다. 작업 파일 삭제도 복제본에만 반영한다. 원본 checkout/reset/clean/commit/push는 하지 않는다. 심볼릭 링크는 중단한다. 무시된 `.env`, 가상환경, 이전 보고서는 복사하지 않는다. 실행 출력은 존재하지 않는 새 경로를 요구한다.

원본 `backend/.env`와 부모 프로세스 환경을 한 번 병합해 모든 자식 프로세스에 전달한다. 환경변수가 `.env`보다 우선한다. 같은 Python 실행 파일, 모델 환경, timeout=180, judge=False, trace_level=summary, 전체 52문항을 사용한다. 골든셋과 Profile 평가기·공통 평가 코드의 파일 해시가 두 버전에서 다르면 실행을 중단한다. 원본 `.env`가 가리키는 DB를 사용하지 않고 기존 Profile 평가기의 합성 저장소 경로만 사용한다. 안전성 스크립트는 추출 파이프라인만 호출한다.

`identity.json`에 실제 소스 파일 해시, Python 버전 및 일부 비밀이 아닌 모델 설정을 기록한다. API 키는 기록하지 않는다. 모델 별칭 뒤의 서버 모델 변경까지 고정할 수는 없다. 원본에서 평가 코드를 추가 수정한 경우에는 비교 전 동일성 검사를 통과하도록 사람이 검토해야 한다. 자동으로 평가 코드를 바꾸지 않는다.

## PowerShell 실행

이 폴더를 원본 저장소의 `tools/profile_benchmark`에 복사한 뒤 아래 명령을 실행한다. 기존 V1 작업 파일에는 손대지 않는다. 결과는 TEMP 하위의 새 폴더에만 생성한다. 네트워크가 차단된 환경에서는 마지막 `--execute` 실행 명령을 사용하지 않는다.

```powershell
cd C:\Users\Playdata\Desktop\mle-01-final-team1
$benchPython = (Resolve-Path '.\backend\.venv\Scripts\python.exe').Path
$benchStamp = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
$benchRun = Join-Path $env:TEMP "profile_repeat_$benchStamp"
$benchSafety = Join-Path $env:TEMP "profile_safety_$benchStamp"
# 먼저 계획 확인: API 호출 없음
& $benchPython tools/profile_benchmark/repeat.py --repo . --out $benchRun
& $benchPython tools/profile_benchmark/safety.py --repo . --out $benchSafety
# 네트워크 사용이 가능한 원본 환경에서 실행
& $benchPython tools/profile_benchmark/repeat.py --repo . --out $benchRun --execute
if (Test-Path "$benchRun\manifest.json") {
    & $benchPython tools/profile_benchmark/aggregate.py "$benchRun\manifest.json" --out "$benchRun\aggregate.json"
}
# 반복 평가 로그에 API/네트워크 오류가 없을 때 별도로 실행
& $benchPython tools/profile_benchmark/safety.py --repo . --out $benchSafety --execute
```

반복 평가에서 오류가 났다면 안전성 실행 명령은 실행하지 말고 환경을 먼저 확인한다. 각 도구는 오류 이후 후속 실행을 중단하고 자동 재시도하지 않는다. 이미 시작된 전체 52문항 평가 내부의 오류 처리·전송 재시도는 기존 평가/운영 코드 그대로다. 도구가 이전에 생성한 디렉터리를 다시 사용하면 중단한다. 재실행 시 새 시간값으로 새 출력 폴더를 사용한다.

## 결과 해석

`manifest.json`은 실행마다 생성된 정확한 새 보고서 경로를 가리킨다. 기존 결과에서 최신 폴더를 추측하지 않는다. 로그, `identity.json`, 단계별 manifest도 남긴다. 프로세스 실패, 52문항 미완료, execution_error/not_run, 모델 오류가 있는 실행은 성능 비교에서 제외한다. 예상된 Legacy failed와 not_supported는 오류 실행 제외 사유가 아니다.

`aggregate.json`에는 실행별 공식/진단 통과율과 분모, Fallback/Classification/전체 LLM 호출, 토큰, 전체 및 통합 Profile Latency가 들어간다. 통합 Profile은 `observations.boundary == unified_profile_v1_real_logic_isolated_storage`인 모든 문항으로 정의한다. prepare_context와 record_memory를 모두 포함한다. 전체 Latency에는 52문항 모두를 포함하며 API 오류 실행은 통째로 제외한다. p95는 기존 평가기와 같은 nearest-rank 방식이다.

정상 V0/V1가 모두 있는 같은 회차만 종합 비교에 사용한다. 실행별 수치와 그 평균·중앙값을 제공하며 p95의 평균/중앙값은 전체 샘플을 합친 p95와 구분한다. 토큰이 누락되면 0으로 채우지 않는다. 기존 Legacy 행의 비계측 모델 사용량을 새로 추정하지 않는다. 모델별 토큰 관측은 기존 평가기 범위에 제한된다.

문항별 상태/점수/진단 변화, 기존 pass check가 fail·review·누락으로 바뀐 경우, critical check가 누락되거나 critical 속성이 제거된 경우를 기록한다. 상태나 점수의 상승도 변화로 표시하므로 `changes_and_regressions`의 모든 행이 퇴행은 아니다. 같은 회차의 고유 case_id끼리 비교하며, 누락 문항도 기록한다. 원래 존재한 실패를 새 회귀로 세지 않는다.

안전성 결과에는 raw Fallback 후보, 병합된 extraction, classification, normalized information, evidence를 담은 파이프라인 반환 전체와 사용량을 저장한다. 나이·주체 및 불명확 소득 일부에 독립적인 자동 기대 조건을 적용하고, 모든 입력의 수동 검토 기준도 제공한다. 근거가 verified가 아닌 항목은 `evidence_issues`에 별도 기록한다. API 오류는 정상 비교에서 제외한다. V0와 V1의 전체 파이프라인 결과가 같은지도 비교한다.

**동일한 출력이 정확성을 보장하지 않는다.** 특히 구직 상태, 가상 저축액, 거주지, 정정·부정 및 자연어 가구 표현은 `review_criteria`에 따라 실제 값/주체/맥락/단언 종류와 근거를 사람이 확인해야 한다. 모든 9문항을 자동 합격으로 표시하지 않으며 `human_review_required=true`를 남긴다. 기존 한글 나이의 근거 미검증 등은 원래 한계인지 새 회귀인지 구분한다. 영구 저장·DB 격리·상담 E2E 품질은 이 스크립트로 검증하지 않는다.

## 예상 비용과 검증 한계

- 반복 평가: V0 22회 × 3 + V1 20회 × 3 = **126회**의 논리적 LLM 호출 예상. Fallback 108회, Classification 18회.
- 9문항 양 버전 안전성: Fallback **18회**, Classification 최대 **18회**, 합계 최대 **36회** 예상.
- 합계 **약 162회**. 응답 후보 및 기존 전송 재시도에 따라 실제 HTTP 요청 수는 달라질 수 있어 상한 보장이 아니다. 별도 Judge는 사용하지 않는다.
- 기존 토큰 수 기준 반복 평가만 약 `(34,412 + 31,470) × 3 = 197,646`토큰. 안전성 추가 토큰은 미정이다.
- 3회는 기술 통계 비교이며 통계적 유의성이나 속도 개선을 보장하지 않는다. ABABAB는 시간 경과 영향을 줄이지만 V0가 항상 먼저 실행되는 순서 효과, 모델 캐시, 서비스 부하와 네트워크 변동은 남는다. 결과를 본 후 유리한 실행만 선택하지 않는다.
- 여기서는 집계/회귀 관련 오프라인 검증 7개와 두 도구의 API 없는 계획 모드를 확인했다. Live 성능이나 안전성의 새 실측 결과는 생성하지 않았다.
