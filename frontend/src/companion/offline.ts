import type { Store } from "./vault";
import type { Transaction } from "@/types/finance";

type Patch = Record<string,unknown> & {sync_version:string};
type Journal = Record<string,Patch>;
type Remote = (path:string, options:RequestInit)=>Promise<Response>;
export type SyncState = {
  online:boolean; pending:number; conflicts:number; saved?:number; error?:string; preparing?:boolean;
};
type Page = {time:number; body:unknown};
const journalKey="pending";
const editable=/^\/(transactions|savings-goals|budgets|recurring-payments)\/[a-zA-Z0-9_-]+$/;
const error=(detail:string,status=503)=>Response.json({detail},{status});

type Category={id:string;name:string;parent_id?:string|null};
export function filterLedger(items:Transaction[],params:URLSearchParams,categories:Category[]=[]) {
  const page=Number(params.get("page")||1), page_size=Number(params.get("page_size")||25);
  const search=params.get("search")?.toLowerCase();
  const family=new Set([params.get("category_id")]);
  if(params.get("category_id")) {
    for (const id of family) {
      for (const c of categories) if (c.parent_id===id) family.add(c.id);
    }
    if (categories.some(c=>family.has(c.id)&&c.name==="Uncategorized")) family.add(null);
  }
  const result=items.filter(t=>{
    if (search && ![t.description,t.user_note,t.counterparty,t.ultimate_creditor].some(s=>s?.toLowerCase().includes(search))) return false;
    if (params.get("merchant_id") && params.get("merchant_id")!==t.merchant_id) return false;
    if (params.get("category_id") && !(t.splits?.length
      ? t.splits.some(s=>family.has(s.category_id)) : family.has(t.category_id??null))) return false;
    if (params.get("transaction_id") && params.get("transaction_id")!==String(t.id)) return false;
    if (params.get("date_from") && t.posting_date<params.get("date_from")!) return false;
    if (params.get("date_to") && t.posting_date>params.get("date_to")!) return false;
    return (["account_id","transaction_type","status","needs_review"] as const)
      .every(k=>!params.get(k)||String(t[k])===params.get(k));
  });
  const sort=params.get("sort_by");
  function value(t:Transaction) {
    switch(sort) {
      case "account":return t.account_name;
      case "category":return t.category_name || "Uncategorized";
      case "merchant":return t.merchant_name || t.description;
      case "status":return t.status;
      default:return t.posting_date;
    }
  }
  const direction=params.get("sort_direction")==="asc"?1:-1;
  result.sort((a,b)=>direction*(sort==="amount"?Number(a.amount)-Number(b.amount):
    (value(a)||"").localeCompare(value(b)||"")));
  return {page,page_size,total:result.length,items:result.slice((page-1)*page_size,page*page_size)};
}

export async function offlineLedger(store:Store,remote:Remote,notify:(s:SyncState)=>void,changed:()=>void) {
  let pending=await store.read<Journal>(journalKey) ?? {};
  let closed=false;
  let checking=false;
  let writing=Promise.resolve();
  let state:SyncState={online:false,pending:Object.keys(pending).length,conflicts:0,saved:await store.read<number>("last-sync")};
  notify(state);
  const update=(patch:Partial<SyncState>)=>{
    state={...state,...patch,pending:Object.keys(pending).length};
    if (!closed) notify(state);
  };
  function serial<T>(work:()=>Promise<T>) {
    const next=writing.then(work);
    writing=next.then(()=>{},()=>{});
    return next;
  }
  async function save(next:Journal) {
    await store.write(journalKey,next);
    pending=next;
    update({});
  }
  async function send(path:string,options:RequestInit) {
    if (closed) throw Error("Locked");
    const result=await remote(path,options);
    if (closed) throw Error("Locked");
    return result;
  }
  async function flush() {
    let count=0;
    for (const [path,patch] of Object.entries(pending)) {
      if (closed) break;
      const response=await send("/mobile/changes"+path,{method:"POST",body:JSON.stringify(patch)});
      if (!response.ok && response.status!==409 && response.status!==422) {
        update({error:"Sync incomplete. Check your desktop version and connection."});
        break;
      }
      const next={...pending};
      delete next[path];
      await save(next);
      if (!response.ok) update({conflicts:state.conflicts+1});
      count++;
    }
    return count;
  }
  async function cache(path:string,body:unknown) {
    try {
      await store.write(path,{time:Date.now(),body});
    } catch {update({error:"Device storage full or unavailable. Offline copy incomplete."});}
  }
  async function overlay(kind:string,rows:Record<string,unknown>[]) {
    if (!Object.keys(pending).length) return rows;
    const categories=kind==="/transactions" ? (await store.read<Page>("/categories"))?.body as {id:string;name:string}[] : undefined;
    return rows.map(row=>{
      const patch=pending[kind+"/"+row.id];
      if (!patch || patch.sync_version!==row.sync_version) return row;
      const copy={...row,...patch};
      if (categories && "category_id" in patch) copy.category_name=categories.find(c=>c.id===patch.category_id)?.name ?? null;
      if (kind==="/recurring-payments" && "active" in patch) copy.status=patch.active?"active":"inactive";
      if (kind==="/budgets") copy.month=row.month;
      return copy;
    });
  }
  async function read(path:string) {
    const [kind,query]=path.split("?");
    const params=new URLSearchParams(query);
    let page:Page|undefined;
    if (state.online) {
      try {
        const response=await send(path,{});
        if (!response.ok) return response;
        const body=await response.json();
        if (!path.startsWith("/monthly-report/export")) await cache(path,body);
        page={body,time:Date.now()};
      } catch { update({online:false}); }
    }
    if (!page && kind==="/transactions" && !params.has("classification_gap") && params.get("spending_tree")!=="true") {
      const ledger=await store.read<Page>("ledger");
      if (ledger) {
        const rows=await overlay(kind,ledger.body as Record<string,unknown>[]);
        const categories=params.get("category_id")?(await store.read<Page>("/categories"))?.body as Category[]:undefined;
        return Response.json(filterLedger(rows as unknown as Transaction[],params,categories));
      }
    }
    page??=await store.read<Page>(path);
    if (!page) return error("Not saved on this phone yet. Open this view once with your desktop connected.");
    const body=page.body;
    if (kind==="/transactions" && body && typeof body==="object" && "items" in body && Array.isArray(body.items))
      return Response.json({...body,items:await overlay(kind,body.items)});
    if (Array.isArray(body)) return Response.json(await overlay(kind,body));
    return Response.json(body);
  }
  async function request(path:string,options:RequestInit) {
    const method=options.method??"GET";
    if (method==="GET") return read(path);
    if (method==="PATCH" && editable.test(path) && typeof options.body==="string") {
      const patch:Patch=JSON.parse(options.body);
      if (patch.sync_version && !patch.remember_category) {
        return serial(async()=>{
          if (closed) throw Error("Locked");
          if (pending[path] && pending[path].sync_version!==patch.sync_version)
            return error("An older edit is waiting to sync. Reconnect first.",409);
          const edit={...pending[path],...patch};
          if (state.online && !pending[path]) {
            try {
              const reply=await send("/mobile/changes"+path,{method:"POST",body:JSON.stringify(edit)});
              if (reply.status===409) {update({conflicts:state.conflicts+1}); changed();}
              if (reply.ok) void prepare();
              return reply;
            } catch {update({online:false});}
          }
          try {await save({...pending,[path]:edit});}
          catch {throw Error("Not saved. Check free space on the phone and retry.");}
          return Response.json({...edit,id:path.split("/").at(-1)},{status:202});
        });
      }
    }
    if (!state.online) return error("This action requires the desktop. Individual edits can be saved offline without merchant rules.");
    try {
      const response=await send(path,options);
      if (response.ok && method!=="GET") void prepare();
      return response;
    } catch {
      update({online:false});
      return error("Connection lost. Check the desktop before repeating the change.");
    }
  }

  let preparing=false;
  let repeat=false;
  async function prepare() {
    if (preparing) {repeat=true;return;}
    preparing=true;
    update({preparing:true});
    const now=new Date();
    const month=(shift:number)=>new Date(Date.UTC(now.getFullYear(),now.getMonth()+shift,1)).toISOString().slice(0,7);
    const m=month(0);
    try {
      const paths=["/monthly-plan?month="+m,"/accounts","/categories","/savings-goals","/budgets?month="+m,
        "/budget-limit?month="+m,"/recurring-payments?include_archived=true","/recurring-payments/forecast?months=6",
        "/monthly-plan?month="+month(-1),"/monthly-plan?month="+month(1),"/categories/spending-tree",
        "/category-rules","/classification/merchant-queue","/ml/status","/what-if?month="+m,
        "/insights?month="+m,"/forecast-settings","/planning/opportunities?months=6"];
      for (const path of paths.slice(0,3)) {
        if (closed || !state.online) return;
        await read(path);
      }
      const accounts=(await store.read<Page>("/accounts"))?.body;
      if(Array.isArray(accounts)) for(const a of accounts) paths.push("/accounts/"+encodeURIComponent(a.id)+"?month="+m);
      const rows:Transaction[]=[];
      let total=0;
      for(let page=1; page<=50 && !closed && state.online; page++) {
        const result=await send("/transactions?page="+page+"&page_size=200&sort_by=date&sort_direction=desc",{});
        if (!result.ok) break;
        const data=await result.json();
        if (page===1) total=data.total;
        if (data.total!==total || !Array.isArray(data.items)) break;
        rows.push(...data.items);
        if (rows.length===total || page===50) {
          if (new Set(rows.map(r=>r.id)).size!==rows.length) break;
          const time=Date.now();
          await store.write("ledger",{time,body:rows});
          await store.write("last-sync",time);
          update({saved:time});
          if (total>rows.length) update({error:"Only the latest 10,000 transactions are available offline."});
          break;
        }
      }
      for(const path of paths.slice(3)) {
        if (closed || !state.online) return;
        await read(path);
      }
    } catch (e) {
      if (e instanceof DOMException) update({error:"Offline copy could not be saved. Check device storage."});
      else update({online:false});
    }
    finally {
      preparing=false;
      update({preparing:false});
      if (repeat && !closed && state.online) {repeat=false;void prepare();}
    }
  }

  async function sync(force=false) {
    if (checking || closed) return;
    checking=true;
    try {
      const response=await send("/health",{});
      if (!response.ok) throw Error();
      const reconnect=!state.online;
      update({online:true});
      const sent=await serial(flush);
      if (reconnect||sent||force||Date.now()-(state.saved??0)>300000) {
        changed();
        await prepare();
      }
    } catch {update({online:false});}
    finally {checking=false;}
  }
  return {request,sync,close:()=>{closed=true;},dismiss:()=>update({conflicts:0,error:undefined})};
}
