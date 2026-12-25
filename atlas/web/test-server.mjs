import {MemoryBucket} from './preview.mjs';
import app from './dist/server/index.js';
import {estimate,assigned} from './capacity.js';
import assert from 'node:assert/strict';
import {readFileSync,readdirSync} from 'node:fs';
import {join} from 'node:path';
import {indexRows,pairedStats,metric} from './paired.js';
const bucket=new MemoryBucket();
const fetchApp=(path,options={})=>app.fetch(new Request('https://local.test'+path,options),{BUCKET:bucket});
const write=(o,more={})=>fetchApp('/api/evidence',{method:'PUT',headers:{'Content-Type':'application/json','X-ComTax-Write':'journal-v1',...more},body:JSON.stringify(o)});
const read=async url=>(await fetchApp(url)).json();
const d=await read('/catalog.json');
assert.equal(d.cells.length,570);
for(const key of Object.keys(d.estimates)){
  const r=estimate(d,{scenario:key}),p=d.estimates[key];
  for(const v of ['api','total','wall','calls','diskGB','rpm','tpm'])assert.ok(Math.abs(r[v]-p[v])<.0001,key+' '+v);
  assert.deepEqual(p.quota,r.quota);
  assert.deepEqual(p.needed,r.needed);
  const fixed=assigned(d,{...d.planning.knobs,...d.planning.scenarios[key]},d.study.waves.map(w=>w.id),r.duration);
  for(const v of Object.keys(fixed))assert.ok(Math.abs(fixed[v]-d.checks.timeline[key][v])<.006,key+' assignment '+v);
}
assert.ok(estimate(d,{limits:{sonnet:{rpm:100}}}).wall>200);
assert.throws(()=>estimate(d,{limits:{unknown:{rpm:100}}}));
assert.throws(()=>estimate(d,{limits:{sonnet:{tpm:-1}}}));
assert.equal((await fetchApp('/api/evidence')).status,405);
assert.equal((await fetchApp('/nope')).status,404);
assert.equal((await fetchApp('/api/cell?lane=study&cell=constructor')).status,404);
const cell='published.gemma.cap10-silent';
const run=cell+'.001.1';
const events=structuredClone(d.examples[cell]);
const sample={run,attempt:1,origin:{runtime:null,task:null,worker:null,image:null,revision:null,versions:null,customer:null},head:'f'.repeat(64),status:'complete',outcome:1,flags:[],calls:{communicator:2,solver:3,simulator:1},
  tools:2,reasoning:{not_returned:3},usage:{input:72,output:18},ended:'2026-12-25T00:00:00.000000+00:00',count:events.at(-1).seq+1,events,scores:[]};
const packet={schema:d.schema,plan:d.plan,lane:'pilot',cell,rows:[sample]};
assert.equal((await write({...packet,lane:'study'})).status,409);
for(const patch of [{worker:10},{runtime:'some-text'},{revision:'unknown'},{task:'a'.repeat(64)},{customer:'e'.repeat(64)},{raw:'no'}]){
  const response=await write({...packet,rows:[{...sample,origin:{...sample.origin,...patch}}]});
  assert.ok([409,422].includes(response.status));
}
for(const [x,status] of [[{plan:'old'},409],[{cell:'unknown'},422],[{lane:'fixture'},422],[{rows:[]},422],[{extra:'no'},422]]){
  assert.equal((await write({...packet,...x})).status,status);
}
assert.equal((await write(packet,{Origin:'https://elsewhere.example'})).status,403);
assert.equal((await write(packet,{'X-ComTax-Write':'none'})).status,415);
for(const x of [{run:cell+'.155.1'},{raw:'removed'},{outcome:2},{attempt:0},{events:[{kind:'draft',seq:1,words:3,text:'one',cut:false}]},
  {events:[{kind:'request',seq:1,body:'no'}]},{events:[]},{calls:{solver:3}},{scores:[{notes:'incomplete'}]}]){
  assert.equal((await write({...packet,rows:[{...sample,...x}]})).status,422);
}
bucket.conflict=true;
assert.equal((await write(packet)).status,409);
assert.equal(Object.keys((await read('/api/status')).all).length,0);
assert.equal((await write(packet)).status,201);
assert.equal((await write(packet)).status,200);
assert.equal((await write({...packet,rows:[{...sample,attempt:2}]})).status,409);
assert.equal((await write({...packet,rows:[{...sample,outcome:0}]})).status,409);
const score={metric:'fidelity',version:'1',value:3,id:'c'.repeat(64),rubric_hash:'a'.repeat(64),evidence:[12]};
const rescored={...packet,rows:[{...sample,scores:[score]}]};
assert.equal((await write(rescored)).status,201);
const modified={...score,value:1};
assert.equal((await write({...packet,rows:[{...sample,scores:[modified,{...score,id:'b'.repeat(64)}]}]})).status,409);
for(const delta of [{tools:3},{calls:{solver:4,communicator:2}},{reasoning:{}},{usage:{output:20}},{events:events.filter(x=>x.kind!=='grade')}]){
  assert.equal((await write({...packet,rows:[{...sample,...delta}]})).status,422);
}
assert.equal((await write(packet)).status,409);
const status=(await read('/api/status')).all;
assert.equal(status['pilot/'+cell].done,1);
assert.equal(status['pilot/'+cell].both,1);
assert.equal(status['study/'+cell],undefined);
const q='?cell='+cell+'&lane=pilot';
assert.equal((await read('/api/cell'+q)).rows.length,1);
assert.deepEqual((await read('/api/trace'+q+'&run='+run+'&attempt=1')),rescored.rows[0]);
const knownScore={...score,id:'7'.repeat(64),metric:'phone.speed_tests',rubric_hash:d.diagnostics['phone.speed_tests'].rubric_hash,value:0};
const extend=scores=>write({...packet,rows:[{...sample,scores:[score,...scores]}]});
assert.equal((await extend([{...knownScore,value:-1}])).status,422);
assert.equal((await extend([{...knownScore,rubric_hash:'2'.repeat(64)}])).status,422);
assert.equal((await extend([knownScore,{...knownScore,id:'b'.repeat(64)}])).status,422);
assert.equal((await extend([knownScore])).status,201);
const projected=(await read('/api/cell'+q)).rows[0];
assert.equal(metric(projected,'phone.speed_tests'),0);
assert.equal(metric(projected,'phone.record_lookups'),null);
const failure={...sample,count:2,head:'b'.repeat(64),events:[{kind:'failure',seq:1}],run:cell+'.002.1',outcome:null,status:'failure'};
const retry={...sample,head:'e'.repeat(64),attempt:2,run:failure.run};
assert.equal((await write({...packet,rows:[retry]})).status,409);
assert.equal((await write({...packet,rows:[failure,retry]})).status,201);
const totals=(await read('/api/status')).all['pilot/'+cell];
assert.equal(totals.done,2);assert.equal(totals.attempts,3);assert.equal(totals.unresolved,0);
if(process.argv[2]){
  const folder=process.argv[2], arms={},tasks=d.tasks.published;
  for(const f of readdirSync(folder).sort().filter(x=>x.endsWith('.json'))){
    const payload=JSON.parse(readFileSync(join(folder,f)));
    assert.equal((await write(payload)).status,201,'Archive integrity '+payload.cell);
    assert.equal((await write(payload)).status,200);
    arms[payload.cell]=indexRows(payload.cell,payload.rows,tasks,true);
    payload.rows[0][2]=.3;
    assert.equal((await write(payload)).status,422);
  }
  for(const t of d.checks.legacy.contrasts) {
    const r=pairedStats(tasks,4,arms[t.a],arms[t.b],t.metric==='both'?'joint':t.metric,{bootstrap:d.bootstrap});
    for(const key of ['delta','lo','hi'])assert.ok(Math.abs(100*r[key]-t[key])<.000501,[key,r[key]*100,t[key],t.a,t.b].join(' '));
    assert.deepEqual([r.n,r.pairs,r.higher,r.lower,r.ties],[t.tasks,t.pairs,t.better,t.worse,t.same]);
  }
  console.log('Matched Python point estimates and both interval endpoints for',d.checks.legacy.contrasts.length,'paired comparisons.');
  const all=Object.entries((await read('/api/status')).all).filter(([k])=>k.startsWith('archive/'));
  assert.equal(all.length,16);assert.equal(all.reduce((n,[,v])=>n+v.done,0),9856);
}
console.log('PASS · 3 budget scenarios, plan and lane checks, sealed writes, interrupted update, retries, rescore and trace retrieval'+(process.argv[2]?', 16 archived conditions':''));

const publishHealth=(q,more={})=>fetchApp('/api/workers',{method:'PUT',headers:{'Content-Type':'application/json','X-ComTax-Write':'journal-v1',...more},body:JSON.stringify(q)});
const snapshot={
  schema:'comtax.workers/1',plan:d.plan,
  workers:[2,3,4,5].map((id,i)=>{
    const v=d.checks.enrollment.workers[id];
    return {id,at:Math.floor(Date.now()/1000)-10,slots:2,issues:0,complete:1,incomplete:1,hold:0,running:2,queued:10,
      unstarted:v.solver+v.conditional-14,core:1,primary:[3206,3320,7967,7979][i],
      hour:2,saved:1,receipts:2,calls:15,cents:11,unknown:0,disk:820,memory:88};
  })
};
assert.equal((await read('/api/status')).workers,null);
assert.equal((await publishHealth(snapshot,{Origin:'https://other.test'})).status,403);
assert.equal((await publishHealth(snapshot)).status,201);
assert.equal((await publishHealth(snapshot)).status,200);
assert.deepEqual((await read('/api/status')).workers,snapshot);
const variant=(values)=>({...snapshot,workers:snapshot.workers.map((w,i)=>i? w:{...w,...values})});
for(const x of [{id:3},{core:2},{at:Date.now()},{queued:11},{saved:3},{note:'private text'},{paused:-1},{paused:1e10},{paused:'oops'},{at:0},{disk:-4}])
  assert.equal((await publishHealth(variant(x))).status,422);
assert.equal((await publishHealth(variant({at:snapshot.workers[0].at-1}))).status,409);
assert.equal((await publishHealth(variant({disk:840}))).status,409);
assert.equal((await publishHealth({...snapshot,workers:snapshot.workers.slice(1)})).status,422);
assert.deepEqual((await read('/api/status')).workers,snapshot);
const withPauses={...snapshot,workers:snapshot.workers.map(w=>({...w,at:w.at+1,paused:Math.min(1,w.unstarted)}))};
assert.equal((await publishHealth(withPauses)).status,201);
assert.deepEqual((await read('/api/status')).workers,withPauses);
console.log('PASS · worker scope, counts, freshness, receipt totals, retry and readback');

// The coverage path accepts fixed counts only, independent of stored traces.
const putCoverage=(body,extra={})=>fetchApp('/api/coverage',{method:'PUT',headers:{'Content-Type':'application/json','X-ComTax-Write':'journal-v1',...extra},body:JSON.stringify(body)});
const coverage={schema:'comtax.coverage/1',plan:d.plan,change:d.checks.enrollment.change_hash,at:snapshot.workers.map(w=>w.at),
  cells:Object.fromEntries(d.cells.filter(c=>!d.checks.enrollment.change.retired.includes(c.arm)).map(c=>[c.cell,[0,0,0,0,2*c.n,...Array(11).fill(0)]]))};
const holdKey=d.cells.find(c=>c.setting==='bank').cell;
coverage.cells[holdKey][4]--;
coverage.cells[holdKey][5]++;
assert.equal((await read('/api/status')).coverage,null);
assert.equal((await putCoverage(coverage,{Origin:'https://other.test'})).status,403);
assert.equal((await putCoverage({...coverage,raw:'do not store'})).status,422);
assert.equal((await putCoverage({...coverage,cells:{}})).status,422);
assert.equal((await putCoverage({...coverage,at:[1,2,3,700]})).status,422);
assert.equal((await putCoverage(coverage)).status,201);
assert.equal((await putCoverage(coverage)).status,200);
const shifted=(i,n)=>{const obj=structuredClone(coverage);obj.cells[holdKey][i]=n;return obj};
assert.equal((await putCoverage(shifted(0,'text'))).status,422);
assert.equal((await putCoverage(shifted(1,1))).status,422);
assert.equal((await putCoverage(shifted(1,-1))).status,422);
const badGate=shifted(6,1); badGate.cells[holdKey][5]=0;
assert.equal((await putCoverage(badGate)).status,422);
const different=shifted(0,1);different.cells[holdKey][5]=0;
assert.equal((await putCoverage(different)).status,409);
assert.equal((await putCoverage({...coverage,at:coverage.at.map(n=>n-1)})).status,409);
different.at=different.at.map(n=>n+1);
assert.equal((await putCoverage(different)).status,201);
const afterCoverage=await read('/api/status');
assert.deepEqual(afterCoverage.coverage,different);
assert.deepEqual(afterCoverage.workers,withPauses);
console.log('PASS · coverage reconciliation, hold reasons, timestamp and readback');
