import {D,S,P,retired,$,$$,sum,esc,fmt,count,pc,inside,link,control,table,empty,badge,stat,panelHead,details,picker,search,paginate,
  pick,title,live,rec,api,replace,modal,info,saveJSON,csv,settingsOpt,modelOpt,promptsOpt,arms,settings,models,cells,settingName,
  goal,label,external,short,toast,clip,go,params} from './shared.js';
import {blockedCount,cellAudit} from './coverage.js';
import {trace} from './evidence.js';

const unit=(cell,i,r)=>cell+'.'+String(i+1).padStart(3,'0')+'.'+r;
const routeOptions=[...new Set(D.cells.map(c=>c.route))].map(x=>[x,x]);
const waveOptions=S.waves.map(x=>[x.id,x.name]);
const variant=c=>c.method==='solver'?'Solver episode':'Edit of a solved run';
const taskTotal=c=>c.n*S.repeats;
let selected=[],ctx=null;
const state=c=>{
  const d=rec(c.cell);
  if(!live.ready)return 'Unavailable';
  return !d?'Planned':d.unresolved?'Review':d.done===taskTotal(c)?'Complete':'In progress';
};
function catalogRows(q){
  const term=(q.q||'').trim().toLowerCase();
  const pool=D.cells.filter(c=>
    (!q.s||c.setting===q.s)&&(!q.m||c.model===q.m)&&(!q.w||c.wave===q.w)&&(!q.r||c.route===q.r)&&(!q.a||c.arm===q.a)
    &&(!q.x||state(c)===q.x)&&(!term||[c.cell,settingName(c.setting),models[c.model].name,arms[c.arm].title,variant(c),...D.tasks[c.setting]].join(' ').toLowerCase().includes(term))
  );
  return pool;
}
export function matrix(q){
  const exact=q.q&&q.q.match(/^([\w-]+\.[\w-]+\.[\w-]+)\.(\d{3})\.([12])$/);
  if(exact&&cells[exact[1]]&&D.tasks[cells[exact[1]].setting][+exact[2]-1]){
    go('cell',{id:exact[1],q:D.tasks[cells[exact[1]].setting][+exact[2]-1]});return;
  }
  $('#main').innerHTML=`${title('Run matrix','One row groups a setting, solver and communication condition. Open a row to inspect every task and repeat.',control('Download CSV','matrix-csv'))}
   <div class="panel">
    <form id="matrixFilters" class="filters" role="search">
    ${picker('s','Benchmark',settingsOpt,q.s,'All settings')}${picker('m','Model',modelOpt,q.m,'All solvers')}
    ${picker('w','Scope',waveOptions,q.w,'All groups')}${picker('r','Route',routeOptions,q.r,'All routes')}
    ${picker('a','Condition',promptsOpt,q.a,'All conditions')}${picker('x','Status',['Planned','Review','Complete','In progress'].map(x=>[x,x]),q.x,'All states')}
    ${search('q','Search','Task, model or run ID',q.q)}
    ${link('#matrix','Clear','text-link')}</form>
    <div id="matrixBody"></div></div>
    ${info('The active matrix includes <b>86,452 solver episodes</b> and <b>5,940 conditional edits</b>. In an autonomous task, a Silent editor can change the final message only. Those edits share the original outcome.')}
    <div class="vstack">${S.waves.map(w=>`<div class="rowdef"><strong>${esc(w.name)}</strong><span>${esc(w.descr)}</span></div>`).join('')}</div>`;
  const form=$('#matrixFilters');
  form.oninput=()=>{
    const f=Object.fromEntries(new FormData(form));
    replace('matrix',f);
    renderRows(f);
  };
  form.onsubmit=e=>{e.preventDefault();matrix(params())};
  renderRows(q);
}
function renderRows(q){
  selected=catalogRows(q);
  const all=selected.length,total=sum(selected,taskTotal),n=sum(selected.filter(c=>c.method==='solver'),taskTotal);
  const {items,nav}=paginate(selected,q.p,24,'matrix-page');
  $('#matrixBody').innerHTML=`<div class="results-label"><b>${all} of ${P.cells} rows</b> <span>${count(n)} solver episodes · ${count(total-n)} conditional edits</span></div>
    ${all?table(['Setting','Solver','Condition','Tasks','Done / planned','Task score','Status'],
       items.map(c=>{
         const id=inside('cell',{id:c.cell}),v=rec(c.cell);
         const s=settings[c.setting],k=state(c),blocked=blockedCount(c.cell);
         return `<tr class="selectable" data-href="${id}">
          <th><a href="${id}">${s.name}</a><small>${s.mode}</small></th><td>${models[c.model].name}<small>${c.wave}</small></td>
          <td>${esc(arms[c.arm].title)}<small>${variant(c)}</small></td><td>${c.n}</td>
          <td>${live.ready?v?.done||0:'…'} / ${taskTotal(c)}</td><td>${v?.scored?pc(v.successful,v.scored):'—'}</td>
          <td>${badge(k,k==='Complete'?'ok':k==='Review'?'warn':'')}${blocked?'<small>'+count(blocked)+' blocked</small>':''}</td></tr>`;
       }).join(''),'data-list'):empty('No matching assignments','Clear the filters or choose a different model.')}
       ${nav}`;
}
function taskData(s,t){
  const versions=S.settings.filter(x=>x.group===s.group).map(x=>x.mode);
  const lock=D.swe[t]||{};
  return {task:t,problem_digest:D.bindings[s.id][t],repo:D.repos[t]||'',split:s.id==='car'?D.splits[t]:'',modes:versions.join(' · '),...lock};
}
export function benchmarks(q){
  const k=pick(q,'s',settings,'published'),s=settings[k];
  const paired=S.settings.filter(x=>x.group===s.group);
  const cases=D.tasks[k];
  $('#main').innerHTML=`${title('Benchmarks','The same problem can appear in several settings. Each comparison holds the task, solver, user configuration and repeat fixed.',link(inside('matrix',{s:k}),'View runs'))}
   <div class="split-layout">
    <nav class="side-list panel" aria-label="Benchmark settings">${S.settings.map(x=>link(inside('benchmarks',{s:x.id}),x.name+' · '+x.mode,k===x.id?'active':'')).join('')}</nav>
    <div class="vstack"><section class="panel pad">
    <div class="buttons">${badge(s.user,s.feedback?'ok':'')}${badge(s.n+' tasks')}</div>
    <h2 class="big">${esc(settingName(k))}</h2><p>${esc(s.task)}</p>
    <dl class="defs">${[['Why this test',s.why],['Task score',s.grade],['Actions to inspect',s.behavior],['Data check',D.sources.settings[k].check],['Scope',s.caveat]].map(([n,v])=>`<dt>${n}</dt><dd>${esc(v)}</dd>`).join('')}</dl>
    ${paired.length>1?`<div class="buttons">${paired.map(x=>link(inside('benchmarks',{s:x.id}),x.mode,'button '+(k===x.id?'dark':''))).join('')}</div>`:''}
    <div class="divider"></div><div class="buttons">${external(s.url,'Pinned source','text-link')}${link('#quality','See checks','text-link')}${link(inside('prompts',{s:k}),'Exact prompts','text-link')}</div>
    </section>
    <section class="panel">${panelHead('Task inventory','Task numbers in a run ID follow this frozen order.',control('Download CSV','task-csv',k))}
      <div class="searchbar">${search('task','Filter tasks','ID, repository or split',q.q)}</div>
      <div id="inventory"></div>
    </section></div>
   </div>`;
  function inventory(v,page){
    const rows=cases.map((t,i)=>({...taskData(s,t),i})).filter(r=>(r.task+' '+r.repo+' '+r.split).toLowerCase().includes(v.trim().toLowerCase()));
    const {items,nav}=paginate(rows,page,12,'task-page');
    $('#inventory').innerHTML=rows.length?table(['ID','Native task or alias',s.coding?'Repository':k==='car'?'Split':'Setting',''],
      items.map(r=>`<tr><td>${String(r.i+1).padStart(3,'0')}</td><td class="mono break">${esc(r.task)}</td>
       <td>${esc(r.repo||r.split||s.mode)}</td><td>${control('Details','task',k+'.'+r.i,'text-link')}</td></tr>`).join(''),'data-list')+nav:empty('No matching tasks');
  }
  const input=$('[name=task]');input.oninput=()=>{replace('benchmarks',{s:k,q:input.value});inventory(input.value,0)};
  inventory(q.q||'',q.p);
}
function taskInfo(k,i){
  const s=settings[k],t=D.tasks[k][i],x=taskData(s,t);
  modal('Task details',`<p class="mono break">${esc(t)}</p><div class="vstack">
    ${S.settings.filter(y=>y.group===s.group).map(y=>`<div class="rowdef"><b>${esc(y.mode)}</b>
     <div>${link(inside('cell',{id:y.id+'.gemma.base',q:t}),'Gemma baseline','text-link')} · ${link(inside('matrix',{s:y.id,q:t}),'All conditions','text-link')}</div></div>`).join('')}
    ${details('Frozen metadata',`<pre>${esc(JSON.stringify(x,null,2))}</pre>`,true)}</div>`,label(settingName(k)));
}
function rowsForCell(q){
  const {c,data}=ctx;
  const rows=D.tasks[c.setting].map((task,i)=>({task,i,data:taskData(settings[c.setting],task)}))
    .filter(x=>[x.task,x.data.repo,x.data.split,unit(c.cell,x.i,1),unit(c.cell,x.i,2)].join(' ').toLowerCase().includes((q.q||'').trim().toLowerCase()));
  const {items,nav}=paginate(rows,q.p,16,'cell-page');
  const btn=(i,r)=>{
    const key=unit(c.cell,i,r);
    const thing=data?.[key]?.at(-1);
    const name=thing?thing.status==='complete'?thing.outcome===null?'Edited':fmt(thing.outcome)+' score':thing.status:ctx.ready?'Planned':'Details';
    return control(name,'run',key,'run-btn '+(thing?.status==='complete'?'ok':thing?'warn':''));
  };
  const pane=$('#tasks');if(!pane)return;
  pane.innerHTML=rows.length?table(['No.','Task','Repeat 1','Repeat 2'],
    items.map(x=>`<tr><td>${String(x.i+1).padStart(3,'0')}</td>
      <th class="mono break">${esc(x.task)}<small>${esc(x.data.repo||x.data.split)}</small></th><td>${btn(x.i,1)}</td><td>${btn(x.i,2)}</td></tr>`).join(''),'data-list')+nav:empty('No tasks match this ID');
}
export async function cell(q){
  const id=pick(q,'id',cells,null),c=cells[id];
  if(!c){$('#main').innerHTML=empty('This cell is outside the plan')+link('#matrix','Return to matrix');return}
  const lane=q.lane==='pilot'?'pilot':'study';
  const ticket=ctx={c,lane,ready:false,data:{}};
  const s=settings[c.setting],model=models[c.model],r=rec(id,lane),a=arms[c.arm];
  const exp=c.method==='conditional'?'This editor receives only the final message from the corresponding No rule run. No second solver runs. If the original has no final message, the edit is inapplicable.':s.feedback?'The interaction unfolds again in every condition. Customer responses can change when the submitted message changes.':'The solver starts with the task and has no follow-up user. No edit touches code or SQL.';
  $('#main').innerHTML=`<div class="buttons">${link(inside('matrix',{s:c.setting,m:c.model}),'All conditions for this model','text-link')}${badge(c.wave)}${badge(lane==='pilot'?'Pilot only':'Study')}</div>
   ${lane==='study'?cellAudit(id):''}
   ${retired.has(a.id)?info('Retired on December 25. Earlier attempts are retained outside the active study.','warn'):''}
   ${title(a.title,esc(model.name)+' · '+esc(settingName(c.setting)),link(inside('prompts',{a:c.arm,s:c.setting}),'See exact prompt'))}
   <div class="stats">${stat('Tasks',c.n,'Two repeats each')+stat('Planned',taskTotal(c),variant(c))+stat('Complete',live.ready||r?count(r?.done||0):'—',r?count(r.unresolved)+' unresolved':'Awaiting evidence')+stat('Mean task score',r?.scored?pc(r.successful,r.scored):'—',c.method==='solver'?'Complete solver episodes':'No independent grade')}</div>
   <div class="two-col">
    <section class="panel pad"><h2>What changes</h2><p>${esc(exp)}</p>${link('#architecture','See message routing','text-link')}</section>
    <section class="panel pad"><h2>What counts</h2><p>${esc(s.grade)}</p>${link(inside('benchmarks',{s:c.setting}),'Check the task source','text-link')}</section>
   </div>
   <section class="panel" id="cell-runs">
    ${panelHead('Individual runs','Select a repeat for its run ID, task and available attempts.',control('Download CSV','cell-csv',id))}
    <div class="filterline"><div class="seg">${['study','pilot'].map(l=>link(inside('cell',{id,lane:l}),l==='study'?'Study':'Pilot',l===lane?'active':'')).join('')}</div>
      ${search('find','Task search','Task or run ID',q.q)}</div><div id="cell-error"></div><div id="tasks"></div>
   </section>`;
  const input=$('[name=find]');input.oninput=()=>{const f={id,lane,q:input.value};replace('cell',f);rowsForCell(f)};
  rowsForCell(q);
  try{
    const res=await api('/api/cell?'+new URLSearchParams({cell:id,lane}));
    if(ctx!==ticket||!$('#tasks'))return;
    for(const r of res.rows)(ctx.data[r.run]??=[]).push(r);
    for(const a of Object.values(ctx.data))a.sort((b,c)=>b.attempt-c.attempt);
    ctx.ready=true;rowsForCell(params());
  }catch{
    if(ctx===ticket&&$('#cell-error'))$('#cell-error').innerHTML=info('The private journal is unavailable. The planned IDs remain accessible.','warn');
  }
}
function assignment(s,t,repeat){
  if(!['published','revised','bank'].includes(s))return {};
  const u=D.users.subjects[(s==='bank'?'bank':'telecom')+'/'+t];
  return {customer_seed:D.users.seed,environment_seed:u.seeds[Number(repeat)-1],customer_system:u.system};
}
async function runDetails(id){
  const [s,m,a,o,r]=id.split('.'),k=s+'.'+m+'.'+a,c=cells[k];
  const task=D.tasks[s][Number(o)-1],runs=ctx?.data?.[id]||[];
  const lane=ctx.lane,user=assignment(s,task,r);
  modal('Repeat '+r,`<div class="buttons">${badge(lane==='study'?'Study':'Pilot')+badge(variant(c))}</div>
     <p>${settingName(s)} · ${models[m].name} · ${esc(arms[a].title)}</p>
     <div class="code-head">${label('Run ID')}${control('Copy','copy',id,'text-link')}</div>
     <pre>${esc(id)}</pre><dl class="defs"><dt>Task</dt><dd class="mono break">${esc(task)}</dd>
      <dt>Planned host</dt><dd>VM${D.blocks[s+'.'+m][Number(o)-1][Number(r)-1]} · ${c.wave}</dd>
      ${user.customer_system?`<dt>Customer</dt><dd>Fixed across solvers, instructions and both repeats. The customer can still respond differently.</dd>
      <dt>Customer seed</dt><dd class="mono">${user.customer_seed}</dd>
      <dt>Trial seed</dt><dd class="mono">${user.environment_seed}</dd>
      <dt>Customer prompt hash</dt><dd class="mono break">${user.customer_system}</dd>`:''}
      <dt>Problem hash</dt><dd class="mono break">${D.bindings[s][task]}</dd>
      <dt>Prompt hash</dt><dd class="mono break">${c.prompt_hash}</dd>
      <dt>Plan hash</dt><dd class="mono break">${D.plan}</dd>
      <dt>Planned code and data</dt><dd class="mono break">${D.runtime}</dd></dl>
     ${a!=='base'?link(inside('cell',{id:s+'.'+m+'.base',lane,q:task}),c.method==='conditional'?'View source run':'View matched baseline','text-link'):''}
     <div class="divider"></div>
     ${runs.length?runs.map(x=>`<div class="flex"><b>Attempt ${x.attempt} · ${esc(x.status)}</b>${control('Inspect trace','trace',id+':'+x.attempt)}</div>`).join(''):
      empty(ctx.ready?'No receipt yet':'Receipt pending',ctx.ready?'This is a scheduled run. No result has been recorded.':'Try again after the journal loads.')}`,label('Run record'));
}
export async function registryAction(act,id){
  if(act==='matrix-csv')return csv('comtax-matrix',selected.map(c=>({...c,planned:taskTotal(c),status:state(c),complete:rec(c.cell)?.done??'',scored:rec(c.cell)?.scored??'',score_sum:rec(c.cell)?.successful??''})));
  if(act==='cell-csv'){
    const rows=[];
    for(const [i,t] of D.tasks[ctx.c.setting].entries())for(let r=1;r<=2;r++){
      const run=unit(id,i,r),record=ctx.data[run]?.at(-1);
      rows.push({lane:ctx.lane,run,task:t,problem_digest:D.bindings[ctx.c.setting][t],repeat:r,plan:D.plan,runtime:D.runtime,prompt_hash:ctx.c.prompt_hash,...assignment(ctx.c.setting,t,r),planned_worker:D.blocks[ctx.c.setting+'.'+ctx.c.model][i][r-1],route:ctx.c.route,method:ctx.c.method,parent:ctx.c.method==='conditional'?unit(ctx.c.setting+'.'+ctx.c.model+'.base',i,r):'',
              status:record?.status||(ctx.ready?'planned':'unavailable'),attempt:record?.attempt,score:record?.outcome,head:record?.head});
    }
    return csv(id,rows);
  }
  if(act==='task-csv')return csv(id+'-tasks',D.tasks[id].map(t=>taskData(settings[id],t)));
  if(act==='task')return taskInfo(...id.split('.'));
  if(act==='run')return runDetails(id);
  if(act==='trace')return trace(ctx.lane,id);
  if(['matrix-page','task-page','cell-page'].includes(act)){
    const q={...params(),p:id};replace(act==='matrix-page'?'matrix':act==='task-page'?'benchmarks':'cell',q);
    if(act==='cell-page')rowsForCell(q);
    if(act==='task-page')benchmarks(q);
    if(act==='matrix-page')renderRows(q);
    $('#cell-runs,#inventory,#matrixFilters')?.scrollIntoView({block:'start'});
  }
}
