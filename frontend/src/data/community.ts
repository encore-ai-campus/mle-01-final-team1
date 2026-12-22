// 커뮤니티 예시 글 (화면 확인용 목업). 실제 서비스에서는 게시판 API로 교체한다.
export type BoardCat = 'qna' | 'review' | 'policy' | 'free'
export const boardCats: Record<BoardCat, string> = { qna: '질문', review: '상품 후기', policy: '정책 정보', free: '자유' }
export type Post = { id: number; cat: BoardCat; title: string; author: string; date: string; views: number; likes: number; body: string; comments: { author: string; date: string; text: string }[]; notice?: boolean }

export const posts: Post[] = [
  { id: 1, notice: true, cat: 'free', title: '[공지] 커뮤니티 이용 안내', author: 'Y:Fin 운영', date: '2026-12-01', views: 412, likes: 8, body: '청년 금융 정보를 나누는 게시판이에요.\n\n· 특정 상품 가입을 권유하거나 개인 연락처를 남기는 글은 숨김 처리돼요.\n· 금리·정책 조건은 바뀔 수 있으니 공식 출처를 함께 적어 주세요.', comments: [] },
  { id: 2, cat: 'qna', title: '청년 월세 지원이랑 버팀목 대출 같이 받을 수 있나요?', author: '마포27', date: '2026-12-18', views: 96, likes: 3, body: '서울 마포구 원룸 월세 55만원이에요. 월세 지원 신청하려는데 전세로 옮기면 버팀목도 같이 되는지 궁금해요.', comments: [{ author: '자취3년차', date: '2026-12-18', text: '중복수혜 제한은 공고문 아래쪽에 따로 적혀 있었어요. 접수처에 한 번 더 확인해 보세요.' }] },
  { id: 3, cat: 'review', title: '12개월 정액적립식 적금 만기 후기 (기본금리 4%)', author: '첫월급', date: '2026-12-16', views: 211, likes: 14, body: '월 50만원씩 12개월 넣었고 우대조건은 하나도 못 채웠어요. 그래도 기본금리가 높아서 세후 이자 11만원 정도 받았습니다.\n\n우대조건은 카드 실적이 대부분이라 현실적으로 기본금리를 보고 고르는 게 낫더라고요.', comments: [{ author: '저축왕', date: '2026-12-16', text: '동의해요. 저도 기본금리 순으로 봐요.' }, { author: '마포27', date: '2026-12-17', text: '저축은행이면 예금자보호 한도만 챙기면 될 것 같아요.' }] },
  { id: 4, cat: 'policy', title: '서울 영테크 무료 재무상담 신청 방법 정리', author: '돈공부중', date: '2026-12-14', views: 158, likes: 11, body: '서울 영테크 홈페이지에서 상담을 신청했어요. 대면·비대면 중에 고를 수 있었고, 자세한 일정은 공고문을 확인해 주세요.', comments: [] },
  { id: 5, cat: 'qna', title: '비상금은 파킹통장 vs 짧은 예금 어디가 나아요?', author: '사회초년생', date: '2026-12-12', views: 133, likes: 5, body: '월급 270이고 비상금 300 목표예요. 바로 꺼내 쓸 수 있는 게 좋을지, 3개월 예금을 굴리는 게 좋을지 고민이에요.', comments: [{ author: '첫월급', date: '2026-12-12', text: '언제 쓸지 모르는 돈이면 입출금 자유로운 쪽이 마음 편했어요.' }] },
  { id: 6, cat: 'free', title: '독립 자금 2천 모으기 6개월차 기록', author: '자취준비', date: '2026-12-10', views: 87, likes: 9, body: '목표 2,000만원 중 740만원까지 왔어요. 월 70씩 넣는 중인데 시뮬레이션 돌려보니 18개월 걸리네요.', comments: [] },
  { id: 7, cat: 'review', title: '인터넷 정기예금 12개월 가입했어요', author: '예금러', date: '2026-12-08', views: 64, likes: 2, body: '앱으로 5분 만에 가입했고 금리는 연 4.15%였어요. 공시 기준일 확인하고 들어가세요.', comments: [] },
  { id: 8, cat: 'policy', title: '청년 적금 정책 소득 증빙은 뭘로 내요?', author: '궁금이', date: '2026-12-05', views: 120, likes: 4, body: '직장인인데 어떤 서류를 준비하면 되는지 궁금해요.', comments: [{ author: '돈공부중', date: '2026-12-05', text: '제출서류는 정책마다 달라서 공고문 서류 항목을 체크리스트에 옮겨 두고 하나씩 챙겼어요.' }] },
  { id: 9, cat: 'free', title: '월급날 자동이체 순서 어떻게 하세요?', author: '루틴', date: '2026-12-02', views: 75, likes: 6, body: '저는 25일 월급 → 26일 적금 → 27일 비상금 → 남은 돈 생활비 순서로 해요.', comments: [] },
]
