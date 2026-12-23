import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { realChecklist, emptyProfile, type ChecklistGroup, type Goal, type HeldProduct, type Profile } from './data/mock'
import { currentUserApi, type LoginResponse } from './api/auth'
import { approveProfileChange, getMyProfile, replaceGoals } from './api/profile'
import { mapGoals, mapHeldProducts, mapProfile, toGoalReplacement } from './data/profileMapper'
import { tidyPolicyChecklist } from './components/policyChecklist'
import { clearChatSession } from './chatSession'

// 인증 사용자 데이터는 API에서 읽고 저장한다. localStorage에는 비계정별 UI 설정만 둔다.

type User = { id: string; name: string; gender: string; birth: string }
type ProfileChange = { at: string; field: string; from: string; to: string }

type Store = {
  user: User | null
  logout: () => void
  profile: Profile
  profileConfirmed: boolean
  saveProfile: (p: Profile) => void
  profileHistory: ProfileChange[]
  goals: Goal[]
  upsertGoal: (g: Goal) => Promise<{ ok: boolean; message?: string }>
  removeGoal: (id: string) => Promise<{ ok: boolean; message?: string }>
  heldProducts: HeldProduct[]
  dataLoading: boolean
  dataError: string | null
  refreshData: () => Promise<void>
  checklist: ChecklistGroup[]
  addChecklist: (group: ChecklistGroup) => void
  toggleCheck: (gid: string, iid: string) => void
  renameCheck: (gid: string, iid: string, label: string) => void
  removeChecklist: (gid: string) => void
  toast: (msg: string) => void
  toastMsg: string | null
  theme: 'light' | 'dark' | 'system'
  setTheme: (t: 'light' | 'dark' | 'system') => void
  authLogin: (result: LoginResponse) => void
}

const Ctx = createContext<Store | null>(null)
export const MAX_GOALS = 3 // 기획서 FR-003 기준 (화면설계서 초안의 '최대 2개'보다 우선)

function load<T>(key: string, fallback: T): T {
  try {
    const v = localStorage.getItem('finpath:' + key)
    return v ? (JSON.parse(v) as T) : fallback
  } catch {
    return fallback
  }
}
function save(key: string, v: unknown) {
  try { localStorage.setItem('finpath:' + key, JSON.stringify(v)) } catch { /* ignore */ }
}

export function StoreProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(() => {
  const token = sessionStorage.getItem('finpath:access_token')
    if (!token) return null

    try {
      const saved = sessionStorage.getItem('finpath:user')
      return saved ? JSON.parse(saved) as User : null
    } catch {
      return null
    }
  })
  const [profile, setProfile] = useState<Profile>(emptyProfile)
  const [profileConfirmed, setConfirmed] = useState(false)
  const [profileHistory] = useState<ProfileChange[]>([])
  const [goals, setGoals] = useState<Goal[]>([])
  const [heldProducts, setHeldProducts] = useState<HeldProduct[]>([])
  const [basicVersion, setBasicVersion] = useState<number | null>(null)
  const [dataLoading, setDataLoading] = useState(false)
  const [dataError, setDataError] = useState<string | null>(null)
  const activeUserId = useRef<string | null>(user?.id ?? null)
  // 체크리스트 진행상태는 아직 계정 데이터가 아닌 화면 설정으로만 유지한다.
  const [checklist, setChecklist] = useState<ChecklistGroup[]>(() => tidyPolicyChecklist(load('checklist.v2', realChecklist)))
  const [toastMsg, setToast] = useState<string | null>(null)
  const [theme, setThemeState] = useState<'light' | 'dark' | 'system'>(() => load('theme', 'system'))


  // JWT 만료 시 React 로그인 상태 초기화
  useEffect(() => {
    const handleAuthExpired = () => {
      clearChatSession()
      setUser(null)
    }

    window.addEventListener('finpath:auth-expired', handleAuthExpired)

    return () => {
      window.removeEventListener('finpath:auth-expired', handleAuthExpired)
    }
  }, [])

  useEffect(() => {
    if (user || !sessionStorage.getItem('finpath:access_token')) return
    void currentUserApi()
      .then((me) => {
        const next = { id: me.user_id, name: me.nickname, gender: me.gender ?? '', birth: me.birth_date }
        sessionStorage.setItem('finpath:user', JSON.stringify(next))
        setUser(next)
      })
      .catch(() => setUser(null))
  }, [user])

  const refreshData = useCallback(async () => {
    if (!user) return
    const expectedUserId = user.id
    setDataLoading(true)
    setDataError(null)
    try {
      const response = await getMyProfile()
      if (activeUserId.current !== expectedUserId) return
      setProfile(mapProfile(response))
      setGoals(mapGoals(response))
      setHeldProducts(mapHeldProducts(response))
      setBasicVersion(response.basic_profile?.version ?? null)
      setConfirmed(Boolean(response.basic_profile || response.financial_profile))
    } catch (error) {
      if (activeUserId.current !== expectedUserId) return
      setDataError(error instanceof Error ? error.message : '사용자 데이터를 불러오지 못했습니다.')
      setProfile(emptyProfile)
      setGoals([])
      setHeldProducts([])
      setBasicVersion(null)
      setConfirmed(false)
    } finally {
      if (activeUserId.current === expectedUserId) setDataLoading(false)
    }
  }, [user])

  useEffect(() => {
    activeUserId.current = user?.id ?? null
    if (!user) {
      setProfile(emptyProfile)
      setGoals([])
      setHeldProducts([])
      setBasicVersion(null)
      setConfirmed(false)
      setDataError(null)
      setDataLoading(false)
      return
    }
    void refreshData()
  }, [user, refreshData])

  useEffect(() => save('checklist.v2', checklist), [checklist])
  useEffect(() => {
    save('theme', theme)
    if (theme === 'system') document.documentElement.removeAttribute('data-theme')
    else document.documentElement.setAttribute('data-theme', theme)
  }, [theme])

  const toast = useCallback((msg: string) => {
    setToast(msg)
    window.setTimeout(() => setToast((m) => (m === msg ? null : m)), 2400)
  }, [])

  const persistGoals = useCallback(async (nextGoals: Goal[]) => {
    if (basicVersion === null) return { ok: false, message: '기본 프로필을 먼저 저장해 주세요.' }
    try {
      const change = await replaceGoals(nextGoals.map(toGoalReplacement), basicVersion)
      await approveProfileChange(change.change_id)
      await refreshData()
      return { ok: true }
    } catch (error) {
      return { ok: false, message: error instanceof Error ? error.message : '목표 저장에 실패했습니다.' }
    }
  }, [basicVersion, refreshData])

  const value = useMemo<Store>(() => ({
    user,
    authLogin: (result) => {
      sessionStorage.setItem('finpath:access_token', result.access_token)
      const next = {
        id: result.user_id,
        name: result.nickname,
        gender: '',
        birth: '',
      }
      sessionStorage.setItem('finpath:user', JSON.stringify(next))
      setUser(next)
    },
    logout: () => {
      clearChatSession()
      sessionStorage.removeItem('finpath:access_token')
      sessionStorage.removeItem('finpath:user')
      setUser(null)
    },
    profile,
    profileConfirmed,
    saveProfile: setProfile,
    profileHistory,
    goals,
    upsertGoal: async (g) => {
      const exists = goals.some((x) => x.id === g.id)
      if (!exists && goals.length >= MAX_GOALS) return { ok: false, message: `목표는 최대 ${MAX_GOALS}개까지 관리할 수 있어요.` }
      return persistGoals(exists ? goals.map((x) => (x.id === g.id ? g : x)) : [...goals, g])
    },
    removeGoal: async (id) => persistGoals(goals.filter((g) => g.id !== id)),
    heldProducts,
    dataLoading,
    dataError,
    refreshData,
    checklist,
    addChecklist: (group) => setChecklist((current) => {
      const existing = current.find((item) => item.id === group.id)
      return existing ? current : [group, ...current]
    }),
    toggleCheck: (gid, iid) =>
      setChecklist((p) => p.map((g) => (g.id !== gid ? g : { ...g, items: g.items.map((i) => (i.id === iid ? { ...i, done: !i.done } : i)) }))),
    renameCheck: (gid, iid, label) => setChecklist((groups) => groups.map((group) => group.id !== gid ? group : {
      ...group, items: group.items.map((item) => item.id !== iid ? item : {
        ...item, label: label.trim(), originalLabel: item.originalLabel ?? item.label, edited: true,
      }),
    })),
    removeChecklist: (gid) => setChecklist((groups) => groups.filter((group) => group.id !== gid)),
    toast,
    toastMsg,
    theme,
    setTheme: setThemeState,
  }), [user, profile, profileConfirmed, profileHistory, goals, persistGoals, heldProducts, dataLoading, dataError, refreshData, checklist, toast, toastMsg, theme])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useStore() {
  const c = useContext(Ctx)
  if (!c) throw new Error('StoreProvider missing')
  return c
}

export const won = (n: number | null | undefined) => typeof n === 'number' && Number.isFinite(n) ? Math.round(n).toLocaleString('ko-KR') + '원' : '정보 없음'
export const man = (n: number | null | undefined) => {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '정보 없음'
  const v = n / 10_000
  if (Math.abs(v) >= 10_000) return (v / 10_000).toFixed(v % 10_000 === 0 ? 0 : 2).replace(/\.?0+$/, '') + '억원'
  return Math.round(v).toLocaleString('ko-KR') + '만원'
}
const finite = (n: number | null | undefined): n is number => typeof n === 'number' && Number.isFinite(n)
export const pct = (a: number | null | undefined, b: number | null | undefined) => finite(a) && finite(b) && b > 0 ? Math.min(100, Math.round((a / b) * 100)) : 0
/** 값이 비어 있으면 0%로 보이지 않게 '-'로 표시한다. */
export const pctLabel = (a: number | null | undefined, b: number | null | undefined) => finite(a) && finite(b) && b > 0 ? `${pct(a, b)}%` : '-'
