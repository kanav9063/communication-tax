import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=path.dirname(fileURLToPath(import.meta.url));
const read=name=>fs.readFileSync(path.join(root,name),'utf8');
const data=JSON.parse(read('data.json'));
if (data.schema!=='comtax.site/1'||data.plan!==data.checks.placement.plan) throw Error('Stale catalog');
const assets={'/':['text/html',read('index.html')],'/app.js':['text/javascript',read('app.js')],
  '/capacity.js':['text/javascript',read('capacity.js')],'/theme.css':['text/css',read('theme.css')],
  '/mark.svg':['image/svg+xml',read('mark.svg')]};
for(const file of ['shared','coverage','workers','enrollment','runplan','overview','registry','design','evidence','budget','release','reader','compare','paired','behavior','goals','uptake'])assets['/'+file+'.js']=['text/javascript',read(file+'.js')];
const out=path.join(root,'dist/server');
fs.mkdirSync(out,{recursive:true});
const js='const DATA='+JSON.stringify(data)+';\nconst STATIC='+JSON.stringify(assets)+';\n'+
  "STATIC['/catalog.json']=['application/json',JSON.stringify(DATA)];\n"+read('server.mjs');
fs.writeFileSync(path.join(out,'index.js'),js);
console.log('Worker ready for',data.cells.length,'cells.',Buffer.byteLength(js),'bytes.');
