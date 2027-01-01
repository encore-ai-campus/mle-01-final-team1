
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  ArrowRight,
  Building2,
  Coins,
  Landmark,
  PiggyBank,
  Wallet,
  Loader2,
} from 'lucide-react'
import { man, useStore } from '../store'
import { ageFromBirthDate } from '../data/profileMapper'
import { deleteAccountApi } from '../api/auth'
import { clearChecklist } from '../data/checklistStorage'
import { Notice } from '../components/ui'
import {
  getMyProfile,
  createInitialProfile,
  createFinancialChange,
  createBasicChange,
  approveProfileChange,
} from '../api/profile'

// SCR-003 프로필 정보 확인·수정
type NumKey =
  | 'monthlyIncome'
  | 'monthlyExpense'
  | 'annualIncome'
  | 'assets'
  | 'debt'
  | 'monthlyDebtPayment'
  | 'savings'
  | 'monthlySavable'

type FinancialDraft = Record<NumKey, string>

const financialColumns: Record<NumKey, string> = {
  monthlyIncome: 'monthly_net_income_krw',
  annualIncome: 'annual_gross_income_krw',
  monthlyExpense: 'monthly_living_expenses_krw',
  assets: 'total_assets_krw',
  debt: 'total_debt_krw',
  monthlyDebtPayment: 'monthly_debt_payment_krw',
  savings: 'available_assets_krw',
  monthlySavable: 'reported_monthly_savings_capacity_krw',
}

const editableFields = Object.keys(financialColumns) as NumKey[]

function readFinancialDraft(financial: Record<string, unknown> | null): FinancialDraft {
  return Object.fromEntries(editableFields.map((key) => {
    const value = financial?.[financialColumns[key]]
    return [key, typeof value === 'number' ? String(value) : '']
  })) as FinancialDraft
}

function editableFinancialDraft(values: FinancialDraft): FinancialDraft {
  return values.debt === '0' ? { ...values, monthlyDebtPayment: '0' } : values
}

type BasicKey = 'regionSido' | 'regionSigungu' | 'employmentStatus' | 'birthDate' | 'householdSize'
type BasicDraft = Record<BasicKey, string>
const basicColumns: Record<BasicKey, string> = {
  regionSido: 'region_sido',
  regionSigungu: 'region_sigungu',
  employmentStatus: 'employment_status',
  birthDate: 'birth_date',
  householdSize: 'household_size',
}
const basicFields = Object.keys(basicColumns) as BasicKey[]
function readBasicDraft(basic: Record<string, unknown> | null): BasicDraft {
  return Object.fromEntries(basicFields.map((key) => [key, String(basic?.[basicColumns[key]] ?? '')])) as BasicDraft
}

const numFields: {
  key: NumKey
  label: string
  icon: typeof Wallet
  max: number
}[] = [
  { key: 'monthlyIncome', label: '월 실수령액', icon: Wallet, max: 100_000_000 },
  { key: 'annualIncome', label: '세전 연소득', icon: Wallet, max: 1_200_000_000 },
  { key: 'monthlyExpense', label: '월 지출', icon: Coins, max: 100_000_000 },
  { key: 'assets', label: '보유 자산', icon: Landmark, max: 10_000_000_000 },
  { key: 'debt', label: '부채', icon: Building2, max: 10_000_000_000 },
  { key: 'monthlyDebtPayment', label: '월 부채 상환액', icon: Coins, max: 100_000_000 },
  { key: 'savings', label: '사용 가능 자산', icon: PiggyBank, max: 10_000_000_000 },
  { key: 'monthlySavable', label: '월 저축 가능액', icon: PiggyBank, max: 100_000_000 },
]

export default function ProfilePage() {
  const { profile, profileHistory, toast, heldProducts, refreshData, user, logout } = useStore()
  const nav = useNavigate()

  const draft = profile

  const [editing, setEditing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [dbLoading, setDbLoading] = useState(true)
  const [dbError, setDbError] = useState('')
  const [saveError, setSaveError] = useState('')
  const [withdrawOpen, setWithdrawOpen] = useState(false)
  const [withdrawPassword, setWithdrawPassword] = useState('')
  const [withdrawConfirmed, setWithdrawConfirmed] = useState(false)
  const [withdrawError, setWithdrawError] = useState('')
  const [withdrawing, setWithdrawing] = useState(false)

  // 실제 Supabase 데이터
  const [dbDraft, setDbDraft] = useState<FinancialDraft | null>(null)
  const [financialDraft, setFinancialDraft] = useState<FinancialDraft | null>(null)
  const [dbVersion, setDbVersion] = useState<number | null>(null)
  const [dbBasicDraft, setDbBasicDraft] = useState<BasicDraft | null>(null)
  const [basicDraft, setBasicDraft] = useState<BasicDraft | null>(null)
  const [basicVersion, setBasicVersion] = useState<number | null>(null)

  useEffect(() => {
    let active = true

    getMyProfile()
      .then((data) => {
        if (!active) return

        const values = readFinancialDraft(data.financial_profile)
        setDbDraft(values)
        setFinancialDraft(editableFinancialDraft(values))
        setDbVersion(data.financial_profile?.version ?? null)
        const basicValues = readBasicDraft(data.basic_profile)
        setDbBasicDraft(basicValues)
        setBasicDraft(basicValues)
        setBasicVersion(data.basic_profile?.version ?? null)
        setDbError('')
      })
      .catch((error) => {
        if (!active) return

        setDbError(
          error instanceof Error
            ? error.message
            : '금융 프로필 조회에 실패했습니다.'
        )
      })
      .finally(() => {
        if (active) setDbLoading(false)
      })

    return () => {
      active = false
    }
  }, [user?.id])

  const initialFinancialDraft = dbDraft ? editableFinancialDraft(dbDraft) : null
  const changedFields = initialFinancialDraft && financialDraft
    ? editableFields.filter((key) => financialDraft[key] !== initialFinancialDraft[key])
    : []
  const changedBasicFields = dbBasicDraft && basicDraft
    ? basicFields.filter((key) => basicDraft[key] !== dbBasicDraft[key])
    : []

  const canEditFinancial =
    !dbLoading &&
    !dbError &&
    !saving &&
    dbDraft !== null
  // 저장된 프로필이 없으면(version null) 첫 항목을 저장할 때 새로 만든다.
  const canEditBasic =
    !dbLoading &&
    !dbError &&
    !saving &&
    dbBasicDraft !== null
  const canEditProfile = canEditFinancial || canEditBasic

  const invalidField = changedFields.find((key) => {
    const value = financialDraft?.[key] ?? ''
    const max = numFields.find((field) => field.key === key)?.max ?? 0
    if (value === '') return key !== 'monthlySavable'
    return !Number.isSafeInteger(Number(value)) || Number(value) < 0 || Number(value) > max
  })
  const amountError = invalidField
    ? `${numFields.find((field) => field.key === invalidField)?.label}은 0원 이상으로 입력해 주세요.`
    : ''
  const basicError = (() => {
    if (!basicDraft || changedBasicFields.length === 0) return ''
    if (changedBasicFields.includes('birthDate') && basicDraft.birthDate.trim() === '') return '수정한 기본 조건을 입력해 주세요.'
    if (changedBasicFields.includes('birthDate')) {
      const date = basicDraft.birthDate
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || Number.isNaN(Date.parse(date)) || date > new Date().toISOString().slice(0, 10)) {
        return '올바른 생년월일을 입력해 주세요.'
      }
    }
    if (changedBasicFields.includes('householdSize') && basicDraft.householdSize.trim() !== '' && (!Number.isSafeInteger(Number(basicDraft.householdSize)) || Number(basicDraft.householdSize) < 1)) {
      return '가구원 수는 1명 이상으로 입력해 주세요.'
    }
    return ''
  })()

  const cancelEdit = () => {
    setFinancialDraft(dbDraft ? editableFinancialDraft(dbDraft) : null)
    setBasicDraft(dbBasicDraft)
    setEditing(false)
    setSaveError('')
  }

  const onSave = async (goChat = false) => {
    if (saving) return

    if (!canEditProfile || (changedFields.length > 0 && !canEditFinancial) || (changedBasicFields.length > 0 && !canEditBasic)) {
      setSaveError('DB 프로필을 불러온 후 수정해 주세요.')
      return
    }

    if (amountError || basicError) {
      setSaveError(amountError || basicError)
      return
    }

    if (changedFields.length === 0 && changedBasicFields.length === 0) {
      setEditing(false)
      if (goChat) {
        nav('/chat?q=' + encodeURIComponent('현재 저장된 금융 프로필로 상담해줘'))
      }
      return
    }

    const formatAmount = (value: string) => value === '' ? '미입력' : Number(value).toLocaleString('ko-KR') + '원'
    const confirmed = window.confirm(
      `${changedFields.map((key) => `${numFields.find((field) => field.key === key)?.label}: ${dbDraft![key] === '' ? '정보 없음' : Number(dbDraft![key]).toLocaleString('ko-KR') + '원'} → ${formatAmount(financialDraft![key])}`).join('\n')}\n` +
      `${changedBasicFields.map((key) => `${basicColumns[key]}: ${dbBasicDraft![key] || '정보 없음'} → ${basicDraft![key]}`).join('\n')}\n\n` +
      `승인하면 공용 Supabase DB에 실제로 반영됩니다.`
    )

    if (!confirmed) return

    setSaving(true)
    setSaveError('')

    try {
      // 각 승인마다 프로필 버전이 올라가므로 순서대로 처리한다.
      let version = dbVersion
      for (const key of changedFields) {
        const input = financialDraft![key]
        const value = input === '' ? null : Number(input)
        const change = version === null
          ? await createInitialProfile('financial', financialColumns[key], value)
          : await createFinancialChange(financialColumns[key], value, version)
        const approved = await approveProfileChange(change.change_id)
        version = approved.new_version
      }

      let nextBasicVersion = basicVersion
      for (const key of changedBasicFields) {
        const input = basicDraft![key].trim()
        const value = input === '' ? null : key === 'householdSize' ? Number(input) : input
        const change = nextBasicVersion === null
          ? await createInitialProfile('basic', basicColumns[key], value)
          : await createBasicChange(basicColumns[key], value, nextBasicVersion)
        const approved = await approveProfileChange(change.change_id)
        nextBasicVersion = approved.new_version
      }

      // 3. DB에서 최신 프로필 재조회
      const refreshed = await getMyProfile()

      const latestValues = readFinancialDraft(refreshed.financial_profile)
      const latestVersion =
        refreshed.financial_profile?.version ?? null

      setDbDraft(latestValues)
      setFinancialDraft(editableFinancialDraft(latestValues))
      setDbVersion(latestVersion)
      const latestBasic = readBasicDraft(refreshed.basic_profile)
      setDbBasicDraft(latestBasic)
      setBasicDraft(latestBasic)
      setBasicVersion(refreshed.basic_profile?.version ?? null)
      setEditing(false)
      await refreshData()

      toast('재무 정보가 DB에 저장되었어요.')

      if (goChat) {
        nav(
          '/chat?q=' +
          encodeURIComponent('현재 저장된 금융 프로필로 상담해줘')
        )
      }
    } catch (error) {
      // 여러 항목 중 앞선 항목만 저장됐을 수 있으므로 DB 상태를 다시 맞춘다.
      try {
        const refreshed = await getMyProfile()
        const latestValues = readFinancialDraft(refreshed.financial_profile)
        setDbDraft(latestValues)
        setFinancialDraft(editableFinancialDraft(latestValues))
        setDbVersion(refreshed.financial_profile?.version ?? null)
        const latestBasic = readBasicDraft(refreshed.basic_profile)
        setDbBasicDraft(latestBasic)
        setBasicDraft(latestBasic)
        setBasicVersion(refreshed.basic_profile?.version ?? null)
        await refreshData()
      } catch {
        // 원래 저장 오류를 우선 보여준다.
      }
      setSaveError(
        error instanceof Error
          ? `${error.message} 저장된 항목이 있을 수 있으므로 현재 값을 확인해 주세요.`
          : '재무 정보 저장에 실패했습니다.'
      )
    } finally {
      setSaving(false)
    }
  }

  const closeWithdraw = () => {
    if (withdrawing) return
    setWithdrawOpen(false)
    setWithdrawPassword('')
    setWithdrawConfirmed(false)
    setWithdrawError('')
  }

  const withdrawAccount = async () => {
    if (withdrawing || !withdrawPassword || !withdrawConfirmed) return
    setWithdrawing(true)
    setWithdrawError('')
    try {
      await deleteAccountApi(withdrawPassword)
      clearChecklist(localStorage, user?.id)
      logout()
      nav('/login', { replace: true })
    } catch (error) {
      setWithdrawError(error instanceof Error ? error.message : '회원탈퇴 요청을 처리하지 못했습니다.')
    } finally {
      setWithdrawing(false)
    }
  }

  const savingsShare = Number.isFinite(draft.monthlyIncome) && draft.monthlyIncome > 0 && Number.isFinite(draft.monthlySavable)
    ? Math.round((draft.monthlySavable / draft.monthlyIncome) * 100)
    : null
  const displayNumber = (value: number) => Number.isFinite(value) ? value.toLocaleString('ko-KR') : ''
  const previewSavable = (() => {
    if (!financialDraft) return Number.NaN
    const income = financialDraft.monthlyIncome
    const expenses = financialDraft.monthlyExpense
    const debt = financialDraft.debt
    const payment = debt === '0' ? 0 : financialDraft.monthlyDebtPayment === ''
      ? null : Number(financialDraft.monthlyDebtPayment)
    return income !== '' && expenses !== '' && payment !== null
      ? Math.max(0, Number(income) - Number(expenses) - payment)
      : Number.NaN
  })()

  const enteredSavingsCapacity = financialDraft?.monthlySavable ?? ''

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">프로필</h1>
          <p className="page-sub">
            피니가 대화에서 추출한 금융 프로필을 확인하고 수정할 수 있어요.
            확인한 정보만 상담에 사용돼요.
          </p>
        </div>

        <div className="row">
          {editing ? (
            <>
              <button
                className="btn"
                disabled={saving}
                onClick={cancelEdit}
              >
                저장 취소
              </button>
              <button
                className="btn btn-primary"
                disabled={(changedFields.length === 0 && changedBasicFields.length === 0) || saving || !!amountError || !!basicError || (changedFields.length > 0 && !canEditFinancial) || (changedBasicFields.length > 0 && !canEditBasic)}
                onClick={() => void onSave()}
              >
                {saving ? '저장 중…' : '확인·저장'}
              </button>
            </>
          ) : (
            <button
              className="btn btn-primary"
              disabled={!canEditProfile}
              onClick={() => {
                setSaveError('')
                setFinancialDraft(dbDraft ? editableFinancialDraft(dbDraft) : null)
                setBasicDraft(dbBasicDraft)
                setEditing(true)
              }}
            >
              수정
            </button>
          )}
        </div>
      </div>

      <div className="kpi-row">
        <div><div className="stat-label">월 실수령액</div><div className="v num">{man(draft.monthlyIncome)}</div><div className="s">세후 기준</div></div>
        <div><div className="stat-label">월 저축 가능액</div><div className="v num">{man(draft.monthlySavable)}</div><div className="s">{savingsShare !== null ? `실수령액의 ${savingsShare}%` : '계산 대기'}</div></div>
        <div><div className="stat-label">순자산</div><div className="v num">{man(draft.assets - draft.debt)}</div><div className="s">자산 − 부채</div></div>
        <div><div className="stat-label">가입 중인 상품</div><div className="v num">{heldProducts.length}개</div><div className="s">예·적금 등</div></div>
      </div>

      <div
        className="grid"
        style={{
          gridTemplateColumns: 'minmax(0,1.6fr) minmax(0,1fr)',
          marginTop: 16,
        }}
      >
        <div className="stack" style={{ gap: 16 }}>
          <div className="card">
            <div className="card-head">
              <h3 className="card-title">
                재무 정보
              </h3>
              <span className={`badge ${dbLoading ? '' : dbError ? 'b-red' : 'b-green'}`} role="status">
                {dbLoading ? '불러오는 중' : dbError ? 'DB 조회 실패' : 'DB 조회 연동 완료'}
              </span>
            </div>

            {dbError && (
              <div className="err-text" role="alert">
                {dbError}
              </div>
            )}

            {saveError && (
              <div className="err-text" role="alert">
                {saveError}
              </div>
            )}

            {!dbLoading && !dbError && dbVersion === null && (
              <div className="small muted">
                아직 저장된 재무 정보가 없습니다. 아는 항목만 입력해 저장할 수 있습니다.
              </div>
            )}

            <div className="grid g2" style={{ gap: 14 }}>
              {numFields.map((f) => (
                <div className="field" key={f.key}>
                  <label
                    htmlFor={f.key}
                    className="row"
                    style={{ gap: 6 }}
                  >
                    {f.label}
                  </label>

                  <div className="input-wrap">
                    <input
                      id={f.key}
                      className={`input num ${
                        f.key === invalidField && editing && amountError
                          ? 'err'
                          : ''
                      }`}
                      disabled={
                        !editing ||
                        (f.key === 'monthlyDebtPayment' && financialDraft?.debt === '0') ||
                        !canEditFinancial
                      }
                      inputMode="numeric"
                      placeholder={dbLoading ? "불러오는 중…" : undefined}
                      value={
                        f.key === 'monthlySavable' && !editing && enteredSavingsCapacity === ''
                          ? displayNumber(previewSavable)
                          : !financialDraft || financialDraft[f.key] === ''
                            ? ''
                            : Number(financialDraft[f.key]).toLocaleString('ko-KR')
                      }
                      onChange={(e) => {
                        const raw = e.target.value.replace(/[^\d]/g, '')

                        setFinancialDraft((current) => {
                          if (!current) return current
                          const next = { ...current, [f.key]: raw }
                          if (f.key === 'debt' && raw === '0') next.monthlyDebtPayment = '0'
                          return next
                        })
                        setSaveError('')
                      }}
                    />
                    <span className="suffix">원</span>
                  </div>

                  {f.key === 'monthlySavable' && !dbLoading && !dbError && (enteredSavingsCapacity === '' || Number.isFinite(previewSavable)) && (
                    <span className="small muted">
                      {enteredSavingsCapacity !== ''
                        ? ''
                        : Number.isFinite(previewSavable) ? '재무 정보로 계산' : '미입력'}
                      {enteredSavingsCapacity !== '' && Number.isFinite(previewSavable)
                        ? `재무 정보로 계산한 금액 ${displayNumber(previewSavable)}원`
                        : ''}
                    </span>
                  )}
                  {f.key === invalidField && editing && amountError && (
                    <span className="err-text">
                      {amountError}
                    </span>
                  )}
                </div>
              ))}
            </div>

            <div style={{ marginTop: 12 }}>
              <Notice tone="info">
                입력한 재무 정보는 확인 후 DB에 저장됩니다.
                월 저축 가능액은 직접 입력할 수 있습니다. 직접 입력한 값을 비우면 재무 정보가 충분할 때 계산한 금액을 표시합니다.
                부채가 0원이면 월 상환액도 0원으로 계산합니다.
                DB에 값이 없는 항목은 빈칸으로 표시됩니다.
              </Notice>
            </div>
          </div>

          <div className="card">
            <div className="card-head">
              <h3 className="card-title">기본 조건</h3>
              {dbLoading && <span className="badge" role="status">불러오는 중</span>}
            </div>

            {basicVersion === null && !dbLoading && !dbError && (
              <div className="small muted">아직 저장된 기본 조건이 없습니다. 아는 항목만 입력해 저장할 수 있습니다.</div>
            )}
            {editing && basicError && <div className="err-text" role="alert">{basicError}</div>}

            <div className="grid g2" style={{ gap: 14 }}>
              <div className="field">
                <label
                  htmlFor="region"
                  className="row"
                  style={{ gap: 6 }}
                >
                  시·도
                </label>

                <input
                  id="region"
                  className="input"
                  disabled={!editing || !canEditBasic}
                  placeholder="예: 서울특별시"
                  value={basicDraft?.regionSido ?? ''}
                  onChange={(e) => setBasicDraft((current) => current ? { ...current, regionSido: e.target.value } : current)}
                />
              </div>

              <div className="field">
                <label htmlFor="region-sigungu" className="row" style={{ gap: 6 }}>시·군·구</label>
                <input id="region-sigungu" className="input" disabled={!editing || !canEditBasic} placeholder="예: 마포구" value={basicDraft?.regionSigungu ?? ''} onChange={(e) => setBasicDraft((current) => current ? { ...current, regionSigungu: e.target.value } : current)} />
              </div>

              <div className="field">
                <label className="row" style={{ gap: 6 }}>
                  재직 여부
                </label>

                <select className="select" disabled={!editing || !canEditBasic} value={basicDraft?.employmentStatus ?? ''} onChange={(e) => setBasicDraft((current) => current ? { ...current, employmentStatus: e.target.value } : current)}>
                  <option value="">정보 없음</option>
                  <option value="employed">재직 중</option>
                  <option value="self_employed">자영업</option>
                  <option value="student">학생</option>
                  <option value="job_seeking">구직 중</option>
                  <option value="unemployed">미재직</option>
                  <option value="other">기타</option>
                </select>
              </div>

              <div className="field">
                <label
                  htmlFor="birth-date"
                  className="row"
                  style={{ gap: 6 }}
                >
                  생년월일
                </label>

                <div className="row" style={{ gap: 10 }}>
                  <input
                    id="birth-date"
                    className="input"
                    type="date"
                    style={{ flex: 1, minWidth: 0 }}
                    disabled={!editing || !canEditBasic}
                    max={new Date().toISOString().slice(0, 10)}
                    value={basicDraft?.birthDate ?? ''}
                    onChange={(e) => setBasicDraft((current) => current ? { ...current, birthDate: e.target.value } : current)}
                  />
                  <span className="badge" aria-live="polite" style={{ whiteSpace: 'nowrap' }}>
                    {ageFromBirthDate(basicDraft?.birthDate) === null
                      ? '만 나이 정보 없음'
                      : `만 ${ageFromBirthDate(basicDraft?.birthDate)}세`}
                  </span>
                </div>
              </div>

              <div className="field">
                <label
                  htmlFor="hh"
                  className="row"
                  style={{ gap: 6 }}
                >
                  가구원 수
                </label>

                <input
                  id="hh"
                  className="input"
                  type="number"
                  min={1}
                  disabled={!editing || !canEditBasic}
                  value={basicDraft?.householdSize ?? ''}
                  onChange={(e) => setBasicDraft((current) => current ? { ...current, householdSize: e.target.value } : current)}
                />
              </div>
            </div>

            <div style={{ marginTop: 16 }}>
              <Notice tone="info">
                주민등록번호·계좌번호는 수집하지 않아요.
                금융정보는 상담에 필요한 최소 항목만 저장하고,
                본인만 조회할 수 있어요.
              </Notice>
            </div>
          </div>

          <div className="card">
            <div className="card-head">
              <h3 className="card-title">가입 중인 상품</h3>
              <span className="faint small">
                유지·해지·교체 비교에 사용돼요
              </span>
            </div>

            {heldProducts.length === 0 && <div className="small muted">DB에 저장된 가입 상품 정보가 없습니다.</div>}

            {heldProducts.map((h) => (
              <div key={h.id} className="list-row">
                <div style={{ flex: 1 }}>
                  <div style={{ fontWeight: 650 }}>
                    {h.name}
                    <span className="faint small">
                      {' '}· {h.bank}
                    </span>
                  </div>

                  <div className="small faint num">
              월 {man(h.monthly)} · 연 {h.rate}% ·{' '}
                    {h.termMonths > 0 ? `${h.paidMonths}/${h.termMonths}회 납입` : '납입 횟수 정보 없음'}
                    {' '}· 가입 {h.joinedAt}
                  </div>
                </div>

                <button
                  className="btn btn-sm"
                  onClick={() => nav('/simulation?tab=held')}
                >
                  비교
                </button>
              </div>
            ))}
          </div>
        </div>

        <div className="stack" style={{ gap: 16 }}>
          <div className="card">
            <div className="card-head">
              <h3 className="card-title">이번 달 저축 계획</h3>
            </div>

            <div
              className="big-value num"
              style={{ margin: '0 0 4px' }}
            >
              {man(draft.monthlySavable)}
            </div>

            <div className="small muted">
              {Number.isFinite(draft.monthlySavable)
                ? '프로필에 입력된 월 저축 가능액 기준'
                : '월 저축 가능액을 입력하면 여기에 표시됩니다.'}
            </div>

            <div className="divider" />

            <div className="row between small">
              <span className="muted">순자산 (DB 기반 계산)</span>
              <span
                className="num"
                style={{ fontWeight: 700 }}
              >
                {man(draft.assets - draft.debt)}
              </span>
            </div>

            <div
              className="row between small"
              style={{ marginTop: 6 }}
            >
              <span className="muted">
                월 실수령액 대비 저축 계획
              </span>

              <span
                className="num"
                style={{ fontWeight: 700 }}
              >
                {savingsShare !== null ? `${savingsShare}%` : '계산 대기'}
              </span>
            </div>

            <button
              className="btn btn-primary btn-block"
              style={{ marginTop: 18 }}
              disabled={saving || dbLoading || !!dbError}
              onClick={() => {
                if (editing && (changedFields.length > 0 || changedBasicFields.length > 0)) {
                  void onSave(true)
                } else if (editing) {
                  setEditing(false)
                  nav(
                    '/chat?q=' +
                    encodeURIComponent('현재 저장된 금융 프로필로 상담해줘')
                  )
                } else {
                  nav(
                    '/chat?q=' +
                    encodeURIComponent('현재 저장된 금융 프로필로 상담해줘')
                  )
                }
              }}
            >
              프로필 저장 후 상담하기
              <ArrowRight size={16} />
            </button>
          </div>

          <div className="card">
            <div className="card-head">
              <h3 className="card-title">
                변경 이력
              </h3>
            </div>

            {profileHistory.length === 0 && (
              <div className="small faint">
                표시할 변경 이력이 없어요.
              </div>
            )}

            {profileHistory.slice(0, 6).map((h, i) => (
              <div
                key={i}
                className="list-row small"
                style={{ alignItems: 'flex-start' }}
              >
                <div style={{ flex: 1 }}>
                  <div style={{ fontWeight: 600 }}>
                    {h.field}
                  </div>

                  <div className="faint num">
                    {h.from}
                    {' '}→{' '}
                    <span style={{ color: 'var(--text)' }}>
                      {h.to}
                    </span>
                  </div>
                </div>

                <span className="xs faint num">{h.at}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="card account-danger-card" style={{ marginTop: 16 }}>
        <div className="card-head">
          <div>
            <h3 className="card-title">계정 관리</h3>
            <p className="small muted" style={{ margin: '6px 0 0' }}>Y:Fin 계정과 저장된 개인정보를 관리합니다.</p>
          </div>
          <button className="btn btn-sm" type="button" onClick={() => { setWithdrawOpen(true); setWithdrawError('') }}>
            회원탈퇴
          </button>
        </div>
      </div>

      {withdrawOpen && (
        <div className="overlay" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) closeWithdraw() }}>
          <div className="modal account-withdraw-modal" role="dialog" aria-modal="true" aria-labelledby="withdraw-title">
            <div className="card-head">
              <h2 id="withdraw-title" className="card-title">회원탈퇴</h2>
              <button className="btn btn-ghost btn-sm" type="button" onClick={closeWithdraw} disabled={withdrawing}>취소</button>
            </div>
            <p className="small muted">탈퇴하면 다음 정보가 즉시 삭제되며 복구할 수 없습니다.</p>
            <ul className="account-withdraw-list">
              <li>계정 및 개인정보</li>
              <li>금융 프로필과 저장된 목표</li>
              <li>상담 기억과 재무계획</li>
            </ul>
            <div className="field">
              <label htmlFor="withdraw-password">현재 비밀번호</label>
              <input
                id="withdraw-password"
                className="input"
                type="password"
                autoComplete="current-password"
                value={withdrawPassword}
                onChange={(event) => { setWithdrawPassword(event.target.value); setWithdrawError('') }}
                disabled={withdrawing}
              />
            </div>
            <label className="account-withdraw-confirm">
              <input
                type="checkbox"
                checked={withdrawConfirmed}
                onChange={(event) => setWithdrawConfirmed(event.target.checked)}
                disabled={withdrawing}
              />
              <span>삭제 내용을 확인했으며, 복구할 수 없다는 점에 동의합니다.</span>
            </label>
            {withdrawError && <div className="err-text" role="alert">{withdrawError}</div>}
            <div className="row" style={{ justifyContent: 'flex-end', marginTop: 16 }}>
              <button className="btn" type="button" onClick={closeWithdraw} disabled={withdrawing}>취소</button>
              <button className="btn btn-danger" type="button" onClick={() => void withdrawAccount()} disabled={withdrawing || !withdrawPassword || !withdrawConfirmed}>
                {withdrawing ? <Loader2 size={16} className="spin" /> : '회원탈퇴'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
