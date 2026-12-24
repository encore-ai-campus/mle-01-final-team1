# V4 적용 및 로컬 Live 평가 안내

이 패키지는 V4 운영 변경과 기존 평가기를 격리된 복제본에서 확인하기 위한 개발자용 안내다. 원본 작업 디렉터리에는 적용하지 않고, 동일한 커밋에서 Baseline과 V4 복제본을 만든다. Live 실행은 기본적으로 비활성화되어 있으며, API 키와 실행 승인은 사용자의 로컬 환경에서만 제공한다.

## 구성과 해석

`profile_memory_v4.patch`는 `8b6f60e`에 적용하는 운영 코드·테스트·평가 실행 도구의 증분 패치다. 기존 52문항 Fixture, 근거 주입 24문항, 개발용 자연어 평가의 정답·채점 기준은 수정하지 않는다. `efficiency_mix`의 12문항은 프로필이 필요 없는 일반 상담, 단일 명시 진술, 복합·불확실 입력을 섞은 호출 경계 진단용 draft다.

V3에서 사용한 독립 40문항은 사용자의 로컬 검수 패키지에서 읽는다. 공개 ZIP에는 원문과 정답을 넣지 않는다. 아래 스크립트는 독립 40문항과 공개된 효율 진단 12문항을 새 임시 View에 합치지만, 원본 평가 파일은 변경하지 않는다. Native evaluator는 `validation=40`, `dev=12`로 원래 split별 결과를 저장한다. 이 52문항 View는 효율 비교용이며 기존 52문항 Fixture 점수와 합산하지 않는다.

Live는 Baseline 1회와 V4 1회만 실행하도록 작성했다. 두 번의 실행이 모두 정상 종료된 경우에만 비교한다. 오류가 난 실행은 자동 재시도하거나 정상 성능에 포함하지 않는다. Native evaluator가 저장하는 input/output token은 현재 계측되지 않으므로 `N/A`로 남기고, 저장된 total token·호출 수·latency만 사용한다.

## PowerShell 실행 명령

아래 블록은 사용자가 원본 프로젝트 위치와 검수 ZIP 위치를 맞춘 뒤 한 번에 실행할 수 있다. 기본값은 패치·데이터 View 준비까지만 수행하며 Live API를 호출하지 않는다. 실제 Live를 실행하려면 마지막의 `$runLive = $true`로 명시적으로 바꾼다.

```powershell
$ErrorActionPreference = 'Stop'
$source = '<PROJECT_ROOT>'
$delivery = (Resolve-Path '.').Path
$patch = Join-Path $delivery 'profile_memory_v4.patch'
$baseline = Join-Path $delivery 'profile-v4-baseline-local'
$v4 = Join-Path $delivery 'profile-v4-local'
$reviewZip = '<REVIEW_ZIP>'
$review = Join-Path $delivery 'profile-v4-private-review'
$view = Join-Path $delivery 'profile-v4-private-view'
$runLive = $false

if ((git -C $source rev-parse HEAD).Trim() -ne '8b6f60e') { throw '원본 HEAD가 8b6f60e가 아닙니다.' }
if (Test-Path $baseline) { throw "이미 존재하는 경로: $baseline" }
if (Test-Path $v4) { throw "이미 존재하는 경로: $v4" }
git clone --no-hardlinks $source $baseline
git clone --no-hardlinks $source $v4
git -C $baseline checkout --detach 8b6f60e
git -C $v4 checkout --detach 8b6f60e
git -C $v4 apply --check $patch
git -C $v4 apply $patch

if (!(Test-Path $reviewZip)) { throw "검수자 ZIP을 찾을 수 없습니다: $reviewZip" }
if (Test-Path $review) { throw "이미 존재하는 경로: $review" }
Expand-Archive -LiteralPath $reviewZip -DestinationPath $review
$reviewRoot = Get-ChildItem -LiteralPath $review -Directory -Recurse |
  Where-Object { Test-Path (Join-Path $_.FullName 'payload\backend\agent_test\profile_accuracy_v2') } |
  Select-Object -First 1
if (!$reviewRoot) { throw '검수 ZIP에서 profile_accuracy_v2 payload를 찾지 못했습니다.' }
$fixed = Join-Path $reviewRoot.FullName 'payload\backend\agent_test\profile_accuracy_v2'
$mix = Join-Path $v4 'tools\profile_v4\efficiency_mix'
if (!(Test-Path (Join-Path $fixed 'data\validation\questions.json'))) { throw '독립 검증 questions.json이 없습니다.' }

# 원본 Q/A를 수정하지 않고 새 View에 40+12 문항을 복사한다.
if (Test-Path $view) { throw "이미 존재하는 경로: $view" }
$null = New-Item -ItemType Directory -Force -Path (Join-Path $view 'data\validation')
python -c @'
import json, hashlib, pathlib, sys
fixed, mix, out = map(pathlib.Path, sys.argv[1:])
def load(p):
    return json.loads(p.read_text(encoding='utf-8'))
fq, fa = load(fixed/'data/validation/questions.json'), load(fixed/'data/validation/answers.json')
mq, ma = load(mix/'data/dev/questions.json'), load(mix/'data/dev/answers.json')
questions, answers = fq + mq, fa + ma
ids = [x['case_id'] for x in questions]
if len(questions) != 52 or len(set(ids)) != 52:
    raise SystemExit('View 문항 수 또는 case_id가 올바르지 않습니다.')
root = out/'data/validation'
root.mkdir(parents=True)
(root/'questions.json').write_text(json.dumps(questions, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
(root/'answers.json').write_text(json.dumps(answers, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
manifest = {
    'version':'v4-efficiency-view-draft-1',
    'split':'validation',
    'count':52,
    'source_groups':{'fixed_validation':40,'efficiency_mix_dev':12},
    'derived_files':{
        'questions_sha256':sha(root/'questions.json'),
        'answers_sha256':sha(root/'answers.json')
    }
}
(out/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
'@ $fixed $mix $view

$python = Join-Path $v4 'backend\.venv\Scripts\python.exe'
if (!(Test-Path $python)) { $python = 'python' }
$runner = Join-Path $v4 'tools\profile_v4\run_existing_evaluation.py'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONIOENCODING = 'utf-8'

if ($runLive) {
  if (!(Test-Path (Join-Path $source 'backend\.env'))) { throw '원본 backend/.env가 없습니다.' }
  foreach ($variant in @(@{Name='baseline';Root=$baseline}, @{Name='v4';Root=$v4})) {
    $out = Join-Path $delivery ("live-" + $variant.Name)
    if (Test-Path $out) { throw "이미 존재하는 결과 경로: $out" }
    & $python $runner --backend (Join-Path $variant.Root 'backend') --mode live --split validation --data-root $view --out $out --approve-live
    if ($LASTEXITCODE -ne 0) { throw "Live 실패: $($variant.Name)" }
  }
} else {
  Write-Host '준비 완료: Live는 실행하지 않았습니다. $runLive = $true로 바꾼 뒤 같은 블록을 실행하세요.'
}
```

실제 Live 전에는 두 복제본의 `backend/.env`를 별도로 준비하고, 같은 모델 설정과 동일한 API 키를 사용한다. `.env`는 ZIP이나 Git에 넣지 않는다. 복제본은 의존성을 새로 설치하지 않고 사용자가 가진 Python 환경을 연결한다. 실행 도구는 OpenAI HTTPS 443 이외의 DNS·소켓 연결을 차단하며, DB에는 연결하지 않는다.

결과를 비교할 때는 `live-baseline`과 `live-v4`의 `summary.json`을 사용한다. `fallback_calls`, `classification_calls`, `total_llm_calls`, `total_tokens`, mean/p95 latency, Raw/Usable F1, evidence verification, context accuracy, question decision, 금지 저장을 함께 확인한다. 입력·출력 토큰이 결과에 없으면 측정 불가로 보고한다. 각 실행은 한 번뿐이므로 통계적 안정성이나 일반화 성능을 주장하지 않는다.

기존 52문항 Fixture는 별도로 `--mode fixture`로 실행한다. 이 결과는 View의 52문항과 합치지 않는다. 변경 후 빠른 검증은 저장소의 focused pytest 명령을 사용하고, Live는 위의 명시적인 사용자 실행 단계에서만 수행한다.
