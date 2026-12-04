# Y:Fin - YOUTH × FINANCE 청년 금융 설계

팀 **캐시캐치 CashCatch** · 프론트엔드 v0.1

사회초년생 금융목표 달성을 지원하는 개인화 GraphRAG 금융상담 에이전트의 **프론트엔드 프로토타입**입니다.
백엔드 없이 목업 데이터로 동작합니다.

## 실행
```bash
npm install
npm run dev      # http://localhost:5173
npm run build    # dist/ 생성
npm run build:artifact  # dist-artifact/index.html 단일 파일 (설치 없이 공유용)
```
데모 계정: `demo` / `demo1234!` (회원가입도 가능, 브라우저 localStorage에 저장)

## 화면 ↔ 문서 추적
| 경로 | 화면 | 근거 |
|---|---|---|
| `/login` | 로그인·회원가입 (ID 중복확인, 필수값·형식 검증) | SCR-001, UC-01 |
| `/` | 홈 대시보드 (목표 진행, 현금흐름, 다음 단계, 최근 상담) | 신규(개요) |
| `/chat` | 챗봇 상담·추천: 프로필 추출→확인, 최대 3개 전략, 조건 일치(충족/추가확인/불충족/판단불가), 공식 출처·기준일, Multi-hop 그래프 경로, Agent 실행 로그, 스트리밍·중단·재시도·연결끊김, 확정표현 가드레일 | SCR-002, FR-001,004,005,008,012~014,017~019, NFR-008,011 |
| `/profile` | 프로필 확인·수정 (범위 검증, 변경 이력, 가입상품) | SCR-003, FR-002,005, NFR-006 |
| `/goals` | 목표 대시보드 (최대 3개, 목표 간 자금 충돌 경고, 달성 예상 그래프) | SCR-004, FR-003 |
| `/simulation` | 목표 달성 시뮬레이션 + 기존 상품 유지·해지·교체 비교, 저장 전 동의 | SCR-002-03, UC-05·06, FR-015, NFR-010 |
| `/checklist` | 신청 준비 체크리스트 (자격·서류·절차·마감·공식URL) | FR-016 |
| `/info` | 금융 정보 검색·필터·상세 (출처·기준일·수집일·최신성 경고) | SCR-005, FR-009,010, NFR-005 |
| `/admin` | 관리자 데이터 현황(데이터셋·청크·품질 이슈)·재색인 | FR-020 (선택) |

## 기획서 우선 적용 사항 (화면설계서 초안과 다른 점)
- 목표 최대 개수: 화면설계서 "최대 2개" → 기획서 FR-003 기준 **최대 3개**
- 화면설계서에 없던 기능 추가: 유지·해지·교체 비교(FR-015), 체크리스트(FR-016), 그래프 시각화(FR-018), 확정 표현 제한(FR-019), Agent 실행 추적(NFR-011), 관리자 문서 등록(FR-020)
- 기획서의 Agent 구성(Supervisor · Profile · Product · Policy · Fund)을 기준으로 표시

## 가정 사항
- 기술 스택: 기획서에 "JavaScript"만 명시 → **React 18 + Vite + TypeScript**, 차트는 Recharts, 아이콘 lucide-react, 폰트 Pretendard
- 서비스명 Y:Fin, 팀명 캐시캐치 CashCatch 반영
- 예금·적금·전세대출·청년정책 정보는 **실데이터**: `python3 scripts/build_real_data.py`가 `../data/processed`에서 화면용 일부(약 30건)와 데이터 현황을 골라 `src/data/real.gen.ts`로 생성 (원본 27MB를 번들하지 않음)
- 사용자 데이터(프로필·목표·가입상품·상담 이력)는 여전히 목업
- 계산(시뮬레이션)은 세전·월복리/단리 단순 가정
- 상태는 `src/store.tsx`에서 localStorage로 관리 → 백엔드 연동 시 `/api/*` 호출로 교체 (파일 내 TODO 표시)
- 상담 응답은 `src/data/chatEngine.ts`의 키워드 기반 목업 → 실제로는 `POST /api/chat` SSE로 교체
- "오류테스트"가 포함된 질문을 보내면 타임아웃 오류 상태를 시연할 수 있음
