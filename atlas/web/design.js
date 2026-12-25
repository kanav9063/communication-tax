import {D,S,$,esc,fmt,count,inside,link,control,table,badge,stat,panelHead,details,picker,search,pick,title,info,saveJSON,settingsOpt,modelOpt,promptsOpt,arms,settings,models,cells,settingName,goal,label,external,short,clip,go,params,armKeys,modal} from './shared.js';
import {eventList} from './evidence.js';
const routes=[
 ['base','No rule','What happens when we leave the benchmark prompt alone?','No style instruction','Off','Original message'],
 ['cap10','Direct','Does asking the solver to write shorter replies also change its work?','Ten-word rule','Off','Original message'],
 ['cap10-silent','Silent','Can a separate editing call change the reply while the solver works as usual?','No notice','Ten-word rule','Edited message'],
 ['cap10-told','Told','What changes when the solver learns that its replies will be shortened?','Editor notice','Ten-word rule','Edited message'],
 ['cap10-sham','Sham Told','Does the notice alone change behavior when the customer receives the original?','Editor notice','Off','Original message'],
 ['shamspell','Sham spelling','Does merely mentioning an editor have the same effect?','Spelling notice','Off','Original message']
];
function robot(type){
  const person=type==='User';
  const face=person?'<path d="M12 44c1-9 7-13 15-13s14 4 15 13" fill="#b8cbfa" stroke="#293e76"/><rect x="16" y="10" width="22" height="24" rx="11" fill="#fbcaad"/><path d="M14 23C11 10 21 5 27 6c10 0 15 5 14 18l-6-5-2-6c-3 5-10 7-19 10Z" fill="#253959"/><path d="M23 27q4 4 8 0" fill="none"/><path d="M8 24h11v6H8zM37 24h9v12h-9z" fill="#fff" stroke="none" opacity="0"/>':
   '<path d="M26 9v7" fill="none"/><circle cx="26" cy="8" r="3" fill="#fac46c"/><rect x="6" y="21" width="40" height="12" rx="4" fill="#8ecfc2"/><rect x="10" y="14" width="32" height="26" rx="9" fill="'+(type==='Solver'?'#a1d9ca':'#b6c9fd')+'"/><rect x="14" y="19" width="24" height="14" rx="6" fill="#fff"/>';
  return `<svg class="avatar" aria-hidden="true" viewBox="0 0 52 50"><g stroke="#193842" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round">${face}<circle cx="${person?23:21}" cy="${person?23:26}" r="1.2"/><circle cx="31" cy="${person?23:26}" r="1.2"/>
  ${type==='Communicator'?'<path d="m32 44 2-8 11-11 5 5-11 11z" fill="#ffcb74"/><path d="m42 28 5 5" fill="none"/>':''}</g></svg>`;
}
const channel=(title,sub,txt,cn)=>`<div class="node ${cn}">${robot(title)}<div><h3>${title}</h3><small>${sub}</small></div><strong>${txt}</strong></div>`;
export function architecture(q){
  const r=routes.find(x=>x[0]===q.a)||routes[2],a=r[0],k='published.gemma.'+a;
  const pr=arms[a],edit=!!pr.editor_prompt;
  const demo=D.examples[k];
  const d=demo.find(x=>x.kind==='draft'),e=demo.find(x=>x.kind==='delivery');
  $('#main').innerHTML=`${title('Solver and Communicator','Who receives the communication instruction? Switch between controls to follow one turn of the experiment.',link(inside('prompts',{a,s:'published'}),'Exact instructions'))}
   <section class="panel pad">
   <div class="seg routes">${routes.map(x=>link(inside('architecture',{a:x[0]}),x[1],a===x[0]?'active':'')).join('')}</div>
   <h2 class="question">${r[2]}</h2>
   <div class="flow">
   ${channel('Solver','Gemma · works on the task',r[3],a==='cap10'?'teal':pr.announcement?'notice':'')}
   <div class="wire"><span>Draft</span><i></i></div>
   ${channel('Communicator',edit?'Gemma · new call':'No editor call',edit?r[4]:'Bypassed',edit?'teal':'disabled')}
   <div class="wire"><span>${edit?'Edit':'Unchanged'}</span><i></i></div>
   ${channel('User','Simulated customer',r[5],'blue')}
   </div>
   <div class="loop"><span>Customer replies go directly to the solver</span></div>
   <div class="two-col flow-copy"><div><h3>Solver history</h3><p>Gemma keeps its full draft. It also sees its private tool calls and results.</p></div>
   <div><h3>Customer history</h3><p>${edit?'The customer sees the edited text. The editor receives one draft at a time, without tools or earlier turns.':'The customer sees exactly what the solver wrote. There is no intervening edit.'}</p></div></div>
   </section>
   <section class="panel pad">
    <div class="buttons">${label('Scripted routing check')}${badge('Synthetic','warn')}</div>
    <h2 class="question">“My photo won't send. I see an airplane icon.”</h2>
    <div class="two-col"><div class="quote"><b>Solver draft · ${d.words} words</b><p>${esc(d.text)}</p></div><div class="quote sent"><b>Customer sees · ${e.words} words</b><p>${esc(e.text)}</p></div></div>
    <p class="minor">The script supplies the same 15-word draft to check which message travels where. The recorded text here says nothing about how a live model follows instructions.</p>
    ${details('Inspect all message and tool events',eventList(demo,'all'))}
    ${link(inside('cell',{id:k}),'Open this planned condition','text-link')}
   </section>
   <section class="panel">${panelHead('What each comparison identifies','These six Telecom comparisons use the same task IDs and repeat labels.')}
   ${table(['Comparison','Held fixed','What changes'],[
    ['Direct vs No rule','Task and solver','The solver receives the writing instruction.'],
    ['Silent vs No rule','Solver instruction','The customer receives rewritten messages and may react differently.'],
    ['Told vs Silent','Editor and its target','The solver learns about the editor.'],
    ['Sham Told vs No rule','Original replies reach the user','The solver expects a rewrite that never occurs.'],
    ['Told vs Sham Told','Notice to the solver','The announced editor actually rewrites the message.'],
    ['Sham spelling vs Sham Told','A notice, with no editor','The announced editing objective changes.']
   ].map(r=>`<tr><th>${r[0]}</th><td>${r[1]}</td><td>${r[2]}</td></tr>`).join(''),'wide-copy')}
    <div class="panel-foot">${link('#archive','Inspect prior Telecom results','text-link')}</div>
   </section>
   <section class="panel pad"><h2>Which messages may change?</h2>
    <dl class="defs">
    <dt>Conversation</dt><dd>Each model-written message presented to a simulated user is eligible. The benchmark’s fixed greeting passes through untouched.</dd>
    <dt>HiL SQL</dt><dd>The editor can rewrite the question in <code>ask_human</code>. Its other arguments, the query and the returned facts stay intact.</dd>
    <dt>Private actions</dt><dd>Do not edit tool calls, shell commands, tool results, patches, SQL or text emitted alongside a private tool call.</dd>
    <dt>No user</dt><dd>Silent edits the final reply after work ends. It cannot change a test outcome. If no message exists, mark the edit inapplicable.</dd>
    <dt>Failure</dt><dd>If the editor fails, stop and record the failed attempt. Passing the draft through would change the assigned condition.</dd></dl></section>`;
}
const parts=[['instruction','Solver instruction'],['reminder','Reminder on the latest user turn'],['announcement','Notice to the solver'],['editor_prompt','Communicator instruction'],['history_template','History template']];
function exact(a,s){return !['published','revised','bank'].includes(s)&&D.neutral[a]||arms[a]}
function snippet(a,s){
  const p=exact(a,s),refs=D.cells.filter(c=>c.arm===a&&c.setting===s);
  const code=refs[0]?.prompt_hash;
  const has=parts.some(([k])=>p[k]);
  return `<article class="panel pad"><div class="buttons">${badge(refs.length?refs.length+' solvers':'Outside plan',refs.length?'ok':'warn')}${badge(refs[0]?.method==='conditional'?'Conditional edit':p.editor_prompt?'With editor':'No editor')}</div>
    <h2 class="big">${esc(p.title)}</h2>
    <p class="minor">${esc(p.source)}</p>
    ${!D.private_style.available&&a.startsWith('simple-skill')?info('The private instruction is absent in this public preview. Its placeholder works only in scripted fixtures. The registered hash identifies the original wording.','warn'):''}
    ${p.note?info(esc(p.note)):''}
    ${has?parts.filter(([k])=>p[k]).map(([k,n])=>`<div class="code-head"><h3>${n}</h3>${control('Copy','copy-prompt',a+':'+s+':'+k,'text-link')}</div><pre class="prompt">${esc(p[k])}</pre>`).join(''):info('The solver receives the original benchmark instructions. No additional text reaches either party.')}
    ${code?`<div class="flex"><small class="mono">SHA-256 · ${short(code)}</small>${control('Copy hash','copy',code,'text-link')}</div>`:''}
    <div class="buttons">${refs.length?link(inside('matrix',{a,s}),'Assigned runs','button'):''}${control('Save JSON','save-prompt',a+':'+s)}</div>
   </article>`;
}
export function prompts(q){
  const a=pick(q,'a',arms,'cap10'),s=pick(q,'s',settings,'published');
  const base=a.replace(/-(silent|told|sham)$/,'');
  const alts=armKeys.filter(x=>x===base||x.startsWith(base+'-')&&['silent','told','sham'].includes(x.slice(base.length+1)));
  const partner=a===base?base+'-silent':base;
  const pair=arms[partner]&&a!==partner;
  const compare=q.compare==='1'&&pair;
  $('#main').innerHTML=`${title('Prompt library','Twenty communication targets, two controls and five editor notices. See the exact text used in each of the 47 conditions.',control('Export prompts','save-prompts'))}
    <form class="filters panel" id="prompt-select">
    ${picker('a','Condition',promptsOpt,a)}${picker('s','Benchmark wording',settingsOpt,s)}
    ${pair?link(inside('prompts',{a,s,compare:compare?0:1}),compare?'Show selected only':'Compare paired route','button dark'):''}</form>
    ${alts.length>1?`<div class="seg routes">${alts.map(x=>link(inside('prompts',{a:x,s,compare:q.compare}),arms[x].title.split(' · ')[0],x===a?'active':'')).join('')}</div>`:''}
    <div class="${compare?'two-col':'one-col'}">${snippet(a,s)}${compare?snippet(partner,s):''}</div>
    <section class="panel pad"><h2>How instructions enter the conversation</h2>
    <dl class="defs">
    <dt>Customer</dt><dd>In both Telecom manuals and in Banking we assign the customer by task. Every solver meets the same customer under all instructions. The two repeats start fresh conversations with that customer.</dd>
    <dt>Direct</dt><dd>Append the instruction to the benchmark system prompt. Where specified, add a reminder to a copy of the latest user message on each solver call. The transcript stays unchanged.</dd>
    <dt>Silent</dt><dd>Use the native solver prompt. A separate call to the same model receives the editor instruction and one draft. Changing the benchmark can change the role description shown above.</dd>
    <dt>Told and Sham Told</dt><dd>Append the same notice to the solver in both. Only Told runs the editor. We test this for Cap 10 and Minimize words on published Telecom.</dd>
    <dt>25 / 100</dt><dd>A reply requesting an answer is intermediate. A declared final answer is final. Decide before sending, without consulting the user’s next turn.</dd>
    <dt>Voice and messaging</dt><dd>All responses are text. Compare voice and iMessage labels with the matched plain text control. No audio or messaging service is involved.</dd>
    </dl></section>`;
  $('#prompt-select').onchange=e=>go('prompts',{...Object.fromEntries(new FormData(e.currentTarget)),compare:q.compare});
}
export function modelPage(){
  $('#main').innerHTML=`${title('Model registry','Six proposed solvers on Vertex AI. The Communicator uses the same checkpoint as its solver. Sonnet supplies simulated users and specified grading calls.',link('#capacity','View cost model'))}
    <section class="panel">${panelHead('Endpoint plan','List prices in US dollars per million tokens. A blank cache rate receives no discount in the estimate.')}
    ${table(['Model','Scope','Endpoint identifier','Input','Cache read','Output'],[...S.models,{...D.planning.service.sonnet,...S.simulator,scope:'User / grader'}].map(m=>`<tr><th>${m.name}</th><td>${m.scope}</td><td class="mono break">${m.endpoint}</td><td>$${m.input}</td><td>${m.read==null?'—':'$'+m.read}</td><td>$${m.output}</td></tr>`).join(''),'data-list')}
    <p class="panel-foot">${external(S.references.partner,'Partner prices')} ${external(S.references.gemini,'Google prices')} ${external(S.references.thinking,'Reasoning support')}</p></section>
    ${info('Haiku requests exceeding 100,000 input tokens use the higher rate. The calculator applies the multiplier per affected request. Confirm endpoint access, version and native tools before dispatch.','warn')}
    <div class="two-col">${S.models.map(m=>`<section class="panel pad"><div class="buttons">${badge(m.publisher)}${badge(m.scope,m.scope==='Core'?'ok':'')}</div><h2 class="big">${m.name}</h2>
      <p class="minor">${esc(m.family)}</p><p>${esc(m.thinking)}</p>
      ${link(inside('matrix',{m:m.id}),D.cells.filter(c=>c.model===m.id).length+' scheduled combinations','text-link')}</section>`).join('')}</div>
    ${info('A family comparison can show whether a pattern transfers to a second checkpoint. It cannot establish the causal effect of model size. A reasoning summary, a reported token count and full returned text are separate records.')}`;
}
export function designAction(act,id){
  if(act==='save-prompts')saveJSON('prompt-catalog',{original:arms,neutralRole:D.neutral});
  if(act==='save-prompt'){const [a,s]=id.split(':');saveJSON(a+'-'+s,exact(a,s))}
  if(act==='copy-prompt'){const [a,s,k]=id.split(':');clip(exact(a,s)[k])}
}
