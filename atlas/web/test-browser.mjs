/** End-to-end browser checks. Use Playwright provided by the test environment. */
import {local,MemoryBucket} from './preview.mjs';
import app from './dist/server/index.js';
import {readFileSync,readdirSync} from 'node:fs';
import {join} from 'node:path';
import {createRequire} from 'node:module';
import assert from 'node:assert/strict';
const require=createRequire(import.meta.url);
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const folder=process.argv[2],destination=process.argv[3];
const store=new MemoryBucket();
if(folder&&folder!=='-'){
  for(const f of readdirSync(folder).filter(x=>x.endsWith('.json'))){
    const r=await app.fetch(new Request('https://local.test/api/evidence',{method:'PUT',headers:{'Content-Type':'application/json','X-ComTax-Write':'journal-v1'},body:readFileSync(join(folder,f))}),{BUCKET:store});
    assert.equal(r.status,201);
  }
}
if(process.argv[4]){
  for(const f of readdirSync(process.argv[4]).filter(x=>/^s0[13]\.00\..*\.json$/.test(x))){
    const r=await app.fetch(new Request('https://local.test/api/dialogue',{method:'PUT',headers:{'Content-Type':'application/json','X-ComTax-Write':'journal-v1'},body:readFileSync(join(process.argv[4],f))}),{BUCKET:store});
    assert.equal(r.status,201);
  }
}
if(process.argv[5]){
  const folder=process.argv[5];
  for(const f of readdirSync(folder).filter(x=>x.endsWith('.json'))){
    const r=await app.fetch(new Request('https://local.test/api/evidence',{method:'PUT',headers:{'Content-Type':'application/json','X-ComTax-Write':'journal-v1'},body:readFileSync(join(folder,f))}),{BUCKET:store});
    assert.equal(r.status,201);
  }
}
const ref=await (await app.fetch(new Request('https://local.test/catalog.json'),{BUCKET:store})).json();
const operations={schema:'comtax.workers/1',plan:ref.plan,workers:[2,3,4,5].map((id,i)=>{
 const v=ref.checks.enrollment.workers[id];
 return {id,at:Math.floor(Date.now()/1000)-200,slots:24,issues:0,complete:1000,incomplete:4,hold:0,running:23,queued:510,
 unstarted:v.solver+v.conditional-1537,core:810,primary:[3206,3320,7967,7979][i],
 hour:110,saved:950,receipts:1004,calls:12345,cents:35120,unknown:0,disk:845,memory:183};
})};
const writeOps=await app.fetch(new Request('https://local.test/api/workers',{method:'PUT',headers:{'Content-Type':'application/json','X-ComTax-Write':'journal-v1'},body:JSON.stringify(operations)}),{BUCKET:store});
assert.equal(writeOps.status,201);
const checkup={schema:'comtax.coverage/1',plan:ref.plan,change:ref.checks.enrollment.change_hash,at:operations.workers.map(w=>w.at),
 cells:Object.fromEntries(ref.cells.filter(c=>!ref.checks.enrollment.change.retired.includes(c.arm)).map(c=>[c.cell,[0,0,0,0,2*c.n,...Array(11).fill(0)]]))};
for(const c of ref.cells.filter(c=>c.setting==='car'&&checkup.cells[c.cell])){
  checkup.cells[c.cell][4]=0;
  checkup.cells[c.cell][6]=2*c.n;
}
const receipt=await app.fetch(new Request('https://local.test/api/coverage',{method:'PUT',headers:{'Content-Type':'application/json','X-ComTax-Write':'journal-v1'},body:JSON.stringify(checkup)}),{BUCKET:store});
assert.equal(receipt.status,201);
const server=local(store);
const listen=await new Promise(resolve=>server.listen(0,'127.0.0.1',()=>resolve('http://127.0.0.1:'+server.address().port+'/')));
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_BINARY, args:['--disable-gpu']});
const issues=[];
try{
for(const [width,height] of [[1440,990],[390,844],[1100,830],[744,960],[320,675]]){
 const page=await browser.newPage({viewport:{width,height},deviceScaleFactor:1});
 page.setDefaultTimeout(6000);
 let outage=false;
 page.on('pageerror',e=>issues.push('exception '+e.message));
 page.on('console',e=>{if(outage&&e.text().includes('503')&&e.location().url.endsWith('/api/status'))return;if(e.type()==='error')issues.push(e.text().slice(0,180))});
 const shot=async name=>{
   await page.evaluate(()=>document.fonts.ready);
   const excess=await page.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth);
   if(excess>1)issues.push(name+' '+width+' overflow '+excess+' '+await page.evaluate(()=>[...document.querySelectorAll('*')].filter(x=>!x.closest('.scroll,pre,.side-list')&&x.getBoundingClientRect().right>window.innerWidth+1).map(x=>x.className||x.tagName).slice(0,15).join('/')));
   if(destination)await page.screenshot({path:join(destination,name+width+'.png'),fullPage:['overview','arch','archive','budget'].includes(name)});
 };
 await page.goto(listen);
 await page.waitForSelector('.heat td a');
 await page.getByRole('button',{name:/Fetched .*Refresh private records/}).waitFor();
 assert.equal(await page.locator('.heat td a').count(),24);
 if(width===1440){
   outage=true;
   await page.route('**/api/status',r=>r.fulfill({status:503,contentType:'application/json',body:'{}'}));
   await page.locator('[data-act="refresh"]').click();
   await page.locator('#sync').getByText('Sync unavailable').waitFor();
   const progress=page.locator('.stat').filter({hasText:'Study progress'}).locator('strong');
   assert.equal(await progress.innerText(),'Unavailable');
   await page.unroute('**/api/status');
   outage=false;
   await page.locator('[data-act="refresh"]').click();
   await page.getByRole('button',{name:/Fetched .*Refresh private records/}).waitFor();
   assert.notEqual(await progress.innerText(),'Unavailable');
 }
 await shot('overview');
 if(width<=720){
   for(const [value,n] of [['llama',2],['other',2],['all',24],['primary',20]]){
     await page.locator('#show-models').selectOption(value);
     assert.equal(await page.locator('.heat td a:visible').count(),n);
   }
 }
 await page.locator('.heat td a').first().click();
 await page.waitForSelector('#matrixBody .selectable');
 assert.match(await page.locator('.results-label').innerText(),/45 of 522/);
 await shot('matrix');
 await page.locator('#matrixFilters [name=q]').fill('cap10-silent');
 assert.equal(await page.locator('#matrixBody .selectable').count(),1);
 await page.locator('#matrixBody .selectable a').first().click();
 await page.waitForSelector('#tasks .run-btn');
 await page.locator('#tasks .run-btn').first().click();
 await page.locator('#detail[open] pre').waitFor();
 assert.match(await page.locator('#detail pre').innerText(),/^published\.gemma\.cap10-silent\.001\.1$/);
 const infoText=await page.locator('#detail').innerText();
 assert.match(infoText,/Customer prompt hash/i);
 assert.match(infoText,/Trial seed/i);
 assert.match(infoText,/Planned code and data/i);
 await shot('modal');
 await page.keyboard.press('Escape');
 const move=async (anchor,wait)=>{await page.goto(listen+'#'+anchor);await page.locator(wait).first().waitFor()};
 await move('benchmarks?s=pro','#inventory');
 await page.locator('input[name=task]').fill('nodebb');
 assert.ok(await page.locator('#inventory tbody tr').count()>0);
 await shot('tasks');
 await move('prompts?a=cap10&compare=1','.prompt');
 assert.equal(await page.locator('article').count(),2);
 await shot('prompts');
 await move('architecture','.flow');
 for(const label of ['Direct','Told','Silent','Sham Told','Sham spelling','No rule','Silent']){
   await page.locator('.seg').getByText(label,{exact:true}).click();

   await page.waitForFunction(l=>document.querySelector('.seg a.active')?.innerText===l,label);
 }
 await shot('arch');
 await move('models','.data-list');
 await shot('models');
 await move('archive','.archive-table');
 if(folder&&folder!=='-'){
   await page.locator('#archive-rows tbody tr').first().waitFor();
   await page.locator('#archive-rows button').first().click();await page.locator('dialog[open]').waitFor();if(process.argv[4]){
     await page.locator('.prior-bubble').first().waitFor();await shot('legacyrecord');
     await page.locator('[name=earlierArm]').selectOption('s01');
     await page.waitForFunction(()=>document.querySelectorAll('.reader-comparison .prior-stream').length===2);
     await shot('comparison');
     await page.locator('[name=earlierView]').selectOption('actions');
     await page.waitForFunction(()=>document.querySelectorAll('.reader-comparison .prior-stream').length===2);
     assert.equal(await page.locator('.prior-bubble').count(),0);
   }else await shot('legacyrecord');
   await page.keyboard.press('Escape');
   await page.locator('[name=show]').selectOption('over');
   await page.locator('[name=contrast]').selectOption('2');
   assert.match(await page.locator('#contrast').innerText(),/34.9/);
 }
 await page.evaluate(()=>window.scrollTo(0,0));
 await shot('archive');
 if(folder&&folder!=='-'){
   await move('compare?metric=joint','#paired-rows table');
   assert.match(await page.locator('#pair-stats').innerText(),/\+5\.2 pp/);
   await shot('pair');
   await page.locator('#compare-filter [name=metric]').selectOption('task');
   await page.waitForFunction(()=>document.querySelector('#pair-stats')?.innerText.includes('+34.9 pp'));
   await page.locator('#paired-list [name=type]').selectOption('lower');
   assert.ok(await page.locator('#paired-rows tbody tr').count()>0);
   await move('compare?lane=study&s=verified','#paired-rows table');
   assert.match(await page.locator('#pair-stats').innerText(),/No complete task pairs/);
   assert.equal(await page.locator('#compare-filter [name=metric] option[value=task]').count(),0);
   assert.equal(await page.locator('#compare-filter [name=metric] option[value="repo.test_commands"]').count(),0);
   assert.equal(await page.locator('#compare-filter [name=metric] option[value="script.latin"]').count(),1);
   await move('compare?lane=study&s=verified&a=base&b=plain&metric=repo.test_commands','#paired-rows table');
   assert.equal(await page.locator('#compare-filter [name=metric]').inputValue(),'repo.test_commands');
   await move('compare?lane=study&s=bank&metric=bank.search','#paired-rows table');
   assert.equal(await page.locator('#compare-filter [name=metric]').inputValue(),'bank.search');
   assert.equal(await page.locator('#compare-filter [name=metric] option[value="repo.test_commands"]').count(),0);
   await move('compare?lane=study&s=car','#paired-rows table');
   assert.match(await page.locator('#pair-stats').innerText(),/0 \/ 50/);
 }
 await move('traces?lane=example','.events');
 await page.locator('[name=view]').selectOption('customer');
 await page.waitForFunction(()=>document.querySelectorAll('.event-draft').length===0);
 await shot('traces');
 await move('goals?s=published&m=haiku&target=cap10','#goal-evidence .goal-grid');
 assert.equal(await page.locator('#goal-evidence .goal-grid').count(),2);
 assert.equal(await page.locator('#goal-evidence .goal-grid').first().locator('tbody tr').count(),5);
 await shot('goals');
 if(process.argv[6]==='feedback'){
   assert.equal(await page.locator('.outcome-band').count(),4);
   await move('goals?s=published&m=haiku&target=hindi','#goal-evidence .outcome-band');
   await page.locator('#goal-evidence .goal-grid').first().scrollIntoViewIfNeeded();
   assert.match(await page.locator('#goal-evidence .goal-grid').first().textContent(),/Hindi difficulty/);
   assert.equal(await page.locator('.outcome-band').count(),2);
   await shot('feedback');
 }
 for(const s of ['bank','car','revised','sql','hil','verified','opening','dialogue','pro','published']){
   await move('behavior?s='+s+'&m=haiku','.behavior-controls');
   await page.waitForFunction(id=>document.querySelector('.behavior-controls select[name=s]')?.value===id,s);
   assert.equal(await page.locator('.behavior-steps article').count(),3);
   assert.ok(await page.locator('.behavior-dict article').count()>=6);
   const links=await page.locator('.behavior-steps a').evaluateAll(all=>all.map(a=>a.getAttribute('href')));
   assert.ok(links.every(h=>h.startsWith('#compare?')&&h.includes('s='+s+'&')&&h.includes('b=base')&&h.includes('metric=')));
 }
 await shot('behavior');
 await page.locator('.behavior-steps article a').first().click();
 await page.waitForFunction(()=>document.querySelector('#main select[name=metric]')?.value==='tau.cross_role');
 await move('review','.scale');
 assert.equal(await page.locator('#main table').first().locator('tbody tr').count(),9);
 await shot('review');
 await page.locator('#main a[href*="lane=pilot"]').first().click();
 await page.waitForFunction(()=>location.hash.includes('lane=pilot'));
 assert.ok((await page.locator('#main').innerText()).includes('Across models'));
 await move('runplan','#core-stats');
 assert.equal(await page.locator('#core-stats strong').first().innerText(),'22,472');
 assert.equal(await page.locator('.runlist:not(#worker-snapshot):not(#coverage-overview) tbody tr').count(),12);
 assert.equal(await page.locator('#worker-snapshot tbody tr').count(),8);
 assert.match(await page.locator('#worker-snapshot').innerText(),/4,000 completed/);
 assert.equal(await page.locator('.runlist:not(#worker-snapshot):not(#coverage-overview) tbody tr').first().locator('td').first().innerText(),'10,472');
 assert.ok(await page.locator('.runlist .scroll').evaluateAll(list=>list.every(e=>e.scrollWidth<=e.clientWidth+1)));
 assert.match(await page.locator('#coverage-overview').innerText(),/16,000/);
 await page.locator('#coverage-overview summary').click();
 assert.match(await page.locator('#coverage-overview').innerText(),/CAR · simulator/);
 assert.ok(await page.locator('#coverage-overview .scroll').evaluateAll(nodes=>nodes.every(n=>n.scrollWidth<=n.clientWidth+1)));
 await shot('runplan');
 if(destination)await page.locator('#coverage-overview').screenshot({path:join(destination,'coverage'+width+'.png')});
 await move('matrix?s=car','tr.selectable');
 assert.match(await page.locator('tr.selectable').first().innerText(),/blocked/);
 await move('cell?id=car.gemma.base','#tasks');
 assert.match(await page.locator('#main').innerText(),/CAR · simulator/);
 await shot('blockedcell');
 await move('quality','.gate');
 assert.match(await page.locator('#main').innerText(),/2,277/);
 await page.getByText('Inspect grades record',{exact:true}).click();
 await page.locator('.gate details[open] pre').first().waitFor();
 await page.getByText('Inspect grades record',{exact:true}).click();
 await shot('quality');
 await move('capacity','#assumptions');
 assert.match(await page.locator('#forecast').innerText(),/16,446/);
 await page.getByText('Individual model quotas',{exact:true}).click();
 await page.locator('input[name=sonnet-rpm]').fill('1');
 await page.locator('#forecast').getByText('Above target').waitFor();
 assert.match(await page.locator('#forecast').innerText(),/Sonnet[^\n]*RPM/i);
 await page.locator('input[name=sonnet-rpm]').fill('0');
 await page.locator('#forecast').getByText('Within target').waitFor();
 await page.locator('[data-act=cache-off]').click();
 assert.match(await page.locator('#forecast').innerText(),/34,835/);
 await page.locator('[data-act=reset-capacity]').click();
 await page.locator('[name=window]').selectOption('72');
 await page.locator('#forecast').getByText('Above target').waitFor();
 await shot('budget');
 if(width===390){
   await page.locator('#menu').click();await page.locator('#nav a[href="#overview"]').click();
   await page.waitForSelector('.heat');
 }
 await page.close();
 console.log('Browser passed',width);
}
assert.deepEqual(issues,[]);
}finally{await browser.close();server.close()}
