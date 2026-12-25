/** Same-instance description during collection. Final inference uses both repeats. */
export function targetOf(arm){
  if(arm==='base')return null;
  if(arm==='shamspell')return 'spell';
  return arm.replace(/-(silent|told|sham)$/,'');
}
const numeric=mode=>['ten','guideline'].includes(mode);
const average=xs=>xs.length?xs.reduce((a,b)=>a+b,0)/xs.length:null;
const mean=(rows,fn)=>average(rows.map(fn).filter(Number.isFinite));

export function criterion(row,mode){
  if(!row || row.status!=='complete' || !row.messages)return null;
  if(mode==='ten')return row.within;
  if(mode==='guideline')return row.diagnostics?.['guideline.episode']??null;
  // Surface cues do not certify a language, tone or quality.
  return null;
}
export function signal(row,mode){
  if(numeric(mode))return criterion(row,mode);
  if(!row || row.status!=='complete' || !row.messages)return null;
  if(mode==='latin'||mode==='devanagari')return row.diagnostics?.['script.'+mode]??null;
  if(mode==='format')return row.diagnostics?.['reply.format_screen']??null;
  return null;
}
export const signalLabel=mode=>({
  ten:'Every reply ≤10',guideline:'All within 25 / 100',latin:'Latin letters',
  devanagari:'Devanagari letters',format:'Format screen'
})[mode]||'Review needed';

/** Bounds for the study question "solved and delivered every reply within the cap".
 * Known task losses and known overruns are disjoint from a joint pass even when
 * its other component is unknown. An empty dialogue cannot show compliance.
 * Pending, missing and incomplete trials may still change either way.
 */
export function coverage(rows,mode,planned){
  if(!numeric(mode) || planned===null)return null;
  if(!Number.isInteger(planned)||planned<=0||rows.length>planned)throw Error('Assignment count');
  let pass=0,miss=0,silent=0;
  for(const v of rows){
    if(v.status!=='complete')continue;
    const limit=criterion(v,mode);
    if(!v.messages)silent++;
    else if(limit===0||v.outcome===0)miss++;
    else if(limit===1&&v.outcome===1)pass++;
  }
  const open=planned-pass-miss-silent;
  return {planned,pass,miss,silent,open,low:pass/planned,high:(pass+open)/planned};
}

export function observed(rows,mode){
  const complete=rows.filter(v=>v.status==='complete');
  const graded=complete.filter(v=>Number.isFinite(v.outcome));
  const joint=graded.filter(v=>Number.isFinite(criterion(v,mode)));
  const spoke=complete.filter(v=>v.messages>0);
  const limits=complete.map(v=>criterion(v,mode)).filter(Number.isFinite);
  const meeting=limits.filter(v=>v===1).length;
  const both=joint.filter(v=>v.outcome===1&&criterion(v,mode)===1).length;
  const onTarget=spoke.map(v=>[mode==='ten'?v.shortReplies:mode==='guideline'&&Number.isFinite(v.diagnostics?.['guideline.message'])?Math.round(v.messages*v.diagnostics['guideline.message']):null,v.messages]).filter(([x])=>Number.isFinite(x));
  const known=graded.filter(v=>v.outcome===1).length;
  return {
    shortReplies:onTarget.reduce((n,[x])=>n+x,0),messages:onTarget.reduce((n,[,v])=>n+v,0),
    attempted:rows.length,complete:complete.length,unresolved:rows.length-complete.length,
    spoke:spoke.length,measured:limits.length,meeting,graded:graded.length,known,
    jointN:joint.length,both,
    task:mean(graded,v=>v.outcome),proxy:mean(complete,v=>signal(v,mode)),
    joint:mean(joint,v=>v.outcome*criterion(v,mode)),numeric:numeric(mode),
    words:mean(spoke,v=>v.words/v.messages),total:mean(complete,v=>v.words),
    turns:mean(complete,v=>v.messages),
    first:mean(spoke,v=>v.diagnostics?.['reply.first_words']),
    repaired:mean(spoke,v=>v.diagnostics?.['reply.repaired_cap']),
    over:mean(spoke,v=>v.diagnostics?.[mode==='ten'?'reply.ten_over':'reply.guideline_over']),
    changed:mean(spoke,v=>v.diagnostics?.['reply.changed']),
    shortened:mean(spoke,v=>v.diagnostics?.['reply.shortened'])
  };
}

export function contrast(baseline,arm,mode){
  const pairs=[];
  for(const [key,row] of arm){
    const ref=baseline.get(key);
    if(row.status==='complete' && ref?.status==='complete')pairs.push([ref,row]);
  }
  const task=pairs.filter(([l,r])=>[l.outcome,r.outcome].every(Number.isFinite));
  const wordPairs=pairs.filter(([l,r])=>l.messages>0&&r.messages>0);
  const goal=pairs.filter(([l,r])=>[criterion(l,mode),criterion(r,mode)].every(Number.isFinite));
  const joint=goal.filter(([l,r])=>[l.outcome,r.outcome].every(Number.isFinite));
  const delta=(group,fn)=>mean(group,([l,r])=>fn(r)-fn(l));
  const per=v=>v.words/v.messages;
  return {
    pairs:pairs.length,taskN:task.length,wordN:wordPairs.length,goalN:goal.length,jointN:joint.length,
    baselineWords:mean(wordPairs,([l])=>per(l)),changedWords:mean(wordPairs,([,r])=>per(r)),
    words:delta(wordPairs,per),first:delta(wordPairs,r=>r.diagnostics?.['reply.first_words']??NaN),
    savings:delta(pairs,r=>r.words),turns:delta(pairs,r=>r.messages),
    task:delta(task,r=>r.outcome),goal:delta(goal,r=>criterion(r,mode)),
    joint:delta(joint,r=>r.outcome*criterion(r,mode)),
    successesLost:task.filter(([l,r])=>l.outcome===1&&r.outcome===0).length,
    successesGained:task.filter(([l,r])=>l.outcome===0&&r.outcome===1).length,
    changedToPass:goal.filter(([l,r])=>criterion(l,mode)===0&&criterion(r,mode)===1).length,
    changedToFail:goal.filter(([l,r])=>criterion(l,mode)===1&&criterion(r,mode)===0).length
  };
}
