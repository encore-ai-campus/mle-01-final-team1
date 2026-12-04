// Fund Agent 계산 로직의 프론트 목업 (단리 적금 기준, 세전)
// TODO(API): POST /api/simulation 결과로 교체

/** 월 적립식 적금 만기 원리금 (단리, 세전) */
export function installmentMaturity(monthly: number, months: number, annualRate: number) {
  const principal = monthly * months
  const interest = monthly * (annualRate / 100 / 12) * (months * (months + 1)) / 2
  return { principal, interest, total: principal + interest }
}

/** 월별 누적 잔액 시계열 */
export function projection(start: number, monthly: number, months: number, annualRate: number) {
  const r = annualRate / 100 / 12
  const out: { month: number; label: string; balance: number; principal: number }[] = []
  let bal = start
  let prin = start
  for (let m = 0; m <= months; m++) {
    out.push({ month: m, label: `${m}개월`, balance: Math.round(bal), principal: Math.round(prin) })
    bal = bal * (1 + r) + monthly
    prin += monthly
  }
  return out
}

/** 기존 적금 유지 · 해지 · 교체 시나리오 비교 (FR-015) */
export function compareHeld(opts: {
  monthly: number; rate: number; termMonths: number; paidMonths: number; earlyRate: number
  newRate: number; horizon: number
}) {
  const { monthly, rate, termMonths, paidMonths, earlyRate, newRate, horizon } = opts
  const remain = termMonths - paidMonths
  // 유지: 만기까지 납입 → 이후 남은 기간은 신규 상품 납입
  const keepMat = installmentMaturity(monthly, termMonths, rate)
  const after = Math.max(0, horizon - remain)
  const keepAfter = installmentMaturity(monthly, after, newRate)
  const keep = keepMat.total + keepAfter.total
  // 해지: 현재 해지(중도해지 금리) → 원금은 보관(무이자 가정), 납입 중단
  const cancelNow = installmentMaturity(monthly, paidMonths, earlyRate)
  const cancel = cancelNow.total
  // 교체: 중도해지 후 신규 상품으로 평가기간 전체 납입 (해지금은 예금 대신 단순 보관 가정)
  const swapNew = installmentMaturity(monthly, horizon, newRate)
  const swap = cancelNow.total + swapNew.total
  const principalKeep = monthly * (termMonths + after)
  const principalSwap = monthly * (paidMonths + horizon)
  return [
    { key: 'keep', name: '유지', total: keep, principal: principalKeep, interest: keep - principalKeep, desc: `만기(${remain}개월 남음)까지 유지 후 신규 상품으로 이어 납입` },
    { key: 'swap', name: '교체', total: swap, principal: principalSwap, interest: swap - principalSwap, desc: '지금 중도해지 후 신규 상품으로 갈아타기' },
    { key: 'cancel', name: '해지', total: cancel, principal: monthly * paidMonths, interest: cancel - monthly * paidMonths, desc: '지금 중도해지하고 추가 납입하지 않음' },
  ]
}

export function monthsNeeded(gap: number, monthly: number) {
  if (monthly <= 0) return Infinity
  return Math.ceil(gap / monthly)
}
