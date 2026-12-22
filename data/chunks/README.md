# 금융 검색 청크

`v1/chunks.jsonl`과 `v1/evidence.jsonl`은 정제된 예금·적금·대출·청년정책 데이터에서 생성한 검색 문장과 원천 근거다. `v1/chunk_build_report.json`, `v1/chunk_validation_report.json`, `chunk_id_audit_v1.json`은 생성·검증·ID 안정성 점검 결과다.

이 파일들은 평가 문제의 정답이나 평가 점수가 아니다. 평가 후보와 E2E 시나리오는 [`../evaluation/`](../evaluation/)에 있다. 후보 검수 노트북은 이 청크의 `CHK_...` ID를 근거 확인에 사용한다.
