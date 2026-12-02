import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowLeft, ArrowRight, Check, Loader2, ShieldCheck } from 'lucide-react'
import { useStore } from '../store'
import { LogoMark, Wordmark } from '../components/Logo'
import { Progress } from '../components/ui'
import { loginApi, registerApi } from '../api/auth'

// SCR-001 로그인·회원가입 (FR-002, UC-01)
export default function Login() {
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  return (
    <div className="auth og-auth">
      <div className="og-sky" aria-hidden="true"><i className="c1" /><i className="c2" /><i className="c3" /><i className="c4" /></div>
      <header className="og-auth-top">
        <Link to="/welcome" className="og-brand" aria-label="Y:Fin 첫 화면으로"><LogoMark size={30} /><Wordmark height={22} /></Link>
        <Link to="/welcome" className="og-auth-back"><ArrowLeft size={14} />첫 화면</Link>
      </header>
      <section className="og-auth-hero">
        <div className="og-kicker">YOUTH × FINANCE · 청년 금융 설계</div>
        <h1 className="og-auth-logo">Y<span>:</span><em>Fin</em></h1>
        <p className="og-auth-head">내 상황에 맞는 금융 전략,<br /><b>근거와 함께</b> 한 번에.</p>
        <div className="og-auth-cards" aria-hidden="true">
          <div className="og-auth-card"><div className="mono-label">GOAL · 2년 뒤 독립</div><div className="og-auth-card-v">800<small>만원</small> <span>/ 2,000만원</span></div><Progress value={40} color="#ffffff" height={6} /></div>
          <div className="og-auth-card"><div className="mono-label">ELIGIBILITY</div><div className="og-auth-card-t">청년도약계좌</div><div className="og-auth-card-s"><Check size={13} />소득 요건 충족 · 가구소득 추가 확인</div></div>
        </div>
        <div className="og-auth-foot"><span><ShieldCheck size={14} />주민등록번호·계좌번호는 수집하지 않아요</span><span>Team 캐시캐치 CashCatch</span></div>
      </section>
      <section className="auth-form-wrap">
        <div className="auth-form">
          <div className="seg" style={{ marginBottom: 28 }}>
            <button className={mode === 'login' ? 'on' : ''} onClick={() => setMode('login')}>로그인</button>
            <button className={mode === 'signup' ? 'on' : ''} onClick={() => setMode('signup')}>회원가입</button>
          </div>
          {mode === 'login'
            ? <LoginForm onSignup={() => setMode('signup')} />
            : <SignupForm />}
        </div>
      </section>
    </div>
  )
}

function LoginForm({ onSignup }: { onSignup: () => void }) {
  const { authLogin } = useStore()
  const nav = useNavigate()
  const [id, setId] = useState('')
  const [pw, setPw] = useState('')
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(false)
  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (loading) return

    if (!id.trim() || !pw) {
      setErr('이메일과 비밀번호를 입력해 주세요.')
      return
    }

    setLoading(true)
    setErr('')

    try {
      const result = await loginApi(id.trim(), pw)
      authLogin(result)
      nav('/')
    } catch (error) {
      const message = error instanceof Error ? error.message : ''

      if (/인증|비밀번호|credentials|unauthorized|401/i.test(message)) {
        setErr('이메일 또는 비밀번호가 올바르지 않습니다. 계정이 없다면 회원가입 후 이용해 주세요.')
      } else {
        setErr(message || '로그인 요청을 처리하지 못했습니다. 서버 연결 상태를 확인해 주세요.')
      }
    } finally {
      setLoading(false)
    }
  }
  return (
    <form onSubmit={submit} className="stack" style={{ gap: 16 }}>
      <div>
        <div className="mono-label" style={{ marginBottom: 8 }}>WELCOME BACK</div>
        <h2 className="serif-title">다시 <em>오셨네요</em>.</h2>
        <p className="muted" style={{ margin: '6px 0 0' }}>이전 상담과 목표를 이어서 볼 수 있어요.</p>
      </div>
      <div className="field"><label htmlFor="id">아이디</label><input id="id" className={`input ${err ? 'err' : ''}`} value={id} onChange={(e) => setId(e.target.value)} placeholder="아이디 입력" autoComplete="username" /></div>
      <div className="field"><label htmlFor="pw">비밀번호</label><input id="pw" type="password" className={`input ${err ? 'err' : ''}`} value={pw} onChange={(e) => setPw(e.target.value)} placeholder="비밀번호 입력" autoComplete="current-password" /></div>
      {err && <div className="err-text" role="alert">{err}</div>}
      <button className="btn btn-primary btn-lg btn-block" disabled={loading}>
        {loading ? <Loader2 size={18} className="spin" /> : <>로그인 <ArrowRight size={17} /></>}
      </button>
      <div className="hint" style={{ textAlign: 'center' }}>
        아직 계정이 없으신가요?{' '}
        <button
          type="button"
          onClick={onSignup}
          style={{
            border: 0,
            background: 'none',
            color: 'var(--primary)',
            fontWeight: 700,
            cursor: 'pointer',
            padding: 0,
          }}
        >
          회원가입하기
        </button>
      </div>
          </form>
        )
      }


function SignupForm() {
  const { authLogin } = useStore()
  const nav = useNavigate()

  const [f, setF] = useState({
    id: '',
    pw: '',
    pw2: '',
    name: '',
    gender: '',
    birth: '',
  })

  const [idChecked, setIdChecked] = useState<null | boolean>(null)
  const [errs, setErrs] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(false)

  const set = (k: keyof typeof f, v: string) => {
    setF((p) => ({ ...p, [k]: v }))
    if (k === 'id') setIdChecked(null)
  }

  const pwRules = [
    { ok: f.pw.length >= 8, label: '8자 이상' },
    {
      ok: /[a-z]/.test(f.pw) && /[A-Z]/.test(f.pw) && /\d/.test(f.pw),
      label: '영문 대·소문자+숫자',
    },
    { ok: /[^A-Za-z0-9]/.test(f.pw), label: '특수문자' },
  ]

  // 서버에 이메일 중복 확인 API가 없으므로 형식만 검사
  const checkId = () => {
    const valid = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(f.id.trim())

    setIdChecked(valid)
    setErrs((e) => ({
      ...e,
      id: valid ? '' : '올바른 이메일 형식으로 입력해 주세요.',
    }))
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (loading) return

    const er: Record<string, string> = {}

    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(f.id.trim())) {
      er.id = '올바른 이메일을 입력해 주세요.'
    }

    if (!pwRules.every((r) => r.ok)) {
      er.pw = '비밀번호 규칙을 확인해 주세요.'
    }

    if (f.pw !== f.pw2) {
      er.pw2 = '비밀번호가 일치하지 않습니다.'
    }

    if (!f.name.trim()) {
      er.name = '이름을 입력해 주세요.'
    }

    if (!f.gender) {
      er.gender = '성별을 선택해 주세요.'
    }

    if (!/^\d{4}-\d{2}-\d{2}$/.test(f.birth)) {
      er.birth = '생년월일을 입력해 주세요.'
    }

    setErrs(er)
    if (Object.keys(er).length > 0) return

    setLoading(true)

    try {
      await registerApi({
        email: f.id.trim(),
        password: f.pw,
        nickname: f.name.trim(),
        birth_date: f.birth,
        gender: f.gender === '남' ? '남성' : '여성',
      })
    } catch (error) {
      setErrs({
        id: error instanceof Error
          ? error.message
          : '회원가입 중 오류가 발생했습니다.',
      })
      setLoading(false)
      return
    }

    // 회원가입 성공 후 실제 로그인    // 회원가입 성공 후 실제 로그인
    try {
      const result = await loginApi(f.id.trim(), f.pw)
      authLogin(result)
      nav('/chat?onboarding=1')
    } catch {
      setErrs({
        id: '회원가입은 완료됐지만 자동 로그인에 실패했습니다. 로그인 탭에서 다시 로그인해 주세요.',
      })
    } finally {
      setLoading(false)
    }
  }

  return (
    <form onSubmit={submit} className="stack" style={{ gap: 14 }} noValidate>
      <div>
        <div className="mono-label" style={{ marginBottom: 8 }}>
          CREATE ACCOUNT
        </div>
        <h2 className="serif-title">계정 <em>만들기</em>.</h2>
        <p className="muted" style={{ margin: '6px 0 0' }}>
          필수: 이메일 · 비밀번호 · 이름 · 성별 · 생년월일
        </p>
      </div>

      <div className="field">
        <label htmlFor="sid">이메일</label>
        <div className="row">
          <input
            id="sid"
            type="email"
            className={`input ${errs.id ? 'err' : ''}`}
            value={f.id}
            onChange={(e) => set('id', e.target.value.trim())}
            placeholder="example@email.com"
            autoComplete="email"
          />
          <button
            type="button"
            className="btn"
            onClick={checkId}
          >
            형식 확인
          </button>
        </div>

        {errs.id
          ? <span className="err-text">{errs.id}</span>
          : idChecked === true
            ? <span className="small" style={{ color: 'var(--green)' }}>
                이메일 형식이 올바릅니다.
              </span>
            : null}
      </div>

      <div className="field">
        <label htmlFor="spw">비밀번호</label>
        <input
          id="spw"
          type="password"
          className={`input ${errs.pw ? 'err' : ''}`}
          value={f.pw}
          onChange={(e) => set('pw', e.target.value)}
          autoComplete="new-password"
        />

        <div className="row" style={{ gap: 12 }}>
          {pwRules.map((r) => (
            <span
              key={r.label}
              className="xs row"
              style={{
                gap: 4,
                color: r.ok ? 'var(--green)' : 'var(--text-3)',
              }}
            >
              <Check size={12} />
              {r.label}
            </span>
          ))}
        </div>
        {errs.pw && <span className="err-text">{errs.pw}</span>}
      </div>

      <div className="field">
        <label htmlFor="spw2">비밀번호 확인</label>
        <input
          id="spw2"
          type="password"
          className={`input ${errs.pw2 ? 'err' : ''}`}
          value={f.pw2}
          onChange={(e) => set('pw2', e.target.value)}
          autoComplete="new-password"
        />
        {errs.pw2 && <span className="err-text">{errs.pw2}</span>}
      </div>

      <div className="grid g2" style={{ gap: 12 }}>
        <div className="field">
          <label htmlFor="sname">이름</label>
          <input
            id="sname"
            className={`input ${errs.name ? 'err' : ''}`}
            value={f.name}
            onChange={(e) => set('name', e.target.value)}
          />
          {errs.name && <span className="err-text">{errs.name}</span>}
        </div>

        <div className="field">
          <label>성별</label>
          <div className="seg" style={{ height: 42, alignItems: 'center' }}>
            {['여', '남'].map((g) => (
              <button
                type="button"
                key={g}
                className={f.gender === g ? 'on' : ''}
                style={{ flex: 1 }}
                onClick={() => set('gender', g)}
              >
                {g}
              </button>
            ))}
          </div>
          {errs.gender && <span className="err-text">{errs.gender}</span>}
        </div>
      </div>

      <div className="field">
        <label htmlFor="sbirth">생년월일</label>
        <input
          id="sbirth"
          type="date"
          className={`input ${errs.birth ? 'err' : ''}`}
          value={f.birth}
          onChange={(e) => set('birth', e.target.value)}
        />
        {errs.birth && <span className="err-text">{errs.birth}</span>}
      </div>

      <button
        className="btn btn-primary btn-lg btn-block"
        style={{ marginTop: 4 }}
        disabled={loading}
      >
        {loading
          ? <Loader2 size={18} className="spin" />
          : '회원가입 완료'}
      </button>
    </form>
  )
}

