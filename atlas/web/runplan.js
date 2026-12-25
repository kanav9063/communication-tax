import {coverageTable} from './coverage.js';
import {workerTable} from './workers.js';
/** Priority is based on the question a comparison answers, never past outcomes. */
import {D,S,P,$,live,rec,stat,count,pc,link,inside,title,panelHead,info,table,details,usd,fmt,sum} from './shared.js';

function slice(query) {
  const cells=D.cells.filter(c=>c.wave===query.w && (!query.s||c.setting===query.s));
  const n=c=>c.n*S.repeats;
  return {
    planned:sum(cells,n),
    solves:sum(cells,c=>c.method==='solver'?n(c):0),
    edits:sum(cells,c=>c.method==='conditional'?n(c):0),
    done:sum(cells,c=>rec(c.cell)?.done||0),
    incomplete:sum(cells,c=>rec(c.cell)?.unresolved||0),
  };
}

const primary=[
  ['published','Telecom · published','Who sees the writing rule?'],
  ['revised','Telecom · revised','How much depends on the manual?'],
  ['bank','Banking','What evidence reached the solver before an account change?'],
];

const breadth=[
  ['sql','SQL · full specification','Does it verify the query?'],
  ['hil','SQL · questions allowed','Did it ask for and obtain missing facts?'],
  ['opening','Coding · opening only','Can the solver infer the missing details?'],
  ['dialogue','Coding · dialogue','Does it ask the developer before editing?'],
  ['verified','Coding · full issue','Does it test the submitted patch?'],
  ['pro','Coding · Pro','What changes on a different set of repositories?'],
  ['car','CAR · Base','Does it clarify a request before acting?'],
];

function section(name,description,inputs) {
  const show=v=>live.ready?count(v):'—';
  const rows=inputs.map(([s,label,why,w='P0'])=>{
    const k={w,s},r=slice(k);
    return `<tr><th>${link(inside('matrix',k),label,'text-link')}<small>${why}</small></th>
      <td data-label="Solves">${count(r.solves)}</td><td data-label="Final edits">${count(r.edits)}</td>
      <td data-label="Closed / planned">${show(r.done)} / ${count(r.planned)}</td><td data-label="Incomplete">${show(r.incomplete)}</td></tr>`;
  }).join('');
  return `<section class="panel runlist">${panelHead(name,description)}
    ${table(['Comparison','Solves','Final edits','Closed / planned','Incomplete'],rows,'data-list')}</section>`;
}

export function runplan(){
  const main=primary.map(([s])=>slice({s,w:'P0'}));
  const planned=sum(main,c=>c.planned),done=sum(main,c=>c.done),incomplete=sum(main,c=>c.incomplete);
  const active=[...primary,...breadth].map(([s])=>slice({s,w:'P0'}));
  const groups=[...active,slice({w:'P1'}),slice({w:'P2'})];
  if(sum(groups,x=>x.planned)!==P.comparisons)throw Error('Incomplete plan');
  const time=D.estimates;
  $('#main').innerHTML=`${title('Run plan','Start with the same problem, solver and customer. Change only how the writing request reaches the model.',link('#quality','Readiness checks'))}
  <div class="stats overview-stats" id="core-stats">
    ${stat('Main comparisons',count(planned),'Two solvers · two repeats')}
    ${stat('Closed',live.ready?count(done):'—',live.ready?pc(done,planned)+' of main assignments':'Sync unavailable')}
    ${stat('Incomplete',live.ready?count(incomplete):'—','Retained without a score')}
    ${stat('Awaiting receipt',live.ready?count(planned-done-incomplete):'—','Includes blocked, open and unsynced work')}
  </div>
  <div class="vstack">
    ${info('Counts come from the last synchronized study receipts. They include correct and incorrect answers. Pilots, scripted checks and the retired “Be concise” pair are separate. A closed record can still need review.')}
    ${workerTable()}
    ${coverageTable()}
    ${section('1 · Main comparisons','Gemma 4 26B and Haiku 5.5. The same 154 Telecom faults appear under both manuals. Banking adds 96 distinct cases.',primary)}
    <section class="panel pad"><h2>One comparison at a time</h2>
      <p>Compare the original prompt and a spelling control with five ways of requesting shorter replies. We test Minimize, the 25/100 guideline, Caveman, a ten-word limit and a ten-word limit with additional formatting rules.</p>
      <p>The solver either gets the rule directly or writes a draft for a separate call to the same model. In Silent, only the editor knows the rule. The user sees the edit and replies to the solver, which keeps its draft.</p>
      <p>On published Telecom, compare Silent with Told, where the solver knows about the editor. Sham Told gives the same notice and sends the original. Test these notices for Minimize and the bundled ten-word rule. A spelling notice checks sensitivity to the announcement.</p>
      <div class="buttons">${link('#architecture','Follow one message')}${link('#prompts','Read the prompts')}${link('#goals?s=published&m=haiku&target=bare','See a matched comparison')}</div>
    </section>
    ${section('2 · Other task designs','Compare the same 30 SQL problems and the same 45 coding issues across their respective settings. Pro uses 51 different issues. Keep the 50 training and 50 test cases in CAR separate.',breadth)}
    ${section('3 · Model and preference comparisons','These can progress independently when capacity and checks allow.',[
      [null,'Additional solvers','Opus, Neon, Scout and Maverick on published Telecom. Availability depends on endpoint checks.','P1'],
      [null,'Additional preferences','Fourteen requests, each direct and edited, across published Telecom, CAR, full-issue and dialogue coding.','P2']
    ])}
    <section class="panel pad">
     <h2>When a result counts</h2>
     <p>Record the instruction, the message the user received, the solver’s actions and the task outcome. A shorter answer can still miss the limit. Report the share meeting both goals on the same assignments.</p>
     <p>Without a conversation, an editor can only change the final message of a completed baseline. Link the edit to that baseline. No new task score is possible.</p>
     ${details('What happens on a failure?',`<p>Keep incorrect answers and all failed attempts. Check the original journal and a restored copy. An empty provider response remains incomplete. Broken graders, missing records or repeated failures pause the affected group. Never change a model or a prompt inside a comparison.</p>`)}
     ${details('How much time is reserved?',`<p>The Dec 25 forecast, based on 1,347 early assignments, allows about $8,036 for the main comparisons including a 15% reserve. Applying that revision to the original plan yields about $21,628 for the full roster. The estimated minimum is 83 hours at ten minutes per coding task or 115 hours at twenty. Actual wall time can be longer. The original calculator estimates ${fmt(time.planning.wall)} hours and ${usd(time.planning.api)} in API usage. The slow scenario is ${fmt(time.slow.wall)} hours and ${usd(time.slow.api)}. These assume available endpoints, ready images and sufficient capacity. They exclude manual review. Current throughput and billing can differ.</p>${link('#capacity','Adjust capacity assumptions','text-link')}`)}
     <div class="buttons">${link('#behavior','Actions by benchmark')}${link('#review','Scoring and audit')}</div>
    </section>
  </div>`;
}
