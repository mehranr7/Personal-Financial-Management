// @vitest-environment node
import {expect,it} from "vitest";
import {offlineLedger,type SyncState} from "./offline";
import type { Store } from "./vault";

function setup(){
  const pages=new Map<string,unknown>();
  const store:Store={
    async read<T>(path:string){ return structuredClone(pages.get(path)) as T|undefined; },
    async write(path:string,data:unknown){ pages.set(path,structuredClone(data)); }
  };
  let online=true, calls=0;
  let state:SyncState;
  const row={id:"t",sync_version:"a",description:"Market",amount:"-5",category_id:"c",posting_date:"2030-01-03",user_note:""};
  const start=()=>offlineLedger(store,async(path,opts)=>{
    if(!online)throw Error("Offline");
    if(path.startsWith("/transactions?"))return Response.json({items:[row],total:1});
    if(path==="/mobile/changes/transactions/t"){
      calls++;
      const edit=JSON.parse(String(opts.body));
      if(edit.sync_version!==row.sync_version)return Response.json({}, {status:409});
      Object.assign(row,edit,{sync_version:"b"});
      return Response.json(row);
    }
    if(path==="/categories")return Response.json([{id:"food",name:"Food"},{id:"c",parent_id:"food",name:"Groceries"}]);
    return Response.json([]);
  },s=>{state=s;},()=>{});
  return {row,start,store,connected:(v:boolean)=>{online=v;},status:()=>state,calls:()=>calls};
}
const edit=(note:string)=>({method:"PATCH",body:JSON.stringify({user_note:note,sync_version:"a"})});
it.each([true,false])("keeps a durable queue and reconciles with desktop conflict=%s",async conflict=>{
  const x=setup();
  let app=await x.start();
  await app.sync();
  x.connected(false);
  await app.sync();
  expect((await app.request("/transactions/t",edit("one"))).status).toBe(202);
  await app.request("/transactions/t",edit("phone"));
  expect(x.status().pending).toBe(1);
  app.close();
  app=await x.start();
  await app.sync();
  const saved=await app.request("/transactions?search=phone&category_id=food",{});
  expect((await saved.json()).items[0].user_note).toBe("phone");
  expect((await app.request("/transactions/t",{method:"DELETE"})).ok).toBe(false);
  expect(x.status().pending).toBe(1);
  if(conflict)Object.assign(x.row,{sync_version:"c",user_note:"desktop"});
  x.connected(true);
  await app.sync();
  await app.sync();
  expect(x.calls()).toBe(1);
  expect(x.status().pending).toBe(0);
  expect(x.status().conflicts).toBe(Number(conflict));
  x.connected(false);
  await app.sync();
  const current=await app.request("/transactions?page=1",{});
  expect((await current.json()).items[0].user_note).toBe(conflict?"desktop":"phone");
});
it("never reports success for an unsaved offline edit or a missing page",async()=>{
  const x=setup();
  x.connected(false);
  const app=await x.start();
  expect((await app.request("/monthly-plan?month=2030-04",{})).ok).toBe(false);
  x.store.write=async()=>{throw Error("quota");};
  await expect(app.request("/transactions/t",edit("test"))).rejects.toThrow("Not saved");
  expect(x.status().pending).toBe(0);
});
