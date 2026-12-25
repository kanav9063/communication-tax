import {D,S,P,counts,settings,pc,usd,fmt,count,live,tally,rec,esc,inside,label,link,stat,meter,panelHead,sum,info,$} from './shared.js';
import {workerBrief} from './workers.js';
function matrix(view){
  const mode=view==='jobs'?'jobs':view==='done'?'done':'arms';
  const bins={};let max=1;
  for(const c of D.cells){
    const key=c.setting+'/'+c.model;
    bins[key]??={jobs:0,arms:0,done:0};
    bins[key].jobs+=c.n*S.repeats;
    bins[key].arms++;
    bins[key].done+=rec(c.cell)?.done||0;
    max=Math.max(max,bins[key][mode]);
  }
  const head=[['Gemma 4','26B A4B'],['Haiku','5.5'],['Opus','5.5'],['Gemini 4','Neon'],['Llama 4','Scout'],['Llama 4','Maverick']];
  const rows=S.settings.map(s=>{
    const hs=S.models.map(m=>{
      const item=bins[s.id+'/'+m.id];
      if(!item)return '<td class="off"><span aria-label="Outside plan">—</span></td>';
      const a=mode==='done'?item.done/item.jobs:item[mode]/max;
      const desc=s.name+' '+s.mode+' · '+m.name+' · '+item.arms+' conditions · '+count(item.jobs)+' planned comparisons';
      return `<td><a class="shade${a===0?0:a<.26?1:a<.45?2:a<.75?3:4}" aria-label="${desc}" title="${desc}" href="${inside('matrix',{s:s.id,m:m.id})}">${mode==='done'&&!live.ready?'…':count(item[mode])}</a></td>`;
    }).join('');
    return `<tr><th scope="row"><a href="${inside('benchmarks',{s:s.id})}">${s.name}<small>${s.mode}</small></a></th><td class="taskn">${s.n}</td>${hs}</tr>`;
  }).join('');
  return `<label class="pick compact-models"><span>Visible models</span><select id="show-models"><option value="primary">Gemma and Haiku</option><option value="other">Opus and Neon</option><option value="llama">Scout and Maverick</option><option value="all">All models, scroll horizontally</option></select></label>
    <div class="scroll gridscroll"><table class="heat" data-show="primary">
  <thead><tr><th>Setting</th><th>Tasks</th>${head.map(([a,b])=>`<th>${a}<small>${b}</small></th>`).join('')}</tr></thead>
  <tbody>${rows}</tbody></table></div>
  <div class="legend"><span class="levels"><i></i><i></i><i></i><i></i></span> ${mode==='done'?'Share complete':'Fewer to more'} <span class="line-key">—</span> Outside plan</div>`;
}
function archive(){
  const rows=D.checks.legacy.arms;
  return `<section class="panel rail-panel">
    ${label('Prior evidence','green')}
    <h2>Who sees the rule?</h2>
    <p class="minor">Telecom success with Gemma and a Sonnet customer. Each row has 616 trials.</p>
    <div class="mini-plot">${[['s01','No rule'],['s02','Direct'],['s03','Silent'],['s04','Told'],['s11','Sham Told']].map(([k,title])=>{
       const d=rows[k];
       return `<a href="${inside('archive',{arm:k})}"><span>${title}</span>${meter(d.success,d.n,k==='s03'?'jade':k==='s02'?'coral':'')}<b>${pc(d.success,d.n)}</b></a>`;
    }).join('')}</div>
    <p class="minor">Silent restored task success. Only <strong>148 of 616</strong> trials also kept every reply within ten words.</p>
    ${link('#compare?metric=joint','Compare both outcomes','text-link')}</section>`;
}
function workload(){
  const colors=['','jade','gold'];
  return `<section class="panel rail-panel">
    ${panelHead('Run plan','Two repeats per task. The December 25 amendment retired the literal “Be concise” pair. Earlier attempts remain in Trace explorer.')}
    <div class="phasebar">${S.waves.map((w,i)=>`<i class="${colors[i]}" style="flex:${P[w.id+'_solver']+(P[w.id+'_conditional']||0)}"></i>`).join('')}</div>
    <div class="phases">${S.waves.map((w,i)=>`<a title="${esc(w.descr)}" href="${inside('matrix',{w:w.id})}"><i class="key ${colors[i]}"></i>${w.name}<b>${count(P[w.id+'_solver']+(P[w.id+'_conditional']||0))}</b></a>`).join('')}</div>
    <div class="divider"></div>
    <div class="pair"><div><small>Main forecast</small><strong>${usd(8036)}</strong></div><div><small>Full forecast</small><strong>${usd(21628)}</strong></div></div>
    ${workerBrief()}
    ${link('#runplan','View priorities and progress','text-link')}</section>`;
}
export function overview(q={}){
  const done=tally('study');
  const obj=$('#main');
  const selected=['arms','jobs','done'].includes(q.view)?q.view:'arms';
  const context={arms:'Each number counts the communication conditions for this setting and model.',jobs:'Two repeats, including conditional edits of completed work.',done:'Completed new comparisons. Archived and scripted examples are excluded.'};
  obj.innerHTML=`<div class="research-title">
   <div>${label('Research question')}<h1>Can we change how an agent communicates <em>without changing how it does the work?</em></h1></div>
   ${link('#architecture','See the experiment','button dark')}</div>
   <div class="stats overview-stats">
     ${stat('Distinct tasks',count(D.sources.matched_units),'750 task entries in 10 settings')}
     ${stat('Solver episodes',count(counts.solvers),'6 models · 2 repeats')}
     ${stat('Conditional edits',count(counts.edits),'Use an existing solution')}
     ${stat('Study progress',live.ready?count(done.done)+' / '+count(P.comparisons):'Unavailable',live.ready?(done.total?count(done.unresolved)+' unresolved':'No study receipts yet'):'Checking receipt storage')}
   </div>
   <div class="overview-grid">
     <section class="panel matrix-panel">
       ${panelHead('Model coverage','Select a number to inspect the planned runs.')}
       <div class="seg">${[['arms','Conditions'],['jobs','Comparisons'],['done','Completed']].map(([k,t])=>link(inside('overview',{view:k}),t,selected===k?'active':'')).join('')}</div>
       <p class="minor heat-intro">${context[selected]}</p>
       ${matrix(selected)}
       <div class="panel-foot">${link('#matrix','Open the full matrix','text-link')}<span>${P.cells} model, setting and condition combinations</span></div>
     </section>
     <div class="vstack">${workload()}${archive()}</div>
   </div>
   <section class="overview-note">${panelHead('How did the work change?','Follow the evidence from the first check through to the final action.',link('#quality','Review readiness','button'))}
     ${info('<a href="#goals">Check whether the instruction worked</a> alongside task success. <b>Follow an action.</b> Did the solver call a tool it could use? Did the customer act? Was the repair verified? <a href="#behavior">Explore behavior by benchmark</a>')}
   </section>`;
  $('#show-models').onchange=e=>$('.heat').dataset.show=e.target.value;
}
