# 문서 적용 및 변경 파일 중심 커밋 명령

원본 프로젝트 루트에서 실행한다. 전달 ZIP은 문서4개만 포함하며 운영 코드를 다시 패치하지 않는다. 기존 보고서는 Git 밖에 백업한다. 증빙 파일이 이미 있으면 덮어쓰지 않고 중단한다. 추가 Live나 전체 테스트 명령은 없다. 마지막 commit 명령은 사용자가 staged diff를 검토한 후 직접 실행한다.

```powershell
$project = (git rev-parse --show-toplevel).Trim()
if ((git branch --show-current).Trim() -ne 'jo/profile-memory-evidence') { throw 'Wrong branch' }
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
$delivery = Join-Path $env:TEMP "profile_v3_final_docs_$stamp"
Expand-Archive -LiteralPath (Join-Path $env:USERPROFILE 'Downloads/profile_memory_v3_final_docs.zip') -DestinationPath $delivery
$reportRel = 'docs/evaluation/profile_memory/reports/V3_evidence_verification.md'
$evidenceRel = 'docs/evaluation/profile_memory/evidence/v3'
$docs = @($reportRel,"$evidenceRel/final_summary.json","$evidenceRel/PR_DRAFT.md","$evidenceRel/APPLY_AND_COMMIT.md")
foreach ($relative in $docs) {
    $target = Join-Path $project $relative
    if ($relative -ne $reportRel -and (Test-Path -LiteralPath $target)) { throw "Existing evidence preserved: $relative" }
}
$oldReport = Join-Path $project $reportRel
if (Test-Path -LiteralPath $oldReport) {
    $backup = Join-Path $env:LOCALAPPDATA "FinY/doc_backups/$stamp"
    New-Item -ItemType Directory -Path $backup -Force | Out-Null
    Copy-Item -LiteralPath $oldReport -Destination (Join-Path $backup 'V3_evidence_verification.md')
}
foreach ($relative in $docs) {
    $target = Join-Path $project $relative
    New-Item -ItemType Directory -Force -Path (Split-Path $target -Parent) | Out-Null
    Copy-Item -LiteralPath (Join-Path $delivery $relative) -Destination $target
}

$paths = @(
 'backend/agent/profile/evidence_validation.py',
 'backend/agent/profile/information_resolution.py',
 'backend/agent/profile/natural_language_facts.py',
 'backend/agent/profile/profile_persistence_pipeline.py',
 'backend/agent/profile/semantic_evidence.py',
 'backend/tests/test_semantic_evidence_v3.py'
) + $docs
$unrelated = @(git diff --cached --name-only | Where-Object { $_ -notin $paths })
if ($unrelated.Count -gt 0) { throw 'Unrelated staged changes exist; separate them before committing' }
git add -- $paths
if ($LASTEXITCODE -ne 0) { throw 'Staging failed' }
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Review whitespace errors before commit' }
git diff --cached --stat
git diff --cached

# staged diff에 독립 원문/정답/Private 결과, .env, API/DB 비밀정보,
# 개인 경로, profile_check.txt가 없는지 확인한 후 다음 명령을 직접 실행한다.
# git commit -m "feat(profile): add independent evidence verification and finalize V3 evaluation"
```

폴더 전체나 `git add .`는 사용하지 않는다. 미추적 평가기 README와 profile_check.txt를 그대로 제외한다. push/병합은 자동 실행하지 않는다. 원본 운영 코드는 이번 분석 단계에서 추가 수정하지 않았다.
