// 화면 보조 계산. 금액 계산(만기·비교)은 백엔드 /api/simulation(Fund Agent 계산식)이 한다.

/** 남은 금액을 월 납입액으로 채우는 데 필요한 개월 수(이자 제외). */
export function monthsNeeded(gap: number, monthly: number) {
  if (monthly <= 0) return Infinity
  return Math.ceil(gap / monthly)
}
