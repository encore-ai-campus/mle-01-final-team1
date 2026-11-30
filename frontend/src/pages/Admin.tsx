import { Database, RefreshCw } from 'lucide-react'
import { DATA_INFO, DATA_VERSION } from '../data/mock'
import { useStore } from '../store'
import { Notice } from '../components/ui'

// FR-020 관리자: 데이터 현황·재색인 (선택 범위)
// 수치는 data/processed · chunk_build_report.json 에서 생성 (scripts/build_real_data.py)
const pipeline = [
  { step: '수집', script: 'collect_*_products.py', desc: '금융상품한눈에·온통청년 API 원천 수집' },
  { step: '전처리', script: 'preprocess_data.py', desc: '필드 정규화·결측 상태 표시 → data/processed' },
  { step: '청킹', script: 'finance_chunk_builder.py', desc: '상품·금리·정책 단위 청크와 근거(evidence) 생성' },
  { step: '그래프 적재', script: 'build_knowledge_graph.py', desc: '온톨로지 기준 노드·관계 생성' },
]

export default function Admin() {
  const { toast } = useStore()
  const totalRecords = DATA_INFO.datasets.reduce((a, d) => a + d.records, 0)

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">데이터 현황·재색인</h1>
          <p className="page-sub">관리자 전용 · 상담과 금융 정보 화면이 사용하는 원천 데이터 상태예요. ({DATA_VERSION} · 생성 {DATA_INFO.generatedAt})</p>
        </div>
        <button className="btn btn-primary" onClick={() => toast('백엔드 연동 후 POST /api/admin/reindex 로 실행돼요')}><RefreshCw size={15} />재색인 요청</button>
      </div>

      <div className="grid g4" style={{ marginBottom: 16 }}>
        <div className="card"><div className="stat-label">원천 레코드</div><div className="stat-value num">{totalRecords.toLocaleString()}</div></div>
        <div className="card"><div className="stat-label">검색 청크</div><div className="stat-value num">{(DATA_INFO.chunkTotal ?? 0).toLocaleString()}</div></div>
        <div className="card"><div className="stat-label">대출 금리 범위 오류</div><div className="stat-value num" style={{ color: DATA_INFO.issues.loanRateRangeViolations ? 'var(--amber)' : undefined }}>{DATA_INFO.issues.loanRateRangeViolations}건</div></div>
        <div className="card"><div className="stat-label">대출 평균금리 미제공</div><div className="stat-value num">{DATA_INFO.issues.loanAverageRateMissing}건</div></div>
      </div>

      <div className="card" style={{ overflowX: 'auto' }}>
        <div className="card-head"><h3 className="card-title"><Database size={16} />데이터셋</h3></div>
        <table className="table">
          <thead><tr><th>데이터셋</th><th>출처</th><th className="r">레코드</th><th className="r">금리 옵션</th><th className="r">청크</th></tr></thead>
          <tbody>
            {DATA_INFO.datasets.map((d) => (
              <tr key={d.key}>
                <td style={{ fontWeight: 600 }}>{d.label}</td>
                <td><span className="badge b-gray">{d.source}</span></td>
                <td className="r num">{d.records.toLocaleString()}</td>
                <td className="r num">{d.options != null ? d.options.toLocaleString() : '-'}</td>
                <td className="r num">{d.chunks != null ? d.chunks.toLocaleString() : '-'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <div className="card-head"><h3 className="card-title">재색인 파이프라인</h3></div>
        {pipeline.map((p, i) => (
          <div key={p.step} className="list-row">
            <span className="badge b-blue num">{i + 1}</span>
            <div style={{ flex: 1 }}>
              <div style={{ fontWeight: 600 }}>{p.step} <span className="faint small num">· {p.script}</span></div>
              <div className="small faint">{p.desc}</div>
            </div>
          </div>
        ))}
      </div>

      <div style={{ marginTop: 16 }}><Notice tone="warn">대출 금리 중 평균금리가 최저금리보다 낮게 공시된 {DATA_INFO.issues.loanRateRangeViolations}건은 원천 오류일 수 있어요. 상담에서는 평균금리 대신 최저~최고 범위만 사용해요.</Notice></div>
    </div>
  )
}
