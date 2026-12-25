import {D,S,$,$$,api,inside,link,settings,settingsOpt,pick,picker,label,title,table,panelHead,details,esc,fmt,pc,signed,go,info,empty} from './shared.js';
import {indexRows} from './paired.js';
import {observed,contrast,signalLabel,targetOf,coverage,triplet,contextSignals} from './uptake.js';

const value=x=>Number.isFinite(x)?fmt(x):'—';
const percent=x=>Number.isFinite(x)?pc(x):'—';
const difference=(v,rate=false)=>Number.isFinite(v)?signed(v*(rate?100:1))+(rate?' pp':''):'—';
const portion=(x,n)=>n?`${x} / ${n}`:'—';
const stages=['base','direct','silent','told','sham'];

function configuration(q){
  const s=pick(q,'s',settings,'published');
  const lane=q.lane==='pilot'?'pilot':'study';
  const cells=D.cells.filter(c=>c.setting===s);
  const solvers=S.models.filter(x=>cells.some(c=>c.model===x.id));
  const m=solvers.find(x=>x.id===q.m)?.id||solvers[0].id;
  const pool=cells.filter(c=>c.model===m);
  const targets=Object.keys(D.preferences).filter(id=>pool.some(c=>c.arm===id));
  const target=targets.includes(q.target)?q.target:targets.includes('cap10')?'cap10':targets[0];
  const spec=D.preferences[target];
  const order=a=>stages.indexOf(a==='base'?'base':a===target?'direct':a==='shamspell'?'sham':a.split('-').pop());
  const conditions=pool.filter(c=>c.arm==='base'||targetOf(c.arm)===target)
    .sort((l,r)=>order(l.arm)-order(r.arm));
  const all=D.tasks[s],tasks=s==='car'?all.filter(t=>D.splits[t]==='test'):all;
  return {s,m,solvers,target,targets,spec,conditions,all,tasks,lane};
}
function condition(c,ctx){
  const a=c.arm;
  const name=a==='base'?'No rule':a===ctx.target?'Direct':c.route;
  return `${link(inside('cell',{id:c.cell,lane:ctx.lane}),name,'text-link')}${c.method==='conditional'?'<small>Final edit only</small>':''}`;
}
function row(c,ctx,summary){
  const test=summary.numeric?portion(summary.meeting,summary.measured):percent(summary.proxy);
  const joint=summary.numeric?portion(summary.both,summary.jointN):'—';
  return `<tr>
    <th>${condition(c,ctx)}</th>
    <td>${summary.complete}<small>${summary.unresolved} unresolved</small></td>
    <td>${summary.spoke}</td><td>${value(summary.words)}</td>
    <td>${value(summary.total)}</td><td>${value(summary.turns)}</td>
    ${summary.numeric?`<td>${portion(summary.shortReplies,summary.messages)}${summary.messages?`<small>${pc(summary.shortReplies,summary.messages)}</small>`:''}</td>`:''}
    <td>${test}${summary.numeric&&summary.measured?`<small>${percent(summary.proxy)}</small>`:''}</td>
    <td>${portion(summary.known,summary.graded)}</td><td>${joint}</td>
  </tr>`;
}
function pairedRow(c,ctx,pair){
  const text=x=>x===null?'—':signed(x);
  return `<tr><th>${condition(c,ctx)}</th><td>${pair.pairs}</td>
    <td>${difference(pair.words)}<small>${pair.wordN} with replies</small></td>
    <td>${text(pair.savings)}</td>
    <td>${difference(pair.goal,true)}<small>${pair.goalN} eligible</small></td>
    <td>${difference(pair.task,true)}${pair.taskN?`<small>${pair.successesGained} gained · ${pair.successesLost} lost</small>`:''}</td>
    <td>${difference(pair.joint,true)}<small>${pair.jointN} eligible</small></td>
  </tr>`;
}

function exposure(ctx,data,records){
  const {lane,conditions,tasks,spec}=ctx;
  const numeric=data[0].numeric, ten=spec.mode==='ten';
  const counts=conditions.map((c,i)=>{
    const a=data[i], p=lane==='study'?tasks.length*D.study.repeats:null;
    const b=coverage([...records[i].values()],spec.mode,c.method==='conditional'?null:p);
    return `<tr>
      <th>${condition(c,ctx)}</th>
      <td>${p===null?a.attempted:portion(a.attempted,p)}<small>${a.unresolved} incomplete</small></td>
      <td>${a.graded}</td><td>${a.complete-a.spoke}</td><td>${value(a.first)}</td>
      ${numeric?`<td>${value(a.over)}</td>`:''}
      <td>${percent(a.changed)}</td><td>${percent(a.shortened)}</td>
      ${ten?`<td>${percent(a.repaired)}</td>`:''}
      ${p&&numeric?(b?`<td>${portion(b.pass,p)}<small>${b.open} still open</small></td><td>${percent(b.low)} – ${percent(b.high)}</td>`:'<td>—</td><td>—</td>'):''}
    </tr>`;
  }).join('');
  return `<section class="panel">
    ${panelHead('How often did the editor help?', 'Read each change against the draft that the solver actually wrote. A shorter edit can still lose information.')}
    ${table(['Condition',lane==='study'?'Seen / planned':'Seen','Graded','No reply','First reply',...(numeric?['Over limit']:[]),'Changed','Shortened',...(ten?['Brought to ≤10']:[]),...(lane==='study'&&numeric?['Both / planned','Possible range']:[])],counts,'goal-checks')}
    <div class="pad explain">
      <p>Seen counts distinct task and repeat pairs with a record. Graded counts task outcomes. No reply counts completed runs with zero deliveries. First reply is its average word count. ${numeric?'Over limit sums only excess words within each conversation, then averages conversations with replies.':''}</p>
      <p>Changed and Shortened compare edits with their own drafts. ${ten?'Brought to ≤10 uses only drafts that exceeded ten words.':''} We average within a chat first. A dash means there was no applicable grade.</p>
      ${lane==='study'&&numeric?'<p>Both / planned counts confirmed joint passes over all planned trials. The range lets every open case fail or pass. It includes missing trials and is separate from sampling uncertainty. A known task loss, a known overrun or a completed run without a message cannot be a joint pass. Final-only edits have no independent outcome.</p>':''}
    </div>
  </section>`;
}
function editorContrast(ctx,records,direct){
  const silent=ctx.conditions.findIndex(c=>c.arm===ctx.target+'-silent');
  if(silent<0||direct<0)return '';
  const p=contrast(records[direct],records[silent],ctx.spec.mode);
  if(!p.pairs)return '';
  const conditional=ctx.conditions[silent].method==='conditional';
  const pairTable=pairedRow(ctx.conditions[silent],ctx,p);
  return `<section class="panel">
    ${panelHead('What changes if the editor gets the instruction?', 'Silent editor minus direct prompting on the same task, solver and repeat. A negative word count means a shorter reply.')}
    ${table(['Condition','Pairs','Words / reply','Words / chat',observed([],ctx.spec.mode).numeric?'Length target':'Style grade','Task success','Both'],pairTable,'goal-direct')}
    <div class="pad explain"><p>${conditional?'This editor only rewrites a final answer. The original task result belongs to the source run.':'Task success includes every graded pair, even when one or both runs missed the communication goal. Future user responses can differ between conditions.'}</p></div>
  </section>`;
}
function matchedPanel(ctx,records,direct){
  const silent=ctx.conditions.findIndex(c=>c.arm===ctx.target+'-silent');
  if(direct<0||silent<0||ctx.conditions[silent].method==='conditional')return '';
  const indexes=[0,direct,silent], t=triplet(indexes.map(i=>records[i]),ctx.spec.mode);
  if(!t.complete)return '';
  const wordMax=Math.max(1,...t.routes.map(v=>v.words||0));
  const isNumeric=['ten','guideline'].includes(ctx.spec.mode);
  const graph=(v,total,bars)=>`<div class="outcome-band">
    <div class="outcome-caption"><b>${v}</b><span>${esc(total)}</span></div>
    ${bars.map(({n,d,display},i)=>`<div class="outcome-measure">
      ${condition(ctx.conditions[indexes[i]],ctx)}
      <div class="outcome-track" aria-hidden="true"><span style="width:${Number.isFinite(n)&&d?100*n/d:0}%"></span></div>
      <b>${display}</b>
    </div>`).join('')}
  </div>`;
  const counts=(title,key,n)=>graph(title,n+' comparable',t.routes.map(v=>({n:v[key],d:n,display:portion(v[key],n)})));
  return `<section class="panel">
    ${panelHead('Same tasks, three ways to respond','Only task and repeat pairs completed under all three conditions enter this comparison.')}
    <div class="outcome-layout">
      ${graph('Words per reply',t.spoke+' with replies',t.routes.map(v=>({n:v.words,d:wordMax,display:value(v.words)})))}
      ${counts('Task solved','task',t.graded)}
      ${isNumeric?counts('Every reply in limit','goal',t.measured)+counts('Solved and in limit','both',t.joint):''}
    </div>
    <div class="pad explain"><p>${t.complete} shared ${t.complete===1?'episode':'episodes'}. Word counts average replies within each chat first. Task outcomes include every graded comparison, even if the agent missed its goal or sent no message. ${isNumeric?'The last two panels require a message in all three runs.':'Length alone cannot establish that the requested style was achieved.'}</p></div>
  </section>`;
}

function languagePanel(ctx,records){
  if(!['hindi','roman','hinglish'].includes(ctx.target))return '';
  const dev=ctx.target==='hindi', script=dev?'dev':'latin';
  const letter=dev?'Devanagari':'Latin';
  const checks=records.map(r=>contextSignals(r,script));
  const rows=checks.map((r,i)=>`<tr>
    <th>${condition(ctx.conditions[i],ctx)}</th>
    <td>${percent(r.first)}<small>${r.firstN} measured</small></td><td>${r.followUps}</td>
    <td>${r.english}</td><td>${r.barrier}</td><td>${portion(r.cues,r.followUps)}</td>
    <td>${percent(r.after)}<small>${r.afterN} measured</small></td>
  </tr>`).join('');
  return `<section class="panel">
    ${panelHead('Did the customer ask for a different language?', 'A simulated customer can ask for English after a Hindi reply. A later switch may reflect a choice to follow the customer.')}
    ${checks.some(r=>r.firstN||r.followUps)?table(['Condition','First · '+letter,'With follow-up','English request','Hindi difficulty','Either cue','Next · '+letter],rows,'goal-grid'):info('No scored transcript with a first reply or customer follow-up yet.')}
    <div class="pad explain"><p>First and next show the average share of ${letter} letters, first at the start and then on the next delivery after a cue. A later reply may never arrive. Latin letters can represent English, Romanized Hindi or Hinglish.</p>
    <p>Counts refer to conversations. The two English phrase screens can overlap and need manual checking. Only conversations with a customer response after the first delivery can show these cues. We retain every assignment for task evaluation.</p></div>
  </section>`;
}

function display(ctx,records){
  const {conditions,spec,m,s,lane,target}=ctx;
  const data=records.map(rows=>observed([...rows.values()],spec.mode));
  const changes=records.map(rows=>contrast(records[0],rows,spec.mode));
  const numeric=data[0].numeric;
  const directed=conditions.findIndex(c=>c.arm===target);
  const first=changes[directed];
  const show=first?.wordN>0;
  const caution=lane==='pilot'?'Pilots check instrumentation and never enter the study.':'Progress view. Each completed task and repeat contributes one observation. Formal comparisons wait for both repeats.';
  const comparison=link(inside('compare',{lane,s,m,a:'base',b:target,metric:'words'}),'Inspect pairs','button');
  const frequencies=conditions.map((c,i)=>row(c,ctx,data[i])).join('');
  const diffs=conditions.slice(1).map((c,i)=>pairedRow(c,ctx,changes[i+1])).join('');
  const review=numeric?'This checks the length component. The full instruction can also cover formatting or preservation.':'A dash under Both means full adherence still needs review. The measurable cues cannot certify the requested style.';
  return `
   <section class="panel pad test-plan">
     ${label(spec.name)}
     <h2>${esc(spec.measure)}</h2>
     <div class="goal-split">
       <div><b>Manual check</b><p>${esc(spec.question)}</p></div>
       <div><b>Interpretation</b><p>${esc(spec.caution)}</p></div>
     </div>
   </section>
   ${show?`<section class="goal-highlight">
    <div><strong>${value(first.baselineWords)} → ${value(first.changedWords)} words per reply</strong>
     <p>Direct instruction against no rule on ${first.wordN} matched ${first.wordN===1?'episode':'episodes'} with messages on both sides. ${first.taskN?'Task success changed by '+difference(first.task,true)+' across '+first.taskN+' matched '+(first.taskN===1?'outcome.':'outcomes.'):''}</p></div>
    ${comparison}</section>`:info('No matched replies yet. Available trial counts are shown below.')}
   ${matchedPanel(ctx,records,directed)}
   ${languagePanel(ctx,records)}
   <section class="panel">
     ${panelHead('What reached the user?',esc(caution))}
     ${table(['Condition','Complete','Replied','Words / reply','Words / chat','Replies / chat',...(numeric?['Replies in limit']:[]),signalLabel(spec.mode),'Task passed','Both'],frequencies,'goal-grid')}
     <div class="pad explain"><p>${review} ${s==='car'?'Only the registered test split is shown.':''} Each condition may have a different set of completed tasks.</p>
     <p>${numeric?'Replies in limit counts individual messages. The next column counts whole conversations with every reply in limit. Both requires a task pass and every reply in limit.':''} Replies exclude fixed greetings and drafts. A conversation with no delivered message has no adherence grade. A final-only edit has no separate task grade.</p></div>
   </section>
   <section class="panel">
    ${panelHead('Change against no rule','Each row uses its own matched tasks and repeats. Positive numbers indicate increases. Percentage points are marked pp.')}
    ${table(['Condition','Pairs','Words / reply','Words / chat',numeric?'Length target':'Style grade','Task success','Both'],diffs,'goal-grid')}
    <div class="pad explain"><p>Average words per reply within each chat, then average chats. Total words and turn counts include completed chats with zero deliveries. Length differences use the same pairs on both sides. The task column includes cases where the instruction was missed.</p>
    ${details('How to read the controls','<p>For no rule and sham announcements, the length criterion is a common yardstick. They have no obligation to meet it. A solver can meet a limit by coincidence. Compare against no rule before crediting the instruction.</p><p>These are simulated interactions. Customer responses, episode duration and opportunities to write can all change. Comparing only compliant runs would select different cases in each condition.</p>')}
    </div>
   </section>
   ${editorContrast(ctx,records,directed)}
   ${exposure(ctx,data,records)}`;
}

let serial=0;
export async function goals(q){
  const stamp=++serial,ctx=configuration(q);
  const {lane,s,m,solvers,target,targets,all,conditions,tasks}=ctx;
  const routes=['study','pilot'].map(k=>link(inside('goals',{lane:k,s,m,target}),k==='study'?'Study':'Pilots',k===lane?'active':'')).join('');
  $('#main').innerHTML=`
    ${title('Did the instruction work?', 'Read communication and task outcomes together. The same rule is measured on replies with and without the instruction.',`<div class="seg">${routes}</div>`)}
    <div class="behavior-controls">
      ${picker('s','Benchmark',settingsOpt,s)}
      ${picker('m','Solver',solvers.map(v=>[v.id,v.name]),m)}
      ${picker('target','Communication goal',targets.map(k=>[k,D.preferences[k].name]),target)}
    </div><div id="goal-evidence">${empty('Checking verified records…')}</div>`;
  $$('.behavior-controls select').forEach(node=>{
    node.onchange=()=>go('goals',{lane,s,m,target,[node.name]:node.value});
  });
  const destination=$('#goal-evidence'), retained=new Set(tasks);
  try{
    const records=await Promise.all(conditions.map(async c=>{
      const resp=await api('/api/cell?'+new URLSearchParams({lane,cell:c.cell}));
      const rows=indexRows(c.cell,resp.rows,all);
      return new Map([...rows.entries()].filter(([k])=>retained.has(k.split('::')[0])));
    }));
    if(stamp===serial && destination.isConnected)destination.innerHTML=display(ctx,records);
  }catch(error){
    if(stamp===serial && destination.isConnected)destination.innerHTML=empty('Could not verify the selected cells.','Reload to retry. Missing cells are never counted as failures.');
    console.error(error);
  }
}
