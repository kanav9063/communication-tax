import assert from 'node:assert/strict';
import {criterion,observed,coverage,contrast,targetOf,signal,triplet,contextSignals} from './uptake.js';

const current={status:'complete',messages:2,words:19,shortReplies:1,within:0,outcome:1,diagnostics:{'guideline.episode':1,'guideline.message':1}};
const silent={...current,messages:0,words:0,shortReplies:0,within:null};
const noGrade={...current,outcome:null};
const failed={...current,status:'failure'};
const caps={...current,words:13,shortReplies:2,within:1,outcome:0};
const retry={...caps,outcome:1};
assert.equal(targetOf('simple-skill-silent'),'simple-skill');
assert.equal(targetOf('shamspell'),'spell');
assert.equal(targetOf('base'),null);
assert.equal(criterion(current,'ten'),0);
assert.equal(criterion(caps,'ten'),1);
assert.equal(criterion(noGrade,'ten'),0);
assert.equal(criterion(silent,'ten'),null);
assert.equal(criterion(failed,'ten'),null);
assert.equal(criterion(current,'guideline'),1);
assert.equal(criterion(current,'shorter'),null);
assert.equal(criterion({...current,diagnostics:{'script.latin':1}},'latin'),null);
assert.equal(signal({...current,diagnostics:{'script.latin':1}},'latin'),1);
const stats=observed([current,silent,noGrade,failed,caps],'ten');
assert.equal(stats.measured,3);
assert.equal(stats.meeting,1);
assert.equal(stats.graded,3);
assert.equal(stats.jointN,2);
assert.equal(stats.both,0);
assert.equal(stats.messages,6);
assert.equal(stats.shortReplies,4);
assert.equal(stats.task,2/3);
assert.equal(stats.turns,1.5);
assert.equal(stats.words,8.5);
assert.equal(observed([failed,silent],'ten').proxy,null);
assert.equal(observed([current],'review').joint,null);
assert.equal(observed([current],'guideline').both,1);
const pending={...retry,outcome:null};
const bounds=coverage([silent,retry,current,failed,pending,caps,noGrade],'ten',8);
assert.deepEqual(bounds,{planned:8,pass:1,miss:3,silent:1,open:3,low:1/8,high:4/8});
assert.deepEqual(coverage([current],'guideline',1),{planned:1,pass:1,miss:0,silent:0,open:0,low:1,high:1});
assert.equal(coverage([current],'review',1),null);
assert.equal(coverage([retry],'ten',null),null);
assert.throws(()=>coverage([current,silent],'ten',1));
const left=new Map([[1,current],[2,silent],[3,caps],[4,failed],[5,current],[6,current]]);
const right=new Map([[1,caps],[2,caps],[3,retry],[4,current],[5,noGrade],[7,current]]);
const pair=contrast(left,right,'ten');
assert.deepEqual([pair.pairs,pair.taskN,pair.wordN,pair.goalN,pair.jointN],[4,3,3,3,2]);
assert.equal(pair.goal,1/3);
assert.equal(pair.task,-1/3);
assert.equal(pair.words,-1);
assert.equal(pair.joint,0.5);
assert.equal(pair.successesGained,1);
assert.equal(pair.successesLost,2);
assert.equal(contrast(left,right,'review').joint,null);
assert.equal(contrast(left,right,'review').goal,null);
assert.equal(contrast(left,new Map(),'ten').words,null);
console.log('PASS · matched task, delivery, whole-conversation and joint denominators.');

const trio=triplet([
  new Map([['a',current],['b',current],['c',caps],['d',retry]]),
  new Map([['a',caps],['b',silent],['d',failed],['e',current]]),
  new Map([['a',retry],['b',current],['c',caps],['d',current]])
],'ten');
assert.deepEqual([trio.complete,trio.spoke,trio.graded,trio.measured,trio.joint],[2,1,2,1,1]);
assert.deepEqual(trio.routes.map(r=>r.task),[2,1,2]);
assert.deepEqual(trio.routes.map(r=>r.goal),[0,1,1]);
assert.deepEqual(trio.routes.map(r=>r.both),[0,0,1]);
assert.deepEqual(trio.routes.map(r=>r.words),[9.5,6.5,6.5]);
assert.throws(()=>triplet([left,right],'ten'));
const none=triplet([left,right,new Map()],'ten');
assert.equal(none.routes[2].both,null);
const fc=new Map([
  ['a',{status:'complete',diagnostics:{'feedback.english':1,'feedback.hindi_barrier':1,'feedback.first_dev':1,'feedback.next_dev':0}}],
  ['b',{status:'complete',diagnostics:{'feedback.english':0,'feedback.hindi_barrier':0,'feedback.first_dev':0.5}}],
  ['c',failed],['d',noGrade]
]);
assert.deepEqual(contextSignals(fc,'dev'),{first:0.75,firstN:2,after:0,afterN:1,
  followUps:2,cues:1,english:1,barrier:1});
console.log('PASS · common tasks, zero replies, missing records and overlapping customer cues.');
