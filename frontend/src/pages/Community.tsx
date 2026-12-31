import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ChevronLeft, MessageSquare, PenLine, Search, ThumbsUp } from 'lucide-react'
import { boardCats, posts as seed, type BoardCat, type Post } from '../data/community'
import { useStore } from '../store'
import { Modal, Notice } from '../components/ui'

// 커뮤니티 게시판 (목업). 레퍼런스: OKKY 커뮤니티 목록, 미코(meeco) 게시판 — 번호·분류·제목[댓글수]·작성자·날짜·조회 열의 웹 게시판형 표
const PAGE = 15
let store: Post[] = [...seed]

export default function Community() {
  const nav = useNavigate()
  const { user, toast } = useStore()
  const [cat, setCat] = useState<'all' | BoardCat>('all')
  const [q, setQ] = useState('')
  const [page, setPage] = useState(1)
  const [writing, setWriting] = useState(false)
  const [draft, setDraft] = useState({ cat: 'qna' as BoardCat, title: '', body: '' })
  const [, force] = useState(0)

  const notices = store.filter((p) => p.notice)
  const list = store.filter((p) => !p.notice && (cat === 'all' || p.cat === cat) && (!q || (p.title + p.body).includes(q.trim()))).sort((a, b) => b.id - a.id)
  const shown = list.slice((page - 1) * PAGE, page * PAGE)
  const pages = Math.max(1, Math.ceil(list.length / PAGE))

  const submit = () => {
    if (!draft.title.trim() || !draft.body.trim()) return
    const id = Math.max(...store.map((p) => p.id)) + 1
    store = [{ id, cat: draft.cat, title: draft.title.trim(), body: draft.body.trim(), author: user?.name ?? '나', date: new Date().toISOString().slice(0, 10), views: 0, likes: 0, comments: [] }, ...store]
    setWriting(false); setDraft({ cat: 'qna', title: '', body: '' }); force((n) => n + 1); toast('글을 올렸어요 (미리보기라 새로고침하면 사라져요)')
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">커뮤니티</h1>
          <p className="page-sub">적금 후기, 청년정책 신청 경험을 나눠요. 금리·조건은 공식 출처로 다시 확인해 주세요.</p>
        </div>
        <button className="btn btn-primary" onClick={() => setWriting(true)}><PenLine size={15} />글쓰기</button>
      </div>

      <div className="tabs-line">
        {(['all', ...Object.keys(boardCats)] as ('all' | BoardCat)[]).map((c) => (
          <button key={c} className={cat === c ? 'on' : ''} onClick={() => { setCat(c); setPage(1) }}>{c === 'all' ? '전체' : boardCats[c]}</button>
        ))}
      </div>

      <div className="board-wrap">
        <table className="board">
          <thead>
            <tr>
              <th className="c hide-sm" style={{ width: 64 }}>번호</th>
              <th style={{ width: 90 }}>분류</th>
              <th>제목</th>
              <th style={{ width: 110 }}>작성자</th>
              <th className="hide-sm" style={{ width: 100 }}>날짜</th>
              <th className="c hide-sm" style={{ width: 64 }}>조회</th>
              <th className="c hide-sm" style={{ width: 64 }}>추천</th>
            </tr>
          </thead>
          <tbody>
            {notices.map((p) => (
              <tr key={p.id} onClick={() => nav(`/community/${p.id}`)} style={{ background: 'var(--bg-sunken)' }}>
                <td className="c hide-sm"><span className="tag-txt" style={{ color: 'var(--primary)' }}>공지</span></td>
                <td><span className="tag-txt">안내</span></td>
                <td className="t-title">{p.title}</td>
                <td className="muted-cell">{p.author}</td>
                <td className="num hide-sm">{p.date.slice(5)}</td>
                <td className="c num hide-sm">{p.views}</td>
                <td className="c num hide-sm">{p.likes}</td>
              </tr>
            ))}
            {shown.map((p) => (
              <tr key={p.id} onClick={() => nav(`/community/${p.id}`)}>
                <td className="c num hide-sm">{p.id}</td>
                <td><span className="tag-txt">{boardCats[p.cat]}</span></td>
                <td className="t-title">{p.title}{p.comments.length > 0 && <span style={{ color: 'var(--primary)', fontWeight: 700, marginLeft: 6, fontSize: 'var(--fs-detail)' }}>[{p.comments.length}]</span>}</td>
                <td className="muted-cell">{p.author}</td>
                <td className="num hide-sm">{p.date.slice(5)}</td>
                <td className="c num hide-sm">{p.views}</td>
                <td className="c num hide-sm">{p.likes}</td>
              </tr>
            ))}
            {shown.length === 0 && <tr><td colSpan={7} className="c muted" style={{ padding: 40 }}>글이 없어요.</td></tr>}
          </tbody>
        </table>
        <div className="board-toolbar" style={{ borderTop: '1px solid var(--border)', borderBottom: 0, justifyContent: 'center', position: 'relative', minHeight: 60 }}>
          <div className="pager" style={{ padding: 0 }}>{Array.from({ length: pages }, (_, k) => k + 1).map((n) => <button key={n} className={n === page ? 'on' : ''} onClick={() => setPage(n)}>{n}</button>)}</div>
          <div className="input-wrap" style={{ position: 'absolute', right: 14, width: 240 }}>
            <Search size={15} style={{ position: 'absolute', left: 11, top: 11, color: 'var(--text-3)' }} />
            <input className="input" style={{ paddingLeft: 34, height: 36 }} placeholder="제목·내용 검색" value={q} onChange={(e) => { setQ(e.target.value); setPage(1) }} aria-label="게시글 검색" />
          </div>
        </div>
      </div>
      <p className="xs faint" style={{ marginTop: 10 }}>미리보기용 예시 글이에요. 실제 게시판 API가 연결되면 교체돼요.</p>

      <Modal open={writing} onClose={() => setWriting(false)} title="글쓰기">
        <div className="stack">
          <div className="field"><label>분류</label><select className="select" value={draft.cat} onChange={(e) => setDraft({ ...draft, cat: e.target.value as BoardCat })}>{Object.entries(boardCats).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
          <div className="field"><label>제목</label><input className="input" value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} maxLength={80} /></div>
          <div className="field"><label>내용</label><textarea className="textarea" rows={7} value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} /></div>
          <Notice tone="info">개인 연락처, 계좌번호, 특정 상품 가입 권유는 적지 말아 주세요.</Notice>
          <div className="row" style={{ justifyContent: 'flex-end' }}><button className="btn" onClick={() => setWriting(false)}>취소</button><button className="btn btn-primary" disabled={!draft.title.trim() || !draft.body.trim()} onClick={submit}>올리기</button></div>
        </div>
      </Modal>
    </div>
  )
}

export function CommunityPost() {
  const { id } = useParams()
  const { user } = useStore()
  const post = store.find((p) => String(p.id) === id)
  const [text, setText] = useState('')
  const [, force] = useState(0)
  if (!post) return <div className="page"><Notice tone="warn">글을 찾을 수 없어요. <Link to="/community">목록으로</Link></Notice></div>
  const idx = store.filter((p) => !p.notice).sort((a, b) => b.id - a.id)
  const pos = idx.findIndex((p) => p.id === post.id)
  return (
    <div className="page" style={{ maxWidth: 900 }}>
      <article className="card" style={{ padding: 0 }}>
        <header className="detail-head">
          <span className="tag-txt">{post.notice ? '공지' : boardCats[post.cat]}</span>
          <h1>{post.title}</h1>
          <div className="post-meta"><span>{post.author}</span><span>{post.date}</span><span>조회 {post.views}</span><span>추천 {post.likes}</span></div>
        </header>
        <div className="post-body">{post.body}</div>
        <div className="row" style={{ justifyContent: 'center', paddingBottom: 22 }}>
          <button className="btn" onClick={() => { post.likes += 1; force((n) => n + 1) }}><ThumbsUp size={15} />추천 {post.likes}</button>
        </div>
        <section style={{ borderTop: '1px solid var(--border)', padding: '6px 24px 20px' }}>
          <h3 className="row" style={{ fontSize: 'var(--fs-body)', gap: 6, margin: '14px 0 4px' }}><MessageSquare size={15} />댓글 {post.comments.length}</h3>
          {post.comments.map((c, k) => <div key={k} className="comment"><div className="row" style={{ gap: 8 }}><b style={{ fontSize: 'var(--fs-detail)' }}>{c.author}</b><span className="xs faint">{c.date}</span></div><div style={{ marginTop: 4 }}>{c.text}</div></div>)}
          <form className="row" style={{ marginTop: 14 }} onSubmit={(e) => { e.preventDefault(); if (!text.trim()) return; post.comments.push({ author: user?.name ?? '나', date: new Date().toISOString().slice(0, 10), text: text.trim() }); setText(''); force((n) => n + 1) }}>
            <input className="input" placeholder="댓글을 입력하세요" value={text} onChange={(e) => setText(e.target.value)} />
            <button className="btn btn-primary" disabled={!text.trim()}>등록</button>
          </form>
        </section>
      </article>
      <div className="board-wrap" style={{ marginTop: 16 }}>
        <table className="board"><tbody>
          {pos > 0 && <tr><td style={{ width: 90 }} className="muted-cell">다음 글</td><td className="t-title"><Link to={`/community/${idx[pos - 1].id}`}>{idx[pos - 1].title}</Link></td></tr>}
          {pos >= 0 && pos < idx.length - 1 && <tr><td style={{ width: 90 }} className="muted-cell">이전 글</td><td className="t-title"><Link to={`/community/${idx[pos + 1].id}`}>{idx[pos + 1].title}</Link></td></tr>}
        </tbody></table>
      </div>
      <Link to="/community" className="btn" style={{ marginTop: 16 }}><ChevronLeft size={15} />목록</Link>
    </div>
  )
}
