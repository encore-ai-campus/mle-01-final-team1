# PowerShell 적용·검토·수동 커밋

이 전달본은 docs만 포함한다. 운영 코드·테스트·평가기 원본26파일은 사용자 프로젝트의 기존 V2.1/V2.2 적용본을 그대로 반영한다. 자동 commit/push/merge 명령은 실행하지 않았다. 아래 명령은 사용자가 검토하며 실행한다. 원본 프로젝트 루트에서 시작한다.

## 1. 압축 해제와 파일별 무결성

```powershell
$repoRoot = (git rev-parse --show-toplevel).Trim()
if ((git branch --show-current).Trim() -ne 'jo/profile-memory-accuracy') { throw 'Wrong branch' }
if (-not ((git rev-parse HEAD).Trim().StartsWith('0fecf9f'))) { throw 'Recheck baseline and code version first' }
$tag = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
$bundle = Join-Path $env:TEMP "profile_v2_docs_$tag"
$zip = Join-Path $env:USERPROFILE 'Downloads\profile_memory_v2_closeout_docs.zip'
Expand-Archive -LiteralPath $zip -DestinationPath $bundle
$evidenceRel = 'docs/evaluation/profile_memory/evidence/v2'
$evidence = Join-Path $bundle $evidenceRel
$manifest = Get-Content -LiteralPath (Join-Path $evidence 'DELIVERY_MANIFEST.json') -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($entry in $manifest.files) {
    $sourceFile = Join-Path $bundle $entry.path
    if ((Get-FileHash -LiteralPath $sourceFile -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry.sha256) { throw "Hash mismatch: $($entry.path)" }
}
```

## 2. 기존 문서 백업 후 docs만 적용

기존 평가 결과 파일을 덮어쓰지 않는다. 기존 V2 보고서는 별도 비공개 백업 후 교체한다. 다른 증빙 파일이 이미 있고 내용이 다르면 중단해 사용자 검토를 받는다.

```powershell
$backup = Join-Path $env:LOCALAPPDATA "FinY\doc_backups\$tag"
New-Item -ItemType Directory -Path $backup | Out-Null
$files = @(Get-ChildItem -LiteralPath (Join-Path $bundle 'docs') -Recurse -File)
foreach ($file in $files) {
    $relative = $file.FullName.Substring($bundle.Length).TrimStart('').Replace('','/')
    if (-not $relative.StartsWith('docs/evaluation/')) { throw 'Unexpected delivery path' }
    $target = Join-Path $repoRoot $relative
    if (Test-Path -LiteralPath $target) {
        $same = (Get-FileHash -LiteralPath $file.FullName).Hash -eq (Get-FileHash -LiteralPath $target).Hash
        if (-not $same -and $relative -ne 'docs/evaluation/profile_memory/reports/V2_extraction_accuracy.md') { throw "Existing evidence differs: $relative" }
    }
}
$oldReport = Join-Path $repoRoot 'docs/evaluation/profile_memory/reports/V2_extraction_accuracy.md'
if (Test-Path -LiteralPath $oldReport) { Copy-Item -LiteralPath $oldReport -Destination (Join-Path $backup 'V2_extraction_accuracy.md') }
foreach ($file in $files) {
    $relative = $file.FullName.Substring($bundle.Length).TrimStart('')
    $target = Join-Path $repoRoot $relative
    New-Item -ItemType Directory -Force -Path (Split-Path $target -Parent) | Out-Null
    Copy-Item -LiteralPath $file.FullName -Destination $target -Force
}
```

## 3. 원본26파일과 포함 경로를 먼저 확인

```powershell
Set-Location $repoRoot
$py = Join-Path $repoRoot 'backend\.venv\Scripts\python.exe'
$evidence = Join-Path $repoRoot $evidenceRel
$includeFile = Join-Path $evidence 'git_include.txt'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONIOENCODING = 'utf-8'

@'
from pathlib import Path
import hashlib,json,sys
root=Path.cwd(); e=root/sys.argv[1]
m=json.loads((e/'planned_git_manifest.json').read_text(encoding='utf-8'))
for entry in m['existing_source_files']:
    p=root/entry['path']; raw=p.read_bytes()
    if hashlib.sha256(raw.replace(b'\r\n',b'\n')).hexdigest()!=entry['lf_sha256']:
        raise SystemExit('Source changed; re-review required: '+entry['path'])
allowed=(e/'git_include.txt').read_text(encoding='utf-8').splitlines()
assert all((root/p).is_file() for p in allowed), 'Missing whitelist file'
print('Source hashes and whitelist files passed')
'@ | & $py - $evidenceRel
if ($LASTEXITCODE -ne 0) { throw 'Pre-stage check failed' }

git status --short
git diff --stat
```

## 4. 명시적 whitelist만 stage하고 내용까지 검사

`git add .`, `git add backend/agent_test/profile_accuracy_v2`, 전체 폴더 재귀 추가는 사용하지 않는다. 이미 staged된 다른 작업이 있으면 중단해 분리한다. 아래 검사는 이미 staged된 파일을 자동으로 제거하지 않는다.

```powershell
$allowed = @(Get-Content -LiteralPath $includeFile -Encoding UTF8)
$unexpected = @(git diff --cached --name-only | Where-Object { $_ -notin $allowed })
if ($unexpected.Count -gt 0) { throw 'Unrelated staged files exist; review and separate them manually' }
git add "--pathspec-from-file=$includeFile"
if ($LASTEXITCODE -ne 0) { throw 'Staging failed' }

@'
from pathlib import Path
import hashlib,json,re,subprocess,sys
e=Path(sys.argv[1]); allowed=set((e/'git_include.txt').read_text(encoding='utf-8').splitlines())
m=json.loads((e/'planned_git_manifest.json').read_text(encoding='utf-8'))
source_hash={x['path']:x['lf_sha256'] for x in m['existing_source_files']}
delivery=json.loads((e/'DELIVERY_MANIFEST.json').read_text(encoding='utf-8'))
docs_hash={x['path']:x['lf_sha256'] for x in delivery['files']}
staged=[p for p in subprocess.check_output(['git','diff','--cached','--name-only','-z']).decode().split('\0') if p]
assert staged and not (set(staged)-allowed),'Unexpected or empty staging'
for p in staged:
    raw=subprocess.check_output(['git','show',':'+p]); normalized=raw.replace(b'\r\n',b'\n')
    expected=source_hash.get(p) or docs_hash.get(p)
    if expected and hashlib.sha256(normalized).hexdigest()!=expected:
        raise SystemExit('Staged content differs from reviewed version: '+p)
    text=raw.decode('utf-8-sig')
    if re.search(r'sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}',text): raise SystemExit('Possible API key: '+p)
    if re.search(r'(?i)(?:postgres(?:ql)?|neo4j|bolt)(?:\+\w+)?://[^\s]+',text): raise SystemExit('Possible DB URL: '+p)
    home_pattern='|'.join([r'[A-Z]:[\\/]+Users[\\/]+','/'+'Users'+'/','/'+'home'+'/','/'+'mnt'+'/'+'data'+'/'])
    if re.search('(?i)'+home_pattern,text): raise SystemExit('Personal absolute path: '+p)
print('Staged whitelist, hashes and high-confidence privacy scan passed')
'@ | & $py - $evidenceRel
if ($LASTEXITCODE -ne 0) { throw 'Staged content verification failed; do not commit' }
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Whitespace check failed' }
git diff --cached --stat
git diff --cached -- docs/evaluation/profile_memory/reports/V2_extraction_accuracy.md
```

위 검사 코드 자체에는 탐지 패턴만 있다. 최종 whitelist와 해시가 독립 원문/정답 및 Private 파일의 포함을 막는다. 일반적인 패턴 검사만으로 모든 비밀정보의 부재를 수학적으로 보장하는 것은 아니다. 반드시 실제 staged diff도 검토한다.

## 5. 선택적 순수 테스트 및 수동 commit

아래는 API/DB 없는 기존 순수 범위를 재확인하는 명령이다. 이번 문서화에서 실행한 테스트 결과라고 보고하지 않는다. 독립 데이터는 준비하거나 열지 않는다. 추가 전체 테스트가 DB 접근을 요구하면 실행하지 않는다.

```powershell
Push-Location (Join-Path $repoRoot 'backend')
& $py -m pytest -q -p no:cacheprovider tests/test_natural_language_facts_v21.py tests/test_explicit_profile_facts_v22.py tests/test_v22_classification_contract.py tests/test_evidence_validation.py tests/test_extraction_pipeline.py tests/test_fallback_extractor.py agent_test/profile_accuracy_v2/test_evaluator.py
$testExit = $LASTEXITCODE
Pop-Location
if ($testExit -ne 0) { throw 'Pure tests failed; do not commit' }

# 실제 staged diff와 검사 결과를 사용자가 확인한 후에만 수동 실행
git commit -m "feat(profile): improve natural-language extraction and evidence validation"
```

push·PR 게시·병합 명령은 제공하지 않는다. PR 제목/본문은 `PR_DRAFT.md`를 사용한다. 새 Live 평가도 이 문서화 범위에서 실행하지 않는다.
