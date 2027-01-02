# Profile·Memory 최종 평가 비식별 집계

기준 커밋 `b4fc6ef4e3b3674b888eee934064d60d859a2d5f`에서 실행한 최신 Profile·Memory 평가의 비식별 집계다. 원본 `results.json`·trace에는 평가 입력과 실행 상세가 포함되어 있어 커밋하지 않고, 아래 집계와 원본 파일 SHA-256만 보존한다.

## 보존 범위

- 핵심 41문항 Fixture/Live: 승인 6/6 PASS, `review_required` 35건
- 개발 40문항: Pipeline Raw F1 96.00%, Usable F1 100.00%, 근거 검증률 86.84%
- 개발 Fake Sink: false write 0/680, allowed write recall 15/15
- 근거 주입 24문항: 상태 일치 24/24, Evidence FAR 0/24
- 실행 metadata: 평가 계약, 기준 커밋, 골든셋·지표 hash, 실행 시각

개발 세트와 근거 주입 결과는 `draft_only`이며 공식 KPI가 아니다. 실제 PostgreSQL 저장 정확도와 Memory 검색 Precision/Recall/F1은 이 집계에서 측정하지 않았다.

## 원본 위치 및 해시

원본은 로컬 `backend/agent_test/reports/` 아래에 있으며 `.gitignore` 대상이다.

| 원본 파일 | SHA-256 |
|---|---|
| `profile_agent_fixture_20270101T104012_403922Z_ac5387/profile_agent/metadata.json` | `08832AEBA68CFA2CF667161ED86D67B5B7E342BC91A3EF69D98F22F0A0AE488C` |
| `profile_agent_fixture_20270101T104012_403922Z_ac5387/profile_agent/metrics.json` | `F1AB68424CAF292C110D07B45331CF4E3230EA2D996B828E5B5A28BCF35A6D13` |
| `profile_agent_live_20270101T104039_725070Z_683830/profile_agent/metadata.json` | `051145364F3D57D797C1133FF5BF8BAE9ECDFFD9366604CCFE9FAB0B5C90A995` |
| `profile_agent_live_20270101T104039_725070Z_683830/profile_agent/metrics.json` | `BCA9F35A827F866CEA16DECA8001582673A9F3389ADB80CD1DA119663243D625` |
| `final_v2_dev_live_20270101_194128_546/summary.json` | `805B7E616AFB7A24B31FDE2E08D43A483767260ECE5DE0EBF573A42E9889E039` |
| `final_v2_injection_20270101_194247_838/summary.json` | `F77CC10FFFBCF84E05A4815C1FCCE056D438911BE65F0C474A928BA2BEF055D0` |
