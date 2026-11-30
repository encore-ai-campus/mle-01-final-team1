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
import Admin from './pages/Admin'
import Landing from './pages/Landing'

export default function App() {
  const { user, toastMsg } = useStore()
  return (
    <>
      <Routes>
        <Route path="/welcome" element={<Landing />} />
        <Route path="/login" element={user ? <Navigate to="/" replace /> : <Login />} />
        <Route element={user ? <Layout /> : <Navigate to="/welcome" replace />}>
          <Route index element={<Home />} />
          <Route path="chat" element={<Chat />} />
          <Route path="profile" element={<ProfilePage />} />
          <Route path="goals" element={<Goals />} />
          <Route path="simulation" element={<Simulation />} />
          <Route path="info" element={<InfoPage />} />
          <Route path="checklist" element={<Checklist />} />
          <Route path="admin" element={<Admin />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      {toastMsg && <div className="toast" role="status"><CheckCircle2 size={16} />{toastMsg}</div>}
    </>
  )
}
