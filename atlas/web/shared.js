export const $=(sel,root=document)=>root.querySelector(sel);
export const $$=(sel,root=document)=>[...root.querySelectorAll(sel)];
export const esc=v=>String(v??'').replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
export const fmt=v=>Number(v).toLocaleString('en-US',{maximumFractionDigits:1});
export const count=v=>Math.round(v).toLocaleString('en-US');
export const usd=n=>'$'+count(n);
export const pc=(n,d=1,l=1)=>d?((100*n/d).toFixed(l)+'%'):'—';
export const signed=x=>(x>=0?'+':'−')+Math.abs(x).toFixed(1);
export const sum=(a,f=x=>x)=>a.reduce((n,x)=>n+f(x),0);
export const short=s=>s?.slice(0,12)||'—';
export const badge=(s,c='')=>`<span class="badge ${c}">${esc(s)}</span>`;
export const external=(link,s,cn='')=>`<a class="${cn}" href="${esc(link)}" rel="noopener noreferrer" target="_blank">${esc(s)}</a>`;
export const inside=(page,params={})=>{
  const q=new URLSearchParams(Object.entries(params).filter(([k,v])=>v!==''&&v!=null));
  return '#'+page+(q.size?'?'+q:'');
};
export const label=(x,c='')=>`<span class="eyebrow ${c}">${esc(x)}</span>`;
export const title=(heading,description='',control='')=>`<div class="title"><div><h1>${esc(heading)}</h1>${description?`<p>${description}</p>`:''}</div>${control}</div>`;
export const control=(s,act,id='',cn='button')=>`<button type="button" class="${cn}" data-act="${act}" data-id="${esc(id)}">${esc(s)}</button>`;
export const option=(key,text,chosen)=>`<option value="${esc(key)}"${key===chosen?' selected':''}>${esc(text)}</option>`;
export const picker=(name,display,values,selected,all='')=>`<label class="pick"><span>${esc(display)}</span><select name="${name}">${all?option('',all,selected):''}${values.map(([k,n])=>option(k,n,selected)).join('')}</select></label>`;
export const search=(name,display,ph,v='')=>`<label class="pick search"><span>${esc(display)}</span><input type="search" name="${name}" value="${esc(v)}" placeholder="${esc(ph)}" autocomplete="off"></label>`;
export const link=(href,text,cn='button')=>`<a class="${cn}" href="${esc(href)}">${esc(text)}</a>`;
export const details=(name,body,open=false)=>`<details${open?' open':''}><summary>${esc(name)}</summary><div class="detailbody">${body}</div></details>`;
export const table=(heads,rows,cn='')=>`<div class="scroll"><table class="${cn}"><thead><tr>${heads.map(h=>`<th scope="col">${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table></div>`;
export const empty=(t,more='')=>`<div class="empty"><strong>${esc(t)}</strong>${more?`<p>${esc(more)}</p>`:''}</div>`;
export const info=(t,kind='')=>`<div class="info ${kind}">${t}</div>`;
export const stat=(k,v,sub='',cn='')=>`<div class="stat ${cn}"><span>${esc(k)}</span><strong>${esc(v)}</strong>${sub?`<small>${sub}</small>`:''}</div>`;
export const meter=(v,max,cn='')=>`<span class="meter ${cn}"><i style="width:${Math.max(0,Math.min(100,100*v/(max||1)))}%"></i></span>`;
export const panelHead=(h,p='',right='')=>`<div class="panel-head"><div><h2>${esc(h)}</h2>${p?`<p>${p}</p>`:''}</div>${right}</div>`;
export const list=items=>`<ul>${items.map(x=>`<li>${x}</li>`).join('')}</ul>`;
export const indexBy=(items,key='id')=>Object.fromEntries(items.map(x=>[x[key],x]));
export async function api(path,signal){
  const r=await fetch(path,{cache:'no-store',signal});
  if(!r.ok)throw new Error('Receipt service returned '+r.status);
  if(!r.headers.get('content-type')?.includes('application/json'))throw new Error('Sign in again to read private records.');
  return r.json();
}
import {enrollment} from './enrollment.js';
const registry=await api('/catalog.json').catch(()=>{
  $('#main').innerHTML=empty('Catalog unavailable','Reload the private Site to sign in and try again.');
  throw Error('Unavailable catalog');
});
export const {data:D,placement:P,retired}=enrollment(registry);
export const S=D.study,settings=indexBy(S.settings),models=indexBy(S.models),cells=indexBy(registry.cells,'cell'),arms=D.prompts;
export const armKeys=[...new Set(D.cells.map(c=>c.arm))];
export const settingName=s=>settings[s].name+' · '+settings[s].mode;
export const goal=a=>arms[a].title.replace(/^(Direct|Silent|Told|Sham Told) · /,'');
export const settingsOpt=S.settings.map(s=>[s.id,settingName(s.id)]);
export const modelOpt=S.models.map(m=>[m.id,m.name]);
export const promptsOpt=armKeys.map(k=>[k,arms[k].title]);
export const counts={solvers:sum(P.placement,v=>v.solver),edits:sum(P.placement,v=>v.conditional)};
export const live={ready:false,records:{},reviews:{},workers:null,coverage:null,stamp:null,error:'',request:0};
export const rec=(cell,lane='study')=>live.records[lane+'/'+cell];
export const tally=(lane,all=false)=>Object.entries(live.records).filter(([k])=>k.startsWith(lane+'/')&&(all||!retired.has(cells[k.split('/')[1]]?.arm))).reduce((a,[_,r])=>{
  for(const key of Object.keys(a))a[key]+=r[key]||0;return a;
},{total:0,done:0,scored:0,successful:0,unresolved:0,flagged:0,attempts:0});
export const go=(page,opts)=>{location.hash=inside(page,opts)};
export function params(){return Object.fromEntries(new URLSearchParams(location.hash.split('?')[1]))}
export function pick(q,k,source,fallback){return Object.hasOwn(source,q[k])?q[k]:fallback}
export function replace(page,opts){history.replaceState({},'',inside(page,opts))}
export function toast(msg){
  const t=$('#toast');t.textContent=msg;t.classList.add('on');clearTimeout(toast.tid);
  toast.tid=setTimeout(()=>t.classList.remove('on'),3200);
}
export function download(name,s,type='text/plain'){
  const a=document.createElement('a');a.download=name;
  a.href=URL.createObjectURL(new Blob([s],{type}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);
}
export const saveJSON=(name,x)=>download(name+'.json',JSON.stringify(x,null,2),'application/json');
export function csv(name,arr){
  const quote=x=>'"'+String(x??'').replace(/"/g,'""')+'"';
  if(!arr.length)return toast('No rows match these filters');
  const keys=Object.keys(arr[0]);
  download(name+'.csv',[keys.join(','),...arr.map(r=>keys.map(k=>quote(r[k])).join(','))].join('\r\n')+'\r\n','text/csv');
}
export function modal(title,body,meta=''){
  const d=$('#detail');
  d.innerHTML=`<div class="modal-head"><div>${meta}<h2>${esc(title)}</h2></div>${control('Close','close')}</div><div class="modal-body">${body}</div>`;
  if(!d.open)d.showModal();
  d.scrollTop=0;
}
export function clip(s){
  navigator.clipboard.writeText(s).then(()=>toast('Copied')).catch(()=>toast('Copy unavailable. Select the text instead.'));
}
export function paginate(rows,index,per,act){
  const pages=Math.max(1,Math.ceil(rows.length/per));
  const p=Math.max(0,Math.min(pages-1,parseInt(index)||0));
  const start=p*per,items=rows.slice(start,start+per);
  const nav=pages===1?'':`<div class="pagination"><span>${count(start+1)}–${count(start+items.length)} of ${count(rows.length)}</span><div class="buttons">
  <button class="button" data-act="${act}" data-id="${p-1}" ${!p?'disabled':''}>Previous</button>
  <button class="button" data-act="${act}" data-id="${p+1}" ${p===pages-1?'disabled':''}>Next</button></div></div>`;
  return {items,nav};
}
