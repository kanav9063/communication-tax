/** Exercise the real Worker behind a memory-only bucket. This file has no network client. */
import {MemoryBucket} from './preview.mjs';
import worker from './dist/server/index.js';
import {readFileSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
const hash=value=>createHash("sha256").update(value).digest('hex');
const [,,file,mode,output]=process.argv;
const request=(b,path,opts)=>worker.fetch(new Request('https://example.invalid'+path,opts),{BUCKET:b});
async function read(b,path){
  const res=await request(b,path);
  assert.equal(res.status,200);
  return res.json();
}
const main=new MemoryBucket(),d=await read(main,'/catalog.json');
async function send(b,cell,rows,lane='pilot'){
  const packet=JSON.stringify({schema:d.schema,plan:d.plan,lane,cell,rows});
  const r=await request(b,'/api/evidence',{method:'PUT',body:packet,headers:{'Content-Type':'application/json','X-ComTax-Write':'journal-v1'}});
  if(r.status!==201)throw Error([cell,rows[0]?.run,r.status,await r.text()].join(' '));
  return (await r.json()).updates;
}
const sample={},stats={source:0,plan:0,cells:0,trace:0,updates:0,external:0,fixture:true};
for(const line of readFileSync(file,'utf-8').trim().split('\n')){
  const entry=JSON.parse(line);
  assert.equal(entry.test_only,true);
  const row=entry.case;
  const cell=row.run.split('.').slice(0,3).join('.');
  if(!sample[cell])sample[cell]=row;
  const b=new MemoryBucket();
  const args='?lane=pilot&cell='+cell;
  const base={...row,scores:row.scores.slice(0,3)};
  assert.equal(await send(b,cell,[base]),1);
  assert.equal(await send(b,cell,[row]),1);
  const returned=await read(b,'/api/trace'+args+'&run='+row.run+'&attempt=1');
  assert.deepEqual(returned,row);
  stats.source++;
  stats.updates+=2;
}
console.log('Projected, rescored and restored',stats.source,'masked fixture attempts');
if(mode==='all'){
  assert.equal(Object.keys(sample).length,d.cells.length);
  for(const c of d.cells){
    const rows=[],cell=c.cell,example=sample[cell];
    for(let i=1;i<=c.n;i++)for(const r of [1,2]){
      const run=cell+'.'+String(i).padStart(3,'0')+'.'+r;
      const t=d.tasks[c.setting][i-1],hasUser=['published','revised','bank'].includes(c.setting);
      const origin={runtime:d.runtime,task:d.bindings[c.setting][t],worker:Number(d.blocks[c.setting+'.'+c.model][i-1][r-1]),
        image:hash('fixture'),revision:'1'.repeat(40),versions:example.origin.versions,
        customer:hasUser?d.users.subjects[(c.setting==='bank'?'bank':'telecom')+'/'+t].system:null};
      rows.push({...example,run,origin,head:hash('offline/'+run)});
    }
    for(let i=0;i<rows.length;i+=24){
      const group=rows.slice(i,i+24);
      assert.equal(await send(main,cell,group,'study'),group.length);
      stats.plan+=group.length;
    }
    const url='?lane=study&cell='+cell;
    const byCell=await read(main,'/api/cell'+url);
    assert.deepEqual(byCell.rows.map(x=>x.run).sort(),rows.map(x=>x.run).sort());
    for(const row of [rows[0],rows.at(-1)]){
      assert.deepEqual(await read(main,'/api/trace'+url+'&run='+row.run+'&attempt=1'),row);
      stats.trace++;
    }
    if((++stats.cells)%50===0)console.log('Local upload checks',stats.cells,stats.plan);
  }
  const all=(await read(main,'/api/status')).all;
  assert.equal(Object.keys(all).length,d.cells.length);
  assert.equal(stats.plan,d.checks.placement.comparisons);
  assert.equal(Object.values(all).reduce((a,v)=>a+v.done,0),stats.plan);
  const expected=d.checks.placement.placement.reduce((n,item)=>n+item.solver,0);
  assert.equal(expected,d.estimates.planning.count.solver);
  assert.equal(Object.values(all).reduce((a,v)=>a+v.scored,0),expected);
  stats.independent=expected;
  stats.origin_checks=stats.plan;
  assert.ok(Object.values(all).every(s=>s.receipt?.length===64));
  assert.ok(Object.keys(all).every(k=>k.startsWith('study/')));
}
if(output)writeFileSync(output,JSON.stringify(stats,null,2)+'\n',{flag:'wx'});
console.log(stats);
