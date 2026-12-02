import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { defaultGoals, defaultProfile, realChecklist, type ChecklistGroup, type Goal, type Profile } from './data/mock'
import type { LoginResponse } from './api/auth'

// 백엔드 연동 전까지 localStorage에 저장하는 목업 상태 저장소
// TODO(API): /api/auth, /api/profile, /api/goals, /api/checklist 로 교체

type User = { id: string; name: string; gender: string; birth: string }
type ProfileChange = { at: string; field: string; from: string; to: string }

type Store = {
  user: User | null
  login: (id: string, pw: string) => { ok: boolean; message?: string }
  signup: (u: User & { pw: string }) => { ok: boolean; message?: string }
  isIdTaken: (id: string) => boolean
  logout: () => void
  profile: Profile
  profileConfirmed: boolean
  saveProfile: (p: Profile) => void
  profileHistory: ProfileChange[]
  goals: Goal[]
  upsertGoal: (g: Goal) => { ok: boolean; message?: string }
  removeGoal: (id: string) => void
  checklist: ChecklistGroup[]
  toggleCheck: (gid: string, iid: string) => void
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

const labels: Partial<Record<keyof Profile, string>> = {
  monthlyIncome: '월 소득', monthlyExpense: '월 지출', assets: '보유 자산', debt: '부채', savings: '저축액',
  monthlySavable: '월 저축 가능액', region: '지역', employment: '재직 여부', age: '나이', householdSize: '가구원 수',
}

// 예시 사용자 이름. 예전 이름(김하늘)으로 저장된 브라우저 데이터도 바꿔 줌
const DEMO_NAME = '김피니'
const renameDemo = <T,>(v: T): T => (v ? JSON.parse(JSON.stringify(v).split('김하늘').join(DEMO_NAME)) : v)

export function StoreProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(() => {
  const token = sessionStorage.getItem('finpath:access_token')
    if (!token) return null

    return renameDemo(load<User | null>('user', null))
  })
  const [accounts, setAccounts] = useState<Record<string, User & { pw: string }>>(() =>
    renameDemo(load('accounts', { demo: { id: 'demo', pw: 'demo1234!', name: DEMO_NAME, gender: '여', birth: '1999-04-12' } })),
  )
  const [profile, setProfile] = useState<Profile>(() => load('profile', defaultProfile))
  const [profileConfirmed, setConfirmed] = useState<boolean>(() => load('profileConfirmed', true))
  const [profileHistory, setHistory] = useState<ProfileChange[]>(() =>
    load('profileHistory', [
      { at: '2026-11-25 14:02', field: '월 저축 가능액', from: '1,000,000원', to: '1,200,000원' },
      { at: '2026-11-12 09:40', field: '월 소득', from: '2,600,000원', to: '2,800,000원' },
    ]),
  )
  const [goals, setGoals] = useState<Goal[]>(() => load('goals', defaultGoals))
  // v2: 실데이터(온통청년) 기반 체크리스트. 예전 목업 체크리스트가 남아 있지 않도록 키를 바꿈
  const [checklist, setChecklist] = useState<ChecklistGroup[]>(() => load('checklist.v2', realChecklist))
  const [toastMsg, setToast] = useState<string | null>(null)
  const [theme, setThemeState] = useState<'light' | 'dark' | 'system'>(() => load('theme', 'system'))


  // JWT 만료 시 React 로그인 상태 초기화
  useEffect(() => {
    const handleAuthExpired = () => {
      setUser(null)
    }

    window.addEventListener('finpath:auth-expired', handleAuthExpired)

    return () => {
      window.removeEventListener('finpath:auth-expired', handleAuthExpired)
    }
  }, [])

  useEffect(() => save('user', user), [user])
  useEffect(() => save('accounts', accounts), [accounts])
  useEffect(() => save('profile', profile), [profile])
  useEffect(() => save('profileConfirmed', profileConfirmed), [profileConfirmed])
  useEffect(() => save('profileHistory', profileHistory), [profileHistory])
  useEffect(() => save('goals', goals), [goals])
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

  const value = useMemo<Store>(() => ({
    user,
    authLogin: (result) => {
      sessionStorage.setItem('finpath:access_token', result.access_token)
      setUser({
        id: result.user_id,
        name: result.nickname,
        gender: '',
        birth: '',
      })
    },
    login: (id, pw) => {
      const a = accounts[id]
      if (!a || a.pw !== pw) return { ok: false, message: '아이디 또는 비밀번호가 올바르지 않습니다.' }
      setUser({ id: a.id, name: a.name, gender: a.gender, birth: a.birth })
      return { ok: true }
    },
    signup: (u) => {
      if (accounts[u.id]) return { ok: false, message: '이미 사용 중인 아이디입니다.' }
      setAccounts((p) => ({ ...p, [u.id]: u }))
      setUser({ id: u.id, name: u.name, gender: u.gender, birth: u.birth })
      return { ok: true }
    },
    isIdTaken: (id) => !!accounts[id],
    
    logout: () => {
      sessionStorage.removeItem('finpath:access_token')
      setUser(null)
    },
    profile,
    profileConfirmed,
    saveProfile: (p) => {
      const now = new Date()
      const at = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')} ${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`
      const changes: ProfileChange[] = []
      ;(Object.keys(p) as (keyof Profile)[]).forEach((k) => {
        if (p[k] !== profile[k] && labels[k]) {
          const f = (v: unknown) => (typeof v === 'number' && k !== 'age' && k !== 'householdSize' ? v.toLocaleString('ko-KR') + '원' : String(v))
          changes.push({ at, field: labels[k]!, from: f(profile[k]), to: f(p[k]) })
        }
      })
      if (changes.length) setHistory((h) => [...changes, ...h].slice(0, 20))
      setProfile(p)
      setConfirmed(true)
    },
    profileHistory,
    goals,
    upsertGoal: (g) => {
      const exists = goals.some((x) => x.id === g.id)
      if (!exists && goals.length >= MAX_GOALS) return { ok: false, message: `목표는 최대 ${MAX_GOALS}개까지 관리할 수 있어요.` }
      setGoals((prev) => (exists ? prev.map((x) => (x.id === g.id ? g : x)) : [...prev, g]))
      return { ok: true }
    },
    removeGoal: (id) => setGoals((p) => p.filter((g) => g.id !== id)),
    checklist,
    toggleCheck: (gid, iid) =>
      setChecklist((p) => p.map((g) => (g.id !== gid ? g : { ...g, items: g.items.map((i) => (i.id === iid ? { ...i, done: !i.done } : i)) }))),
    toast,
    toastMsg,
    theme,
    setTheme: setThemeState,
  }), [user, accounts, profile, profileConfirmed, profileHistory, goals, checklist, toast, toastMsg, theme])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useStore() {
  const c = useContext(Ctx)
  if (!c) throw new Error('StoreProvider missing')
  return c
}

export const won = (n: number) => Math.round(n).toLocaleString('ko-KR') + '원'
export const man = (n: number) => {
  const v = n / 10_000
  if (Math.abs(v) >= 10_000) return (v / 10_000).toFixed(v % 10_000 === 0 ? 0 : 2).replace(/\.?0+$/, '') + '억원'
  return Math.round(v).toLocaleString('ko-KR') + '만원'
}
export const pct = (a: number, b: number) => (b <= 0 ? 0 : Math.min(100, Math.round((a / b) * 100)))
