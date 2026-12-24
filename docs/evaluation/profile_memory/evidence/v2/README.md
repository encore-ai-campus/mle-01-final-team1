# V2 비식별 성능 증빙

모든 신규 정확도 결과는 v2-draft-1의 draft 진단이다. 개발/독립·Offline/Live 점수를 합산하지 않는다. 이 폴더에는 독립 입력·정답·원시 후보·문항별 Private 출력이 없다. 기존 보고서를 읽어 재집계했으며 API/DB를 호출하지 않았다.

| 파일 | 내용 |
|---|---|
| development_baseline_offline/live/injection.json | 최초 개발40 Offline·Live와 주입24 별도 집계 |
| development_v21_offline/live/injection.json | V2.1 동일 범위 |
| development_v22_offline/live/injection.json | V2.2 동일 범위 |
| independent_offline_public.json | 기존 독립 Offline A/B 공개 집계 원본 바이트 |
| independent_live_public.json | 유효 A1/B1 및 실패 제외 정보가 있는 공개 집계 원본 바이트 |
| independent_live_failed_a2_public.json | case_id/응답 없는 오류·부분 비용·제외 사유 |
| fixture_regression_public.json | 기존52 before/after 직접 대조, 443 critical 동일 |
| test_history_public.json | 과거 테스트 수, 미확보 증거와 중복 범위 구분 |
| source_manifest.json | 상대 출처와 SHA256, 공개 집계 출처 |
| metric_crosscheck.json/csv | 수치의 근거 파일·JSON pointer·분모/분자 대조 |
| code_change_inventory.json | 운영7·테스트6 함수명·줄·해시 |
| evaluator_inclusion_review.json | 평가기/개발·주입 포함13, 제외 및 skip 계약 |
| privacy_scan.json | 최종 whitelist/패키지의 비밀정보·개인 경로·독립 데이터 검사 |
| CHANGES_AND_GIT.md | 누적 변경과 반영/제외 판단 |
| git_include.txt / git_exclude.txt | 명시적 포함 경로와 제외 검토 목록 |
| planned_git_manifest.json | 원본26파일의 승인된 해시와 문서 경로 |
| PR_DRAFT.md | PR 제목과 본문 초안 |
| APPLY_AND_COMMIT.md | 백업·적용·staging 검증·수동 commit 명령 |
| DELIVERY_MANIFEST.json | 이 문서 전달본의 파일별 SHA256; 자기 자신은 제외 |

실패A2의 비용은 정상 성능 비교에서 제외하지만 기록 비용에서 숨기지 않는다. public 집계에 n=1 표준편차0이 있어도 반복 안정성이 입증된 것은 아니다. fake storage는 실제 PostgreSQL 거래를 측정하지 않는다. 독립 데이터를 이용한 추가 개발을 하지 않는다.
