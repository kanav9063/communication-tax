/** JSON-lines bridge used exclusively by the offline publisher test. No network. */
import {createInterface} from 'node:readline';
import {MemoryBucket} from './preview.mjs';
import app from './dist/server/index.js';
const BUCKET=new MemoryBucket();
for await(const line of createInterface({input:process.stdin,crlfDelay:Infinity})){
  const {path,payload}=JSON.parse(line);
  const body=payload&&Buffer.from(payload,'base64').toString();
  const headers=body?{'Content-Type':'application/json','X-ComTax-Write':'journal-v1'}:{};
  const res=await app.fetch(new Request('http://example.invalid'+path,{headers,method:body?'PUT':'GET',body:body||undefined}),{BUCKET});
  console.log(JSON.stringify([res.status,await res.json()]));
}
