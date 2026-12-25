import {live,count,usd,sum,panelHead,table,badge,meter,details,info} from './shared.js';

const total=(rows,key)=>sum(rows,v=>v[key]);
const stamp=sec=>new Date(sec*1000).toISOString().slice(0,16).replace('T',' ')+' UTC';
const last=rows=>Math.min(...rows.map(v=>v.at));
const old=rows=>Date.now()/1000-last(rows)>7200;

export function workerBrief(){
  const rows=live.workers?.workers;
  if(!live.ready||!rows)return '';
  const running=rows.filter(v=>v.slots>0).length;
  return `<p class="worker-brief">At ${stamp(last(rows))}, ${running} of 4 workers had active batches. ${count(total(rows,'complete'))} study results recorded.${old(rows)?' Snapshot over two hours old.':''}</p>`;
}

export function workerTable(){
  const w=live.workers?.workers;
  if(!live.ready||!w)return info('Worker snapshot unavailable. The comparison tables below use independently copied records.');
  const at=last(w), done=total(w,'complete'), copy=total(w,'saved'), closed=total(w,'receipts');
  const warn=total(w,'issues'), unknown=total(w,'unknown');
  const paused=sum(w,v=>v.paused??0);
  const state=old(w)?'Snapshot over two hours old':warn?count(warn)+' alerts':'No active alert at check';
  const body=w.map(v=>`<tr>
    <th scope="row">VM${v.id}<small>${count(v.slots)} slots</small></th>
    <td data-label="Main results"><span><b>${count(v.core)}</b> / ${count(v.primary)}</span>${meter(v.core,v.primary)}</td>
    <td data-label="In progress">${count(v.running)}</td>
    <td data-label="Queued">${count(v.queued)}</td>
    <td data-label="Last hour">${count(v.hour)}</td>
    <td data-label="Incomplete">${count(v.incomplete)}</td>
    <td data-label="Review">${count(v.hold)}</td>
    <td data-label="Cost">${usd(v.cents/100)}</td></tr>`).join('');
  const receipts=w.map(v=>`<tr><th scope="row">VM${v.id}</th>
    <td data-label="Copied">${count(v.saved)} / ${count(v.receipts)}</td>
    <td data-label="Free memory">${count(v.memory)} GiB</td>
    <td data-label="Free disk">${count(v.disk)} GiB</td>
    <td data-label="Alerts">${count(v.issues)}</td></tr>`).join('');
  return `<section id="worker-snapshot" class="panel runlist">
    ${panelHead('Worker progress',stamp(at)+' · '+count(done)+' completed across all settings. The tables below update after the backup and scoring checks.',badge(state,old(w)||warn?'warn':'ok'))}
    ${table(['Worker','Main results','In progress','Queued','Last hour','Incomplete','Review','Cost'],body,'data-list')}
    ${paused?`<p class="worker-brief"><b>${count(paused)} assignments paused</b> after repeated simulator refusals. These remain in the plan and have no score. The incomplete column counts attempts that actually started.</p>`:''}
    <div class="panel-foot"><span><b>${count(copy)} / ${count(closed)}</b> records copied to a second server</span>
     <span>${count(total(w,'calls'))} requests · <b>${usd(total(w,'cents')/100)}</b> estimated API cost${unknown?' · '+count(unknown)+' bills missing':''}</span></div>
    <div class="worker-notes">${details('How to read this snapshot',`<p>The main column counts scored runs in both Telecom versions and Banking. Other columns include every setting. A wrong answer counts as a completed run. An incomplete attempt has no score. Review counts closed attempts awaiting investigation.</p>
     <p>In progress counts open journals. Queued counts untouched assignments in running batches. Last hour counts newly closed records, including failures. A slot can be between tasks. The remaining assignments have yet to enter a batch.</p>
     <p>Copies and API cost include closed study records from the retired prompts. They exclude pilots, open calls, review and VM charges. The original journal stays on its worker.</p>
     ${table(['Worker','Verified copies','Free memory','Free disk','Alerts'],receipts,'data-list')}`)}</div>
  </section>`;
}
