import { useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { BookOpen, ChevronRight, Database, Home, LogOut, Menu, MessageCircle, Moon, Sun, Target, Monitor, PanelLeftClose, PanelLeftOpen, type LucideIcon } from 'lucide-react'
import { useStore } from '../store'
import { LogoMark, Wordmark } from './Logo'

// 폴더형 메뉴: 상위 메뉴(폴더) → 하위 화면. 레퍼런스: Stripe 대시보드 사이드바, Notion 페이지 트리
type Leaf = { to: string; label: string; count?: (s: ReturnType<typeof useStore>) => number | null }
type Folder = { id: string; label: string; icon: LucideIcon; children: Leaf[] }
export const NAV: Folder[] = [
  { id: 'consult', label: '상담', icon: MessageCircle, children: [
    { to: '/chat', label: '피니 상담' },
    { to: '/checklist', label: '신청 체크리스트', count: (s) => s.checklist.reduce((a, g) => a + g.items.filter((i) => !i.done).length, 0) || null },
    { to: '/calendar', label: '일정 캘린더' },
  ] },
  { id: 'plan', label: '내 자산 설계', icon: Target, children: [
    { to: '/goals', label: '목표' },
    { to: '/simulation', label: '시뮬레이션' },
    { to: '/profile', label: '프로필' },
  ] },
  { id: 'info', label: '정보', icon: BookOpen, children: [
    { to: '/info', label: '금융상품·청년정책' },
    // 커뮤니티(/community)는 12-21 유진 결정으로 메뉴에서 뺌. 화면 코드(pages/Community.tsx)는 남겨 둠.
  ] },
  { id: 'admin', label: '관리자', icon: Database, children: [
    { to: '/admin', label: '데이터 현황·재색인' },
  ] },
]

export function crumbsFor(path: string): { folder?: string; page: string; parent?: { to: string; label: string } } {
  if (path === '/') return { page: '홈' }
  for (const f of NAV) {
    const leaf = [...f.children].sort((a, b) => b.to.length - a.to.length).find((c) => path === c.to || path.startsWith(c.to + '/'))
    if (leaf) return path === leaf.to ? { folder: f.label, page: leaf.label } : { folder: f.label, parent: leaf, page: '상세' }
  }
  return { page: '' }
}

export default function Layout() {
  const store = useStore()
  const { user, logout, theme, setTheme } = store
  const [open, setOpen] = useState(false)
  const [collapsed, setCollapsed] = useState(false)
  const loc = useLocation()
  const activeFolder = NAV.find((f) => f.children.some((c) => loc.pathname === c.to || loc.pathname.startsWith(c.to + '/')))?.id
  const [folders, setFolders] = useState<Record<string, boolean>>({ consult: true, plan: true, info: true, admin: false })
  const ThemeIcon = theme === 'dark' ? Moon : theme === 'light' ? Sun : Monitor
  const nextTheme = theme === 'system' ? 'light' : theme === 'light' ? 'dark' : 'system'
  const themeLabel = { system: '시스템', light: '라이트', dark: '다크' }[theme]
  const c = crumbsFor(loc.pathname)

  return (
    <div className="app">
      <div className="mobile-top">
        <button className="btn btn-ghost btn-icon" onClick={() => setOpen((o) => !o)} aria-label="메뉴"><Menu size={20} /></button>
        <Link to="/welcome" className="brand" style={{ padding: 0 }} aria-label="Y:Fin 서비스 소개"><LogoMark size={30} /><Wordmark height={20} /></Link>
        <div style={{ width: 38 }} />
      </div>
      <aside className={`sidebar ${open ? 'open' : ''} ${collapsed ? 'collapsed' : ''}`} onClick={() => setOpen(false)}>
        <button className="sidebar-collapse" type="button" onClick={(e) => { e.stopPropagation(); setOpen(false); setCollapsed(true) }} aria-label="메뉴 접기" title="메뉴 접기"><PanelLeftClose size={18} /></button>
        <Link to="/welcome" className="brand" aria-label="Y:Fin 서비스 소개" title="서비스 소개 보기">
          <LogoMark size={34} />
          <div><Wordmark height={21} /><small>YOUTH × FINANCE 청년 금융 설계</small></div>
        </Link>
        <nav className="sidebar-nav" aria-label="주요 메뉴">
        <NavLink to="/" end className={({ isActive }) => `nav-item top ${isActive ? 'active' : ''}`}><Home size={16} />홈</NavLink>
        {NAV.map((f) => {
          const isOpen = folders[f.id] || activeFolder === f.id
          return (
            <div className="nav-group" key={f.id}>
              <button type="button" className={`nav-folder ${isOpen ? 'open' : ''} ${activeFolder === f.id ? 'has-active' : ''}`} aria-expanded={isOpen}
                onClick={(e) => { e.stopPropagation(); setFolders((s) => ({ ...s, [f.id]: !isOpen })) }}>
                <f.icon size={16} />{f.label}<ChevronRight size={14} className="chev" />
              </button>
              {isOpen && (
                <div className="nav-children">
                  {f.children.map((n) => {
                    const count = n.count?.(store)
                    return (
                      <NavLink key={n.to} to={n.to} className={({ isActive }) => `nav-item ${isActive || loc.pathname.startsWith(n.to + '/') ? 'active' : ''}`}>
                        {n.label}{count ? <span className="nav-count">{count}</span> : null}
                      </NavLink>
                    )
                  })}
                </div>
              )}
            </div>
          )
        })}
        </nav>
        <div className="sidebar-foot">
          <button className="nav-item" style={{ border: 0, background: 'transparent', cursor: 'pointer' }} onClick={(e) => { e.stopPropagation(); setTheme(nextTheme) }}>
            <ThemeIcon size={15} />테마: {themeLabel}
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
        <div className="topbar">
          {collapsed && <button className="sidebar-expand" type="button" onClick={() => setCollapsed(false)} aria-label="메뉴 펼치기" title="메뉴 펼치기"><PanelLeftOpen size={18} /></button>}
          <nav className="crumbs" aria-label="현재 위치">
            <Link to="/">홈</Link>
            {c.folder && <><ChevronRight size={13} /><span>{c.folder}</span></>}
            {c.parent && <><ChevronRight size={13} /><Link to={c.parent.to}>{c.parent.label}</Link></>}
            {c.page && c.page !== '홈' && <><ChevronRight size={13} /><b>{c.page}</b></>}
          </nav>
          <div className="topbar-actions">
            {loc.pathname !== '/chat' && <Link to="/chat" className="btn btn-sm"><MessageCircle size={14} />피니에게 묻기</Link>}
          </div>
        </div>
        <Outlet />
      </main>
    </div>
  )
}
