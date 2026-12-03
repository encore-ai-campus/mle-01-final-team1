
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  ArrowRight,
  Briefcase,
  Building2,
  CalendarClock,
  Coins,
  History,
  Landmark,
  MapPin,
  PiggyBank,
  Users,
  Wallet,
} from 'lucide-react'
import { man, useStore } from '../store'
import { Notice } from '../components/ui'
import {
  getMyProfile,
  createFinancialChange,
  approveProfileChange,
} from '../api/profile'

// SCR-003 프로필 정보 확인·수정
type NumKey =
  | 'monthlyIncome'
  | 'monthlyExpense'
  | 'assets'
  | 'debt'
  | 'savings'
  | 'monthlySavable'

const numFields: {
  key: NumKey
  label: string
  icon: typeof Wallet
  max: number
}[] = [
  { key: 'monthlyIncome', label: '월 소득', icon: Wallet, max: 100_000_000 },
  { key: 'monthlyExpense', label: '월 지출', icon: Coins, max: 100_000_000 },
  { key: 'assets', label: '보유 자산', icon: Landmark, max: 10_000_000_000 },
  { key: 'debt', label: '부채', icon: Building2, max: 10_000_000_000 },
  { key: 'savings', label: '현재 저축액', icon: PiggyBank, max: 10_000_000_000 },
  { key: 'monthlySavable', label: '월 저축 가능액', icon: PiggyBank, max: 100_000_000 },
]

const regions = [
  '서울특별시 마포구',
  '서울특별시 강남구',
  '서울특별시 관악구',
  '경기도 성남시',
  '경기도 수원시',
  '인천광역시 연수구',
  '부산광역시 해운대구',
  '대전광역시 유성구',
]

export default function ProfilePage() {
  const { profile, profileHistory, toast, heldProducts, refreshData, user } = useStore()
  const nav = useNavigate()

  const draft = profile

  const [editing, setEditing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [dbLoading, setDbLoading] = useState(true)
  const [dbError, setDbError] = useState('')
  const [saveError, setSaveError] = useState('')

  // 실제 Supabase 데이터
  const [dbIncome, setDbIncome] = useState<number | null>(null)
  const [incomeDraft, setIncomeDraft] = useState<number | null>(null)
  const [dbVersion, setDbVersion] = useState<number | null>(null)

  useEffect(() => {
    let active = true

    getMyProfile()
      .then((data) => {
        if (!active) return

        const income =
          data.financial_profile?.monthly_net_income_krw ?? null

        setDbIncome(income)
        setIncomeDraft(income)
        setDbVersion(data.financial_profile?.version ?? null)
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

  const incomeDirty =
    dbIncome !== null &&
    incomeDraft !== null &&
    incomeDraft !== dbIncome

  const canEditIncome =
    !dbLoading &&
    !dbError &&
    !saving &&
    dbIncome !== null &&
    dbVersion !== null

  const incomeError =
    incomeDraft === null
      ? '월 소득 정보가 없습니다.'
      : !Number.isSafeInteger(incomeDraft) ||
          incomeDraft < 0 ||
          incomeDraft > 100_000_000
        ? '월 소득은 0원 이상 1억 원 이하로 입력해 주세요.'
        : ''

  const cancelEdit = () => {
    setIncomeDraft(dbIncome)
    setEditing(false)
    setSaveError('')
  }

  const onSave = async (goChat = false) => {
    if (saving) return

    if (!canEditIncome || incomeDraft === null || dbVersion === null) {
      setSaveError('DB 프로필을 불러온 후 수정해 주세요.')
      return
    }

    if (incomeError) {
      setSaveError(incomeError)
      return
    }

    if (!incomeDirty) {
      setEditing(false)
      if (goChat) {
        nav('/chat?q=' + encodeURIComponent('현재 저장된 금융 프로필로 상담해줘'))
      }
      return
    }

    const confirmed = window.confirm(
      `월 소득을 변경하시겠습니까?\n\n` +
      `현재: ${dbIncome?.toLocaleString('ko-KR')}원\n` +
      `변경: ${incomeDraft.toLocaleString('ko-KR')}원\n\n` +
      `승인하면 공용 Supabase DB에 실제로 반영됩니다.`
    )

    if (!confirmed) return

    setSaving(true)
    setSaveError('')

    try {
      // 1. 변경 요청 생성
      const change = await createFinancialChange(
        'monthly_net_income_krw',
        incomeDraft,
        dbVersion,
        'update'
      )

      // 2. 사용자가 확인한 변경 요청 승인
      await approveProfileChange(change.change_id)

      // 3. DB에서 최신 프로필 재조회
      const refreshed = await getMyProfile()

      const latestIncome =
        refreshed.financial_profile?.monthly_net_income_krw ?? null
      const latestVersion =
        refreshed.financial_profile?.version ?? null

      setDbIncome(latestIncome)
      setIncomeDraft(latestIncome)
      setDbVersion(latestVersion)
      setEditing(false)
      await refreshData()

      toast('월 소득 변경이 승인되어 DB에 저장되었어요.')

      if (goChat) {
        nav(
          '/chat?q=' +
          encodeURIComponent('현재 저장된 금융 프로필로 상담해줘')
        )
      }
    } catch (error) {
      setSaveError(
        error instanceof Error
          ? error.message
          : '월 소득 변경에 실패했습니다.'
      )
    } finally {
      setSaving(false)
    }
  }

  const surplus = draft.monthlyIncome - draft.monthlyExpense
  const displayNumber = (value: number) => Number.isFinite(value) ? value.toLocaleString('ko-KR') : ''

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">프로필·목표 입력</h1>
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
                disabled={!incomeDirty || saving || !canEditIncome || !!incomeError}
                onClick={() => void onSave()}
              >
                {saving ? '저장 중…' : '확인·저장'}
              </button>
            </>
          ) : (
            <button
              className="btn btn-primary"
              disabled={!canEditIncome}
              onClick={() => {
                setSaveError('')
                setIncomeDraft(dbIncome)
                setEditing(true)
              }}
            >
              수정
            </button>
          )}
        </div>
      </div>

      <div
        className="grid"
        style={{
          gridTemplateColumns: 'minmax(0,1.6fr) minmax(0,1fr)',
        }}
      >
        <div className="stack" style={{ gap: 16 }}>
          <div className="card">
            <div className="card-head">
              <h3 className="card-title">
                재무 정보 (월 소득만 DB 연동)
              </h3>
              <span className="badge b-green">
                DB 조회 연동
              </span>
            </div>

            {dbLoading && (
              <div className="small muted">
                금융 프로필을 불러오는 중...
              </div>
            )}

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

            {!dbLoading && !dbError && dbIncome === null && (
              <div className="small muted">
                DB에 등록된 월 소득 정보가 없습니다.
                먼저 금융 프로필을 생성해야 합니다.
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
                    <f.icon size={14} />
                    {f.label}
                  </label>

                  <div className="input-wrap">
                    <input
                      id={f.key}
                      className={`input num ${
                        f.key === 'monthlyIncome' && editing && incomeError
                          ? 'err'
                          : ''
                      }`}
                      disabled={
                        !editing ||
                        f.key !== 'monthlyIncome' ||
                        !canEditIncome
                      }
                      inputMode="numeric"
                      value={
                        f.key === 'monthlyIncome'
                          ? incomeDraft?.toLocaleString('ko-KR') ?? ''
                          : displayNumber(draft[f.key])
                      }
                      onChange={(e) => {
                        if (f.key !== 'monthlyIncome') return

                        const raw = e.target.value.replace(/[^\d]/g, '')

                        setIncomeDraft(
                          raw === '' ? 0 : Number(raw)
                        )
                        setSaveError('')
                      }}
                    />
                    <span className="suffix">원</span>
                  </div>

                  {f.key === 'monthlyIncome' && editing && incomeError && (
                    <span className="err-text">
                      {incomeError}
                    </span>
                  )}
                </div>
              ))}
            </div>

            <div style={{ marginTop: 12 }}>
              <Notice tone="info">
                월 소득은 Supabase에 저장된 실제 정보입니다.
                수정 시 확인 후 DB에 반영됩니다.
                DB에 없는 항목은 “정보 없음”으로 표시하며 계산에 사용하지 않아요.
              </Notice>
            </div>
          </div>

          <div className="card">
            <div className="card-head">
              <h3 className="card-title">기본 조건</h3>
            </div>

            <div className="grid g2" style={{ gap: 14 }}>
              <div className="field">
                <label
                  htmlFor="region"
                  className="row"
                  style={{ gap: 6 }}
                >
                  <MapPin size={14} />
                  지역
                </label>

                <select
                  id="region"
                  className="select"
                  disabled
                  value={draft.region}
                  onChange={() => {}}
                >
                  {[...new Set([draft.region, ...regions])].map(
                    (r) => (
                      <option key={r}>{r}</option>
                    )
                  )}
                </select>
              </div>

              <div className="field">
                <label className="row" style={{ gap: 6 }}>
                  <Briefcase size={14} />
                  재직 여부
                </label>

                <div
                  className="seg"
                  style={{
                    height: 42,
                    alignItems: 'center',
                    opacity: 0.7,
                  }}
                >
                  {(['재직 중', '미재직', '구직 중'] as const).map(
                    (v) => (
                      <button
                        key={v}
                        type="button"
                        disabled
                        className={draft.employment === v ? 'on' : ''}
                        style={{ flex: 1 }}
                      >
                        {v}
                      </button>
                    )
                  )}
                </div>
              </div>

              <div className="field">
                <label
                  htmlFor="age"
                  className="row"
                  style={{ gap: 6 }}
                >
                  <CalendarClock size={14} />
                  만 나이
                </label>

                <input
                  id="age"
                  className="input"
                  type="number"
                  disabled
                  value={Number.isFinite(draft.age) ? draft.age : ''}
                  readOnly
                />
              </div>

              <div className="field">
                <label
                  htmlFor="hh"
                  className="row"
                  style={{ gap: 6 }}
                >
                  <Users size={14} />
                  가구원 수
                </label>

                <input
                  id="hh"
                  className="input"
                  type="number"
                  min={1}
                  disabled
                  value={Number.isFinite(draft.householdSize) ? draft.householdSize : ''}
                  readOnly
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
                <div
                  className="icon-tile"
                  style={{
                    background: 'var(--teal-soft)',
                    color: 'var(--teal)',
                  }}
                >
                  <PiggyBank size={18} />
                </div>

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
          <div
            className="card"
            style={{
              background:
                'linear-gradient(160deg, var(--primary-soft), var(--bg-elev) 60%)',
            }}
          >
            <div className="stat-label">
              월 여유 자금 (DB 기반 계산)
            </div>

            <div
              className="big-value num"
              style={{ margin: '6px 0 4px' }}
            >
              {man(surplus)}
            </div>

            <div className="small muted">
              소득 {man(draft.monthlyIncome)}
              {' '}− 지출 {man(draft.monthlyExpense)}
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
                저축 가능액 / 여유자금 (DB 기반 계산)
              </span>

              <span
                className="num"
                style={{ fontWeight: 700 }}
              >
                {Number.isFinite(surplus) && surplus > 0
                  ? Math.round(
                      (draft.monthlySavable / surplus) * 100
                    )
                  : '정보 없음'}{Number.isFinite(surplus) && surplus > 0 ? '%' : ''}
              </span>
            </div>

            <button
              className="btn btn-primary btn-block"
              style={{ marginTop: 18 }}
              disabled={saving || dbLoading || !!dbError}
              onClick={() => {
                if (editing && incomeDirty) {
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
                <History size={15} />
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
    </div>
  )
}
