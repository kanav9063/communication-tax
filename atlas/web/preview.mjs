/** Local, ephemeral development harness. No outbound traffic or credentials.
 * Run in a disposable sandbox with synthetic evidence. Do not expose the port.
 */
import {createServer} from 'node:http';
import {pathToFileURL} from 'node:url';
import app from './dist/server/index.js';
export class MemoryBucket{
  constructor(){this.objects=new Map();this.rev=0;this.conflict=false}
  async put(key,content,options={}){
    const existing=this.objects.get(key);
    if(this.conflict&&key.includes('/index/')){this.conflict=false;return null}
    if(options.onlyIf?.etagMatches&&existing?.etag!==options.onlyIf.etagMatches)return null;
    if(options.onlyIf?.etagDoesNotMatch==='*'&&existing)return null;
    const v={key,customMetadata:options.customMetadata,etag:'etag'+(++this.rev),text:async()=>content,json:async()=>JSON.parse(content)};
    this.objects.set(key,v);
    return v;
  }
  async get(key){return this.objects.get(key)||null}
  async list({prefix,limit,cursor}){
    const a=[...this.objects.values()].filter(x=>x.key.startsWith(prefix));
    const start=Number(cursor||0),end=start+Math.min(limit,3);
    return {objects:a.slice(start,end),truncated:end<a.length,cursor:String(end)};
  }
}
export function local(bucket=new MemoryBucket()){
  return createServer(async(req,res)=>{
    try{
      const chunks=[];for await(const c of req)chunks.push(c);
      const u=new URL(req.url,'http://127.0.0.1');
      const request=new Request(u,{method:req.method,headers:req.headers,body:chunks.length?Buffer.concat(chunks):undefined});
      const output=await app.fetch(request,{BUCKET:bucket});
      res.writeHead(output.status,Object.fromEntries(output.headers));
      res.end(Buffer.from(await output.arrayBuffer()));
    }catch{res.writeHead(500);res.end('Local preview error')}
  });
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
  local().listen(4173,'127.0.0.1',()=>console.log('Ephemeral preview available on http://127.0.0.1:4173'));
}
