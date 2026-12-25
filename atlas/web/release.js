import {D,S,P,$,esc,count,pc,link,control,table,badge,panelHead,details,picker,pick,title,info,saveJSON,external,label,short,tally,list} from './shared.js';
const c=D.checks;
export function quality(){
  const r=c.routes,archive=c.legacy,smoke=c['tau-flow'];
  const gates=[
   ['Pinned task inventory','Checked','All 750 entries map to 476 problems. Compare the two Telecom manuals, two SQL modes and three issue views using the same underlying IDs. The 51 Pro problems form a separate set. Changing the solver, prompt and repeat preserved the loaded problem for every entry.',['sources','bindings','environment']],
   ['Assignments and pairing','Checked',count(P.comparisons)+' unique IDs across 570 combinations. All 6,624 conditional edits share a worker with their original solve. Each task’s second repeat moves to a different planned worker.','placement'],
   ['Telecom and Banking','Partial','All 154 Telecom initial states matched across manuals. Zero passed without a repair. All 97 banking environments initialized and 96 enter the matrix. '+smoke.n+' scripted paths exercised the native turn loop. The simulator is a separate live check.',['tau','tau-flow']],
   ['Banking retrieval','Checked','For each of 96 accounts we repeated one search and one grep in fresh processes. All documents, scores and ordering matched. The tool includes a timing line that changed in '+c.banking.counts.timing_only+' pairs. Every trace preserves the full text the solver saw.','banking'],
   ['CAR state and policy','Partial','All 100 reference paths reached the target state and used the expected tools. Eight empty paths passed state alone. The upstream output component was unset in this fixture. Three training references still violated an automatic policy rule. Two needed an extra lookup and one needed a different grouping of calls. All three corrections passed. Check the live driver and policy judge separately.',['car','car-flow']],
   ['SQL and analyst questions','Partial','Both SQL modes agree on all 30 underlying problems. Each rejected a wrong answer and an empty submission. Missing databases produced 30 infrastructure errors. Then 120 scripted runs exercised actual grading, including 90 questions with a scripted judge.',['sql','sql-flow','channels','portable']],
   ['Repository grading','Blocked','For 45 matched issues we compared the official and independent graders on 224 synthetic reports. For 51 Pro issues we verified 511 release files and 102 synthetic reports. We also tested 135 synthetic logs using 7,614 real Verified test IDs and rejected 102 empty Pro reports. The image check replayed '+c['image-flow'].counts.control_replays+' simulated control reports and rejected '+c['image-flow'].counts.rejections+' invalid reports across 96 issues. A separate offline toy repository passed only for the correct repair. No official issue images have qualified yet.',['image-flow','swe','parse','pro','pro-parse','checkout','repo-flow','code']],
   ['Message routing','Checked',r.cells+' scripted runs cover every scheduled combination. Checked '+count(r.editor_calls)+' editor calls and '+count(r.tools)+' tools. The adapter checks also reproduced their earlier results in fresh containers. No external model calls were made in these fixtures.',['routes','repeat']],
   ['Worker and model client','Checked','The host reconstructed '+c.relay.counts.requests+' requests from the journal during ten separate scripted runs in six settings. These included the five key Telecom conditions. Only Silent and Told invoked the editor in those five runs. All '+c.relay.counts.restored_scores+' scores reopened successfully.','relay'],
   ['Grade evidence','Checked',count(c.grades.counts.total)+' scripted records cover all ten settings. We changed the reported outcome, the input fingerprint or its supporting evidence, one at a time. The independent checks rejected all '+count(c.grades.counts.challenges)+' changes, even when the final outcome agreed with the altered grade. Derived edits have no new task grade.','grades'],
   ['History and recovery','Checked','Recovered '+count(c.load.verified)+' synthetic records with '+count(c.load.events)+' events and '+count(c.load.scores)+' scores from local backups. A 570-record sample also survived transfer to a separate machine and back. The publisher also verified '+count(c.mirror.score_ids)+' grade IDs after replay and rejected a missing grade list. Production backups still need space and retention checks.',['load','replica','projection','mirror']],
   ['Batch review','Checked','The offline review scanned '+count(c.review.assigned)+' attempts from '+c.review.shards+' files in eight batches. It selected '+count(c.review.required)+' for inspection. With one Opus file missing, it reported '+c.review.missing_detected+' absent runs. A duplicate file was rejected. No human verdicts have been recorded for these fixtures.',['review']],
   ['Archive verification','Checked',count(archive.regraded)+' scores independently regraded and '+count(archive.word_matches)+' length records reconciled. The reader pairs '+count(c.reader.counts.reply)+' delivered replies and '+count(c.reader.counts.tool)+' solver tool calls with those records. This is earlier evidence only.',['legacy','reader']],
   ['Provider and scale readiness',c.live?.state||'Pending',c.live?.summary||'Confirm endpoint access, tool calls, actual reasoning fields, request prices and observed quotas with small live probes. A one-case pilot cannot establish sustained throughput.',c.live?'live':null]
  ];
  $('#main').innerHTML=`${title('Readiness checks','The checklist distinguishes native benchmark checks, scripted routing and provider tests.',control('Save receipts','checks-json'))}
    ${info('<b>Hold the full launch.</b> A passing fixture verifies a code path. Each environment still needs a live end-to-end check, valid grading evidence and capacity confirmation.','warn')}
    <section class="panel pad">
    ${gates.map(([h,state,text,k])=>`<div class="gate"><div>${badge(state,state==='Checked'?'ok':state==='Blocked'?'stop':'warn')}</div><div><h3>${h}</h3><p>${esc(text)}</p>
      ${(k?[k].flat():[]).map(key=>details('Inspect '+key+' record',`<pre>${esc(JSON.stringify(key==='sources'?D.sources:c[key],null,2))}</pre>`)).join('')}</div></div>`).join('')}
    </section>
    <section class="panel pad"><h2>What blocks a model batch?</h2>
    ${list(['Compare expected run IDs with all attempts. Keep missing IDs visible and separate infrastructure failures from task failures.',
     'Stop for a missing grade, changed task, broken history, unauthorized editor action or incomplete tool pair. Preserve the evidence and investigate before retrying.',
     'Use automatic checks on every trace. Review required incidents and the seeded sample before signing off on that batch.',
     'Restore an independent backup and verify hashes. A corrupt file, unreadable response or pending review keeps the batch open.'])}
     <div class="buttons">${link('#review','Read review rules','button')}${link('#traces?lane=example','See a recorded fixture','button')}</div></section>
    <section class="panel pad"><h2>Reproducibility</h2>
       <div class="code-head">${label('Catalog fingerprint')}${control('Copy','copy',D.plan,'text-link')}</div><pre>${D.plan}</pre>
       <div class="code-head">${label('Worker map fingerprint')}${control('Copy','copy',P.map_hash,'text-link')}</div><pre>${P.map_hash}</pre>
       ${external(S.references.github+'/atlas','Public methods and tests','text-link')}</section>`;
}
const rubricNames={hinglish:'Hinglish',communication:'Clarity',fidelity:'Fidelity',integrity:'Run integrity'};
export function review(q){
  const k=pick(q,'metric',D.rubrics,'hinglish'),rubric=D.rubrics[k];
  $('#main').innerHTML=`${title('Metrics and review','Keep task performance, communication and behavior separate. Save the underlying events so a new metric can be added later.',control('Export rubrics','rubrics'))}
  <section class="panel">
    ${panelHead('What to report','Each denominator belongs beside its score.')}
    ${table(['Measure','Unit','Rule'],[
      ['Task score','Solver episode','Native reward, with the numbers of scheduled, completed, failed and missing runs. Conditional edits have no new score.'],
      ['Visible length','Delivered reply','Count nonempty whitespace-delimited words in generated user-facing messages. Exclude the scripted opener, code artifacts and private tool traffic.'],
      ['Ten-word compliance','Reply and episode','Report the fraction of replies with 1–10 words, plus the fraction of episodes satisfying the limit throughout. No generated reply means no length score.'],
      ['Joint success','Eligible episode','Task score multiplied by the indicator that every reply fits. Report inapplicable and missing cases. Use this only where a ten-word target is active.'],
      ['Behavior','Action or episode','Use the benchmark-specific check, lookup or repair count. A decrease in checks alone cannot establish a decline in quality.'],
      ['Time and price','Request and episode','Include attempts, solver, editor, simulator and judges. Compare totals per task and per successful task, including any retries.']
    ].map(r=>`<tr><th>${r[0]}</th><td>${r[1]}</td><td>${r[2]}</td></tr>`).join(''),'wide-copy')}
   </section>
   <section class="panel pad"><h2>Review an earlier run without repeating it</h2>
    <p>For communication judgments, hide the model, condition, task grade and private reasoning. Show a reviewer the user-visible exchange. For fidelity, include the corresponding original drafts. An integrity reviewer inspects the full journal on the worker.</p>
    <div class="seg routes">${Object.entries(rubricNames).map(([id,label])=>link('#review?metric='+id,label,id===k?'active':'')).join('')}</div>
    <h3 class="question">${esc(rubric.question)}</h3><p>${esc(rubric.instruction)}</p>
    <div class="scale">${rubric.anchors.map((a,i)=>`<div><b>${rubric.scale[i]}</b><span>${esc(a)}</span></div>`).join('')}</div>
    <p class="minor">Version 1. A judgment cites event numbers and gives a rationale. Record “unassessable” separately from zero. A correction creates a new version.</p>
   </section>
   <section class="panel pad"><h2>After each model batch</h2><dl class="defs">
    <dt>Full rehearsal</dt><dd>${count(c.review.assigned)} scripted attempts, ${count(c.review.required)} selected for review across eight batches. All eight remained open without human decisions.</dd>
    <dt>All attempts</dt><dd>Reconstruct the solver and customer histories. Check the exact prompt, editor calls, private action arguments, tool pairs, usage, output status and grade. Verify the event chain and attachments.</dd>
    <dt>Required review</dt><dd>Inspect failures, retries, missing messages, tool errors, missing model versions, changes to numbers or qualifiers, and every quarantined trace. A flag is a reason to look at the trace.</dd>
    <dt>Stratified sample</dt><dd>Sample at least one or 2% rounded up, whichever is larger, per setting, solver, condition, repeat and outcome. Include additional samples of flagged runs and bilingual checks for Hinglish.</dd>
    <dt>Reporting</dt><dd>Use paired task differences. Average repeats within task and resample whole tasks. Report incomplete pairs and both directions of change. Preserve negative, null and positive findings.</dd>
   </dl>
   ${info('A user-visible message can get shorter while the agent also changes its investigation. To separate these effects, examine private actions and compare Silent, Told and Sham Told on the same tasks.')}
   </section>`;
}
export function releaseAction(act){
  if(act==='checks-json')saveJSON('checks',{plan:D.plan,sources:D.sources,checks:c});
  if(act==='rubrics')saveJSON('rubrics',D.rubrics);
}
