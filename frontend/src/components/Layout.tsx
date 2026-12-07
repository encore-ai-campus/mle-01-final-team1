import { useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { BookOpen, Calculator, Database, Home, ListChecks, LogOut, Menu, MessageCircle, Moon, Sun, Target, UserRound, Monitor, PanelLeftClose, PanelLeftOpen } from 'lucide-react'
import { useStore } from '../store'
import { LogoMark, Wordmark } from './Logo'

const nav = [
  { to: '/', label: '메인', icon: Home, color: 'var(--text)', bg: 'var(--gray-soft)' },
  { to: '/chat', label: '피니 상담', icon: MessageCircle, color: 'var(--primary)', bg: 'var(--primary-soft)' },
  { to: '/profile', label: '프로필·목표 입력', icon: UserRound, color: 'var(--pink)', bg: 'var(--pink-soft)' },
  { to: '/goals', label: '목표 대시보드', icon: Target, color: 'var(--purple)', bg: 'var(--purple-soft)' },
  { to: '/simulation', label: '시뮬레이션', icon: Calculator, color: 'var(--teal)', bg: 'var(--teal-soft)' },
  { to: '/checklist', label: '신청 체크리스트', icon: ListChecks, color: 'var(--green)', bg: 'var(--green-soft)' },
  { to: '/info', label: '금융 정보', icon: BookOpen, color: 'var(--amber)', bg: 'var(--amber-soft)' },
]

export default function Layout() {
  const { user, logout, theme, setTheme } = useStore()
  const [open, setOpen] = useState(false)
  const [collapsed, setCollapsed] = useState(false)
  const loc = useLocation()
  const ThemeIcon = theme === 'dark' ? Moon : theme === 'light' ? Sun : Monitor
  const nextTheme = theme === 'system' ? 'light' : theme === 'light' ? 'dark' : 'system'
  const themeLabel = { system: '시스템', light: '라이트', dark: '다크' }[theme]

  return (
    <div className="app">
      <div className="mobile-top">
        <button className="btn btn-ghost btn-icon" onClick={() => setOpen((o) => !o)} aria-label="메뉴"><Menu size={20} /></button>
        <Link to="/welcome" className="brand" style={{ padding: 0 }} aria-label="Y:Fin 서비스 소개"><LogoMark size={30} /><Wordmark height={20} /></Link>
        <div style={{ width: 38 }} />
      </div>
      <aside className={`sidebar ${open ? 'open' : ''} ${collapsed ? 'collapsed' : ''}`} onClick={() => setOpen(false)}>
        <button className="sidebar-collapse" type="button" onClick={(e) => { e.stopPropagation(); setOpen(false); setCollapsed(true) }} aria-label="메뉴 접기" title="메뉴 접기"><PanelLeftClose size={20} /></button>
        <Link to="/welcome" className="brand" aria-label="Y:Fin 서비스 소개" title="서비스 소개 보기">
          <LogoMark size={36} />
          <div><Wordmark height={22} /><small>YOUTH × FINANCE 청년 금융 설계</small></div>
        </Link>
        {nav.map((n) => (
          <NavLink key={n.to} to={n.to} end={n.to === '/'} className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}>
            <span className="ico" style={{ background: n.bg, color: n.color }}><n.icon size={15} /></span>
            {n.label}
          </NavLink>
        ))}
        <div className="nav-label">관리자</div>
        <NavLink to="/admin" className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}>
          <span className="ico" style={{ background: 'var(--gray-soft)' }}><Database size={15} /></span>
          데이터 현황·재색인
        </NavLink>
        <div className="sidebar-foot">
          <div className="xs faint" style={{ padding: '0 12px' }}>Team 캐시캐치 CashCatch</div>
          <button className="nav-item" style={{ border: 0, background: 'transparent', cursor: 'pointer' }} onClick={(e) => { e.stopPropagation(); setTheme(nextTheme) }}>
            <span className="ico"><ThemeIcon size={15} /></span>테마: {themeLabel}
          </button>
          <div className="user-chip">
            <div className="avatar">{user?.name.slice(0, 1)}</div>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontWeight: 650, fontSize: 14 }}>{user?.name}</div>
              <div className="faint xs">@{user?.id}</div>
            </div>
            <button className="btn btn-ghost btn-icon btn-sm" onClick={logout} aria-label="로그아웃" title="로그아웃"><LogOut size={16} /></button>
          </div>
        </div>
      </aside>
      <main className="main" key={loc.pathname}>
        {collapsed && <button className="sidebar-expand" type="button" onClick={() => setCollapsed(false)} aria-label="메뉴 펼치기" title="메뉴 펼치기"><PanelLeftOpen size={20} /></button>}
        <Outlet />
      </main>
    </div>
  )
}
