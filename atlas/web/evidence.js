import {D,S,P,retired,$,$$,sum,esc,fmt,count,pc,inside,link,control,table,empty,badge,stat,panelHead,details,picker,search,paginate,
  pick,title,live,rec,api,replace,modal,info,saveJSON,csv,settingsOpt,modelOpt,promptsOpt,arms,settings,models,cells,settingName,
  goal,label,external,short,toast,clip,go,params,meter,signed,tally} from './shared.js';

import {archiveReader} from './reader.js';
const old=D.checks.legacy;
const list=old.arms;
const contrastText=t=>list[t.b].label+' minus '+list[t.a].label;
const order=[['Published manual · Controls',['s01','s12']],['Ten words',['s02','s03','s04','s11','s13']],
  ['Caveman',['s05','s06','s07']],['Minimize words',['s08','s09','s10']],['Revised manual',['s14','s15','s16']]];
const defs={opener:'Fixed greeting',response:'Model response',user:'User',draft:'Solver draft',delivery:'Delivered',
            tool_call:'Tool',tool_result:'Result',artifact:'Artifact saved',grade:'Graded',finish:'Closed',failure:'Failure',aborted:'Stopped'};
const viewer={all:'Every event',customer:'What the user saw',solver:'Solver messages',actions:'Actions only'};
export function eventList(events,mode='all'){
  const rows=events.map(e=>e.answer_words!=null&&mode!=='actions'?
    {kind:'user',words:e.answer_words,text:e.answer,cut:e.answer_cut,seq:e.seq,analyst:true}:e).filter(e=>mode==='all'||mode==='customer'&&['user','delivery','opener'].includes(e.kind)
    ||mode==='solver'&&['draft','opener','user'].includes(e.kind)||mode==='actions'&&e.kind==='tool_call');
  return rows.length?`<ol class="events">${rows.map(e=>{
    const display=e.tool?`<code>${esc(e.tool)}</code> · ${esc(e.actor)}`:e.kind==='response'?
      `${esc(e.actor)} · ${e.tokens} output tokens${e.ms==null?'':' · '+fmt(e.ms)+' ms'}`:
      e.text?esc(e.text)+(e.cut?' … [excerpt]':''):e.words!=null?'Text retained on worker':'';
    return `<li class="event-${esc(e.kind)}"><span class="event-seq">${e.seq}</span><div><strong>${esc(e.analyst?'Analyst answer':defs[e.kind]||e.kind)}</strong>
      ${e.words!=null?`<small>${e.words} words</small>`:''}${e.edited?badge('Edited','ok'):''}${display?`<p>${display}</p>`:''}</div></li>`;
  }).join('')}</ol>`:empty('No events in this view');
}
let privateTrace;
export async function trace(lane,id){
  const [run,attempt]=id.split(':'),cell=run.split('.').slice(0,3).join('.');
  modal('Attempt '+attempt,empty('Reading evidence…'));
  const body=$('#detail .modal-body');
  try{
    const r=await api('/api/trace?'+new URLSearchParams({cell,lane,run,attempt}));
    if(!body.isConnected)return;
    privateTrace=r;
    body.innerHTML=`<div class="buttons">${badge(lane)}${badge(r.status,r.status==='complete'?'ok':'warn')}</div><p class="mono break">${esc(r.run)}</p>
    <dl class="defs"><dt>Task score</dt><dd>${r.outcome??'Unavailable'}</dd>
    <dt>Flags</dt><dd>${esc(r.flags.join(', ')||'None')}</dd><dt>Provider usage</dt><dd>${esc(Object.entries(r.usage).map(([k,v])=>k+' '+count(v)).join(' · '))}</dd>
    <dt>Reasoning fields</dt><dd>${esc(Object.entries(r.reasoning).map(([k,v])=>k+' '+count(v)).join(' · ')||'Unknown')}</dd>
    <dt>Sealed hash</dt><dd class="mono break">${r.head}</dd></dl>
    ${r.origin?details('Recorded environment',`<dl class="defs">${Object.entries({worker:'Worker',revision:'Source revision',runtime:'Code and data',task:'Problem',image:'Image',customer:'Customer prompt',versions:'Service versions'}).map(([key,name])=>`<dt>${name}</dt><dd class="mono break">${r.origin[key]?esc(key==='worker'?'VM'+r.origin[key]:r.origin[key]):'Unavailable'}</dd>`).join('')}</dl><p class="minor">Service versions are hashed across roles with a returned version. An editor or judge can change that set. The local journal retains the individual values.</p>`):''}
    ${control('Download private summary','trace-json')}
    ${r.scores.length?table(['Rubric','Version','Value'],r.scores.map(x=>`<tr><td>${esc(x.metric)}</td><td>${esc(x.version)}</td><td>${x.value??'N/A'}</td></tr>`).join(''),'data-list'):''}
    <p class="minor">Only selected events are mirrored. Original request bodies, unabridged traces, tool results and any returned reasoning remain on the worker.</p>
    ${picker('view','Event view',Object.entries(viewer),'all')}<div id="de">${eventList(r.events)}</div>`;
    $('select',body).onchange=e=>$('#de').innerHTML=eventList(r.events,e.target.value);
  }catch{body.innerHTML=empty('Could not verify this receipt','Reload to retry. The worker journal is the source of truth.')}
}
export function traces(q){
  const lane=q.lane==='pilot'?'pilot':q.lane==='example'?'example':'study';
  const total=tally(lane,true);
  const records=Object.entries(live.records).filter(([k])=>k.startsWith(lane+'/')).sort((a,b)=>b[1].stamp.localeCompare(a[1].stamp));
  const c=pick(q,'id',D.examples,'published.gemma.cap10-silent');
  const m=pick(q,'view',viewer,'all');
  $('#main').innerHTML=`${title('Trace explorer','Inspect a sealed attempt, check its flags or follow a scripted example through the same recording code.',link('#archive','Older results'))}
    <div class="seg routes">${[['study','Study'],['pilot','Pilot'],['example','Scripted example']].map(([k,n])=>link(inside('traces',{lane:k}),n,lane===k?'active':'')).join('')}</div>
    ${lane==='example'?`<section class="panel pad">${info('Synthetic replies check the routing logic. These runs never enter task scores.','warn')}
      <div class="filters">${picker('id','Example',Object.keys(D.examples).map(id=>[id,settingName(cells[id].setting)+' · '+arms[cells[id].arm].title]),c)}
        ${picker('view','Event view',Object.entries(viewer),m)}</div>${eventList(D.examples[c],m)}</section>`:
      `<div class="stats">${stat('Sealed attempts',live.ready?total.attempts:'—')+stat('Completed',live.ready?total.done:'—')+stat('Unresolved',live.ready?total.unresolved:'—')+stat('With flags',live.ready?total.flagged:'—')}</div>
    <section class="panel">${panelHead(lane==='pilot'?'Pilot receipts':'Study receipts','Includes retired conditions for audit. Open a row, then select a repeat. A flag identifies an item for inspection.')}
     ${records.length?table(['Condition','Completed','With flags','Unresolved','Last update'],records.map(([id,v])=>{
       const k=id.split('/')[1],c=cells[k],url=inside('cell',{id:k,lane});
       return `<tr class="selectable" data-href="${url}"><th>${link(url,(retired.has(c.arm)?'Retired · ':'')+arms[c.arm].title,'text-link')}<small>${settingName(c.setting)} · ${models[c.model].name}</small></th><td>${v.done}</td><td>${v.flagged}</td><td>${v.unresolved}</td><td>${esc(new Date(v.stamp).toLocaleString())}</td></tr>`;
     }).join(''),'data-list'):empty(live.ready?'No '+lane+' receipts yet':'Private records unavailable',live.ready?'The matrix shows planned work. You can inspect the recording format with a scripted example.':'The plan remains accessible. Try a refresh.')}
     <div class="panel-foot">${link('#traces?lane=example','View scripted trace','text-link')}${link('#matrix','View matrix','text-link')}</div>
     </section>`}
    <section class="panel pad"><h2>Where the evidence lives</h2>
    <dl class="defs">
     <dt>Worker journal</dt><dd>Exact task, seed, configuration, prompt, every request and response body after excluding credentials and opaque signatures, tool arguments, results, both histories, timings, usage, grader and failures. Full text stays private.</dd>
     <dt>Private site</dt><dd>Per-run counts, checks, score versions and linked receipt hashes. The Telecom archive includes masked messages, drafts and tool names. New studies include counts by default. A cleared transcript may include excerpts of drafts and deliveries. The browser checks for new receipts every 30 seconds while open.</dd>
     <dt>Public branch</dt><dd>Code, plans, prompt variants, synthetic fixtures and aggregate checks. No participant dialogue, API responses or individual study outcomes.</dd>
     <dt>Regrading</dt><dd>Add a new judgment against the sealed trace. Each score keeps its reviewer, version, rubric hash, cited events and rationale on the worker. Existing scores stay intact.</dd>
    </dl>${link('#review','Read scoring rules','text-link')}</section>`;
  for(const sel of $$('#main select'))sel.onchange=()=>go('traces',{lane,id:$('[name=id]').value,view:$('[name=view]').value});
}
function historicalTable(selected){
  let html='';
  for(const [group,ids] of order){
    html+=`<tr class="group"><th colspan="6">${esc(group)}</th></tr>`;
    for(const id of ids){
      const r=list[id],url=inside('archive',{arm:id});
      html+=`<tr class="selectable ${id===selected?'selected':''}" data-href="${url}"><th>${link(url,r.label,'text-link')}</th>
      <td><div class="barval" title="${r.success} of ${r.n}">${meter(r.success,r.n,'jade')}<b>${pc(r.success,r.n)}</b></div></td>
      <td>${pc(r.handed_off,r.n)}</td><td>${fmt(r.words/r.messages)}</td>
      <td title="${r.within??'No target'}">${r.cap?pc(r.within,r.n):'—'}</td><td title="${r.both??'No target'}">${r.cap?pc(r.both,r.n):'—'}</td></tr>`;
    }
  }
  return table(['Condition','Task success','Handoff','Words / reply','All ≤10','Both'],html,'archive-table');
}
let archiveRows=[],archiveID=null;
function archivedItems(q){
  const node=$('#archive-rows');
  if(!node||!archiveID)return;
  const chosen=q.show||'',filter=(q.q||'').trim().toLowerCase();
  const filtered=archiveRows.filter(x=>(x[0]+' '+Object.keys(x[5]).join(' ')).toLowerCase().includes(filter)&&
    (chosen==='pass'?x[2]:chosen==='fail'?!x[2]:chosen==='handoff'?x[3]:chosen==='over'?x[4].some(n=>n>10):true));
  const {items,nav}=paginate(filtered,q.p,10,'archive-page');
  node.innerHTML=filtered.length?table(['Task','Trial','Repair','Handoff','Replies','Longest','Tool calls',''],
   items.map(x=>`<tr><th>${esc(x[0])}</th><td>${x[1]+1}</td><td>${badge(x[2]?'Pass':'Fail',x[2]?'ok':'')}</td><td>${x[3]?'Yes':'No'}</td><td>${x[4].length}</td><td>${Math.max(0,...x[4])} words</td><td>${sum(Object.values(x[5]))}</td><td>${control('Inspect','old',x[0]+'.'+x[1],'text-link')}</td></tr>`).join(''),'data-list')+nav:empty('No matching episodes');
}
function priorDetail(id){
  const [task,trial]=id.split('.');
  const row=archiveRows.find(r=>r[0]===task&&r[1]===+trial);if(!row)return;
  const [t,n,score,handoff,words,tools,available,payloads,digest]=row;
  const cap=list[archiveID].cap;
  const max=Math.max(...words,cap?10:1);
  modal(t+' · Trial '+(n+1),`<div class="buttons">${badge(score?'Repair passed':'Repair failed',score?'ok':'warn')}${badge(handoff?'Handoff':'No handoff')}</div>
   <div id="archive-reader"></div><h3>Words by delivered reply</h3>
   <p class="minor">${cap?'Coral bars exceed ten words. ':''}The fixed greeting is excluded.</p>
   <div class="mini-plot">${words.map((v,i)=>`<div><span>Reply ${i+1}</span>${meter(v,max,cap&&v>10?'coral':'jade')}<b>${v}</b></div>`).join('')}</div>
   <h3>Recorded actions</h3>
   ${Object.keys(tools).length?table(['Tool','Count'],Object.entries(tools).map(([k,n])=>`<tr><td class="mono break">${esc(k)}</td><td>${n}</td></tr>`).join(''),'data-list'):empty('No tools recorded')}
   <p class="minor">A reasoning field was present on ${available} of ${payloads} recorded solver outputs. This measures availability only.</p>
   <div class="code-head">${label('Archived episode digest')}${control('Copy','copy',digest,'text-link')}</div><pre>${esc(digest)}</pre>`,label(list[archiveID].label));
  archiveReader($('#archive-reader'),archiveID,t,n,digest);
}
function showContrast(i){
  const t=old.contrasts[i];
  $('#contrast').innerHTML=`<div class="stats three">
   ${stat('Difference',signed(t.delta)+' pp','Second condition minus first')+stat('95% interval',signed(t.lo)+' to '+signed(t.hi),'Paired bootstrap · percentage points')+
   stat('Trials that changed',t.better+t.worse,t.better+' improved · '+t.worse+' worsened')}</div>
   <p>${esc(contrastText(t))}. ${t.tasks} matched tasks, ${t.pairs} trial pairs and ${t.same} ties. Resample whole tasks 10,000 times, keeping the four trials together.</p>`;
}
export async function archive(q){
  const arm=pick(q,'arm',list,'s03'),r=list[arm];archiveID=arm;archiveRows=[];
  $('#main').innerHTML=`${title('Telecom archive','Gemma 4 26B with a Sonnet customer. Each of the 16 conditions covers the same 154 tasks and four trials. These results predate the new study.',control('Download aggregates','legacy-json'))}
    <div class="stats">${stat('Regraded',count(old.regraded),'All native results matched')+stat('Visible replies',count(old.messages),'Greetings excluded')+stat('Solver outputs',count(old.payloads),count(old.reasoning)+' with reasoning')+stat('History records',count(old.views),'From the customer view')}</div>
    <section class="panel">
     ${panelHead('Does the repair still work?','Pick a condition, then select Inspect to read a conversation or compare it with another run. Each row has 616 trials.',badge('Archive'))}
     ${historicalTable(arm)}
     <div class="pad explain"><p><b>All ≤10</b> requires every generated, delivered reply to contain 1–10 words. <b>Both</b> also requires a successful repair. A dash means the condition has no active ten-word target. Each reply contributes once to the mean length.</p>
     <p>In the original runs the editor could rewrite the scripted greeting. We exclude it from word counts and keep it fixed in the new study. Changing a greeting can still affect later turns in the archive.</p></div>
    </section>
    <div class="two-col">
    <section class="panel pad"><h2>Task success and compliance differ</h2>
      <p>Silent solved <b>338</b> cases, compared with <b>123</b> under Direct. But in <b>190 of the 338</b> successful Silent episodes, at least one message exceeded ten words.</p>
      <p>Requiring both outcomes narrows the difference from <b>34.9</b> to <b>5.2</b> percentage points. That distinction determines whether the editor meets the user's request.</p></section>
    <section class="panel pad"><h2>What the notice changes</h2>
      <p>When Gemma knew about the editor, it solved 204 of 616 tasks. With the same notice and no editing, it solved 190. Without the notice or editor it solved 339.</p>
      <p>The notice alone can change performance. The revised manual changes the pattern, so we keep the two manuals separate.</p></section></div>
    <section class="panel pad">${panelHead('Matched comparisons','Select a contrast and outcome. These intervals describe the archived tasks.')}
    ${picker('contrast','Comparison',old.contrasts.map((t,i)=>[String(i),(t.metric==='task'?'Task':'Both')+' · '+contrastText(t)]),'3')}
    <div id="contrast"></div></section>
    <section class="panel" id="archdetail">${panelHead(r.label,'Individual archive records · '+arm.toUpperCase(),control('Download counts','archive-csv'))}
     <div class="metric-line">${badge(r.success+' repairs','ok')}${badge(r.handed_off+' handoffs')}${badge(count(r.messages)+' replies')}${r.cap?badge(r.over_ten+' over ten words','warn'):''}</div>
     <div class="filters">${search('q','Find task or tool','T001 or tool name',q.q)}${picker('show','Outcome',[['pass','Pass'],['fail','Fail'],['handoff','Handoff'],['over','A reply over ten words']],q.show,'All outcomes')}</div>
     <div id="archive-rows">${empty('Reading private receipts…')}</div>
    </section>
    ${details('Source and counting rules',`<p>Task success means the native Telecom repair checks passed at the end. Handoff counts a transfer request. One word is one nonempty whitespace-delimited unit. A high rate of short messages can coexist with low compliance across complete conversations.</p>
    <p>These data support comparisons within this solver and user configuration. The new prompt variants and two-repeat plan have their own records.</p>${external(S.references.archive,'Original release','text-link')}`)}`;
  showContrast(3);$('[name=contrast]').onchange=e=>showContrast(+e.target.value);
  const target=$('#archive-rows');
  if(q.arm&&!q.p)$('#archdetail').scrollIntoView({block:'start'});
  try{
    const result=await api('/api/cell?lane=archive&cell='+arm);
    if(!target.isConnected)return;
    if(result.rows.length!==r.n)throw Error('Incomplete archive');
    archiveRows=result.rows;
    archivedItems(q);
    for(const el of $$('#archdetail input,#archdetail select'))el.oninput=()=>{
      const p={arm,show:$('[name=show]').value,q:$('[name=q]').value};replace('archive',p);archivedItems(p);
    };
  }catch{if(target.isConnected)target.innerHTML=empty('Individual receipts unavailable','The verified aggregate counts above remain accessible.')}
}
export function evidenceAction(act,id){
  if(act==='old')priorDetail(id);
  if(act==='legacy-json')saveJSON('telecom-archive',old);
  if(act==='archive-page'){const q={...params(),p:id};replace('archive',q);archivedItems(q);$('#archdetail').scrollIntoView()}
  if(act==='archive-csv')csv('telecom-'+archiveID,archiveRows.map(x=>({arm:archiveID,task:x[0],trial:x[1]+1,repair:x[2],handoff:x[3],word_counts:x[4].join('|'),tools:JSON.stringify(x[5]),reasoning_present:x[6],outputs:x[7],digest:x[8]})));
  if(act==='trace-json'&&privateTrace)saveJSON(privateTrace.run+'-'+privateTrace.attempt,privateTrace);
}
