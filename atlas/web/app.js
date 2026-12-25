import {$,$$,esc,control,badge,api,D,S,live,params,short,toast,clip,external,link} from './shared.js';
import {compare,compareAction} from './compare.js';
import {goals} from './goals.js';
import {behavior} from './behavior.js';
import {overview} from './overview.js';
import {runplan} from './runplan.js';
import {matrix,benchmarks,cell,registryAction} from './registry.js';
import {architecture,prompts,modelPage,designAction} from './design.js';
import {traces,archive,evidenceAction} from './evidence.js';
import {budget,budgetAction} from './budget.js';
import {quality,review,releaseAction} from './release.js';
const pages={
 overview:['Overview',overview,'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z'],
 matrix:['Run matrix',matrix,'M3 4h18v16H3zM3 9h18M3 14h18M9 4v16M15 4v16'],
 benchmarks:['Benchmarks',benchmarks,'M3 4h6l3 3 3-3h6v15h-6l-3 2-3-2H3zM12 7v14'],
 architecture:['Architecture',architecture,'M3 8h6v7H3zM15 3h6v6h-6zM15 15h6v6h-6zM9 11.5h3M12 6v12M12 6h3M12 18h3'],
 prompts:['Prompt library',prompts,'M4 4h16v13H9l-5 4zM8 9h8M8 13h5'],
 models:['Models',modelPage,'M12 2 3 7v10l9 5 9-5V7zM3 7l9 5 9-5M12 12v10'],
 goals:['Goal attainment',goals,'M12 3a9 9 0 1 1-9 9 9 9 0 0 1 9-9M7 12l3 3 7-7'],
 behavior:['Agent behavior',behavior,'M3 5h6v4H3zM15 15h6v4h-6zM9 7h6q3 0 3 3v5M3 15h6v4H3zM6 9v6'],
 compare:['Compare',compare,'M3 7h17m-5-5 5 5-5 5M21 17H4m5-5-5 5 5 5'],
 archive:['Telecom archive',archive,'M3 4h18v4H3zM5 8v12h14V8M9 12h6'],
 traces:['Trace explorer',traces,'M4 3v17h16M4 9h5l2 5 4-11 2 6h4'],
 review:['Metrics & review',review,'M5 4h14v17H5zM9 2h6v5H9zM8 13l3 3 5-6'],
 runplan:['Run plan',runplan,'M9 5h12M9 12h12M9 19h12M2 5l1 1 2-2M2 12l1 1 2-2M2 19l1 1 2-2'],
 quality:['Readiness',quality,'M12 2l8 3v6c0 5-4 9-8 11-4-2-8-6-8-11V5Z M8 11l3 3 5-5'],
 capacity:['Time & cost',budget,'M12 3a9 9 0 1 0 9 9h-9z M16 2v6h6a8 8 0 0 0-6-6z'],
 cell:['Run detail',cell]
};
const group=[['Study',['overview','matrix','benchmarks','architecture','prompts','models']],['Evidence',['goals','behavior','compare','traces','review','archive']],['Operations',['runplan','quality','capacity']]];
const current=()=>{const k=location.hash.slice(1).split('?')[0];return Object.hasOwn(pages,k)?k:'overview'};
function nav(){
  const active=current()==='cell'?'matrix':current();
  $('#nav').innerHTML=group.map(([title,keys])=>`<div><span>${title}</span>${keys.map(k=>{
    const [name,,path]=pages[k];
    return `<a href="#${k}"${active===k?' aria-current="page"':''}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${path}"/></svg>${name}</a>`;
  }).join('')}</div>`).join('');
}
$('#railfoot').innerHTML=`<div class="plan-id"><span>Catalog v2</span>${control(short(D.plan),'copy',D.plan,'mono text-link')}</div><small>Owner-only workspace</small>`;
$('#source').innerHTML=external(S.references.github,'GitHub','button');
function closeMenu(){document.body.classList.remove('openmenu');$('#menu').setAttribute('aria-expanded','false')}
function render(stay=false){
  delete document.body.dataset.refresh;
  const k=current();
  if(!stay){closeMenu();$('#detail').close();window.scrollTo(0,0)}
  nav();
  $('#crumb').innerHTML=`<span>Communication Tax</span><i>/</i><b>${esc(pages[k][0])}</b>`;
  document.title=pages[k][0]+' · ComTax';
  Promise.resolve(pages[k][1](params())).catch(e=>{
    $('#main').innerHTML='<div class="empty">This view could not load. Return to <a href="#overview">Overview</a>.</div>';
    console.error(e);
  });
}
async function refresh(force=false){
  if(document.hidden&&!force)return;
  const stamp=++live.request,first=!live.stamp;
  if(force||first)$('#sync').textContent='Checking receipts…';
  const prev=JSON.stringify([live.records,live.reviews,live.workers,live.coverage]),previousReady=live.ready;
  try{
    const obj=await api('/api/status',AbortSignal.timeout(12000));
    if(stamp!==live.request)return;
    if(obj.plan!==D.plan||!obj.all||typeof obj.all!=='object'||Array.isArray(obj.all))throw Error('Catalog changed');
    live.records=obj.all;live.reviews=obj.reviews||{};live.workers=obj.workers||null;live.coverage=obj.coverage||null;live.ready=true;live.error='';
  }catch(e){
    if(stamp!==live.request)return;
    live.error=e.name==='TimeoutError'?'Timed out':'Sync unavailable';
    live.ready=false;live.records={};live.reviews={};live.workers=null;live.coverage=null;
  }
  live.stamp=new Date();
  const status=live.ready?'Fetched '+live.stamp.toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}):live.error;
  $('#sync').innerHTML=`<button data-act="refresh" type="button" title="Refresh private records" aria-label="${esc(status)}. Refresh private records"><span>${esc(status)}</span>
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 10a8 8 0 1 0 0 5M20 4v6h-6"/></svg></button>`;
  if((force||first||previousReady!==live.ready||current()==='runplan'&&live.workers?.workers.some(v=>Date.now()/1000-v.at>7200)&&!$('#worker-snapshot')?.textContent.includes('over two hours old')||prev!==JSON.stringify([live.records,live.reviews,live.workers,live.coverage]))&&['overview','matrix','traces','cell','compare','review','behavior','goals','runplan'].includes(current())){
    if(!$('#detail').open&&!['INPUT','SELECT','TEXTAREA'].includes(document.activeElement.tagName))render(true);
    else document.body.dataset.refresh='pending';
  }
}
$('#menu').onclick=()=>$('#menu').setAttribute('aria-expanded',String(document.body.classList.toggle('openmenu')));
document.addEventListener('keydown',e=>{if(e.key==='Escape')closeMenu()});
function releaseRefresh(){
 if(document.body.dataset.refresh&&!$('#detail').open&&!['INPUT','SELECT','TEXTAREA'].includes(document.activeElement.tagName))render(true);
}
$('#detail').addEventListener('close',releaseRefresh);
document.addEventListener('focusout',()=>{if(document.body.dataset.refresh)setTimeout(releaseRefresh,0)});
document.addEventListener('click',e=>{
  const a=e.target.closest('a');
  if(a){
    if(a.getAttribute('href')?.startsWith('#')){
      closeMenu();$('#detail').close();
      if(a.hash===location.hash&&a.hash!=='#main')render();
    }
    return;
  }
  if(document.body.classList.contains('openmenu')&&!e.target.closest('#rail,#menu')){closeMenu();return}
  const button=e.target.closest('[data-act]');
  if(!button){
    const row=e.target.closest('[data-href]');
    if(row&&window.getSelection().isCollapsed)location.hash=row.dataset.href;
    return;
  }
  const {act,id}=button.dataset;
  if(act==='refresh')return refresh(true);
  if(act==='close')return $('#detail').close();
  if(act==='copy')return clip(id);
  if(['matrix-csv','cell-csv','task-csv','task','run','trace','matrix-page','task-page','cell-page'].includes(act))return registryAction(act,id);
  compareAction(act,id);designAction(act,id);budgetAction(act,id);releaseAction(act,id);evidenceAction(act,id);
});
window.addEventListener('hashchange',()=>render());
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
render();refresh();setInterval(refresh,30000);
