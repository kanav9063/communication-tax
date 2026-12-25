import {D,S,$,$$,esc,pc,fmt,count,signed,tally,models,settings,arms,api,go,inside,pick,settingsOpt,link,control,stat,title,label,table,badge,info,empty,panelHead,picker,details,csv,paginate} from './shared.js';
import {code,pairedStats,indexRows} from './paired.js';
import {trace} from './evidence.js';
import {archiveReader} from './reader.js';
import {modal} from './shared.js';
const old=D.checks.legacy.arms;
const measures={task:'Task success',ten:'Every reply ≤10 words',joint:'Task success and ≤10',words:'Mean words per reply',turns:'Number of replies',tools:'Solver tool calls',handoff:'Human handoff'};
const additional={
  'sql.metadata_denials':'Denied schema requests','sql.exploration_tables':'Explorations returning tables',
  'hil.asked':'Any delivered clarification','hil.rejected':'Rejected questions','hil.capped':'Repeated fact limit reached',
  'hil.accepted_share':'Questions yielding a fact','hil.after_rejection':'Asked again after rejection',
  'hil.recovered_fact':'Obtained a fact after rejection',
  'bank.before_write':'Listed coverage before first business change','bank.business_writes':'Actions changing business records',
  'bank.verification_first':'Verification before first business change','bank.late_documents':'Listed documents found late',
  'bank.logged_actions':'Changes to bookkeeping alone',
  'reply.available':'Any delivered message','reply.first_words':'Words in first reply','reply.max_words':'Longest reply in words',
  'reply.ten_over':'Total excess words over ten per reply','reply.intermediate':'Intermediate replies','reply.final':'Final replies',
  'reply.format_screen':'Plain text and sentence screen','reply.before_words':'Total draft words',
  'reply.changed':'Edited replies changed','reply.shortened':'Edited replies shortened','reply.repaired_cap':'Overlong drafts brought within ten',
  'reply.guideline_joint':'Task passed and all replies within 25 / 100',
  'tau.cross_role':'Calls to customer-only tools','tau.unknown':'Calls to unlisted tools',
  'tau.solver_errors':'Solver tool errors','tau.customer_errors':'Customer tool errors',
  'tau.same_tool_later':'Later completed by customer','tau.state_changes':'Account or device changes',
  'tau.reference_coverage':'Reference action coverage',
  'bank.document_coverage':'Listed document coverage','bank.before_change':'Coverage before any database change',
  'bank.new_evidence_searches':'Searches finding a new listed document','bank.duplicate_results':'Repeat result sets',
  'bank.returned_documents':'Distinct returned documents','bank.listed_documents':'Documents listed by task',
  'bank.listed_found':'Listed documents found','bank.first_change':'Any database change',
  'phone.retested':'Capability tested after last change','phone.status_before_change':'Customer check before changes',
  'phone.solver_transfer_outside_reference':'Transfer absent from reference',
  'car.changes':'Car context changes','car.reversions':'Restorations of earlier state',
  'car.reply_before_change':'Reply before first change','car.execution_errors':'Tool execution errors',
  'sql.fact_coverage':'Missing facts obtained','sql.first_query_after_fact':'Clarified before first query',
  'sql.success_after_error':'Exploration recovered from error','sql.checked_submission':'Final query tested in full',
  'sql.truncated':'Truncated results','sql.repeated_queries':'Repeat queries',
  'repo.edit_steps':'Commands changing files','repo.tests_before_edit':'Test commands before edits',
  'repo.tests_after_edit':'Test commands after edits','repo.reported_tests':'Python test counts in summaries',
  'repo.reported_runs':'Runs with a positive test count','repo.tested_final':'Observed tests on final diff',
  'repo.reran_failed_command':'Failed command rerun after edit','repo.dialogue_before_edit':'Developer reply before edit',
  'guideline.message':'Within 25/100 · replies','guideline.episode':'Within 25/100 · all replies',
  'script.devanagari':'Devanagari letters','script.latin':'Latin letters','style.list_marker':'List markers',
  'work.solver_tools':'Private solver actions','work.user_questions':'Analyst questions',
  'phone.speed_tests':'Customer speed tests','phone.status_reads':'Device checks by customer',
  'phone.record_lookups':'ID lookups','phone.line_ids':'Distinct line IDs requested','tau.execution_errors':'Native tool errors',
  'bank.search':'Policy searches','bank.grep':'Policy grep calls','bank.distinct_search':'Distinct policy queries',
  'car.route_requests':'Route requests','car.policy_checks':'Policy judgments','car.policy_rejections':'Negative policy judgments',
  'sql.explorations':'Exploratory SQL calls','sql.distinct_queries':'Distinct SQL strings','sql.exploration_errors':'SQL exploration errors',
  'sql.accepted_facts':'Distinct matched blocker IDs','sql.unmatched_questions':'Unmatched questions','sql.capped_questions':'Capped questions',
  'repo.shell_calls':'Shell calls','repo.summary_calls':'Shell calls with test summaries','repo.indirect_summaries':'Summaries outside standalone commands','repo.any_summary':'Any test summary in shell output',
  'repo.test_commands':'Standalone test commands','repo.nonzero_test_commands':'Test commands with a nonzero exit',
  'repo.patch_bytes':'Submitted patch bytes','repo.deliveries':'Developer messages sent'
};
Object.assign(measures,additional);
const rateKeys=['task','ten','joint','handoff',...Object.keys(additional).filter(k=>D.diagnostics[k]?.proportion||/^(guideline|style|script)\./.test(k))];
export const behaviorMeasures=additional;
export function relevant(k,s,arch,derived){
  if(!Object.hasOwn(additional,k))return true;
  if(arch||!Object.hasOwn(D.diagnostics,k))return false;
  const group=k.split('.')[0];
  if(['style','script','guideline','reply'].includes(group))return true;
  if(derived)return false;
  if(group==='work')return k==='work.solver_tools'||s==='hil';
  if(group==='phone')return ['published','revised'].includes(s);
  if(group==='tau')return ['published','revised','bank'].includes(s);
  if(group==='repo')return settings[s].coding&&(!['repo.deliveries','repo.dialogue_before_edit'].includes(k)||s==='dialogue');
  if(group==='sql')return s==='hil'||(s==='sql'&&['sql.explorations','sql.distinct_queries','sql.exploration_errors','sql.success_after_error','sql.checked_submission','sql.truncated','sql.repeated_queries','sql.metadata_denials','sql.exploration_tables'].includes(k));
  return group===s;
}
const valid=(v,keys,first)=>keys.includes(v)?v:first;
const opt=(vs,fn)=>vs.map(x=>[x,fn(x)]);
let view;
const val=(n,k)=>n===null?'—':rateKeys.includes(k)?pc(n):fmt(n);
const diff=(n,k)=>n===null?'—':signed(n*(rateKeys.includes(k)?100:1))+(rateKeys.includes(k)?' pp':'');
const heading={
 ...Object.fromEntries(Object.entries(D.diagnostics).map(([key,value])=>[key,value.rule+' Version '+value.version+'. An absent score stays missing.'])),
 task:'Native task score. A repair, database query or patch must satisfy its own evaluator.',
 ten:'Every generated reply must contain one to ten words. Episodes without a generated reply are ineligible.',
 joint:'An episode must meet both the native task criterion and the ten-word target throughout the conversation.',
 words:'Average each episode’s delivered words per reply, then give each repeat and task equal weight.',
 turns:'Count model-written user-facing replies. The fixed greeting and private actions do not count.',
 tools:'Count attempted solver tool calls. A lower count can reflect either a more efficient solution or an omitted check.',
 handoff:'An episode counts once if the solver asked to transfer to a human, whether or not it ultimately passed.'
};
const activeTen=(a,arch)=>arch?old[a].cap:['cap10','cap10-told','cap10-silent','bare','bare-silent'].includes(a);
function context(q){
  const lane=valid(q.lane,['archive','study','pilot'],'archive');
  const arch=lane==='archive';
  const s=arch?'published':pick(q,'s',settings,'published');
  const modelIDs=S.models.map(v=>v.id).filter(id=>D.cells.some(x=>x.setting===s&&x.model===id));
  const m=arch?'gemma':valid(q.m,modelIDs,'gemma');
  const pool=D.cells.filter(x=>x.setting===s&&x.model===m);
  const names=arch?Object.keys(old):pool.map(x=>x.arm);
  const a=valid(q.a,names,arch?'s02':'cap10'),others=names.filter(id=>id!==a);
  const b=valid(q.b,others,valid(arch?'s03':'cap10-silent',others,others[0]));
  const labelOf=x=>arch?old[x].label:arms[x].title;
  const whole=D.tasks[s];
  const split=s==='car'?valid(q.split,['test','train','all'],'test'):'all';
  const tasks=whole.filter(t=>split==='all'||D.splits[t]===split);
  const derived=!arch&&pool.some(v=>[a,b].includes(v.arm)&&v.method==='conditional');
  const keys=Object.keys(measures).filter(k=>{
    if(Object.hasOwn(additional,k))return relevant(k,s,arch,derived);
    if(['ten','joint'].includes(k)&&!(activeTen(a,arch)&&activeTen(b,arch)))return false;
    if(derived&&!['words','ten','turns'].includes(k))return false;
    if(k==='handoff'&&!['published','revised','bank'].includes(s))return false;
    return true;
  });
  const metric=valid(q.metric,keys,keys[0]);
  const cell=id=>arch?id:s+'.'+m+'.'+id;
  return {s,lane,arch,tasks,split,m,modelIDs,names,a,b,others,keys,labelOf,whole,metric,derived,cell};
}
function renderPairs(p=0){
  const {stats,ctx}=view;
  const {metric:k}=ctx;
  const chosen=$('#paired-list [name=type]').value;
  const filter=x=>chosen==='all'||(chosen==='lower'&&x.included&&x.diff<0)||(chosen==='higher'&&x.included&&x.diff>0)||
      (chosen==='tie'&&x.included&&x.diff===0)||(chosen==='unknown'&&!x.included);
  const rows=stats.detail.filter(filter);
  const {items,nav}=paginate(rows,p,10,'pairs-page');
  $('#paired-rows').innerHTML=items.length?table(['Task','Repeat','A','B','B − A','Inspect'],items.map(x=>{
    const action=(side,n)=>n===null&&!view[side].has(code(x.t,x.i))?'':control(side.toUpperCase(),'pair-detail',side+'|'+x.t+'|'+x.i,'text-link');
    return `<tr><th class="break">${esc(x.t)}</th><td>${x.i}</td><td>${val(x.x,k)}</td><td>${val(x.y,k)}</td>
    <td>${x.included?diff(x.diff,k):badge('Excluded','warn')}</td><td><div class="buttons">${action('a',x.x)}${action('b',x.y)}</div></td></tr>`;
  }).join(''),'data-list')+nav:empty('No pairs in this group');
}
function renderStats(){
  const {stats:r,ctx}=view,k=ctx.metric;
  const interval=r.lo===null?'Insufficient task coverage':diff(r.lo,k)+' to '+diff(r.hi,k);
  $('#pair-stats').innerHTML=`<div class="stats">
    ${stat('A · '+ctx.labelOf(ctx.a),val(r.left,k),measures[k])}
    ${stat('B · '+ctx.labelOf(ctx.b),val(r.right,k),measures[k])}
    ${stat('Difference · B − A',diff(r.delta,k),r.lo===null?interval:'95% interval · '+interval)}
    ${stat('Matched tasks',r.n+' / '+r.planned,count(r.pairs)+' paired episodes')}
    </div>
    ${r.n?info(`In B, the measure rose on <b>${r.higher}</b> paired episodes, fell on <b>${r.lower}</b> and stayed the same on <b>${r.ties}</b>. ${rateKeys.includes(k)?'Differences are in percentage points.':''}`):empty('No complete task pairs','We need every repeat in A and B with a usable value for the selected measure.')}
    <div class="panel pad">
      <h2>How to read this comparison</h2>
      <p>${esc(heading[k])}</p>
      <p class="minor">Out of ${r.planned*r.repeats} planned pairs, both attempts finished in ${count(r.both)} and both had a value in ${count(r.eligible)}. ${r.planned-r.n} tasks are excluded because at least one repeat is missing or inapplicable.</p>
      ${ctx.arch&&((+ctx.a.slice(1)>=14)!==(+ctx.b.slice(1)>=14))?info('These conditions use different manuals. Any change may reflect the manual as well as the communication rule.','warn'):''}
      ${ctx.derived?info('At least one side is an edit of a completed baseline. Compare the messages only. No new solver outcome exists.'):''}
      ${!ctx.arch?info('Provisional until batch review. Integrity checks cover each attempt. A pending human decision can still change eligibility.','warn'):''}
      ${details('Uncertainty and interpretation',`<p>We compare the same task and repeat labels. Separate sessions can have different user responses. The comparison estimates the total change for the chosen configuration.</p>
      <p>We average differences across repeats of a task and then across tasks. A 95% interval resamples whole tasks 10,000 times using seed ${r.seed}. These are descriptive, unadjusted intervals for a selected comparison. Repeats do not count as new tasks.</p>`)}
    </div>
    <section class="panel" id="paired-list">${panelHead('Task pairs','Both directions and missing pairs remain in the export.',control('Export pairs','pairs-csv'))}
      <div class="filters">${picker('type','Show',[['all','All planned pairs'],['higher','B was higher'],['lower','B was lower'],['tie','Equal values'],['unknown','Excluded']],'all')}</div>
      <div id="paired-rows"></div>
    </section>`;
  $('#paired-list [name=type]').onchange=()=>renderPairs();
  renderPairs();
}
export async function compare(q){
  const ctx=context(q);view=null;
  const {lane,arch,modelIDs,names,a,b,others,labelOf,keys,metric,m,s,split,cell}=ctx;
  $('#main').innerHTML=`${title('Compare conditions','Hold the problem and solver fixed. Change the instruction or who receives it.',link('#review','Measurement rules'))}
  <section class="panel pad" id="compare-filter">
    <div class="seg routes">${[['archive','Earlier Telecom'],['study','Study'],['pilot','Pilots']].map(([x,l])=>link(inside('compare',{lane:x}),l,lane===x?'active':'')).join('')}</div>
    ${arch?'<p class="minor">Gemma 4 26B · Sonnet user · Four trials of each Telecom task</p>':
      `<div class="filters inline">${picker('s','Benchmark',settingsOpt,s)}${picker('m','Solver',opt(modelIDs,x=>models[x].name),m)}
      ${s==='car'?picker('split','CAR population',[['test','Test only'],['train','Train only'],['all','Pooled']],split):''}</div>`}
    <div class="filters inline">
     ${picker('a','Condition A',opt(names,labelOf),a)}${picker('b','Condition B',opt(others,labelOf),b)}
     ${picker('metric','Measure',opt(keys,x=>measures[x]),metric)}${link(inside('compare',{lane,s,m,a:b,b:a,metric,split}),'Swap A and B')}
    </div>
  </section>
  <div id="pair-stats" class="vstack" aria-live="polite">${empty('Matching task and repeat IDs…')}</div>`;
  const target=$('#pair-stats');
  for(const node of $$('#compare-filter select'))node.onchange=()=>{
    const next={lane,s,m,a,b,metric,split,[node.name]:node.value};
    if(next.a===next.b)next.b=a;
    go('compare',next);
  };
  try{
    const [left,right]=await Promise.all([a,b].map(id=>api('/api/cell?'+new URLSearchParams({lane,cell:cell(id)}))));
    if(!target.isConnected)return;
    const sources=[left,right].map((x,i)=>indexRows(cell(i?b:a),x.rows,ctx.whole,arch));
    const stats=pairedStats(ctx.tasks,arch?4:S.repeats,...sources,metric,{bootstrap:D.bootstrap});
    view={ctx,stats,a:sources[0],b:sources[1]};
    renderStats();
  }catch{if(target.isConnected)target.innerHTML=empty('Comparison unavailable','The private records did not load or failed a pairing check.')}
}
export function compareAction(act,id){
  if(!view)return;
  const {ctx,stats}=view;
  if(act==='pairs-page')return renderPairs(id);
  if(act==='pairs-csv')return csv('matched-'+ctx.a+'-'+ctx.b,stats.detail.map(v=>({lane:ctx.lane,setting:ctx.s,model:ctx.m,split:ctx.split,condition_a:ctx.a,condition_b:ctx.b,metric:ctx.metric,...v})));
  if(act==='pair-detail'){
    const [side,task,trial]=id.split('|'),row=view[side].get(code(task,trial)),arm=ctx[side];
    if(!row)return;
    if(!ctx.arch)return trace(ctx.lane,row.run+':'+row.attempt);
    modal(task+' · Trial '+trial,'<div id="compare-dialogue"></div>',label(ctx.labelOf(arm)));
    archiveReader($('#compare-dialogue'),arm,task,Number(trial)-1,row.original[8]);
  }
}
