/** Study populations come only from the catalog. Missing attempts remain visible. */
export function metric(row,k){
  if(!row||row.status!=='complete')return null;
  if(k==='task')return row.outcome;
  if(k==='joint')return row.outcome!==null&&row.within!==null?row.outcome*row.within:null;
  if(k==='ten')return row.within;
  if(k==='words')return row.messages?row.words/row.messages:null;
  if(k==='turns')return row.messages;
  if(k==='tools')return row.solverTools??null;
  if(k==='handoff')return row.handoff??null;
  if(k.includes('.'))return Object.hasOwn(row.diagnostics||{},k)?row.diagnostics[k]:null;
  throw Error('Unknown measure');
}
export const code=(t,r)=>t+'::'+r;
export function indexRows(c,rows,tasks,archive=false){
  const index=new Map();
  for(const v of rows){
    if(archive){
      const [t,r,outcome,handoff,lengths,tools]=v;
      if(index.has(code(t,r+1))||!tasks.includes(t)||!Number.isInteger(r)||r<0||r>3)throw Error('Archive pairing error');
      index.set(code(t,r+1),{outcome,handoff,words:lengths.reduce((s,x)=>s+x,0),messages:lengths.length,
        within:lengths.length?+lengths.every(x=>x>0&&x<=10):null,solverTools:Object.values(tools).reduce((s,x)=>s+x,0),
        original:v,status:'complete'});
    }else{
      const parts=v.run.split('.'),t=tasks[+parts[3]-1],r=+parts[4];
      if(!t||parts.slice(0,3).join('.')!==c||![1,2].includes(r))throw Error('Unregistered attempt');
      const id=code(t,r),previous=index.get(id);
      if(previous&&previous.attempt===v.attempt)throw Error('Duplicate attempt');
      if(!previous||v.attempt>previous.attempt)index.set(id,v);
    }
  }
  return index;
}
const avg=x=>x.reduce((s,v)=>s+v,0)/x.length;
// Use the same resampling stream as Python random.Random(seed).choices.
// The catalog supplies the 624-word initial state for this fixed analysis seed.
function uniform(bootstrap) {
  if(bootstrap?.seed!==20261225||bootstrap.state.length!==624)throw Error('Missing resampling plan');
  const a=new Uint32Array(bootstrap.state);
  let i=624;
  function step(){
    if(i===624){
      for(let j=0;j<624;j++){
        const x=(a[j]&0x80000000)|(a[(j+1)%624]&0x7fffffff);
        a[j]=a[(j+397)%624]^(x>>>1)^((x&1)?0x9908b0df:0);
      }
      i=0;
    }
    let y=a[i++];
    y^=y>>>11;y^=(y<<7)&0x9d2c5680;y^=(y<<15)&0xefc60000;y^=y>>>18;
    return y>>>0;
  }
  return ()=>((step()>>>5)*67108864+(step()>>>6))/9007199254740992;
}
function interval(diffs,replicates,bootstrap){
  if(diffs.length<2)return [null,null];
  const n=diffs.length,points=new Float64Array(replicates);
  const random=uniform(bootstrap);
  for(let r=0;r<replicates;r++){
    let sum=0;
    for(let i=0;i<n;i++){
      sum+=diffs[Math.floor(random()*n)];
    }
    points[r]=sum/n;
  }
  points.sort();
  return [.025,.975].map(q=>{
    const p=(points.length-1)*q,i=Math.floor(p);
    return points[i]+(p-i)*(points[i+1]-points[i]);
  });
}
export function pairedStats(tasks,repeats,a,b,k,options={}){
  const {replicates=10000,bootstrap}=options,seed=bootstrap?.seed;
  if(tasks.length!==new Set(tasks).size||!Number.isInteger(repeats)||repeats<1||!Number.isInteger(replicates)||replicates<100||!seed)
    throw Error('Invalid population');
  const detail=[],left=[],right=[],diffs=[];
  let higher=0,lower=0,both=0,eligible=0;
  for(const t of tasks){
    const trials=[];
    for(let i=1;i<=repeats;i++){
      const key=code(t,i),l=a.get(key),r=b.get(key);
      const x=metric(l,k),y=metric(r,k);
      const ok=[x,y].every(v=>Number.isFinite(v));
      if(l?.status==='complete'&&r?.status==='complete')both++;
      if(ok)eligible++;
      trials.push({t,i,x,y,diff:ok?y-x:null});
    }
    const included=trials.every(x=>x.diff!==null);
    if(included){
      left.push(avg(trials.map(x=>x.x)));right.push(avg(trials.map(x=>x.y)));
      diffs.push(avg(trials.map(x=>x.diff)));
      higher+=trials.filter(x=>x.diff>0).length;lower+=trials.filter(x=>x.diff<0).length;
    }
    detail.push(...trials.map(x=>({...x,included})));
  }
  const [lo,hi]=interval(diffs,replicates,bootstrap),n=diffs.length;
  return {planned:tasks.length,n,repeats,both,eligible,pairs:n*repeats,left:n?avg(left):null,right:n?avg(right):null,
    delta:n?avg(diffs):null,lo,hi,higher,lower,ties:n*repeats-higher-lower,seed,replicates,detail};
}
