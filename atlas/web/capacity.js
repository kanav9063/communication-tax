// Mirrors comtax.forecast. The build includes Python totals for cross-checks.
export function estimate(data,settings={}){
  const p=data.planning;
  const k={...p.knobs,...p.scenarios[settings.scenario||'planning'],...settings.knobs};
  for(const key of ['hit','solverHit','auditFraction','haikuLong','util']){
    if(!Number.isFinite(k[key])||k[key]<0||k[key]>1)throw Error('Expected a fraction for '+key);
  }
  if(!(k.util>0&&k.targetHours>k.overhead&&k.scale>0&&[1,2].includes(k.rounds)))throw Error('Invalid capacity inputs');
  const models=Object.fromEntries(data.study.models.map(m=>[m.id,m]));
  const rates={...models,...p.service};
  const context=Object.fromEntries(data.study.settings.map(s=>[s.id,s]));
  const pool=settings.workers||p.resources;
  const length=s=>{
    const v=s||'',style=data.private_style;
    return Array.from(v).length+(style&&v.includes(style.marker)?style.length-Array.from(style.marker).length:0);
  };
  const requests={},tokens={},roles={},times={repository:0,standard:0,car:0};
  let edits=0,solver=0,conditional=0,mb=0;
  function charge(role,model,job,n,hit,extra=0){
    const r=rates[model];
    if(r.read===null)hit=0;
    const write=hit&&['haiku','opus','sonnet'].includes(model)?1.25:1;
    const factor=model==='haiku'&&role==='solver'?1+4*k.haikuLong:1;
    const input=n*(job.input*k.scale+extra),output=n*job.output*k.scale;
    requests[model]=(requests[model]||0)+job.requests*n;
    tokens[model]=(tokens[model]||0)+input+output;
    roles[role]=(roles[role]||0)+factor*(input*(hit*(r.read||0)+(1-hit)*r.input*write)+output*r.output)/1e6;
  }
  for(const c of data.cells){
    if(settings.waves&&!settings.waves.includes(c.wave))continue;
    const s=context[c.setting],a=(!['published','revised','bank'].includes(c.setting)&&data.neutral[c.arm])||data.prompts[c.arm];
    const lane=s.coding?'repository':'standard',job=p.jobs[lane],n=c.n*k.rounds;
    const isSolver=c.method==='solver';
    if(isSolver){
      solver+=n;
      const seconds=s.coding?60*k.minutes:k.seconds+(c.setting==='car'?k.carStartup:0);
      if(c.setting==='car')times.car+=seconds*n;
      times[lane]+=seconds*n;
      mb+=n*job.sizeMB*k.scale;
      const extra=(length(a.instruction)+length(a.announcement)+length(a.reminder))*job.requests/4;
      charge('solver',c.model,job,n,k.solverHit,extra);
      if(s.feedback)charge('user','sonnet',p.jobs[c.setting==='hil'?'answerJudge':s.coding?'interactiveCode':'simulator'],n,c.setting==='hil'?0:k.hit);
      if(c.setting==='car')charge('policy','sonnet',p.jobs.carPolicy,n,0);
    }else conditional+=n;
    if(a.editor_prompt){
      const count=n*(isSolver?(c.setting==='hil'?4:job.edits):1);
      charge('editor',c.model,p.jobs.editor,count,0,length(a.editor_prompt)/4);
      times[isSolver?lane:'standard']+=count*k.editSeconds;
      if(c.setting==='car')times.car+=count*k.editSeconds;
      mb+=count*.01;edits+=count;
    }
    if(k.auditFraction)charge('review','sonnet',p.jobs.review,n*k.auditFraction,0);
  }
  const buf=1+k.reserve,hours=k.targetHours-k.overhead;
  const slots={repository:0,standard:0,car:0};
  for(const node of pool){
    slots.repository+=node.code;slots.standard+=node.other;
    slots.car+=data.checks.placement.placement.find(x=>x.worker===node.worker).carSlots;
  }
  const duration={},needed={};
  for(const lane of Object.keys(times)){
    const slotHrs=times[lane]*buf/k.util/3600;
    duration[lane]=slotHrs?slotHrs/slots[lane]:0;needed[lane]=Math.ceil(slotHrs/hours);
  }
  const sum=d=>Object.values(d).reduce((u,v)=>u+v,0);
  const calls=sum(requests),units=sum(tokens);
  if(k.rpm>0)duration.rpm=calls*buf/k.rpm/60;
  if(k.tpm>0)duration.tpm=units*buf/k.tpm/60;
  for(const [id,limit] of Object.entries(settings.limits||{})){
    if(!Object.hasOwn(rates,id))throw Error('Unknown endpoint');
    for(const key of ['rpm','tpm']){
      const number=limit[key]??0;
      if(!Number.isFinite(number)||number<0)throw Error('Endpoint limits must be nonnegative');
      if(number>0&&requests[id])duration[id+'.'+key]=(key==='rpm'?requests[id]:tokens[id])*buf/number/60;
    }
  }
  const wall=Math.max(...Object.values(duration))+k.overhead;
  const api=sum(roles)*buf,diskGB=mb*buf/1000;
  const vm=k.hourly*pool.length*wall,storage=diskGB*k.storagePrice;
  const perMin=n=>Math.ceil(n*buf/hours/60);
  const quota=Object.fromEntries(Object.keys(tokens).map(m=>[m,{tpm:perMin(tokens[m]),rpm:perMin(requests[m])}]));
  return {api,total:api+vm+storage,vm,storage,wall,calls,roles,slots,needed,quota,diskGB,edits,solver,conditional,
    rpm:perMin(calls),tpm:perMin(units),duration,requests,tokens};
}

/** Replay actual assignment weights when all workers are present. Counts are
 * derived from the immutable task map, not the nominal size of the worker pool. */
export function assigned(data,k,waves,duration){
  const p=data.planning,spec=Object.fromEntries(data.study.settings.map(x=>[x.id,x]));
  const counts={};
  for(const [key,placements] of Object.entries(data.blocks)){
    counts[key]=Array.from({length:k.rounds},(_,r)=>placements.reduce((c,v)=>{
      c[v[r]]=(c[v[r]]||0)+1; return c;
    },{}));
  }
  const groups=[];
  for(const c of data.cells){
    if(!waves.includes(c.wave))continue;
    const s=spec[c.setting],repo=s.coding,job=p.jobs[repo?'repository':'standard'];
    const solve=c.method==='solver',car=c.setting==='car';
    const edits=data.prompts[c.arm].editor_prompt?(solve?(c.setting==='hil'?4:job.edits):1):0;
    const sec=(solve?(repo?60*k.minutes:k.seconds+k.carStartup*Number(car)):0)+k.editSeconds*edits;
    const loads=counts[c.setting+'.'+c.model];
    for(const [r,part] of loads.entries()){
      for(const [worker,n] of Object.entries(part)){
        groups.push([r,c.wave,worker,repo&&solve?'code':'other',sec*n]);
        if(car)groups.push([r,c.wave,worker,'car',sec*n]);
      }
    }
  }
  const capacity=Object.fromEntries(p.resources.map(item=>[item.worker,{...item,car:data.checks.placement.placement.find(x=>x.worker===item.worker).carSlots}]));
  function phase(repeats,subset){
    const times={};
    for(const [r,w,host,lane,load] of groups){
      if(!repeats.includes(r)||!subset.includes(w))continue;
      const key=host+'-'+lane;
      times[key]=(times[key]||0)+load*(1+k.reserve)/3600/k.util/capacity[host][lane];
    }
    return Math.max(0,...Object.values(times));
  }
  const rounds=Array.from({length:k.rounds},(_,i)=>i);
  const limited=t=>Math.max(t,...Object.entries(duration||{}).filter(([name])=>/rpm|tpm/.test(name)).map(([,hours])=>hours))+k.overhead;
  const sum=a=>a.reduce((i,x)=>i+x,0);
  return {assigned:limited(phase(rounds,waves)),
    repeat_barriers:limited(sum(rounds.map(r=>phase([r],waves)))),
    core_before_extensions:limited(sum(rounds.flatMap(r=>[['P0','P1'],['P2']].map(g=>phase([r],g))))),
    strict_sequence:limited(sum(rounds.flatMap(r=>waves.map(w=>phase([r],[w])))))};
}
