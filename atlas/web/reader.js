import {D,api,esc,badge,count,picker,empty,details,control,info} from './shared.js';
const arms=D.checks.legacy.arms;
const names=Object.keys(arms).sort().map(k=>[k,arms[k].label]);
function transcript(v,mode){
  let n=0;
  const blocks=[];
  for(const [kind,text,size,original,before] of v.events){
    if(kind==='tool'){
      if(mode!=='customer')blocks.push(`<div class="prior-tool"><span>Tool</span> <code>${esc(text)}</code></div>`);
      continue;
    }
    if(kind==='user'){
      if(mode!=='actions')blocks.push(`<div class="prior-bubble client"><b>Simulated customer</b><p>${esc(text)}</p></div>`);
      continue;
    }
    if(kind==='greeting'){
      if(mode!=='actions')blocks.push(`<div class="prior-greet">${details('Greeting as delivered',`<p>${esc(text)}</p>`)}</div>`);
      continue;
    }
    n++;
    if(mode==='actions')continue;
    const hasChange=original!==null;
    blocks.push(`<div class="prior-bubble agent">
       <div class="reader-meta"><b>Reply ${n}</b><span>${hasChange?before+' → ':''}${size} word${size===1?'':'s'}</span></div>
       <p>${esc(text)}</p>
       ${hasChange&&mode==='drafts'?details('Original draft · '+before+' words',`<p>${esc(original)}</p>`):''}
       </div>`);
  }
  const tools=v.events.filter(e=>e[0]==='tool').length;
  return `<div class="reader-meta"><div class="buttons">${badge(v.score?'Repair passed':'Repair failed',v.score?'ok':'warn')}${v.handoff?badge('Handoff'):''}</div><span>${n} replies · ${tools} tool calls</span></div>
    <div class="prior-stream">${blocks.join('')||empty('No tool calls')}</div>`;
}
const load=(arm,task,n)=>api('/api/dialogue?'+new URLSearchParams({arm,task,trial:n}));
export async function archiveReader(root,arm,task,n,digest){
  if(!root)return;
  root.innerHTML=`<p class="minor">Reading the private transcript…</p>`;
  try{
    const record=await load(arm,task,n);
    if(!root.isConnected)return;
    if(!record.available)throw Error('Not mirrored');
    if(record.head!==digest)throw Error('Wrong record');
    const view=`<section class="reader-block">
      <h3>Recorded conversation</h3>
      <div class="filters">${picker('earlierView','View',[['drafts','Delivery and drafts'],['customer','Customer exchange'],['actions','Tool sequence']],'drafts')}
      ${picker('earlierArm','Compare same task and trial',names.filter(x=>x[0]!==arm),'','One conversation')}</div>
      <p class="minor">Separate runs can diverge. The user here is simulated. Identifiers are masked and word counts use the original delivery. Tool arguments and reasoning stay on the worker.</p>
      <div class="reader-comparison"></div>
      </section>`;
    root.innerHTML=view;
    const mode=root.querySelector('[name=earlierView]'),second=root.querySelector('[name=earlierArm]');
    const group=root.querySelector('.reader-comparison');
    const dialog=root.closest('dialog');
    let request=0;
    const column=(k,item)=>`<section><h3>${esc(arms[k].label)}</h3>${transcript(item,mode.value)}</section>`;
    const render=async ()=>{
      const key=second.value;
      const current=++request;
      if(!root.isConnected)return;
      dialog?.classList.toggle('compare-dialog',Boolean(key));
      group.classList.toggle('two-readers',Boolean(key));
      group.innerHTML=column(arm,record)+(key?'<p class="minor">Reading comparison…</p>':'');
      if(!key)return;
      try{
        const rhs=await load(key,task,n);
        if(!rhs.available)throw Error('Not mirrored');
        if(current===request)group.innerHTML=column(arm,record)+column(key,rhs);
      }catch{if(current===request)group.innerHTML=column(arm,record)+info('Second transcript is unavailable.','warn')}
    };
    mode.onchange=render;second.onchange=render;
    dialog?.addEventListener('close',()=>dialog.classList.remove('compare-dialog'),{once:true});
    render();
  }catch{if(root.isConnected)root.innerHTML=info('Only the verified counts are available for this episode.','warn')}
}
