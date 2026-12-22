import { Navigate, Route, Routes } from 'react-router-dom'
import { CheckCircle2 } from 'lucide-react'
import { useStore } from './store'
import Layout from './components/Layout'
import Login from './pages/Login'
import Home from './pages/Home'
import Chat from './pages/Chat'
import ProfilePage from './pages/Profile'
import Goals from './pages/Goals'
import Simulation from './pages/Simulation'
import InfoPage from './pages/Info'
import Checklist from './pages/Checklist'
import Landing from './pages/Landing'
import InfoDetail from './pages/InfoDetail'
import CalendarPage from './pages/Calendar'

export default function App() {
  const { user, toastMsg } = useStore()
  return (
    <>
      <Routes>
        <Route path="/welcome" element={<Landing />} />
        <Route path="/login" element={user ? <Navigate to="/" replace /> : <Login />} />
        <Route element={user ? <Layout /> : <Navigate to="/login" replace />}>
          <Route index element={<Home />} />
          <Route path="chat" element={<Chat />} />
          <Route path="profile" element={<ProfilePage />} />
          <Route path="goals" element={<Goals />} />
          <Route path="simulation" element={<Simulation />} />
          <Route path="info" element={<InfoPage />} />
          <Route path="info/:id" element={<InfoDetail />} />
          <Route path="calendar" element={<CalendarPage />} />
          <Route path="checklist" element={<Checklist />} />
        </Route>
        {/* 커뮤니티 라우트는 제외(12-21). 다시 켜려면 pages/Community의 Community·CommunityPost를 community, community/:id로 연결 */}
        {/* 관리자 라우트는 제외(12-22, 백엔드 admin API 없음). 다시 켜려면 pages/Admin을 import해 Layout 안에 admin으로 연결하고 Layout NAV에 메뉴 추가 */}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      {toastMsg && <div className="toast" role="status"><CheckCircle2 size={16} />{toastMsg}</div>}
    </>
  )
}
