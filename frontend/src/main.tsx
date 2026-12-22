import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter, MemoryRouter } from 'react-router-dom'
import App from './App'
import { StoreProvider } from './store'
import './styles.css'
import './landing.css'
import './origin.css'
import './refresh.css'

// 아티팩트(단일 HTML) 빌드에서는 URL 대신 메모리 라우터 사용
// 처음 열면 로그인 상태와 상관없이 항상 랜딩(/welcome)부터 보여줌
const Router = import.meta.env.VITE_ARTIFACT
  ? ({ children }: { children: React.ReactNode }) => <MemoryRouter initialEntries={['/welcome']}>{children}</MemoryRouter>
  : BrowserRouter
if (!import.meta.env.VITE_ARTIFACT && window.location.pathname === '/') {
  let seen = false
  try { seen = sessionStorage.getItem('finpath:landing-seen') === '1'; sessionStorage.setItem('finpath:landing-seen', '1') } catch { /* 저장소 차단 시 무시 */ }
  if (!seen) window.history.replaceState(null, '', '/welcome')
}
// Pretendard 하나로 통일: 로컬은 필요한 글자만 내려받고, 단일 HTML(아티팩트)은 폰트를 파일 안에 포함
if (import.meta.env.VITE_ARTIFACT) import('pretendard/dist/web/variable/pretendardvariable.css')
else import('pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css')

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <Router>
      <StoreProvider>
        <App />
      </StoreProvider>
    </Router>
  </React.StrictMode>,
)
