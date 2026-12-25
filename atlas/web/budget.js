import {D,S,P,$,$$,esc,fmt,count,pc,inside,link,control,table,badge,stat,panelHead,details,picker,pick,title,info,saveJSON,models,label,external,usd,meter,sum,replace,params} from './shared.js';
import {estimate,assigned} from './capacity.js';
const plan=D.planning;
const fields=[
 ['minutes','Minutes per code task',1,360,1],['seconds','Seconds per other task',1,7200,1],
 ['carStartup','Extra seconds per CAR start',0,7200,1],['editSeconds','Seconds per edit',0,300,0.5],['scale','Token volume multiplier',0.1,10,.1],
 ['hit','Simulator cache hit %',0,100,.1,100],['solverHit','Solver cache hit %',0,100,.1,100],
 ['util','Slot utilization %',1,100,1,100],['reserve','Retry reserve %',0,200,1,100],
 ['haikuLong','Haiku long-context share %',0,100,1,100],['auditFraction','Extra LLM review %',0,100,1,100],
 ['overhead','Setup hours',0,48,.5],['targetHours','Deadline hours',1,720,1],
 ['rpm','Request limit per minute',0,1e8,1],['tpm','Token limit per minute',0,1e10,1],
 ['hourly','Average VM price per hour ($)',0,1000,.01],['storagePrice','Storage per GB ($)',0,1000,.01]
];
let last;
function input([k,n,lo,hi,step,factor],knobs){
  return `<label class="pick"><span>${n}</span><input type="number" name="${k}" min="${lo}" max="${hi}" step="any" value="${+(knobs[k]*(factor||1)).toFixed(4)}" required></label>`;
}
const roleNames={solver:'Solver',editor:'Communicator',user:'Simulated users / HiL judge',policy:'CAR policy grading',review:'Optional LLM reviews'};
function recalc(){
  const out=$('#forecast'),form=$('#assumptions');
  const f=Object.fromEntries(new FormData(form)),knobs={rounds:+f.rounds};
  for(const field of fields){
    const [key,,,,,factor=1]=field;
    knobs[key]=Number(f[key])/factor;
  }
  const workers=plan.resources.filter(x=>f['vm'+x.worker]);
  const waves=S.waves.filter(w=>f[w.id]).map(w=>w.id);
  if(!form.checkValidity()||!waves.length||!workers.length||knobs.targetHours<=knobs.overhead){
    last=null;out.innerHTML=info('Choose a worker and a group. Enter values in range and allow more time than setup alone.','warn');return;
  }
  const limits=Object.fromEntries([...S.models.map(m=>m.id),'sonnet'].map(m=>[m,{rpm:Number(f[m+'-rpm']),tpm:Number(f[m+'-tpm'])}]));
  const r=estimate(D,{knobs,waves,workers,limits});
  const noCache=estimate(D,{knobs:{...knobs,solverHit:0,hit:0},waves,workers});
  const fixed=workers.length===4?assigned(D,knobs,waves,r.duration):null;
  last={plan:D.plan,waves,workers,knobs,limits,estimate:r,fixed};
  const urgent=r.wall>knobs.targetHours;
  const top=Object.entries(r.duration).sort((a,b)=>b[1]-a[1])[0][0];
  const saturated={standard:'Non-code tasks',repository:'Code tasks',car:'CAR memory limits',rpm:'The request limit',tpm:'The token limit'}[top]||((models[top.split('.')[0]]?.name||plan.service[top.split('.')[0]]?.name||'Provider')+' '+top.split('.')[1]?.toUpperCase());
  const share=r.total;
  const frozen=workers.length===4&&waves.length===3&&knobs.rounds===2;
  out.innerHTML=`<div class="forecast-hero"><div>${label('Estimated total')}<strong>${usd(r.total)}</strong><p>${usd(r.api)} API · ${usd(r.vm)} VMs · ${usd(r.storage)} storage</p></div>
     <div>${label('Estimated time')}<strong>${fmt(r.wall)} h</strong>
     ${badge(urgent?'Above target':'Within target',urgent?'warn':'ok')}</div></div>
   <p class="minor">${saturated} set the longest duration. With zero cache hits the API estimate is <b>${usd(noCache.api)}</b>.</p>
   ${info(`For ${knobs.targetHours} hours, plan on at least <b>${r.needed.repository} code slots</b> and <b>${r.needed.standard} other slots</b>, plus <b>${count(r.rpm)} requests</b> and <b>${count(r.tpm)} tokens</b> per minute across all endpoints.`,urgent?'warn':'')}
   ${fixed?`<section class="panel pad"><h2>When can each wave start?</h2>
     <p>With the assigned tasks on each worker, compare how long it takes if later runs wait for earlier groups to finish.</p>
     <dl class="defs tight">
      <dt>Continuous queues</dt><dd>${fmt(fixed.assigned)} h</dd>
      <dt>Wait between repeats</dt><dd>${fmt(fixed.repeat_barriers)} h</dd>
      <dt>Wait for P0 and P1 before P2 in each repeat</dt><dd>${fmt(fixed.core_before_extensions)} h</dd>
      <dt>Wait after every wave</dt><dd>${fmt(fixed.strict_sequence)} h</dd>
     </dl>
     <p class="minor">Setup is counted once. These estimates exclude time spent waiting for people to review traces. Any endpoint limit is averaged across the whole schedule. Actual bursts can take longer.</p>
    </section>`:''}
   <section class="panel pad"><h2>Estimated API charges</h2>
    <div class="mini-plot price">${Object.entries(r.roles).sort((a,b)=>b[1]-a[1]).map(([k,v])=>`<div><span>${roleNames[k]}</span>${meter(v*(1+knobs.reserve),r.api,k==='solver'?'jade':'')}<b>${usd(v*(1+knobs.reserve))}</b></div>`).join('')}</div>
    <p class="minor">Includes a ${pc(knobs.reserve,1,0)} reserve for retries. Individual charges depend on actual context lengths and cache writes.</p>
    ${control('Save scenario','scenario-json')}</section>
   <section class="panel pad"><h2>Workload</h2>
    <dl class="defs tight">
    <dt>Episodes</dt><dd>${count(r.solver)} solver runs and ${count(r.conditional)} conditional edits</dd>
    <dt>Requests</dt><dd>${count(r.calls)} before reserve, including ${count(r.edits)} editor requests</dd>
    <dt>Trace storage</dt><dd>${fmt(r.diskGB)} GB before replicas, databases and code images</dd>
    <dt>Slots offered</dt><dd>${r.slots.repository} code and ${r.slots.standard} other on ${workers.length} VM${workers.length===1?'':'s'}</dd>
    <dt>Code lane</dt><dd>${fmt(r.duration.repository)} h with edits</dd>
    <dt>Other lane</dt><dd>${fmt(r.duration.standard)} h with final-message edits</dd>
    <dt>CAR within other</dt><dd>${r.slots.car} of ${r.slots.standard} slots can fit CAR. Those jobs alone need ${fmt(r.duration.car)} h.</dd>
    </dl>
    ${frozen?'':info('This is a what-if budget. A partial run needs a new worker map. Extension groups also require their matching baseline runs.')}</section>
   <section class="panel">
    ${panelHead('Throughput needed','Average required across the selected hours. Check each endpoint’s own limits and leave room for bursts.')}
    ${table(['Provider model','Calls / min','Tokens / min'],Object.entries(r.quota).map(([m,x])=>`<tr><th>${models[m]?.name||plan.service[m]?.name}</th><td>${count(x.rpm)}</td><td>${count(x.tpm)}</td></tr>`).join(''),'data-list')}
   </section>`;
}
export function budget(q){
  const choice=pick(q,'case',plan.scenarios,'planning');
  const knobs={...plan.knobs,...plan.scenarios[choice]};
  const cohort=plan.history;
  $('#main').innerHTML=`${title('Time and cost','Compare capacity and price assumptions before committing to a launch. Changes here are local estimates. They do not schedule work.',link('#models','Endpoint prices'))}
   <div class="two-col estimate-shell">
    <form id="assumptions" class="panel pad">
    <h2>Capacity assumptions</h2>
    <div class="seg routes">${[['fast','Fast'],['planning','Planning'],['slow','Slow']].map(([k,v])=>link(inside('capacity',{case:k}),v,choice===k?'active':'')).join('')}</div>
    <fieldset><legend>Experiment groups</legend>${S.waves.map(w=>`<label><input type="checkbox" name="${w.id}" checked>${w.name}</label>`).join('')}</fieldset>
    <div class="filters inline">${picker('rounds','Repeats',[['1','One'],['2','Two']],'2')}
       ${picker('window','Quick target',[['96','96 hours'],['72','72 hours'],['48','48 hours'],['0','Custom']],'96')}</div>
    <fieldset><legend>Assumed availability</legend>${plan.resources.map(w=>`<label><input type="checkbox" name="vm${w.worker}" checked>VM${w.worker}</label>`).join('')}</fieldset>
    <div class="divider"></div>
    <div class="formgrid">${fields.map(f=>input(f,knobs)).join('')}</div>
    ${details('Individual model quotas',`<p class="minor">Enter a limit for each model where known. Zero leaves that limit unspecified.</p><div class="formgrid">${[...S.models.map(m=>m.id),'sonnet'].map(id=>['rpm','tpm'].map(unit=>input([id+'-'+unit,(models[id]?.name||plan.service[id].name)+' '+unit.toUpperCase(),0,1e10,1],{[id+'-'+unit]:0})).join('')).join('')}</div>`)}
    <p class="minor">A zero quota leaves capacity unverified. VM and storage charges default to zero until entered.</p>
    <div class="buttons">${control('No cache','cache-off')}${control('Reset scenario','reset-capacity')}</div></form>
    <div class="vstack" id="forecast" aria-live="polite"></div>
   </div>
   <section class="panel">${panelHead('Proposed worker map','Base plan with all four workers. This table remains fixed as you change scenarios.')}
    ${table(['Worker','Code / other','CAR max','Cores','Peak RAM','Solver runs','Edits','Disk above reserve'],P.placement.map((v,i)=>`<tr>
      <th>VM${v.worker}</th><td>${plan.resources[i].code} / ${plan.resources[i].other}</td><td>${v.carSlots}</td><td>${v.cores}</td><td>${v.ram} GiB</td><td>${count(v.solver)}</td><td>${count(v.conditional)}</td><td>${v.availableDisk} GB</td></tr>`).join(''),'data-list')}
    <div class="pad explain"><p>The assignment groups all conditions for the same setting, task, solver and repeat. This keeps a conditional edit beside its source. Repeats rotate between workers. Preserve 40 GB of memory and 500 GB of disk per host.</p>
    <p>Fresh resource checks and exclusive reservations are required before launch. Per-job memory is a planning allowance. Allow 16 GiB per host for existing usage and 6 GiB per CAR worker, within the non-code pool. A full scripted CAR replay peaked at 3.27 GiB. Recheck free resources at each start. Large images may reduce code capacity. Time to stage new images, wait for access or conduct human review is outside the estimate.</p></div></section>
   <section class="panel pad"><h2>Time for review</h2>
    <p>The offline rehearsal selected <b>${count(D.checks.review.required)}</b> of ${count(D.checks.review.assigned)} scripted attempts for private inspection. At 2 minutes each that is <b>${fmt(D.checks.review.required/30)} reviewer hours</b>. A real batch may have more exceptions. The forecast above covers machine time.</p>
    <p>Review completed groups as they arrive. Hold unresolved groups and their dependent runs. ${link('#review','Inspect the review criteria')}</p></section>
   <section class="panel pad"><h2>Where the assumptions come from</h2>
    <p>Across ${count(cohort.episodes)} earlier Telecom trials, Gemma averaged ${count(cohort.solverInput)} input and ${count(cohort.solverOutput)} output tokens per episode. Sonnet averaged ${count(cohort.userInput)} input tokens with a ${pc(cohort.userHit)} cache hit rate.</p>
    <p>${esc(cohort.codeProxy)} The planning case assumes 20 minutes per repository task and 150 seconds for other tasks, before editor calls. The forecast adds 18 seconds per CAR start and budgets three policy calls. These are hypotheses to test with pilots.</p>
    ${details('Per-episode token and call assumptions',table(['Role or task','Input','Output','Calls','Edits'],Object.entries(plan.jobs).map(([k,j])=>`<tr><th>${k}</th><td>${count(j.input)}</td><td>${count(j.output)}</td><td>${j.requests}</td><td>${j.edits??'—'}</td></tr>`).join(''),'data-list')+
       '<p>Editor and review rows are per call. A HiL question uses up to four planned editor calls per episode in this forecast. An autonomous Silent edit budgets one call even when no final text is available.</p>')}
    ${details('Calculation',`<p>Estimate uncached and cached input, output and extra prompt tokens per role. Price Claude cache misses at the five-minute write rate when caching is on. The long-context field estimates the share of Haiku solver usage subject to a fivefold rate. Cache rates for Llama are unset.</p>
       <p>Multiply active worker time by the retry factor, divide by available slots and utilization, then take the longest lane or quota duration. Add setup once. We assume the two lanes run concurrently and work can be balanced. A blocking review can extend this schedule.</p>`)}
    <p class="minor">USD price snapshot · ${esc(plan.date)} · ${external(S.references.partner,'Partner models')} · ${external(S.references.gemini,'Google models')}</p>
   </section>`;
  const form=$('#assumptions');
  form.oninput=e=>{
    if(e.target.name==='window'&&e.target.value!=='0')form.elements.targetHours.value=e.target.value;
    if(e.target.name==='targetHours')form.elements.window.value=['48','72','96'].includes(e.target.value)?e.target.value:'0';
    recalc();
  };
  form.onsubmit=e=>e.preventDefault();recalc();
}
export function budgetAction(act){
  if(act==='cache-off'){$('[name=hit]').value='0';$('[name=solverHit]').value='0';recalc()}
  if(act==='reset-capacity')budget(params());
  if(act==='scenario-json'&&last)saveJSON('comtax-scenario',last);
}
