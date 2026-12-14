// Run with existing frontend dev dependencies: node --test tests/chat-progress.test.cjs
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const vm = require('node:vm')
const cache = new Map()
function load(name) {
  const filename = path.resolve(__dirname, '../src/api', name + '.ts')
  if (cache.has(filename)) return cache.get(filename).exports
  const module = { exports: {} }
  cache.set(filename, module)
  const code = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, esModuleInterop: true },
  }).outputText
  vm.runInThisContext('(function(require,module,exports){' + code + '\n})', { filename })(
    dependency => dependency.endsWith('.json') ? require(path.resolve(path.dirname(filename), dependency)) : dependency.startsWith('./') ? load(dependency.slice(2)) : require(dependency), module, module.exports)
  return module.exports
}
const p = load('chatProgress')
const s = load('chatStream')
const run = 'obs_' + '1'.repeat(32)
const id = n => 'run_' + n.toString(16).padStart(32, '0')
const event = (sequence, agent, n, status = 'running') => ({ run_id: run, sequence,
  event: status === 'running' ? 'agent.started' : 'agent.' + status, agent, execution_id: id(n), status })
const started = { run_id: run, sequence: 1, event: 'run.started', status: 'running' }
const terminal = (sequence, status = 'completed') => ({run_id: run, sequence, event: status === 'waiting_for_user' ? 'run.waiting_for_input' : status === 'failed' ? 'run.failed' : 'run.completed', status})
const reduce = (...events) => events.reduce((state, e) => p.reduceProgress(state, p.parseProgress('progress', e)), p.initialProgress())
const frame = (type, value, nl = '\n') => `event: ${type}${nl}data: ${JSON.stringify(value)}${nl}${nl}`
const result = { consultation_id: 'consultation_example', status: 'completed', response: { answer: '상담 결과입니다.' }, pending_input: [] }
function response(text, chunkSize = 11) {
  const bytes = new TextEncoder().encode(text)
  let offset = 0
  const body = new ReadableStream({ pull(controller) {
    if (offset >= bytes.length) controller.close()
    else { controller.enqueue(bytes.slice(offset, offset + chunkSize)); offset += chunkSize }
  } })
  return new Response(body, { headers: { 'Content-Type': 'text/event-stream; charset=utf-8' } })
}

test('every registered progress agent has display metadata and parses without a gap', () => {
  const agents = Object.keys(p.agentLabels)
  assert.ok(agents.length > 0)
  for (const agent of agents) {
    assert.ok(p.agentLabels[agent].trim())
    assert.ok(p.agentChipName(agent).trim())
    const state = reduce(started, event(2, agent, 1), event(3, agent, 1, 'completed'))
    assert.equal(state.gap, false)
    assert.equal(state.executions[id(1)].agent, agent)
    assert.equal(state.executions[id(1)].status, 'completed')
  }
  assert.equal(p.parseProgress('progress', event(2, 'unregistered_agent_fixture', 1)), null)
})

test('parallel product, policy and distinct fund tasks are tracked by execution ID', () => {
  const state = reduce(started, event(2,'product',1),event(3,'policy',2),event(4,'fund',3),event(5,'fund',4),event(6,'fund',3,'completed'))
  const groups = p.progressGroups(state)
  assert.equal(groups.find(g=>g.agent==='product').running,1)
  assert.equal(groups.find(g=>g.agent==='policy').running,1)
  assert.equal(groups.find(g=>g.agent==='fund').running,1)
  assert.equal(groups.find(g=>g.agent==='fund').completed,1)
})
test('replan starts new agent executions without erasing past or fabricating pending work', () => {
  const state = reduce(started,event(2,'supervisor',1),event(3,'supervisor',1,'completed'),event(4,'supervisor',2))
  assert.deepEqual(p.progressGroups(state).map(x=>[x.agent,x.running,x.completed]),[['supervisor',1,1]])
})
test('agent terminal status is distinct from overall run outcome', () => {
  const state = reduce(started,event(2,'policy',1),event(3,'policy',1,'failed'),event(4,'product',2),event(5,'product',2,'needs_input'),terminal(6,'waiting_for_user'))
  assert.equal(state.runStatus,'waiting_for_user')
  assert.equal(state.executions[id(1)].status,'failed')
  assert.equal(state.executions[id(2)].status,'needs_input')
})
test('stale or foreign run events do not contaminate active request', () => {
  const state = reduce(started,event(2,'fund',1))
  assert.equal(p.reduceProgress(state,p.parseProgress('progress',event(2,'fund',1))),state)
  assert.equal(p.reduceProgress(state,p.parseProgress('progress',{...event(3,'fund',1,'completed'),run_id:'obs_'+'2'.repeat(32)})),state)
})
test('terminal status cannot regress to running for the same execution',()=>{
  const state=reduce(started,event(2,'policy',1),event(3,'policy',1,'completed'),event(4,'policy',1))
  assert.equal(state.executions[id(1)].status,'completed')
})
test('gap or sequence jump clears stale running statuses and reports uncertainty',()=>{
  const state=reduce(started,event(2,'product',1))
  const gap=p.reduceProgress(state,p.parseProgress('progress_gap',{run_id:run,dropped:3}))
  assert.equal(gap.gap,true);assert.deepEqual(gap.executions,{})
  const next=p.reduceProgress(state,p.parseProgress('progress',event(5,'fund',2)))
  assert.equal(next.gap,true);assert.deepEqual(Object.keys(next.executions),[id(2)])
})
test('unknown event, invalid status, raw text and prototype keys are not rendered',()=>{
  assert.equal(p.parseProgress('progress',{...event(2,'__proto__',1)}),null)
  assert.equal(p.parseProgress('progress',{...event(2,'product',1),status:'completed'}),null)
  assert.equal(p.parseProgress('progress',{...event(2,'product',1),sequence:NaN}),null)
  const safe=p.parseProgress('progress',{...event(2,'product',1),objective:'private',user_query:'private'})
  assert.equal('objective' in safe,false);assert.equal('user_query' in safe,false)
})
test('new turn starts clean; terminal run ignores any later activity',()=>{
  const state=reduce(started,event(2,'fund',1),terminal(3))
  assert.equal(p.reduceProgress(state,p.parseProgress('progress',event(4,'product',2))),state)
  assert.deepEqual(p.initialProgress().executions,{})
})
test('byte-split UTF-8, CRLF, heartbeat and parallel events preserve original final result',async()=>{
  const seen=[]
  const wire=frame('progress',started,'\r\n')+': keep-alive\r\n\r\n'+frame('progress',event(2,'product',1),'\r\n')+frame('progress',event(3,'policy',2))+frame('result',result,'\r\n')
  assert.deepEqual(await s.readChatStream(response(wire,1),e=>seen.push(e)),result)
  assert.deepEqual(seen.map(e=>e.sequence),[1,2,3])
})
test('multiple frames in a single chunk and multiline SSE data',async()=>{
  const data='event: result\ndata: {"status":"completed",\ndata: "response":{"answer":"완료"}}\n\n'
  const seen=[]
  const answer=await s.readChatStream(response(frame('progress',started)+data,9999),e=>seen.push(e))
  assert.equal(answer.response.answer,'완료');assert.equal(seen.length,1)
})
test('server error detail matches existing API behavior',async()=>{
  await assert.rejects(s.readChatStream(response(frame('error',{http_status:422,detail:{message:'추가 답변을 확인해 주세요.'}})),()=>{}),/추가 답변을 확인/)
})
test('missing final frame is failure, not a successful partial result',async()=>{
  await assert.rejects(s.readChatStream(response(frame('progress',started)),()=>{}),/서버에서 상담이 완료되었을 수 있습니다/)
})
test('malformed final response fails; unknown or malformed progress does not discard valid result',async()=>{
  const seen=[]
  await assert.rejects(s.readChatStream(response('event: result\ndata: {broken\n\n'),()=>{}),/형식/)
  assert.deepEqual(await s.readChatStream(response('event: progress\ndata: {broken\n\n'+frame('result',result)),e=>seen.push(e)),result)
  assert.equal(seen.length,0)
})
test('gap notifications use the backend progress_gap protocol',async()=>{
  const seen=[]
  await s.readChatStream(response(frame('progress',started)+frame('progress_gap',{run_id:run,dropped:2})+frame('result',result)),e=>seen.push(e))
  assert.equal(seen[1].kind,'gap')
})
test('abort cancels reading without delivering late results',async()=>{
  const c=new AbortController()
  let cancelled=false
  const stream=new ReadableStream({cancel(){cancelled=true}})
  const pending=s.readChatStream(new Response(stream,{headers:{'Content-Type':'text/event-stream'}}),()=>{},c.signal)
  c.abort()
  await assert.rejects(pending,e=>e.name==='AbortError')
  assert.equal(cancelled,true)
})
test('only missing endpoint permits compatibility fallback with same request body',async()=>{
  const calls=[]
  const init={method:'POST',body:JSON.stringify({message:'질문',consultation_id:'c',answers:{q:{term:12}},clarification_reply:true,confirmation_action:'confirm'})}
  const actual=await s.requestChatStream(async(url,options)=>{calls.push([url,options]);return url.endsWith('/stream')?new Response('',{status:404}):Response.json(result)},init,()=>{},r=>r.json())
  assert.deepEqual(actual,result);assert.deepEqual(calls.map(x=>x[0]),['/api/chat/stream','/api/chat']);assert.equal(calls[1][1],init)
})
test('no automatic replay on disconnect or application error after accepting the stream',async()=>{
  for(const wire of [frame('progress',started),frame('error',{http_status:409,detail:'상담 처리 중'})]) {
    let calls=0
    await assert.rejects(s.requestChatStream(async()=>{calls++;return response(wire)}, {},()=>{},r=>r.json()))
    assert.equal(calls,1)
  }
})
test('no fallback for authentication errors or unexpected success content type',async()=>{
  for(const bad of [new Response('',{status:401}),new Response('',{status:503}),Response.json(result)]) {
    let calls=0
    await assert.rejects(s.requestChatStream(async()=>{calls++;return bad},{},()=>{},async()=>{throw new Error('HTTP error')}))
    assert.equal(calls,1)
  }
})
