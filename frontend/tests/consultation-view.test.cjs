// Run after npm install: node --test tests/consultation-view.test.cjs
const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const path=require('node:path');const ts=require('typescript');const Module=require('node:module');
const src=path.resolve(__dirname,'../src/components/consultationView.ts');const mod=new Module(src,module);mod._compile(ts.transpileModule(fs.readFileSync(src,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText,src);const v=mod.exports;
const m=(name,value,scenario_id,id)=>({name,value,scenario_id,dashboard_calculation_id:id,unit:'KRW'});
test('candidate provenance names only the datasets identified by processed evidence',()=>{
  assert.deepEqual(v.candidateSourceNames({evidence_refs:['savings|fss:s1|base_rate|processed','savings|fss:s1|eligible_member|processed']}),['금융감독원 금융상품통합비교공시']);
  assert.deepEqual(v.candidateSourceNames({evidence_refs:['youth_policy|p1|application_period_code|processed']}),['청년정책 API']);
  assert.deepEqual(v.candidateSourceNames({evidence_refs:['neo4j:RateOption:r1#base_rate','other|r1|base_rate|processed']}),[]);
});
test('exact decimal strings, zero, and missing are distinct',()=>{assert.equal(v.fmt('12345678901234567890.125','KRW'),'12,345,678,901,234,567,890.125원');assert.equal(v.fmt(0,'KRW'),'0원');assert.equal(v.fmt(null,'KRW'),'미확인')});
test('deposit highlights net maturity and net interest; never recalculate',()=>{const metrics=[m('gross_maturity_krw',7294000),m('net_interest_krw',248724),m('net_maturity_krw',7248724)];assert.deepEqual(v.primaryMetrics(metrics,'calculate_deposit_maturity').map(x=>x.value),[7248724,248724])});
test('loan highlights first month payment and total payment',()=>{assert.deepEqual(v.primaryMetrics([m('total_payment_krw',10000),m('first_month_payment_krw',1000)],'calculate_loan_schedule').map(x=>x.name),['first_month_payment_krw','total_payment_krw'])});
test('same candidate across scenarios stays independent; wrong scenario excluded',()=>{const key='t/r/p',card={ref:{source_task_id:'t',source_run_id:'r',candidate_id:'p'},scenario_id:'s1'};const {groups,unlinked,invalid}=v.groupCalculations({calculations:[{calculation_id:'a',scenario_id:'s1',candidate_refs:[key]},{calculation_id:'b',scenario_id:'s2',candidate_refs:[key]}],metrics:[m('net_maturity_krw',100,'s1','a'),m('net_maturity_krw',200,'s2','b'),m('net_maturity_krw',900,'s2','a')]});assert.deepEqual(groups.map(g=>g.metrics.map(m=>m.value)),[[100],[200]]);assert.equal(unlinked.length,0);assert.equal(invalid[0].value,900);assert.equal(v.linkedToCard(groups[0],card),true);assert.equal(v.linkedToCard(groups[1],card),false)});
test('multiple-candidate and ambiguous metric references do not yield headline',()=>{const c={ref:{source_task_id:'t',source_run_id:'r',candidate_id:'p'}};assert.equal(v.linkedToCard({calc:{candidate_refs:['t/r/p','t/r/p2']},metrics:[]},c),false);assert.equal(v.primaryMetrics([m('net_maturity_krw',10),m('net_maturity_krw',20)],'calculate_deposit_maturity').length,0)});
test('main card calculation IDs are authoritative when present',()=>{const key='t/r/p',card={ref:{source_task_id:'t',source_run_id:'r',candidate_id:'p'},scenario_id:'s',dashboard_calculation_ids:['a']},g={calc:{calculation_id:'a',candidate_refs:[key],scenario_id:'s'},metrics:[]};assert.equal(v.linkedToCard(g,card),true);assert.equal(v.linkedToCard(g,{...card,dashboard_calculation_ids:[]}),false);assert.equal(v.linkedToCard({...g,calc:{...g.calc,calculation_id:'b'}},card),false)});
test('latest same-basis comparisons require exact metrics and candidate scope',()=>{const keys=['t/r/p','u/r/p2'],calcs=keys.map((k,i)=>({calculation_id:'c'+i,scenario_id:'s',candidate_refs:[k]})),metrics=keys.map((k,i)=>({...m('net_maturity_krw',100+i,'s','c'+i),metric_id:'m'+i,amount_basis:'net'})),row={scenario_id:'s',name:'net_maturity_krw',amount_basis:'net',cells:keys.map((k,i)=>({candidate_ref:k,calculation_id:'c'+i,metric_id:'m'+i}))},d={calculations:calcs,metrics,verified_comparison_view:{candidate_metric_rows:[row]}};assert.deepEqual(v.verifiedComparisonRows(d)[0].cells.map(c=>c.metric.value),[100,101]);assert.equal(v.verifiedComparisonRows({...d,metrics:[metrics[0],{...metrics[1],scenario_id:'other'}]}).length,0);assert.equal(v.verifiedComparisonRows({...d,metrics:[metrics[0],{...metrics[1],amount_basis:'gross'}]}).length,0)});
test('current acceptance governs review chips; only missing field falls back to legacy verdicts', () => {
  const delivery = [
    {agent:'product',acceptance_status:'passed',reflection_status:'revise'},
    {agent:'policy',acceptance_status:'revise'},
    {agent:'fund',acceptance_status:'needs_check'},
    {agent:'legacy',evidence_status:'revise'},
    {agent:'unknown',acceptance_status:null,reflection_status:'revise'},
    {agent:'',acceptance_status:'revise'},
  ]
  assert.deepEqual([...v.reviewBlockedAgents({execution:{candidate_delivery:delivery}})].sort(), ['fund','legacy','policy'])
})
test('partial coverage still marks omitted agents and tolerates missing historical fields', () => {
  const result = {response:{dashboard:{objective_coverage:{status:'partial',tasks:[{agent:'product',status:'covered'},{agent:'fund',status:'missing'}]}}}}
  assert.deepEqual([...v.reviewBlockedAgents(result)], ['fund'])
  assert.deepEqual([...v.reviewBlockedAgents(null)], [])
})
test('coverage reasons show incomplete requested facts without diagnostic codes',()=>{assert.deepEqual(v.coverageReasons(['REQUESTED_FACT_INCOMPLETE','SEARCH_MODE_MISMATCH','UNKNOWN_CODE','UNKNOWN_CODE']),['요청된 조사 사실 일부 누락','검색 범위 재확인 필요','추가 확인 필요']);assert.deepEqual(v.coverageReasons([]),['추가 확인 필요'])});
test('comparison rows use Korean names and never show an internal key',()=>{
  assert.equal(v.label('housing_total_cost_krw'),'비교 기간 주거비 총액');
  assert.equal(v.label('remaining_months'),'남은 계약 기간');
  assert.equal(v.label('unregistered_metric_krw'),'계산 항목');
  assert.equal(v.label('푸른 적금'),'푸른 적금');
});
test('max-rate ranked candidate shows the preferential max rate first with the base rate', () => {
  const opt = (base, max) => ({key_attributes:{rate_options:[{term_months:{value:18},base_rate:{value:base},...(max===null?{}:{max_rate:{value:max}})}]}})
  assert.deepEqual(v.candidateRate({...opt(2.15, 4.7), rank_basis:{field:'max_rate',direction:'desc'}}), {main:'연 4.7%', sub:'18개월 · 우대 충족 시 · 기본 2.15%'})
  // 기본 순서·기본금리 정렬, 두 금리가 같거나 최고금리가 없으면 기존처럼 기본금리가 앞.
  assert.equal(v.candidateRate(opt(2.15, 4.7)).main, '연 2.15%')
  assert.equal(v.candidateRate({...opt(2.15, 4.7), rank_basis:{field:'base_rate',direction:'desc'}}).main, '연 2.15%')
  assert.equal(v.candidateRate({...opt(3.3, 3.3), rank_basis:{field:'max_rate',direction:'desc'}}).main, '연 3.3%')
  assert.equal(v.candidateRate({...opt(3.3, null), rank_basis:{field:'max_rate',direction:'desc'}}).main, '연 3.3%')
})
test('expected amount shows base and preferential calculations as two lines, otherwise one', () => {
  const g = (id, basis, value) => ({calc:{calculation_id:id, tool:'calculate_savings_maturity', rate_basis:basis}, metrics:[m('net_maturity_krw', value, null, id)]})
  const lines = v.candidateAmounts([g('b', 'max_rate', 5120000), g('a', 'base_rate', 5040000)])
  assert.deepEqual(lines.map(x => [x.basis, x.metric.value]), [['기본금리 기준', 5040000], ['우대 충족 시', 5120000]])
  assert.deepEqual(v.candidateAmounts([g('a', 'base_rate', 5040000)]).map(x => [x.basis, x.metric.value]), [['', 5040000]])
  assert.deepEqual(v.candidateAmounts([g('a', undefined, 700)]).map(x => x.metric.value), [700])
  assert.equal(v.rateBasisLabel('max_rate'), '우대 충족 시')
  assert.equal(v.rateBasisLabel('min_rate'), '')
})
