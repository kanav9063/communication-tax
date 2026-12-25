/** The immutable registry also contains historical conditions, addressable by ID. */
import { estimate } from './capacity.js';

export function enrollment(registry){
  const frozen=registry.checks.placement, current=registry.checks.enrollment;
  if(!current || registry.plan!==current.plan) throw Error('Missing enrollment receipt');
  const retired=new Set(current.change.retired);
  const cells=registry.cells.filter(c=>!retired.has(c.arm));
  const placement=frozen.placement.map(v=>({...v,...current.workers[v.worker]}));
  const P={...frozen,...current.active,comparisons:current.records,cells:current.cells,placement};
  if(cells.length!==P.cells || cells.reduce((s,c)=>s+c.n*registry.study.repeats,0)!==P.comparisons ||
    placement.reduce((s,x)=>s+x.solver+x.conditional,0)!==P.comparisons){
    throw Error('Enrollment count mismatch');
  }
  const study={...registry.study,core:registry.study.core.filter(x=>!retired.has(x))};
  const data={...registry,study,cells};
  data.estimates=Object.fromEntries(Object.keys(registry.estimates).map(s=>[s,estimate(data,{scenario:s})]));
  return {data,placement:P,retired};
}
