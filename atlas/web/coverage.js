/** Coverage readings are independent of the later upload of reviewable transcripts. */
import {D,live,table,count,sum,panelHead,details,info} from './shared.js';

const reasons=[
  'Banking case 005 · repeated simulator refusals',
  'CAR · simulator or judge reply failed format checks',
  'Scout and Maverick · endpoints unavailable',
  'Neon · editor did not reliably return a reply at the assigned limit',
  'Verified family · repository image has yet to pass both controls',
  'Pro · repository image has yet to pass both controls',
  'Gemma · too many incomplete submissions in the first Verified batch',
  'Gemma · dialogue pilot has yet to qualify',
  'Gemma · opening-only pilot has yet to qualify',
  'Gemma · Pro pilot check pending',
  'No graded baseline for a linked edit'
];
const stamp=at=>new Date(Math.min(...at)*1000).toISOString().slice(0,16).replace('T',' ')+' UTC';
const statuses=['Closed','Incomplete','Review','Running','Waiting','Blocked'];
const add=rows=>statuses.map((_,i)=>sum(rows,r=>i===5?sum(r.slice(i)):r[i]));
const holds=row=>reasons.map((why,i)=>[why,row[5+i]]).filter(([,n])=>n).sort((a,b)=>b[1]-a[1]);

export function blockedCount(id){
  const row=live.ready&&live.coverage?.cells[id];
  return row?sum(row.slice(5)):0;
}

export function cellAudit(id){
  if(!live.ready||!live.coverage?.cells[id])return '';
  const {at,cells}=live.coverage,row=cells[id];
  const summary=add([row]).map((n,i)=>n?count(n)+' '+statuses[i].toLowerCase():'').filter(Boolean).join(' · ');
  const why=holds(row).map(([label,n])=>label+' ('+count(n)+')').join('. ');
  return info('<b>Assignment check · '+stamp(at)+'</b><br>'+summary+(why?'<br>'+why+'.':'')+'<br>Trace uploads and assignment checks have separate timestamps.');
}

export function coverageTable(){
  if(!live.ready||!live.coverage)return '';
  const {at,cells}=live.coverage;
  const all=Object.values(cells), byMethod=key=>D.cells.filter(c=>c.method===key).map(c=>cells[c.cell]);
  const values=[['Independent solves',add(byMethod('solver'))],['Linked edits',add(byMethod('conditional'))]];
  const labels=['Activity',...statuses];
  const body=values.map(([name,v])=>'<tr><th scope="row">'+name+'<small>'+count(sum(v))+' planned</small></th>'+
    v.map((n,i)=>'<td data-label="'+statuses[i]+'">'+count(n)+'</td>').join('')+'</tr>').join('');
  const obstacles=holds(Array.from({length:16},(_,i)=>sum(all,v=>v[i])));
  const grouped=obstacles.map(([why,n])=>'<tr><th scope="row">'+why+'</th><td data-label="Blocked">'+count(n)+'</td></tr>').join('');
  return '<section class="panel runlist" id="coverage-overview">'+
    panelHead('What remains across the study','Full roster checked at '+stamp(at)+'. The worker readings above update more often.')+
    table(labels,body,'data-list')+
    '<div class="worker-notes"><p>Waiting includes queued work and edits that still need a baseline. Blocked assignments have never started. Incomplete attempts have a trace and no grade. A linked edit reuses a solve and adds no independent score.</p>'+
    (grouped?details('Why '+count(add(all)[5])+' assignments are blocked',table(['First obstacle','Blocked'],grouped,'data-list')+
    '<p>Each assignment appears once, even if it has several obstacles. Open a row in the matrix for its breakdown.</p>'):'')+
    '</div></section>';
}
