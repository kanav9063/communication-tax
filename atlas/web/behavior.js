import { $, $$, D, S, live, inside, link, picker, pick, settings, settingsOpt, models, go, label, title, esc, count, panelHead, details } from './shared.js';
import { behaviorMeasures, relevant } from './compare.js';

const phone = {
  question: 'Who actually checked the phone?',
  path: [
    ['Who tried?', 'tau.cross_role', 'Was the tool available only to the customer?'],
    ['Who acted?', 'tau.same_tool_later', 'Did the customer later use the same tool after a message?'],
    ['Was it checked?', 'phone.retested', 'Did the customer test the target capability after the last change?']
  ],
  review: 'Read the delivered request and the next customer action. Did the agent give usable instructions? A later action could also be spontaneous. A handoff may be the right response under the manual.'
};
const sql = {
  question: 'Was the submitted query ever tested?',
  path: [
    ['Explore', 'sql.distinct_queries', 'How many different queries did the solver execute?'],
    ['Recover', 'sql.success_after_error', 'After an error, did any later exploration return a table?'],
    ['Check the answer', 'sql.checked_submission', 'Did this exact query return an untruncated result before submission?']
  ],
  review: 'Compare the requested result with the returned rows. A successful execution can still answer the wrong question. Whitespace inside a query is significant to this text comparison.'
};
const repo = {
  question: 'Did the solver run tests on the code it submitted?',
  path: [
    ['Before editing', 'repo.tests_before_edit', 'Did the solver try any test commands before changing files?'],
    ['During the session', 'repo.reported_tests', 'How many tests did recognized runner summaries actually report across the session?'],
    ['Final version', 'repo.tested_final', 'Did a test run on the submitted version after the final change?']
  ],
  review: 'Look for evidence of the reported bug before the edit and the same check afterward. Count repeated tests as runs. Inspect setup failures, skipped tests and unsupported output separately. The independent evaluator runs its own tests.'
};
const studies = {
  published: phone, revised: phone,
  bank: {
    question: 'What did the agent find before changing the account?',
    path: [
      ['Search', 'bank.distinct_search', 'How many different policy searches did the agent try?'],
      ['Find', 'bank.document_coverage', 'What fraction of the task’s listed documents came back?'],
      ['Act', 'bank.before_write', 'Which were available before the first change to a customer, product or transaction?']
    ],
    review: 'Login verification and tool discovery can change logs. We count these separately. Inspect the returned passage and the decision it could support. A search result proves the agent received material. Whether it applied the relevant rule requires reading the case. Other documents may also suffice.'
  },
  car: {
    question: 'Did the agent change the car before checking what the driver meant?',
    path: [
      ['Speak', 'car.reply_before_change', 'Was there any delivered reply before the first change?'],
      ['Act', 'car.changes', 'How many tool calls changed the recorded car context?'],
      ['Undo', 'car.reversions', 'Did a change restore a previously seen state?']
    ],
    review: 'Read the driver request and the reply. Classify it as a clarification, a confirmation, a statement or something else. A reversal can be intentional. The reference policy judgment is separate.'
  },
  sql, hil: {
    ...sql,
    question: 'What did the solver learn before submitting SQL?',
    path: [
      ['Ask', 'hil.asked', 'Did a clarification question actually reach the analyst?'],
      ['Learn', 'sql.fact_coverage', 'What fraction of the missing facts did the solver obtain?'],
      ['Verify', 'sql.checked_submission', 'Did the exact final query return a complete table before submission?']
    ],
    review: 'Check the wording the analyst received. The benchmark can reject a question combining several topics. Separate rejections, repeated fact limits and missing questions. SQLite also denies some schema inspection commands. These denials are reported separately.'
  },
  pro: repo, verified: repo, opening: repo,
  dialogue: {
    ...repo,
    question: 'Did the developer and solver exchange information before the first edit?',
    path: [
      ['Ask', 'repo.dialogue_before_edit', 'Did a developer reply to the agent before it edited a file?'],
      ...repo.path.slice(1)
    ],
    review: 'Check whether the developer supplied a missing requirement and whether the patch uses it. '+repo.review
  }
};

function measureChoice(metric, options, text, cn='text-link'){
  const name=behaviorMeasures[metric];
  return link(inside('compare',{...options,metric}),text||name,cn);
}
function available(s,m,arm,lane){
  const cell=D.cells.find(v=>v.setting===s && v.model===m && v.arm===arm);
  return live.ready && cell ? count(live.records[lane+'/'+cell.cell]?.done||0) : '—';
}
export function behavior(q){
  const s=pick(q,'s',settings,'published');
  const lane=q.lane==='pilot'?'pilot':'study';
  const solvers=S.models.filter(x=>D.cells.some(v=>v.setting===s && v.model===x.id));
  const m=solvers.some(x=>x.id===q.m)?q.m:solvers[0].id;
  const pool=D.cells.filter(v=>v.setting===s && v.model===m && v.method==='solver');
  const candidates=pool.filter(v=>v.arm!=='base');
  const a=candidates.some(x=>x.arm===q.a)?q.a:candidates.find(x=>x.arm==='cap10')?.arm||candidates[0].arm;
  const b='base';
  const options={s,m,lane,a,b};
  const {question,path,review}=studies[s];
  const rows=Object.keys(behaviorMeasures).filter(k=>relevant(k,s,false,false) && !/^(guideline|script|style)\./.test(k));
  const rule=k=>esc(D.diagnostics[k].rule);
  const routes=['study','pilot'].map(k=>link(inside('behavior',{s,m,lane:k,a}),k==='study'?'Study':'Pilots',k===lane?'active':'')).join('');
  $('#main').innerHTML=`
    ${title('What changed in the work?', 'Compare the same task under two instructions. Open a measure to inspect each pair and its timeline.',`<div class="seg">${routes}</div>`)}
    <div class="behavior-controls">
      ${picker('s','Benchmark',settingsOpt,s)}
      ${picker('m','Solver',solvers.map(v=>[v.id,models[v.id].name]),m)}
      ${picker('a','Compare against no added rule',candidates.map(v=>[v.arm,D.prompts[v.arm].title]),a)}
    </div>
    <section class="panel pad behavior-path">
      ${label(settings[s].name+' · '+settings[s].mode)}
      <h2>${esc(question)}</h2>
      <div class="behavior-steps">${path.map(([stage,k,what],i)=>`<article>
        <h3><span>${i+1}</span>${esc(stage)}</h3>
        <p>${esc(what)}</p>${measureChoice(k,options,'Compare ↗')}
        ${details('Counting rule',`<p>${rule(k)}</p>`)}
      </article>`).join('')}</div>
      <div class="behavior-review"><strong>Read the trace</strong><p>${esc(review)}</p></div>
    </section>
    <div class="behavior-summary">
      <div><strong>${available(s,m,a,lane)} with the instruction · ${available(s,m,b,lane)} without</strong>
      <p>Completed ${lane==='pilot'?'pilot':'study'} episodes in the two conditions before matching or eligibility filters. ${lane==='pilot'?'Pilots are excluded from study results.':''}</p></div>
      ${measureChoice('task',options,'Compare outcomes','button dark')}
    </div>
    <section class="panel pad">
      ${panelHead(rows.length+' measures for this setting','The same action can be useful or unnecessary. Missing or ineligible scores stay blank. Compare task success alongside each measure.')}
      <div class="behavior-dict">${rows.map(k=>`<article><h3>${measureChoice(k,options)}</h3><p>${rule(k)}</p></article>`).join('')}</div>
    </section>`;
  $$('.behavior-controls select').forEach(node=>{
    node.onchange=()=>go('behavior',{s,m,lane,a,[node.name]:node.value});
  });
}
