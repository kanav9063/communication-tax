/* Private single-owner Site. The hosting boundary authenticates the owner
 * or service before this Worker runs. Do not deploy as a public application.
 * Content-addressed bodies are put before an index advances, using R2 CAS.
 */
const enc=new TextEncoder();
const paths=new Map(DATA.cells.map(c=>[c.cell,c]));
const root='atlas/v1/'+DATA.plan+'/';
const lanes=['study','pilot','archive'];
const has=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);
const plain=x=>x!==null&&typeof x==='object'&&!Array.isArray(x);
const integer=(x,n=1e9)=>Number.isSafeInteger(x)&&x>=0&&x<=n;
const hex=x=>typeof x==='string'&&/^[0-9a-f]{64}$/.test(x);
const atom=x=>typeof x==='string'&&/^[a-zA-Z0-9_./:-]{1,96}$/.test(x)&&!x.includes('..');
const headers={
 'Cache-Control':'no-store, private','X-Content-Type-Options':'nosniff',
 'Referrer-Policy':'no-referrer','Permissions-Policy':'camera=(), microphone=(), geolocation=()',
 'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'"
};
const json=(d,code=200)=>new Response(JSON.stringify(d),{status:code,headers:{...headers,'Content-Type':'application/json; charset=utf-8'}});
class Invalid extends Error {constructor(message='Invalid record',code=422){super(message);this.code=code}}
function check(v,msg,code){if(!v)throw new Invalid(msg,code)}
const validName=(lane,id)=>lanes.includes(lane)&&(lane==='archive'?has(DATA.checks.legacy.arms,id):paths.has(id));
function fields(o,keys,required=keys){
  check(plain(o)&&Object.keys(o).every(k=>keys.includes(k))&&required.every(k=>has(o,k)),'Unexpected fields');
}
function metrics(obj,allowed){
  check(plain(obj)&&Object.entries(obj).every(([k,v])=>(allowed?allowed.includes(k):atom(k))&&integer(v)));
}
async function sha(str){
  const b=await crypto.subtle.digest('SHA-256',enc.encode(str));
  return Array.from(new Uint8Array(b),n=>n.toString(16).padStart(2,'0')).join('');
}
async function archive(d) {
  const arm=DATA.checks.legacy.arms[d.cell];
  check(d.rows.length===arm.n&&await sha(JSON.stringify(d.rows))===arm.digest,'Archive fingerprint mismatch');
  return {total:arm.n,done:arm.n,unresolved:0,successful:arm.success,scored:arm.n};
}
function validateAttempt(r,cell,lane){
  fields(r,['run','attempt','head','origin','status','outcome','flags','calls','tools','reasoning','usage','ended','count','events','scores']);
  check(typeof r.run==='string'&&r.run.startsWith(cell.cell+'.'));
  const tail=r.run.slice(cell.cell.length+1);
  check(/^[0-9]{3}\.[12]$/.test(tail)&&+tail.slice(0,3)>=1&&+tail.slice(0,3)<=cell.n,'Unknown task');
  check(integer(r.attempt,99)&&r.attempt>0&&hex(r.head)&&integer(r.tools)&&integer(r.count,1000000)&&r.count>=2);
  check(['complete','failure','quarantined','aborted'].includes(r.status)&&typeof r.ended==='string'&&
        /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}\+00:00$/.test(r.ended));
  if(r.status==='quarantined')check(r.origin===null,'Quarantine must withhold worker details');
  else {
    const o=r.origin,i=Number(tail.slice(0,3))-1,repeat=Number(tail.at(-1))-1;
    fields(o,['runtime','task','customer','worker','revision','image','versions']);
    const t=DATA.tasks[cell.setting][i],actual=DATA.bindings[cell.setting][t],lock=lane==='study';
    const customer=['published','revised','bank'].includes(cell.setting)?DATA.users.subjects[(cell.setting==='bank'?'bank':'telecom')+'/'+t]:null;
    check((o.worker===null||[2,3,4,5].includes(o.worker))&&(o.revision===null||typeof o.revision==='string'&&/^[0-9a-f]{40}$/.test(o.revision)));
    check(['runtime','task','customer','image','versions'].every(k=>o[k]===null||hex(o[k])),'Receipt format');
    check(o.task===actual||(!lock&&o.task===null),'Wrong problem binding',409);
    check(o.customer===null||o.customer===customer?.system,'Customer assignment changed',409);
    if(lock){
      check(o.runtime===DATA.runtime&&o.revision&&o.image&&o.worker===Number(DATA.blocks[cell.setting+'.'+cell.model][i][repeat]),'Worker or runtime changed',409);
      if(customer&&r.status==='complete')check(o.customer===customer.system,'Customer prompt missing',409);
    }
  }
  const graded=r.status==='complete'&&cell.method==='solver';
  check(graded?typeof r.outcome==='number'&&r.outcome>=0&&r.outcome<=1:r.outcome===null,'Wrong outcome type');
  metrics(r.calls,['solver','communicator','simulator','grader']);
  metrics(r.reasoning,['not_returned','returned','summary','absent','redacted','unavailable','unsupported','empty','not_requested','disabled','omitted','unknown']);
  metrics(r.usage,['input','output','cache_write','cache_read','thinking']);
  check(Array.isArray(r.flags)&&r.flags.length<64&&r.flags.every(atom));
  check(Array.isArray(r.events)&&Array.isArray(r.scores));
  let last=0,words=[],drafts=0,outputs=0;
  const counts={},actors={};
  const n=k=>counts[k]||0;
  const sum=o=>Object.values(o).reduce((a,b)=>a+b,0);
  const validWords=(text,cut,count)=>{
    check(typeof text==='string'&&Array.from(text).length<=2400&&typeof cut==='boolean');
    if(!cut)check(text.split(/[\p{White_Space}\u001c-\u001f]+/u).filter(Boolean).length===count,'Word count');
  };
  for(const e of r.events){
    check(integer(e.seq,r.count-1)&&e.seq>last,'Event sequence');
    last=e.seq;
    counts[e.kind]=n(e.kind)+1;
    let keys=['kind','seq'];
    if(['draft','delivery','user','opener'].includes(e.kind)){
      keys.push('words');check(integer(e.words));
      if(has(e,'text')){
        keys.push('text','cut');
        validWords(e.text,e.cut,e.words);
      }
      if(e.kind==='delivery'){
        keys.push('edited');
        check(e.edited===Boolean(DATA.prompts[cell.arm].editor_prompt),'Unscheduled editor');
        check(e.words>0&&drafts===words.length+1,'Missing or empty draft');
        words.push(e.words);
      }
      if(e.kind==='draft'){check(e.words>0&&drafts===words.length);drafts++}
    }else if(e.kind==='response'){
      keys.push('actor','tokens','ms');
      outputs+=e.tokens;
      actors[e.actor]=(actors[e.actor]||0)+1;
      check(['solver','simulator','grader','communicator'].includes(e.actor)&&integer(e.tokens)&&integer(e.ms));
    }else if(['tool_call','tool_result'].includes(e.kind)){
      keys.push('actor','tool');check(['solver','user'].includes(e.actor)&&atom(e.tool));
      if(has(e,'answer_words')){
        check(e.kind==='tool_result'&&e.tool==='ask_human'&&e.actor==='solver'&&cell.setting==='hil'&&integer(e.answer_words));
        keys.push('answer_words');
        if(has(e,'answer')){
          keys.push('answer','answer_cut');
          validWords(e.answer,e.answer_cut,e.answer_words);
        }
      }
    }else check(['aborted','finish','failure','artifact','grade'].includes(e.kind));
    fields(e,keys);
  }
  if(r.status==='complete'){
    check(r.events.at(-1)?.kind==='finish'&&last===r.count-1&&words.length===drafts);
    check((r.calls.communicator||0)===(DATA.prompts[cell.arm].editor_prompt?words.length:0));
    check(cell.method==='solver'?r.calls.solver>0:!r.calls.solver);
    check(n('grade')===1&&n('finish')===1&&n('failure')===0&&n('aborted')===0,'Invalid terminal evidence');
    check(n('tool_call')===r.tools&&n('tool_result')===r.tools,'Tool counts differ');
    check(sum(r.calls)===n('response')&&Object.entries(actors).every(([k,v])=>r.calls[k]===v),'Response count differs');
    check(sum(r.reasoning)===(r.calls.solver||0),'Reasoning availability missing');
    check(outputs===(r.usage.output||0)&&(r.usage.cache_read||0)+(r.usage.cache_write||0)<=(r.usage.input||0)
      &&(r.usage.thinking||0)<=outputs,'Usage mismatch');
    if(cell.method==='conditional')check(!r.calls.simulator&&!r.calls.grader&&!r.tools&&!n('artifact')&&words.length<=1);
  }else if(r.status==='quarantined'){
    check(!r.events.length&&!r.scores.length,'Quarantine must withhold evidence');
  }else{
    check(r.events.at(-1)?.kind===r.status&&last===r.count-1&&!n('finish'),'Incomplete failure evidence');
  }
  const ids=new Set(),diagnostics={};
  for(const s of r.scores){
    fields(s,['id','metric','version','value','rubric_hash','evidence']);
    check(hex(s.id)&&hex(s.rubric_hash)&&atom(s.metric)&&atom(s.version)&&!ids.has(s.id));
    check(s.value===null||Number.isFinite(s.value));
    check(Array.isArray(s.evidence)&&s.evidence.every(n=>integer(n,r.count-1)));
    if(has(DATA.diagnostics,s.metric)&&DATA.diagnostics[s.metric].version===s.version){
      check(s.rubric_hash===DATA.diagnostics[s.metric].rubric_hash&&!has(diagnostics,s.metric),'Conflicting deterministic score');
      const fraction=DATA.diagnostics[s.metric].proportion||/^(guideline|style|script)\./.test(s.metric)||s.metric==='phone.handoff';
      check(s.value===null||(fraction?s.value>=0&&s.value<=1:integer(s.value)),'Invalid measure');
      diagnostics[s.metric]=s.value;
    }
    ids.add(s.id);
  }
  const solverActions=r.events.filter(e=>e.kind==='tool_call'&&e.actor==='solver');
  return {attempt:r.attempt,run:r.run,head:r.head,ended:r.ended,status:r.status,outcome:r.outcome,flags:r.flags.length,
          solverTools:solverActions.length,handoff:+solverActions.some(e=>e.tool.startsWith('transfer_to_human')),
          words:words.reduce((a,b)=>a+b,0),messages:words.length,shortReplies:words.filter(n=>n>0&&n<=10).length,within:words.length?+words.every(n=>n>0&&n<=10):null,
          diagnostics,scoreIds:[...ids].sort()};
}
function stats(rows){
  const latest=new Map();
  for(const row of rows)if(!latest.has(row.run)||latest.get(row.run).attempt<row.attempt)latest.set(row.run,row);
  const s={total:latest.size,attempts:rows.length,done:0,unresolved:0,flagged:0,successful:0,scored:0,eligible:0,within:0,both:0};
  for(const r of latest.values()){
    if(r.flags)s.flagged++;
    if(r.status!=='complete'){s.unresolved++;continue}
    s.done++;
    if(r.outcome!==null){s.scored++;s.successful+=r.outcome}
    if(r.within!==null){s.eligible++;s.within+=r.within;s.both+=(r.outcome||0)*r.within}
  }
  return s;
}
async function ingest(request,bucket){
  const origin=request.headers.get('Origin');
  check(!origin||origin===new URL(request.url).origin,'Origin mismatch',403);
  check(request.headers.get('X-ComTax-Write')==='journal-v1'&&request.headers.get('Content-Type')==='application/json','Use the journal publisher',415);
  check(Number(request.headers.get('Content-Length')||0)<1000000,'Packet too large',413);
  const raw=await request.text();
  check(enc.encode(raw).byteLength<1000000,'Packet too large',413);
  let d;
  try{d=JSON.parse(raw)}catch{throw new Invalid('Invalid JSON',400)}
  fields(d,['schema','plan','lane','cell','rows']);
  check(d.schema===DATA.schema&&d.plan===DATA.plan,'Catalog changed',409);
  check(validName(d.lane,d.cell)&&Array.isArray(d.rows)&&d.rows.length>0,'Unknown cell');
  const id=d.lane+'/'+d.cell,key=root+'index/'+id;
  const before=await bucket.get(key);
  const old=before?await before.json():null;
  let body,totals,updates=0;
  if(d.lane==='archive'){
    totals=await archive(d);
    if(old)return json({status:'unchanged',id});
    body={rows:d.rows};updates=d.rows.length;
  }else{
    check(d.rows.length<=24,'Split batches by cell');
    const rows=old?.rows||[];
    const index=new Map(rows.map((r,i)=>[r.run+':'+r.attempt,i]));
    const batch=await sha(raw);
    let i=0;
    for(const item of d.rows){
      const meta=validateAttempt(item,paths.get(d.cell),d.lane), uid=item.run+':'+item.attempt;
      const existing=rows[index.get(uid)];
      meta.scoreViews=Object.fromEntries(await Promise.all(item.scores.map(async s=>[s.id,await sha(JSON.stringify(s))])));
      const eventHash=await sha(JSON.stringify({...item,scores:[]}));
      if(existing){
        check(existing.head===item.head&&existing.eventHash===eventHash,'Sealed attempt changed',409);
        check(existing.scoreIds.every(h=>meta.scoreIds.includes(h)&&existing.scoreViews[h]===meta.scoreViews[h]),'Stale or changed score',409);
        if(existing.scoreIds.length===meta.scoreIds.length){i++;continue}
      }else{
        const prev=rows[index.get(item.run+':'+(item.attempt-1))];
        check(item.attempt===1||prev&&['aborted','failure'].includes(prev.status),'Invalid retry',409);
      }
      if(!existing)index.set(uid,rows.length);
      rows[index.get(uid)]={...meta,eventHash,batch,offset:i++};
      updates++;
    }
    if(!updates)return json({status:'unchanged',id});
    await bucket.put(root+'body/'+batch,raw,{onlyIf:{etagDoesNotMatch:'*'}});
    body={rows};totals={...stats(rows),receipt:await attemptRoot(rows)};
  }
  const stamp=new Date().toISOString();
  const updated=await bucket.put(key,JSON.stringify({...body,stamp}),{
    onlyIf:before?{etagMatches:before.etag}:{etagDoesNotMatch:'*'},
    customMetadata:{summary:JSON.stringify({...totals,stamp})}
  });
  check(updated,'Concurrent write. Refresh and replay the packet.',409);
  return json({id,status:'saved',updates,totals},201);
}
async function dialogue(request,url,bucket){
  const pins=DATA.checks.reader;
  if(!pins)return json({available:false});
  if(request.method==='PUT'){
    const origin=request.headers.get('Origin');
    check(!origin||origin===url.origin,'Origin mismatch',403);
    check(request.headers.get('X-ComTax-Write')==='journal-v1'&&request.headers.get('Content-Type')==='application/json','Use the journal publisher',415);
    check(Number(request.headers.get('Content-Length')||0)<1000000,'Packet too large',413);
    const raw=await request.text();
    check(enc.encode(raw).length<1000000,'Packet too large',413);
    let d;try{d=JSON.parse(raw)}catch{throw new Invalid('Invalid JSON',400)}
    fields(d,['schema','plan','arm','part','rows']);
    const code=d.arm+'.'+d.part;
    const digest=await sha(raw);
    check(d.plan===DATA.plan&&d.schema===pins.schema&&has(pins.packets,code)&&pins.packets[code]===digest,'Transcript digest mismatch');
    const dest=root+'transcripts/'+digest;
    const existing=await bucket.get(dest);
    if(existing){
      check(await sha(await existing.text())===digest,'Previous packet changed',503);
      return json({stored:code,digest,episodes:d.rows.length},200);
    }
    const result=await bucket.put(dest,raw,{onlyIf:{etagDoesNotMatch:'*'}});
    check(result,'Concurrent update. Retry once.',409);
    return json({stored:code,digest,episodes:d.rows.length},201);
  }
  if(request.method!=='GET')return json({error:'Unsupported method'},405);
  const arm=url.searchParams.get('arm'),task=url.searchParams.get('task'),trial=url.searchParams.get('trial');
  check(validName('archive',arm)&&/^[0-3]$/.test(trial),'Unknown episode',404);
  const i=DATA.tasks.published.indexOf(task);
  check(i>=0,'Unknown task',404);
  const id=arm+'.'+String(Math.floor(i/8)).padStart(2,'0');
  const h=pins.packets[id];
  check(hex(h),'Unknown batch',404);
  const b=await bucket.get(root+'transcripts/'+h);
  if(!b)return json({available:false});
  const bytes=await b.text();
  check(await sha(bytes)===h,'Transcript digest mismatch',503);
  const d=JSON.parse(bytes);
  const index=await bucket.get(root+'index/archive/'+arm);
  if(!index)return json({available:false});
  const row=d.rows.find(r=>r[0]===task&&r[1]===+trial);
  const anchor=(await index.json()).rows.find(r=>r[0]===task&&r[1]===+trial);
  check(row&&anchor&&anchor[8]===row[2],'Transcript does not match receipt',503);
  const lengths=row[3].filter(e=>e[0]==='reply').map(e=>e[2]);
  check(JSON.stringify(anchor[4])===JSON.stringify(lengths),'Word counts differ',503);
  return json({available:true,arm,task,trial:+trial,head:row[2],events:row[3],packet:h,score:anchor[2],handoff:anchor[3]});
}


const byCode=(a,b)=>a===b?0:a<b?-1:1;
const reviewGroups=new Set(['all/all',...DATA.cells.map(c=>c.wave+'/'+c.model)]);
const cohortCells=(wave,model)=>DATA.cells.filter(c=>wave==='all'||c.wave===wave&&c.model===model)
  .sort((a,b)=>byCode(a.cell,b.cell));
async function attemptRoot(rows){
  const ordered=rows.map(r=>[r.run,r.attempt,r.head,r.scoreIds]).sort((a,b)=>byCode(a[0],b[0])||a[1]-b[1]);
  return sha(JSON.stringify(ordered));
}
async function summaries(bucket,stem){
  const prefix=root+stem+'/',result={};
  let cursor;
  do{
    const list=await bucket.list({prefix,limit:500,cursor,include:['customMetadata']});
    for(const obj of list.objects){
      const id=obj.key.slice(prefix.length);
      if(!obj.customMetadata?.summary)continue;
      if(stem==='index'?!validName(...id.split('/')):!['pilot','study'].includes(id.split('/')[0])||!reviewGroups.has(id.slice(id.indexOf('/')+1)))continue;
      result[id]=JSON.parse(obj.customMetadata.summary);
    }
    cursor=list.truncated?list.cursor:undefined;
  }while(cursor);
  return result;
}
async function inspectReview(r,index){
  const rows=cohortCells(r.wave,r.model);
  let expected=0,attempts=0,completed=0,present=0;
  const ids=rows.map(c=>{
    const summary=index[r.lane+'/'+c.cell];
    expected+=2*c.n;
    if(summary){
      attempts+=summary.attempts;
      present+=summary.total;
      completed+=summary.done;
    }
    return [c.cell,summary?.receipt||null];
  });
  return r.runtime===DATA.runtime&&r.plan===DATA.plan&&r.expected===expected&&r.completed===completed
    &&r.attempts===attempts&&r.missing===expected-present&&r.root===await sha(JSON.stringify(ids));
}
// A census has its own timestamp. It never overwrites journals or a worker pulse.
async function saveCoverage(request,bucket){
  const origin=request.headers.get('Origin');
  check(!origin||origin===new URL(request.url).origin,'Origin mismatch',403);
  check(request.headers.get('X-ComTax-Write')==='journal-v1'&&request.headers.get('Content-Type')==='application/json','Use the journal publisher',415);
  check(Number(request.headers.get('Content-Length')||0)<=65536,'Report too large',413);
  const raw=await request.text();
  check(enc.encode(raw).length<=65536,'Report too large',413);
  let data;
  try{data=JSON.parse(raw)}catch{throw new Invalid('Invalid coverage report',400)}
  fields(data,['schema','plan','change','at','cells']);
  const scope=DATA.checks.enrollment;
  check(data.change===scope.change_hash,'Stale enrollment',409);
  const active=DATA.cells.filter(c=>!scope.change.retired.includes(c.arm));
  check(data.schema==='comtax.coverage/1'&&data.plan===DATA.plan,'Unknown plan');
  const at=data.at;
  check(Array.isArray(at)&&at.length===4&&at.every(t=>integer(t,Date.now()/1000+300)&&t>0));
  check(Math.max(...at)-Math.min(...at)<=600,'Read all workers together');
  check(plain(data.cells)&&Object.keys(data.cells).length===active.length,'Missing cells');
  for(const c of active){
    const row=data.cells[c.cell];
    check(Array.isArray(row)&&row.length===16&&row.every(n=>integer(n,c.n*DATA.study.repeats)));
    check(row.reduce((total,n)=>total+n,0)===c.n*DATA.study.repeats,'Check assignment totals');
    const s=c.setting,gemma=c.model==='gemma';
    const gates=[s==='bank',s==='car',['scout','maverick'].includes(c.model),c.model==='neon',
      ['verified','opening','dialogue'].includes(s),s==='pro',gemma&&s==='verified',
      gemma&&s==='dialogue',gemma&&s==='opening',gemma&&s==='pro',c.method==='conditional'];
    check(gates.every((active,i)=>active||!row[i+5]),'Hold in unrelated cell');
  }
  const key=root+'coverage';
  const prior=await bucket.get(key);
  if(prior){
    const old=await prior.json();
    check(at.every((n,i)=>n>=old.at[i]),'Stale coverage',409);
    if(at.every((n,i)=>n===old.at[i])){
      check(active.every(c=>data.cells[c.cell].every((n,i)=>n===old.cells[c.cell][i])),'Conflicting observations',409);
      return json({status:'unchanged'});
    }
  }
  const result=await bucket.put(key,raw,{onlyIf:prior?{etagMatches:prior.etag}:{etagDoesNotMatch:'*'}});
  check(result,'Refresh coverage',409);
  return json({status:'saved'},201);
}
async function saveWorkers(request,bucket){
  const origin=request.headers.get('Origin');
  check(!origin||origin===new URL(request.url).origin,'Origin mismatch',403);
  check(request.headers.get('X-ComTax-Write')==='journal-v1'&&request.headers.get('Content-Type')==='application/json','Use the journal publisher',415);
  check(Number(request.headers.get('Content-Length')||0)<=4096,'Report too large',413);
  const raw=await request.text();
  check(enc.encode(raw).length<=4096,'Report too large',413);
  let data;
  try{data=JSON.parse(raw)}catch{throw new Invalid('Invalid worker report',400)}
  fields(data,['schema','plan','workers']);
  check(data.schema==='comtax.workers/1'&&data.plan===DATA.plan&&Array.isArray(data.workers)&&data.workers.length===4);
  const key=root+'last-workers';
  const prior=await bucket.get(key);
  const before=prior?await prior.json():null;
  const states=['complete','incomplete','hold','running','queued','unstarted'];
  const names=['id','at',...states,'core','primary','slots','issues','hour','saved','receipts','calls','unknown','cents','disk','memory'];
  const observed=data.workers.map((v,i)=>{
    const keys=Object.hasOwn(v,'paused')?[...names,'paused']:names;
    fields(v,keys);
    const placement=DATA.checks.enrollment.workers[i+2];
    check(v.id===i+2&&keys.every(k=>integer(v[k],1e12)),'Only numeric worker counts are accepted');
    check(states.reduce((n,k)=>n+v[k],0)===placement.solver+placement.conditional,'Wrong assigned total');
    check((v.paused??0)<=v.unstarted,'Cannot pause an active assignment');
    check(v.core<=v.complete&&v.core<=v.primary&&v.primary===[3206,3320,7967,7979][i],'Wrong priority counts');
    check(v.receipts>=v.complete+v.incomplete+v.hold&&v.saved<=v.receipts&&v.unknown<=v.receipts,'Wrong receipt totals');
    check(v.at>0&&v.at*1000<=Date.now()+300000&&v.slots<=80,'Invalid time or slots');
    if(before)check(v.at>=before.workers[i].at,'Stale worker snapshot',409);
    return v.at;
  });
  check(Math.max(...observed)-Math.min(...observed)<=300,'Read the four machines together');
  if(before&&observed.every((n,i)=>n===before.workers[i].at)){
    check(JSON.stringify(before)===JSON.stringify(data),'Conflicting observations',409);
    return json({status:'unchanged'});
  }
  const saved=await bucket.put(key,raw,{onlyIf:prior?{etagMatches:prior.etag}:{etagDoesNotMatch:'*'}});
  check(saved,'Refresh worker status',409);
  return json({status:'saved'},201);
}

async function saveReview(request,bucket){
  const origin=request.headers.get('Origin');
  check(!origin||origin===new URL(request.url).origin,'Origin mismatch',403);
  check(request.headers.get('X-ComTax-Write')==='journal-v1'&&request.headers.get('Content-Type')==='application/json','Use the journal publisher',415);
  check(Number(request.headers.get('Content-Length')||0)<2048,'Review too large',413);
  const raw=await request.text();
  check(enc.encode(raw).length<2048,'Review too large',413);
  let r;
  try{r=JSON.parse(raw)}catch{throw new Invalid('Review is invalid',400)}
  const measures=['expected','attempts','completed','missing','required','pending','rejected','differences'];
  fields(r,['schema','runtime','plan','lane','wave','model','root','report','finished',...measures]);
  check(r.schema==='comtax.review/1'&&['study','pilot'].includes(r.lane)&&atom(r.wave)&&atom(r.model)&&reviewGroups.has(r.wave+'/'+r.model));
  check(hex(r.report)&&hex(r.root)&&measures.every(k=>integer(r[k]))&&r.attempts>0&&r.required<=r.attempts&&r.pending<=r.required
     &&r.rejected<=r.attempts&&r.completed+r.missing<=r.expected&&r.completed<=r.attempts);
  check(r.finished===(r.expected===r.completed&&!r.missing&&r.required>0&&!r.pending&&!r.rejected&&!r.differences),'Review flags disagree');
  const id=[r.lane,r.wave,r.model].join('/'),key=root+'reviews/'+id,prior=await bucket.get(key);
  check(await inspectReview(r,await summaries(bucket,'index')),'Results or worker changed. Review the current journals.',409);
  if(prior){
    const old=await prior.json();
    if(old.report===r.report&&old.root===r.root&&old.runtime===r.runtime)return json({id,status:'unchanged'});
  }
  const stamp=new Date().toISOString(),summary=JSON.stringify({...r,stamp});
  check(enc.encode(summary).length<970,'Review metadata too large',413);
  const updated=await bucket.put(key,summary,{onlyIf:prior?{etagMatches:prior.etag}:{etagDoesNotMatch:'*'},customMetadata:{summary}});
  check(updated,'Concurrent review. Refresh and replay.',409);
  return json({id,status:'saved'},201);
}

async function handle(request,env) {
  const url=new URL(request.url);
  const path=url.pathname;
  if(request.method==='GET'&&has(STATIC,path)){
    const [mime,content]=STATIC[path];
    return new Response(content,{headers:{...headers,'Content-Type':mime+'; charset=utf-8'}});
  }
  if(!path.startsWith('/api/'))return json({error:'Missing page'},404);
  const bucket=env.BUCKET;
  if(!bucket)return json({error:'Storage unavailable'},503);
  if(path==='/api/dialogue')return dialogue(request,url,bucket);
  if(path==='/api/coverage')return request.method==='PUT'?saveCoverage(request,bucket):json({error:'Unsupported method'},405);
  if(path==='/api/workers')return request.method==='PUT'?saveWorkers(request,bucket):json({error:'Unsupported method'},405);
  if(path==='/api/reviews')return request.method==='PUT'?saveReview(request,bucket):json({error:'Unsupported method'},405);
  if(path==='/api/evidence')return request.method==='PUT'?ingest(request,bucket):json({error:'Unsupported method'},405);
  if(request.method!=='GET')return json({error:'Unsupported method'},405);
  if(path==='/api/status'){
    const [all,reviews,latest,audit]=await Promise.all([summaries(bucket,'index'),summaries(bucket,'reviews'),bucket.get(root+'last-workers'),bucket.get(root+'coverage')]);
    for(const r of Object.values(reviews))r.current=await inspectReview(r,all);
    return json({plan:DATA.plan,all,reviews,workers:latest?await latest.json():null,coverage:audit?await audit.json():null});
  }
  if(path==='/api/cell'||path==='/api/trace'){
    const lane=url.searchParams.get('lane'),cell=url.searchParams.get('cell');
    check(validName(lane,cell),'Unknown study cell',404);
    const current=await bucket.get(root+'index/'+lane+'/'+cell);
    if(!current)return json({rows:[]},path==='/api/trace'?404:200);
    const d=await current.json();
    if(path==='/api/cell')return json({stamp:d.stamp,rows:lane==='archive'?d.rows:d.rows.map(({eventHash,scoreViews,batch,offset,...r})=>r)});
    const attempt=+url.searchParams.get('attempt'),run=url.searchParams.get('run');
    const record=d.rows.find(r=>r.run===run&&r.attempt===attempt);
    check(record,'No such receipt',404);
    const data=await bucket.get(root+'body/'+record.batch);
    check(data,'Missing referenced record',503);
    const raw=await data.text();
    check(await sha(raw)===record.batch,'Record drift',503);
    const result=JSON.parse(raw).rows[record.offset];
    check(result.head===record.head,'Index drift',503);
    return json(result);
  }
  return json({error:'Missing endpoint'},404);
}
export default {async fetch(request,env){
  try{return await handle(request,env)}catch(e){
    if(e instanceof Invalid)return json({error:e.message},e.code);
    return json({error:'Storage or validation error'},500);
  }
}};
