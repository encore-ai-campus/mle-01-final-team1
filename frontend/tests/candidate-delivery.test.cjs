// Run with the existing TypeScript dev dependency. No new browser test library.
const {test}=require('node:test')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const ts=require('typescript')
const vm=require('node:vm')
const cache=new Map()
let mockAuthFetch
function load(name){
  const filename=path.resolve(__dirname,'../src/api',name+'.ts')
  if(cache.has(filename))return cache.get(filename).exports
  const mod={exports:{}};cache.set(filename,mod)
  const code=ts.transpileModule(fs.readFileSync(filename,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020,esModuleInterop:true}}).outputText
  vm.runInThisContext('(function(require,module,exports){'+code+'\n})',{filename})(dep=>dep==='./authFetch'?{...load('authFetch'),authFetch:(...args)=>mockAuthFetch(...args)}:dep.endsWith('.json')?require(path.resolve(path.dirname(filename),dep)):dep.startsWith('./')?load(dep.slice(2)):require(dep),mod,mod.exports)
  return mod.exports
}
const {readChatStream,requestChatStream}=load('chatStream')
const card=(id,sid,selected)=>({ref:{source_task_id:'p_'+sid,source_run_id:'r_'+sid,candidate_id:id},scenario_id:sid,name:'검수 후보 '+id,selected_for_answer:selected,condition_assessment:{eligibility_status:'needs_check'},key_attributes:{rate_options:[{base_rate:{value:3.5,unit:'%/year'}}]},dashboard_calculation_ids:['c_'+sid]})
const cards=[card('same','s1',true),card('same','s2',false)]
const result={status:'partial',response:{answer:'검수된 결과',candidate_cards:cards,dashboard:{candidate_catalog:cards,calculations:[{calculation_id:'c_s1',scenario_id:'s1'},{calculation_id:'c_s2',scenario_id:'s2'}]}},execution:{candidate_delivery:[{search_selected_count:2,verified_catalog_count:2,displayed_card_count:2}]}}
const frame=(event,data)=>`event: ${event}\r\ndata: ${JSON.stringify(data)}\r\n\r\n`
function stream(){
  const run='obs_'+'1'.repeat(32)
  const bytes=new TextEncoder().encode(frame('progress',{run_id:run,sequence:1,event:'run.started',status:'running'})+frame('progress',{run_id:run,sequence:2,event:'run.completed',status:'partial'})+frame('result',result))
  let pos=0
  return new Response(new ReadableStream({pull(c){if(pos>=bytes.length)c.close();else{c.enqueue(bytes.slice(pos,pos+3));pos+=3}}}),{headers:{'Content-Type':'text/event-stream'}})
}
test('terminal progress followed by result preserves all cards, scenarios and calculations',async()=>{
  const events=[];const actual=await readChatStream(stream(),e=>events.push(e))
  assert.deepEqual(actual,result)
  assert.equal(actual.response.candidate_cards[1].selected_for_answer,false)
  assert.equal(events.length,2)
})
test('JSON fallback and streamed consultation deliver identical candidate payload',async()=>{
  const calls=[];const read=r=>r.json()
  const streamed=await requestChatStream(async(url)=>{calls.push(url);return stream()}, {},()=>{},read)
  assert.deepEqual(calls,['/api/chat/stream'])
  calls.length=0
  const json=await requestChatStream(async(url)=>{calls.push(url);return url.endsWith('/stream')?new Response('',{status:404}):Response.json(result)}, {},()=>{},read)
  assert.deepEqual(streamed,json)
  assert.deepEqual(calls,['/api/chat/stream','/api/chat'])
})

test('actual installed chatApi preserves the complete candidate response on both routes',async()=>{
  const {chatApi}=load('chat');const calls=[]
  mockAuthFetch=async(url)=>{calls.push(url);return url.endsWith('/stream')?stream():Response.json(result)}
  assert.deepEqual(await chatApi('질문',null,undefined,undefined,false,undefined,()=>{}),result)
  assert.deepEqual(await chatApi('질문'),result)
  assert.deepEqual(calls,['/api/chat/stream','/api/chat'])
})
