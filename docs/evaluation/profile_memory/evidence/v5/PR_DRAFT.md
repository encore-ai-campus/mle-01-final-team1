# PR draft

## Title

profile: reuse request-scoped profile reads

## Description

Profile Agent와 Supervisor의 동일 요청 내 Profile 조회를 요청 단위 세션으로 재사용한다.

- 일반 필드 중복 read 제거
- 저장 Snapshot과 context 준비 결과 재사용
- 동일 contract Snapshot 재사용
- 실패 read 미캐시, 성공 저장 후 invalidate
- 사용자·요청 간 캐시 공유 없음
- 기존 인증, allow_save, Snapshot 계약 유지
- 관련 테스트 114개와 신규 6개 통과

실제 PostgreSQL SQL Count와 latency는 DB 미연결 환경에서 측정하지 않았다.
